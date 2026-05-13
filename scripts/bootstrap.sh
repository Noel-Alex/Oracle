#!/bin/bash
# ORACLE Phase 0 — Bootstrap script
# Handles: cleanup of legacy containers, compose launch, health waiting,
#          NATS stream initialization.
#
# Usage:  ./bootstrap.sh
# Run from the directory containing docker-compose.yml

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m'

info()   { echo -e "${GREEN}[OK]${NC}  $*"; }
warn()   { echo -e "${YELLOW}[WARN]${NC} $*"; }
err()    { echo -e "${RED}[ERR]${NC} $*"; }

echo "============================================"
echo "  ORACLE Phase 0 — Infrastructure Bootstrap"
echo "============================================"
echo

# ── 1. Stop legacy standalone containers managed by compose now ──
LEGACY_CONTAINERS=(oracle-nats oracle-qdrant oracle-neo4j)

for c in "${LEGACY_CONTAINERS[@]}"; do
    if docker ps -a --format '{{.Names}}' | grep -qx "$c"; then
        running=$(docker ps --format '{{.Names}}' | grep -cx "$c" || true)
        if [ "$running" -gt 0 ]; then
            warn "Stopping legacy container: $c"
            docker stop "$c" 2>/dev/null || true
            # Remove it so compose can recreate with new config
            docker rm "$c" 2>/dev/null || true
            info "Removed: $c"
        fi
    fi
done

# ── 2. Pull images ──
echo
echo "Pulling images..."
docker compose pull

# ── 3. Start services ──
echo
echo "Starting all services..."
docker compose up -d

# ── 4. Wait for health ──
echo
echo "Waiting for services to become healthy..."

# PostgreSQL — wait for pg_isready
echo -n "  PostgreSQL..."
timeout=60
while [ $timeout -gt 0 ]; do
    if docker exec oracle-postgres pg_isready -U oracle -d oracle &>/dev/null; then
        echo ""
        info "PostgreSQL healthy"
        break
    fi
    echo -n "."
    sleep 2
    timeout=$((timeout - 2))
done
if [ $timeout -le 0 ]; then err "PostgreSQL did not become healthy in time"; fi

# NATS — wait for monitoring endpoint
echo -n "  NATS..."
timeout=30
while [ $timeout -gt 0 ]; do
    status=$(curl -sf http://localhost:8222/healthz 2>/dev/null || echo "fail")
    if [ "$status" = "ok" ]; then
        echo ""
        info "NATS healthy"
        break
    fi
    echo -n "."
    sleep 2
    timeout=$((timeout - 2))
done
if [ $timeout -le 0 ]; then err "NATS did not become healthy in time"; fi

# Qdrant — wait for healthz
echo -n "  Qdrant..."
timeout=30
while [ $timeout -gt 0 ]; do
    status=$(curl -sf http://localhost:16333/healthz 2>/dev/null || echo "fail")
    if [ "$status" = "ok" ]; then
        echo ""
        info "Qdrant healthy"
        break
    fi
    echo -n "."
    sleep 2
    timeout=$((timeout - 2))
done
if [ $timeout -le 0 ]; then warn "Qdrant not yet healthy (still starting)"; fi

# Neo4j — wait for HTTP
echo -n "  Neo4j..."
timeout=120
while [ $timeout -gt 0 ]; do
    status=$(curl -sf http://localhost:17474 2>/dev/null && echo "ok" || echo "fail")
    if [ "$status" = "ok" ]; then
        echo ""
        info "Neo4j healthy"
        break
    fi
    echo -n "."
    sleep 5
    timeout=$((timeout - 5))
done
if [ $timeout -le 0 ]; then warn "Neo4j not yet healthy (still starting, may take 90s)"; fi

# LiteLLM — wait for /health
echo -n "  LiteLLM..."
timeout=90
while [ $timeout -gt 0 ]; do
    status=$(curl -sf http://localhost:4000/health 2>/dev/null && echo "ok" || echo "fail")
    if [ "$status" = "ok" ]; then
        echo ""
        info "LiteLLM healthy"
        break
    fi
    echo -n "."
    sleep 3
    timeout=$((timeout - 3))
done
if [ $timeout -le 0 ]; then warn "LiteLLM not yet healthy (still starting)"; fi

# ── 5. Initialize NATS streams ──
echo
echo "Initializing NATS JetStream streams..."
if command -v python3 &>/dev/null && pip show nats-py &>/dev/null 2>&1; then
    python3 scripts/init-nats-streams.py
elif docker ps --format '{{.Names}}' | grep -qx oracle-nats-init; then
    info "NATS stream init handled by oracle-nats-init container"
else
    warn "No NATS init script available — run docker compose up oracle-nats-init"
fi

# ── 6. Summary ──
echo
echo "============================================"
echo "  Service endpoints:"
echo "============================================"
echo "  PostgreSQL:  localhost:15432 (oracle/oracle_secret)"
echo "  NATS:        localhost:4222"
echo "  NATS mon:    localhost:8222"
echo "  LiteLLM:     localhost:4000"
echo "  Neo4j:       localhost:17474 (browser), localhost:17687 (bolt)"
echo "  Qdrant:      localhost:16333"
echo "============================================"
echo
info "Phase 0 infrastructure is ready."
