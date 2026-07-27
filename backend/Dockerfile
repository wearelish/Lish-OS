# ============================================================
# Lish OS — Backend Dockerfile
# Multi-stage build: builder → production
# ============================================================

# ── Stage 1: builder ──────────────────────────────────────────
FROM python:3.12-slim AS builder

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build

# Copy and install Python dependencies into a prefix we can copy later
COPY requirements.txt .
RUN pip install --upgrade pip \
    && pip install --prefix=/install --no-cache-dir -r requirements.txt


# ── Stage 2: production ───────────────────────────────────────
FROM python:3.12-slim AS production

# Install only the runtime system libraries needed
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Create a non-root user
RUN groupadd --gid 1001 appgroup \
    && useradd --uid 1001 --gid appgroup --shell /bin/bash --create-home appuser

WORKDIR /app

# Copy installed packages from builder
COPY --from=builder /install /usr/local

# Copy application source
COPY --chown=appuser:appgroup . .

# Switch to non-root user
USER appuser

# Expose the application port
EXPOSE 8000

# Healthcheck (mirrors docker-compose healthcheck)
HEALTHCHECK --interval=10s --timeout=5s --start-period=10s --retries=5 \
    CMD curl -f http://localhost:8000/api/v1/health || exit 1

# Default environment — overridden by docker-compose / k8s
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    BACKEND_HOST=0.0.0.0 \
    BACKEND_PORT=8000 \
    BACKEND_WORKERS=1

CMD ["sh", "-c", "uvicorn app.main:app \
    --host ${BACKEND_HOST} \
    --port ${BACKEND_PORT} \
    --workers ${BACKEND_WORKERS} \
    --proxy-headers \
    --forwarded-allow-ips='*'"]


# ── Stage 3: test ─────────────────────────────────────────────
# Inherits the complete production image unchanged.
# The tests/ directory is NOT baked in — it is mounted at runtime
# by docker-compose.test.yml, keeping the production image clean.
# This stage is ONLY used by docker-compose.test.yml — it is never
# pushed to a registry or deployed.
FROM production AS test

# Override the production CMD: run pytest against the tests/ directory.
# pyproject.toml testpaths = ["tests"] is honoured automatically.
# tests/ is provided via a bind mount in docker-compose.test.yml.
# -p no:cacheprovider avoids permission errors writing .pytest_cache
# as the non-root appuser.
CMD ["python", "-m", "pytest", "--tb=short", "-v", "-p", "no:cacheprovider"]
