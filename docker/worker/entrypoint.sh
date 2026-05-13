#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# ORACLE Ingestion Worker Entrypoint
# ---------------------------------------------------------------------------
# Runs the Oracle ingestion worker as a NATS subscriber.
#
# GPU Mutex Integration:
#   - If GPU is available, sets CUDA_VISIBLE_DEVICES and enables GPU mode
#   - Validates GPU accessibility before starting the worker
#   - Falls back to CPU-only if no GPU is present
#
# Usage (inside container):
#   /entrypoint.sh                          # all capabilities
#   /entrypoint.sh embedding,parsing        # subset of capabilities
#   /entrypoint.sh with extra worker args   # forwarded to python
# ---------------------------------------------------------------------------
set -euo pipefail

log() {
    echo "[$(date -u '+%Y-%m-%dT%H:%M:%S')] $*" >&2
}

# ---- GPU detection -------------------------------------------------------
GPU_AVAILABLE=false

if command -v nvidia-smi &>/dev/null && nvidia-smi >/dev/null 2>&1; then
    GPU_AVAILABLE=true
    CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}"
    export CUDA_VISIBLE_DEVICES
    log "GPU detected (CUDA_VISIBLE_DEVICES=${CUDA_VISIBLE_DEVICES})"
else
    log "No GPU detected -- running in CPU-only mode"
fi

# ---- NATS connectivity check ---------------------------------------------
# Support both plain and authenticated NATS URLs
NATS_URL="${ORACLE_NATS_URL:-nats://nats:4222}"
# Use explicit token if provided; fall back to compose default
NATS_AUTH_TOKEN="${NATS_AUTH_TOKEN:-nats_auth_token}"

# Inject auth token into URL if not already embedded in the URL
# For NATS --auth=token, the token goes in the user part: nats://token@host:port
if [ -n "$NATS_AUTH_TOKEN" ] && [[ "$NATS_URL" != *"@"* ]]; then
    NATS_URL=$(echo "$NATS_URL" | sed "s|nats://|nats://${NATS_AUTH_TOKEN}@|")
fi

# Extract host and port from URL (handles nats://, nats://user:pass@, ports)
NATS_HOSTPORT=$(echo "$NATS_URL" | sed 's|nats://||;s|[^/]*@||;s|/.*||')
NATS_HOST=$(echo "$NATS_HOSTPORT" | cut -d: -f1)
NATS_PORT=$(echo "$NATS_HOSTPORT" | cut -d: -f2)
NATS_PORT="${NATS_PORT:-4222}"

log "Waiting for NATS at ${NATS_HOST}:${NATS_PORT}..."
max_retries=30
retry=0
while ! nc -z "$NATS_HOST" "$NATS_PORT" 2>/dev/null; do
    retry=$((retry + 1))
    if [ "$retry" -ge "$max_retries" ]; then
        log "ERROR: Could not connect to NATS after ${max_retries} attempts"
        exit 1
    fi
    log "NATS not ready (attempt $retry/$max_retries) -- sleeping 2s"
    sleep 2
done
log "NATS is reachable at ${NATS_URL}"

# ---- Environment summary -------------------------------------------------
log "Worker ID:       ${ORACLE_WORKER_ID:-auto}"
log "Capabilities:    ${ORACLE_CAPABILITIES:-all}"
log "Health port:     ${ORACLE_HEALTH_PORT:-8080}"
log "NATS URL:        ${ORACLE_NATS_URL:-nats://nats:4222}"
log "LiteLLM URL:     ${LITELLM_URL:-http://litellm:4000}"
log "Neo4j URI:       ${NEO4J_URI:-bolt://neo4j:7687}"
log "Qdrant URL:      ${QDRANT_URL:-http://qdrant:6333}"
log "Postgres DSN:    ${POSTGRES_DSN:-postgresql://oracle:***@postgres:5432/oracle}"
log "GPU available:   ${GPU_AVAILABLE}"

# ---- Start worker --------------------------------------------------------
# Forward all extra arguments to the Python worker command
exec python -m oracle.worker \
    --nats-url "${NATS_URL}" \
    "${@}"
