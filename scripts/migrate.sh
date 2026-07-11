#!/usr/bin/env bash
# ============================================================
# Lish OS — Database migration script
# Runs Alembic migrations inside the backend container.
# Usage:
#   ./scripts/migrate.sh                  # upgrade to head
#   ./scripts/migrate.sh downgrade -1     # roll back one
#   ./scripts/migrate.sh current          # show current revision
#   ./scripts/migrate.sh history          # show migration history
# ============================================================
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CYAN='\033[0;36m'; GREEN='\033[0;32m'; RESET='\033[0m'
info()    { echo -e "${CYAN}[migrate]${RESET} $*"; }
success() { echo -e "${GREEN}[migrate]${RESET} $*"; }

cd "$REPO_ROOT"

# Default to upgrade head if no argument given
ALEMBIC_CMD="${1:-upgrade head}"
shift 2>/dev/null || true   # consume first arg; remaining passed through

info "Running: alembic $ALEMBIC_CMD $*"
docker compose exec backend alembic $ALEMBIC_CMD "$@"
success "Migration complete"
