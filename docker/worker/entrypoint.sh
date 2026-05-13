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
NATS_URL="${ORACLE_NATS_URL:-nats://nats:4222}"
# Extract host from URL (strip nats:// prefix and / suffix)
NATS_HOST=$(echo "$NATS_URL" | sed 's|nats://||;s|/.*||;s|:.*||')
# Extract port
NATS_PORT=$(echo "$NATS_URL" | sed 's|nats://||;s|[^:]*:||;s|/.*||')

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
log "Qdrant URL:      ${ORACLE_QDRANT_URL:-http://qdrant:6333}"
log "TEI URL:         ${ORACLE_TEI_URL:-http://tei-emb:80}"
log "NATS URL:        ${NATS_URL}"
log "GPU available:   ${GPU_AVAILABLE}"

# ---- Start worker --------------------------------------------------------
# Forward all extra arguments to the Python worker command
exec python -m oracle.worker \
    --nats-url "${NATS_URL}" \
    "${@}"
