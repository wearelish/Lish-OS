# Architecture Overview

## System Diagram

```
                        ┌─────────────────────────────────────┐
                        │              Docker Network          │
                        │                                      │
Browser / Client  ──▶   │  Nginx (:80)                        │
                        │    │                                 │
                        │    ├─── /api/*  ──▶  Backend (:8000) │
                        │    │                  FastAPI        │
                        │    │                    │            │
                        │    │               ┌───┴────┐        │
                        │    │               │Postgres│        │
                        │    │               │ (:5432)│        │
                        │    │               └────────┘        │
                        │    │               ┌────────┐        │
                        │    │               │ Redis  │        │
                        │    │               │ (:6379)│        │
                        │    │               └────────┘        │
                        │    │               ┌────────┐        │
                        │    │               │ Ollama │        │
                        │    │               │(:11434)│        │
                        │    │               └────────┘        │
                        │    │                                 │
                        │    └─── /      ──▶  Frontend (:3000) │
                        │                     Next.js          │
                        └─────────────────────────────────────┘
```

## Services

| Service  | Image / Source          | Port  | Role                        |
|----------|-------------------------|-------|-----------------------------|
| nginx    | nginx:1.27-alpine       | 80    | Reverse proxy, TLS, routing |
| backend  | ./backend (Python 3.12) | 8000  | REST API (FastAPI)          |
| frontend | ./frontend (Node 22)    | 3000  | Web UI (Next.js 15)         |
| postgres | postgres:17-alpine      | 5432  | Primary relational database |
| redis    | redis:7-alpine          | 6379  | Cache, session, pub/sub     |
| ollama   | ollama/ollama:latest    | 11434 | Local LLM runtime           |

## Request Lifecycle

1. Browser sends request to `http://localhost` (Nginx on port 80).
2. Nginx evaluates the path prefix:
   - `/api/*` → proxied to the FastAPI backend container.
   - All other paths → proxied to the Next.js frontend container.
3. FastAPI handles the request, optionally querying PostgreSQL or Redis.
4. Response is returned through Nginx to the client.

## Key Design Decisions

- **Standalone Next.js output** — the frontend Docker image uses `output: "standalone"` so only the minimal Node.js runtime and app files are packaged.
- **Multi-stage Docker builds** — both backend and frontend images use multi-stage builds to separate build tooling from the final production image.
- **Non-root containers** — both application containers run as unprivileged users (`appuser` / `nextjs`).
- **Health checks** — every service declares a Docker health check; `depends_on` with `condition: service_healthy` enforces correct startup order.
- **Structured logging** — the backend uses `structlog` for JSON-formatted logs in production and pretty console output in development.
