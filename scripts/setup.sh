#!/usr/bin/env bash
# ============================================================
# Lish OS — Project setup script
# Copies .env.example → .env if it doesn't exist yet,
# validates required tools, and installs local dependencies.
# ============================================================
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# ── Colour helpers ─────────────────────────────────────────────
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
CYAN='\033[0;36m'; RESET='\033[0m'
info()    { echo -e "${CYAN}[setup]${RESET} $*"; }
success() { echo -e "${GREEN}[setup]${RESET} $*"; }
warn()    { echo -e "${YELLOW}[setup]${RESET} $*"; }
error()   { echo -e "${RED}[setup]${RESET} $*" >&2; exit 1; }

# ── Prerequisite checks ────────────────────────────────────────
check_tool() {
  local tool=$1 min_version=$2
  if ! command -v "$tool" &>/dev/null; then
    error "$tool is not installed. Please install it first."
  fi
  success "$tool found: $(command -v "$tool")"
}

info "Checking prerequisites..."
check_tool docker   "26"
check_tool node     "22"
check_tool python3  "3.12"
check_tool npm      ""
check_tool git      ""

# Verify docker compose V2 (plugin syntax)
if ! docker compose version &>/dev/null; then
  error "Docker Compose V2 plugin not found. Update Docker Desktop or install the compose plugin."
fi
success "docker compose V2 found"

# ── Environment file ───────────────────────────────────────────
ENV_FILE="$REPO_ROOT/.env"
ENV_EXAMPLE="$REPO_ROOT/.env.example"

if [[ -f "$ENV_FILE" ]]; then
  warn ".env already exists — skipping copy"
else
  cp "$ENV_EXAMPLE" "$ENV_FILE"
  success ".env created from .env.example"
  warn "Review and update passwords in .env before starting the stack!"
fi

# ── Frontend deps ──────────────────────────────────────────────
info "Installing frontend dependencies..."
(cd "$REPO_ROOT/frontend" && npm install)
success "Frontend dependencies installed"

# ── Backend virtualenv ─────────────────────────────────────────
VENV_DIR="$REPO_ROOT/backend/.venv"
if [[ ! -d "$VENV_DIR" ]]; then
  info "Creating backend virtual environment..."
  python3 -m venv "$VENV_DIR"
fi

info "Installing backend dependencies..."
"$VENV_DIR/bin/pip" install --upgrade pip --quiet
"$VENV_DIR/bin/pip" install -r "$REPO_ROOT/backend/requirements.txt" --quiet
success "Backend dependencies installed"

echo ""
success "Setup complete! Run the following to start the stack:"
echo -e "  ${CYAN}docker compose up --build${RESET}"
