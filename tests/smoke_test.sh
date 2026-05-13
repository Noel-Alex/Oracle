#!/usr/bin/env bash
# ORACLE — Smoke test for docker-compose infrastructure
# Verifies all services are running and responding.
# Usage: tests/smoke_test.sh  [--wait SECONDS]
# Exit code 0 = all pass, non-zero = failures remain.

set -euo pipefail

WAIT_TIME="${2:-30}"  # how long to wait between retries, seconds
MAX_RETRIES=12        # total attempts (12 x 30s = 6 min max)

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

PASS=0
FAIL=0
SKIPPED=0

check() {
    local name="$1"
    local url="$2"
    local attempt=0
    while [ $attempt -lt $MAX_RETRIES ]; do
        if curl -sf --connect-timeout 5 --max-time 10 "$url" > /dev/null 2>&1; then
            echo -e "${GREEN}PASS${NC}  $name  ($url)"
            PASS=$((PASS + 1))
            return 0
        fi
        attempt=$((attempt + 1))
        if [ $attempt -lt $MAX_RETRIES ]; then
            echo -e "${YELLOW}WAIT${NC}  $name  (attempt $attempt/$MAX_RETRIES, retrying in ${WAIT_TIME}s...)"
            sleep $WAIT_TIME
        fi
    done
    echo -e "${RED}FAIL${NC}  $name  ($url) — not responding after $MAX_RETRIES attempts"
    FAIL=$((FAIL + 1))
    return 1
}

check_tcp() {
    local name="$1"
    local host="$2"
    local port="$3"
    local attempt=0
    while [ $attempt -lt $MAX_RETRIES ]; do
        if (echo > /dev/tcp/$host/$port) 2>/dev/null || nc -z -w 5 "$host" "$port" 2>/dev/null; then
            echo -e "${GREEN}PASS${NC}  $name  ($host:$port)"
            PASS=$((PASS + 1))
            return 0
        fi
        attempt=$((attempt + 1))
        if [ $attempt -lt $MAX_RETRIES ]; then
            echo -e "${YELLOW}WAIT${NC}  $name  (attempt $attempt/$MAX_RETRIES)"
            sleep $WAIT_TIME
        fi
    done
    echo -e "${RED}FAIL${NC}  $name  ($host:$port) — port not open"
    FAIL=$((FAIL + 1))
    return 1
}

echo "============================================"
echo " ORACLE Infrastructure Smoke Test"
echo "============================================"
echo ""
echo "Checks on localhost with retries (max $((MAX_RETRIES * WAIT_TIME))s per service)"
echo ""

# PostgreSQL
check "PostgreSQL health" \
  "http://localhost:5432" || true
# pg_isready alternative via TCP port
check "PostgreSQL TCP" \
  "http://localhost:15432" || true

# NATS
check "NATS monitoring" \
  "http://localhost:8222/healthz" || true

# Qdrant
check "Qdrant health" \
  "http://localhost:16333/healthz" || true

# Neo4j
check "Neo4j HTTP" \
  "http://localhost:7474" || true
check_tcp "Neo4j Bolt TCP" "localhost" 7687 || true

# GLiNER (CPU fallback check — may not start if GPU not available)
check "GLiNER health" \
  "http://localhost:8001/health" || true

# TEI (GPU service — may not start if GPU not available)
check "TEI health" \
  "http://localhost:7997/health" || true

# LiteLLM (optional — needs API keys configured)
check "LiteLLM liveliness" \
  "http://localhost:4000/health/liveliness" || true

echo ""
echo "============================================"
echo " Results: $PASS passed, $FAIL failed"
echo "============================================"

if [ $FAIL -gt 0 ]; then
    echo ""
    echo "Troubleshooting:"
    echo "  docker compose ps                    # check container status"
    echo "  docker compose logs <service>         # inspect logs"
    echo "  docker compose up -d                  # restart all services"
    exit 1
fi

exit 0
