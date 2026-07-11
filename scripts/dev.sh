#!/usr/bin/env bash
# ============================================================
# Lish OS — Start the full development stack
# Builds images if needed, starts all services, and tails logs.
# ============================================================
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

CYAN='\033[0;36m'; RESET='\033[0m'
info() { echo -e "${CYAN}[dev]${RESET} $*"; }

# Ensure .env exists
if [[ ! -f "$REPO_ROOT/.env" ]]; then
  info ".env not found — running setup first..."
  bash "$REPO_ROOT/scripts/setup.sh"
fi

info "Starting Lish OS development stack..."
cd "$REPO_ROOT"

# Build and start in the background; then follow logs
docker compose up --build --detach "$@"

echo ""
info "Services are starting. Waiting for health checks..."
sleep 3

docker compose ps

echo ""
info "URLs:"
echo "  Frontend      →  http://localhost"
echo "  API Docs      →  http://localhost/api/docs"
echo "  Health Check  →  http://localhost/api/v1/health"
echo ""
info "Following logs (Ctrl+C to stop following — services keep running):"
docker compose logs --follow
