# Lish OS — AI Workforce Operating System

> A production-ready platform for building and running AI digital employees.

## Stack

| Layer | Technology |
|---|---|
| Frontend | Next.js 15, React 19, TypeScript, Tailwind CSS |
| Backend | Python 3.12, FastAPI |
| Database | PostgreSQL 17 |
| Cache | Redis 7 |
| AI Runtime | Ollama |
| Reverse Proxy | Nginx |
| Containers | Docker, Docker Compose |

---

## Quick Start

### Prerequisites

- [Docker](https://docs.docker.com/get-docker/) ≥ 26
- [Docker Compose](https://docs.docker.com/compose/) ≥ 2.24

### 1. Configure

```bash
git clone https://github.com/wearelish/Lish-OS.git
cd Lish-OS
cp .env.example .env
# Edit .env — change POSTGRES_PASSWORD and REDIS_PASSWORD at minimum
```

### 2. Start

```bash
docker compose up --build
```

### 3. Open

| URL | Description |
|---|---|
| http://localhost | Frontend (Next.js) |
| http://localhost/api/docs | API documentation (Swagger UI) |
| http://localhost/api/v1/health | Infrastructure health check |
| http://localhost/api/v1/kernel/status | AI Kernel status |

---

## API Endpoints

| Method | Path | Description |
|---|---|---|
| GET | `/api/v1/health` | PostgreSQL + Redis liveness |
| GET | `/api/v1/kernel/status` | Full AI Kernel health report |
| GET | `/api/v1/kernel/runtimes` | Registered inference runtimes |
| GET | `/api/v1/kernel/tools` | Registered tools + schemas |
| GET | `/api/v1/kernel/employees` | Registered employee types |

---

## AI Kernel Architecture

The **Kernel** is the central AI operating system that coordinates every AI subsystem. It is a process-wide singleton initialised at application startup and torn down cleanly on shutdown.

### High-Level Diagram

```
FastAPI Application
    │
    └─── Kernel (singleton)
              │
              ├─── RuntimeManager ──── OllamaRuntime ──→ Ollama container
              │                   └─── (future: OpenAI, vLLM, …)
              │
              ├─── MemoryManager ───── InProcessMemoryProvider (dev)
              │                   └─── (future: Redis, PostgreSQL+pgvector)
              │
              ├─── ToolManager ──────── ToolRegistry (indexed by name/category/tag)
              │
              ├─── EmployeeRegistry ─── (future: ResearcherEmployee, WriterEmployee, …)
              │
              └─── Orchestrator ──────── receives Instructions
                                         resolves ExecutionPlan
                                         routes to Employee → Runtime
```

### Kernel Public API

```python
from app.kernel import kernel

await kernel.initialize()                         # start all subsystems
await kernel.shutdown()                           # stop all subsystems

await kernel.register_runtime("ollama", runtime)  # add inference backend
await kernel.register_tool(my_tool)               # add a callable tool
await kernel.register_memory_provider("redis", p) # add memory backend
kernel.register_employee("researcher", ResearcherEmployee)  # add employee type

report = await kernel.health()                    # aggregate health dict
```

### Subsystems

#### RuntimeManager (`app/runtime/`)

Manages one or more inference backends. Every backend implements `BaseRuntime`:

```python
class MyRuntime(BaseRuntime):
    runtime_name = "my_backend"

    async def initialize(self) -> None: ...
    async def shutdown(self)  -> None: ...
    async def generate(self, request: GenerateRequest) -> GenerateResponse: ...
    async def chat(self, request: ChatRequest) -> ChatResponse: ...
    async def list_models(self) -> list[str]: ...
    async def health(self) -> dict: ...
```

`OllamaRuntime` is the default — it makes real HTTP calls to the Ollama container via `httpx`. Additional runtimes (OpenAI-compatible, vLLM) can be registered without changing any existing code.

#### MemoryManager (`app/memory/`)

Routes read/write/search operations across multiple storage backends. Every backend implements `BaseMemoryProvider`. The `ContextManager` maintains a per-session sliding conversation window that can be serialised to any provider.

| Provider | Status | Use case |
|---|---|---|
| `InProcessMemoryStore` | Sprint 2 stub | Dev/testing only |
| Redis | Sprint 4 | Short-term session memory |
| PostgreSQL + pgvector | Sprint 5 | Long-term semantic memory |

#### ToolManager (`app/tools/`)

Maintains a `ToolRegistry` indexed by name, category, and tag. The execution pipeline validates parameters, calls `tool.run()`, and returns a typed `ToolResult`. Tool schemas follow the OpenAI function-calling format and can be passed directly to compatible model APIs.

```python
class WebSearchTool(BaseTool):
    name        = "web_search"
    description = "Search the web for current information."
    category    = "research"
    tags        = ["search", "internet"]
    parameters  = [ToolParameter("query", type="string", required=True)]

    async def run(self, input: ToolInput) -> ToolResult:
        query = input.require("query")
        ...
        return ToolResult.success_result(output="results here")
```

#### EmployeeRegistry (`app/employees/`)

Maps type names to `BaseEmployee` subclasses and provides a factory method to instantiate employees with injected dependencies (runtime, memory, tools, prompts).

```python
class ResearcherEmployee(BaseEmployee):
    employee_type = "researcher"
    default_model = "llama3:8b"

    async def _execute(self, ctx: TaskContext) -> TaskResult:
        # Build prompt, call runtime, return result
        ...
```

#### Orchestrator (`app/kernel/orchestrator.py`)

Receives `Instruction` objects, resolves an `ExecutionPlan` (employee type, runtime, tools, memory context), and routes execution. Returns `ExecutionResult`. Sprint 3 defines the interface; routing logic is implemented in Sprint 4 when concrete employees exist.

#### PromptManager (`app/prompts/`)

Composes prompts using Jinja2 templates. Built-in templates cover the base system prompt, user turns, and tool-result observations. Override or extend via `PromptManager.register_template()`.

### Lifecycle

```
Application startup
    ├── Redis warmed up
    └── Kernel.initialize()
            ├── RuntimeManager.initialize()
            ├── MemoryManager.initialize()
            ├── ToolManager.initialize()
            ├── EmployeeRegistry created
            ├── Orchestrator wired with all subsystems
            └── OllamaRuntime registered as default

Application shutdown
    ├── Kernel.shutdown()
    │       ├── Orchestrator stopped
    │       ├── EmployeeRegistry stopped
    │       ├── ToolManager.shutdown()
    │       ├── MemoryManager.shutdown()
    │       └── RuntimeManager.shutdown() → OllamaRuntime.shutdown()
    └── Redis closed
```

### Component Lifecycle States

Every managed component progresses through these states:

```
REGISTERED → INITIALIZING → RUNNING → STOPPING → STOPPED
                  └─────────────────────────────→ ERROR
```

---

## Project Structure

```
lish-os/
├── backend/                       FastAPI application
│   ├── app/
│   │   ├── api/v1/                HTTP route handlers
│   │   │   ├── health.py          GET /api/v1/health
│   │   │   └── kernel.py          GET /api/v1/kernel/*
│   │   ├── core/                  Cross-cutting infrastructure
│   │   │   ├── config/            pydantic-settings
│   │   │   ├── logging/           structlog
│   │   │   ├── database/          SQLAlchemy async engine
│   │   │   ├── cache/             Redis async client
│   │   │   └── security/          Hashing utilities
│   │   ├── kernel/                AI operating system
│   │   │   ├── kernel.py          Master Kernel class
│   │   │   ├── orchestrator.py    Task routing engine
│   │   │   ├── registry.py        Generic ComponentRegistry[T]
│   │   │   ├── lifecycle.py       State machine manager
│   │   │   ├── application.py     FastAPI factory (create_app)
│   │   │   └── lifespan.py        Startup / shutdown hooks
│   │   ├── runtime/               Inference backends
│   │   │   ├── runtime.py         BaseRuntime ABC
│   │   │   ├── ollama_runtime.py  OllamaRuntime (httpx)
│   │   │   └── runtime_manager.py Multi-runtime manager
│   │   ├── memory/                Memory providers
│   │   │   ├── memory_provider.py BaseMemoryProvider ABC
│   │   │   ├── memory_manager.py  Multi-provider manager
│   │   │   └── context_manager.py Per-session context window
│   │   ├── tools/                 Callable tools
│   │   │   ├── base_tool.py       BaseTool ABC + schemas
│   │   │   ├── tool_registry.py   Indexed registry
│   │   │   └── tool_manager.py    Execution pipeline
│   │   ├── prompts/               Prompt composition
│   │   │   ├── template_loader.py Jinja2 loader
│   │   │   └── prompt_manager.py  System/user/tool builders
│   │   ├── employees/             AI employee framework
│   │   │   ├── base_employee.py   BaseEmployee ABC
│   │   │   └── employee_registry.py Type registry + factory
│   │   ├── models/                SQLAlchemy ORM models
│   │   ├── schemas/               Pydantic I/O schemas
│   │   ├── repositories/          Data access layer
│   │   ├── services/              Business logic layer
│   │   ├── events/                In-process event bus
│   │   ├── tasks/                 Background task registry
│   │   └── utils/                 Shared helpers
│   ├── alembic/                   Database migrations
│   └── Dockerfile
├── frontend/                      Next.js 15 application
├── docker/                        Nginx + PostgreSQL configs
├── docs/                          Architecture, API, deployment
├── scripts/                       setup.sh, dev.sh, health-check.sh
├── infrastructure/                Terraform skeleton
└── docker-compose.yml
```

---

## Development

### Full stack (recommended)

```bash
docker compose up --build
```

### Backend only (hot-reload)

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### Frontend only

```bash
cd frontend
npm install && npm run dev
```

### Useful commands

```bash
# View all logs
docker compose logs -f

# Open a backend shell
docker compose exec backend bash

# Connect to PostgreSQL
docker compose exec postgres psql -U lishos -d lishos

# Full reset (removes data volumes)
./scripts/reset.sh --volumes
```

---

## Health Checks

```bash
# Infrastructure (PostgreSQL + Redis)
curl http://localhost/api/v1/health

# AI Kernel subsystems
curl http://localhost/api/v1/kernel/status
```

---

## Environment Variables

See [.env.example](.env.example) for all available configuration options.

---

## Sprint History

| Sprint | Focus | Status |
|---|---|---|
| Sprint 1 | Project foundation (Docker, FastAPI, Next.js) | ✅ Done |
| Sprint 2 | Clean Architecture refactor | ✅ Done |
| Sprint 3 | AI Kernel Foundation | ✅ Done |
| Sprint 4 | Concrete AI employees + Orchestrator routing | Planned |
| Sprint 5 | Memory backends (Redis + pgvector) | Planned |

---

## License

MIT
