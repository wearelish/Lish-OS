# Development Guide

## Prerequisites

| Tool           | Minimum version | Install                              |
|----------------|-----------------|--------------------------------------|
| Docker         | 26              | https://docs.docker.com/get-docker/  |
| Docker Compose | 2.24            | included with Docker Desktop          |
| Node.js        | 22 (LTS)        | https://nodejs.org/                  |
| Python         | 3.12            | https://www.python.org/downloads/    |

## Getting Started

### Full stack via Docker (recommended)

```bash
# 1. Copy and configure environment variables
cp .env.example .env

# 2. Build and start all services
docker compose up --build

# 3. Watch logs for a specific service
docker compose logs -f backend
```

### Backend only (hot-reload)

```bash
cd backend
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Run with auto-reload
uvicorn app.main:app --reload --port 8000
```

### Frontend only (hot-reload)

```bash
cd frontend
npm install
npm run dev
```

The dev server starts at http://localhost:3000.

## Environment Variables

Copy `.env.example` to `.env` at the repo root. Docker Compose will pick it up automatically.

Key variables to change for local development:

| Variable          | Default    | Notes                         |
|-------------------|------------|-------------------------------|
| POSTGRES_PASSWORD | changeme   | Use a strong password         |
| REDIS_PASSWORD    | changeme   | Use a strong password         |
| LOG_LEVEL         | INFO       | Set to DEBUG for verbose logs |
| APP_ENV           | development| Controls log format           |

## Running Tests

### Backend

```bash
cd backend
pytest -v
```

### Frontend

```bash
cd frontend
npm run type-check
npm run lint
```

## Database Migrations

```bash
# Create a new migration
cd backend
alembic revision --autogenerate -m "describe your change"

# Apply pending migrations
alembic upgrade head

# Roll back one migration
alembic downgrade -1
```

## Useful Docker Commands

```bash
# Rebuild a single service
docker compose up --build backend

# Open a shell in the backend container
docker compose exec backend bash

# Connect to PostgreSQL
docker compose exec postgres psql -U lishos -d lishos

# Connect to Redis
docker compose exec redis redis-cli -a changeme

# View all container logs
docker compose logs -f

# Stop and remove containers (keeps volumes)
docker compose down

# Stop and remove containers + volumes (full reset)
docker compose down -v
```

## Code Style

- **Backend**: follow PEP 8; `ruff` for linting, `mypy` for type checking.
- **Frontend**: ESLint (`eslint-config-next`), TypeScript strict mode.
