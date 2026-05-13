#!/usr/bin/env bash
set -euo pipefail

# Smoke test for oracle-worker:latest image
echo "=== ORACLE Worker Smoke Test ==="

# Clean up any previous test container
docker rm -f oracle-smoke-test 2>/dev/null || true

# Start the worker container
echo "[1] Starting container..."
CID=$(docker run -d --name oracle-smoke-test \
  --network oracle-network \
  -e ORACLE_WORKER_ID=smoke-test-001 \
  -e ORACLE_NATS_URL=nats://oracle-nats:4222 \
  -e ORACLE_QDRANT_URL=http://oracle-qdrant:6333 \
  -e ORACLE_CAPABILITIES=parsing,embedding,extraction \
  -e ORACLE_HEALTH_PORT=8080 \
  -e LITELLM_URL=http://oracle-gliner:4000 \
  -e NEO4J_URI=bolt://oracle-neo4j:7687 \
  -e POSTGRES_DSN="postgresql://oracle@oracle-postgres:5432/oracle" \
  -p 18080:8080 \
  oracle-worker:latest)

echo "Container ID: ${CID}"

# Wait for startup
echo "[2] Waiting 5s for startup..."
sleep 5

# Check logs for worker_id
echo "[3] Checking logs for worker_id..."
docker logs oracle-smoke-test 2>&1 | grep -i "worker_id\|worker id\|Worker ID" | head -5 || echo "WARNING: No worker_id in logs yet"

# Check logs for subscription info
echo "[4] Checking logs for subscriptions..."
docker logs oracle-smoke-test 2>&1 | grep -i "subscrib\|capabilit" | head -5 || echo "WARNING: No subscription info in logs"

# Check health endpoint
echo "[5] Checking health endpoint..."
curl -sf http://localhost:18080/health 2>&1 && echo " (OK)" || echo "(FAILED or not ready)"

# Check container status
echo "[6] Container status:"
docker inspect oracle-smoke-test --format '{{.State.Status}} (exit code: {{.State.ExitCode}})' 2>&1 || true

# Test SIGTERM handling
echo "[7] Sending SIGTERM..."
docker stop --time 10 oracle-smoke-test 2>&1 || true

# Verify clean exit
echo "[8] Checking graceful shutdown..."
docker logs oracle-smoke-test 2>&1 | grep -i "shutdown\|drain\|closing" | head -5 || echo "WARNING: No shutdown logs found"

EXIT_CODE=$(docker inspect oracle-smoke-test --format '{{.State.ExitCode}}' 2>&1)
echo "Exit code: ${EXIT_CODE}"
if [ "$EXIT_CODE" = "0" ]; then
    echo "PASS: Clean exit on SIGTERM"
else
    echo "WARN: Non-zero exit code (${EXIT_CODE})"
fi

# Cleanup
docker rm oracle-smoke-test 2>/dev/null || true
echo "=== Smoke test complete ==="
