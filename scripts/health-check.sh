#!/usr/bin/env bash
# ============================================================
# Lish OS — Health check script
# Polls /api/v1/health and pretty-prints the result.
# Usage: ./scripts/health-check.sh [base_url]
# ============================================================
set -euo pipefail

BASE_URL="${1:-http://localhost}"
HEALTH_URL="$BASE_URL/api/v1/health"

GREEN='\033[0;32m'; RED='\033[0;31m'; YELLOW='\033[1;33m'
CYAN='\033[0;36m'; RESET='\033[0m'

echo -e "${CYAN}Checking health at:${RESET} $HEALTH_URL"

HTTP_CODE=$(curl -s -o /tmp/lishos_health.json -w "%{http_code}" \
  --connect-timeout 5 --max-time 10 "$HEALTH_URL" || echo "000")

if [[ "$HTTP_CODE" == "000" ]]; then
  echo -e "${RED}✗ Could not connect to $HEALTH_URL${RESET}"
  echo "  Is the stack running? Try: docker compose up --build"
  exit 1
fi

echo -e "HTTP status: ${CYAN}${HTTP_CODE}${RESET}"

if command -v jq &>/dev/null; then
  RESULT=$(jq '.' /tmp/lishos_health.json)
  STATUS=$(jq -r '.status' /tmp/lishos_health.json)
else
  RESULT=$(cat /tmp/lishos_health.json)
  STATUS=$(python3 -c "import json,sys; print(json.load(open('/tmp/lishos_health.json'))['status'])" 2>/dev/null || echo "unknown")
fi

echo ""
echo "$RESULT"
echo ""

if [[ "$STATUS" == "healthy" ]]; then
  echo -e "${GREEN}✓ System healthy${RESET}"
  exit 0
elif [[ "$STATUS" == "degraded" ]]; then
  echo -e "${YELLOW}⚠ System degraded — one or more services are unhealthy${RESET}"
  exit 1
else
  echo -e "${RED}✗ System unhealthy (HTTP $HTTP_CODE)${RESET}"
  exit 1
fi
