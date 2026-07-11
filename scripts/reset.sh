#!/usr/bin/env bash
# ============================================================
# Lish OS — Reset script
# Stops all containers and optionally wipes Docker volumes.
# Usage:
#   ./scripts/reset.sh          # stop containers only
#   ./scripts/reset.sh --volumes # also delete all data volumes
# ============================================================
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

RED='\033[0;31m'; YELLOW='\033[1;33m'; GREEN='\033[0;32m'
CYAN='\033[0;36m'; RESET='\033[0m'
info()  { echo -e "${CYAN}[reset]${RESET} $*"; }
warn()  { echo -e "${YELLOW}[reset]${RESET} $*"; }
error() { echo -e "${RED}[reset]${RESET} $*" >&2; }

WIPE_VOLUMES=false
for arg in "$@"; do
  [[ "$arg" == "--volumes" ]] && WIPE_VOLUMES=true
done

cd "$REPO_ROOT"

if $WIPE_VOLUMES; then
  warn "This will permanently delete all database and cache data."
  read -rp "Are you sure? Type 'yes' to confirm: " confirm
  if [[ "$confirm" != "yes" ]]; then
    info "Aborted."
    exit 0
  fi
  info "Stopping containers and removing volumes..."
  docker compose down --volumes --remove-orphans
  echo -e "${GREEN}✓ Containers and volumes removed${RESET}"
else
  info "Stopping containers (volumes preserved)..."
  docker compose down --remove-orphans
  echo -e "${GREEN}✓ Containers stopped${RESET}"
fi
