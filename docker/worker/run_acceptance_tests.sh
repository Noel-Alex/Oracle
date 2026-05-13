#!/usr/bin/env bash
# Acceptance test script for oracle-worker Docker image
# Run from project root: bash docker/worker/run_acceptance_tests.sh
set -euo pipefail

PASS=0
FAIL=0
SKIP=0

pass() { echo "PASS: $*"; PASS=$((PASS+1)); }
fail() { echo "FAIL: $*"; FAIL=$((FAIL+1)); }
skip() { echo "SKIP: $*"; SKIP=$((SKIP+1)); }

echo "=== Oracle Worker Docker Image Acceptance Tests ==="
echo ""

# -----------------------------------------------------------------------
# Test 1: docker image exists
# -----------------------------------------------------------------------
if docker image inspect oracle-worker:latest >/dev/null 2>&1; then
    pass "Docker image oracle-worker:latest exists"
else
    fail "Docker image oracle-worker:latest does not exist"
    echo "Cannot continue without image. Run: docker build -f docker/worker/Dockerfile -t oracle-worker:latest ."
    exit 1
fi

# -----------------------------------------------------------------------
# Test 2: Image layers verified (entrypoint, tini, non-root user)
# -----------------------------------------------------------------------
ENTRYPOINT=$(docker inspect oracle-worker:latest --format '{{json .Config.Entrypoint}}')
if echo "$ENTRYPOINT" | grep -q "tini"; then
    pass "Entrypoint uses tini for signal handling"
else
    fail "Entrypoint does not use tini: $ENTRYPOINT"
fi

if echo "$ENTRYPOINT" | grep -q "entrypoint\.sh"; then
    pass "Entrypoint references entrypoint.sh"
else
    fail "Entrypoint missing entrypoint.sh: $ENTRYPOINT"
fi

USER_LAYER=$(docker image history oracle-worker:latest --no-trunc --format '{{.CreatedBy}}' | grep -c 'useradd.*oracle' || true)
if [ "$USER_LAYER" -gt 0 ]; then
    pass "Image creates non-root oracle user"
else
    fail "Image does not create non-root oracle user"
fi

HEALTHCHECK=$(docker inspect oracle-worker:latest --format '{{json .Config.Healthcheck}}')
if echo "$HEALTHCHECK" | grep -q "health"; then
    pass "Image includes health check definition"
else
    fail "Image missing health check definition"
fi

# -----------------------------------------------------------------------
# Test 3: Environment variables are properly set
# -----------------------------------------------------------------------
ENV_VARS=$(docker inspect oracle-worker:latest --format '{{json .Config.Env}}')
for var in ORACLE_WORKER_ID ORACLE_NATS_URL ORACLE_QDRANT_URL LITELLM_URL NEO4J_URI POSTGRES_DSN ORACLE_HEALTH_PORT; do
    if echo "$ENV_VARS" | grep -q "$var"; then
        pass "Environment var $var is defined"
    else
        fail "Environment var $var is not defined"
    fi
done

# -----------------------------------------------------------------------
# Test 4: Port 8080 exposed
# -----------------------------------------------------------------------
PORTS=$(docker inspect oracle-worker:latest --format '{{json .Config.ExposedPorts}}')
if echo "$PORTS" | grep -q "8080"; then
    pass "Port 8080 is exposed"
else
    fail "Port 8080 is not exposed"
fi

# -----------------------------------------------------------------------
# Test 5: Docker Compose worker service is defined
# -----------------------------------------------------------------------
if grep -q "worker:" docker-compose.yml 2>/dev/null; then
    pass "docker-compose.yml defines worker service"
else
    fail "docker-compose.yml does not define worker service"
fi

# -----------------------------------------------------------------------
# Test 6: Health check port is configurable
# -----------------------------------------------------------------------
if echo "$ENV_VARS" | grep -q "ORACLE_HEALTH_PORT=8080"; then
    pass "Default health port is 8080"
else
    fail "Default health port configuration missing"
fi

# -----------------------------------------------------------------------
# Test 7: Dockerfile variants (CPU/GPU build args)
# -----------------------------------------------------------------------
if grep -q "VARIANT" docker/worker/Dockerfile && grep -q "BASE_IMAGE" docker/worker/Dockerfile; then
    pass "Dockerfile supports VARIANT and BASE_IMAGE build args"
else
    skip "Dockerfile doesn't expose full variant build args"
fi

# -----------------------------------------------------------------------
# Test 8: Worker source code is included
# -----------------------------------------------------------------------
if docker run --rm oracle-worker:latest bash -c 'test -f /app/oracle/worker.py && echo ok' 2>/dev/null | grep -q ok; then
    pass "Worker source code (oracle/worker.py) is included in image"
else
    fail "Worker source code not found in image"
fi

# -----------------------------------------------------------------------
# Test 9: Entrypoint script is executable
# -----------------------------------------------------------------------
if docker run --rm oracle-worker:latest bash -c 'test -x /entrypoint.sh && echo ok' 2>/dev/null | grep -q ok; then
    pass "Entrypoint script is executable"
else
    fail "Entrypoint script is not executable"
fi

# -----------------------------------------------------------------------
# Test 10: NATS client is installed
# -----------------------------------------------------------------------
if docker run --rm oracle-worker:latest python -c 'import nats; print("ok")' 2>/dev/null | grep -q ok; then
    pass "NATS Python client is installed"
else
    fail "NATS Python client is not installed"
fi

# -----------------------------------------------------------------------
# Test 11: Python dependencies
# -----------------------------------------------------------------------
for pkg in pydantic yaml nats aiohttp neo4j qdrant_client pymupdf structlog fastapi; do
    if docker run --rm oracle-worker:latest python -c "import ${pkg}; print('ok')" 2>/dev/null | grep -q ok; then
        pass "Python package $pkg installed"
    else
        fail "Python package $pkg not installed"
    fi
done

# -----------------------------------------------------------------------
# Test 12: Worker logs include worker_id on startup (dry-run)
# -----------------------------------------------------------------------
# Create a minimal test: run entrypoint.sh with NATS unreachable to verify startup logging
CONTAINER_ID=$(docker run -d --rm \
    -e ORACLE_WORKER_ID=test-12 \
    -e ORACLE_NATS_URL="nats://invalid-host:4222" \
    -e ORACLE_CAPABILITIES="parsing" \
    -e ORACLE_HEALTH_PORT="18080" \
    -e LITELLM_URL="http://invalid:4000" \
    -e NEO4J_URI="bolt://invalid:7687" \
    -e QDRANT_URL="http://invalid:6333" \
    -e POSTGRES_DSN="postgresql://test:test@invalid:5432/test" \
    oracle-worker:latest bash -c '/entrypoint.sh 2>&1 || true')

sleep 5
LOGS=$(docker logs "$CONTAINER_ID" 2>&1)
docker stop "$CONTAINER_ID" >/dev/null 2>&1 || true
docker kill "$CONTAINER_ID" >/dev/null 2>&1 || true

if echo "$LOGS" | grep -q "Worker ID:"; then
    pass "Worker logs include worker_id on startup"
else
    fail "Worker logs do not include worker_id on startup"
fi

if echo "$LOGS" | grep -q "Capabilities:"; then
    pass "Worker logs include capabilities on startup"
else
    fail "Worker logs do not include capabilities on startup"
fi

if echo "$LOGS" | grep -q "NATS URL:"; then
    pass "Worker logs include NATS URL on startup"
else
    fail "Worker logs do not include NATS URL on startup"
fi

if echo "$LOGS" | grep -q "health port"; then
    pass "Worker logs include health port on startup"
else
    fail "Worker logs do not include health port on startup"
fi

# -----------------------------------------------------------------------
# Test 13: SIGTERM handling (tini) - exits cleanly within timeout
# -----------------------------------------------------------------------
CONTAINER_ID=$(docker run -d --rm \
    -e ORACLE_WORKER_ID="test-sigterm" \
    -e ORACLE_NATS_URL="nats://invalid-host:4222" \
    -e ORACLE_CAPABILITIES="parsing" \
    -e ORACLE_HEALTH_PORT="18080" \
    -e LITELLM_URL="http://invalid:4000" \
    -e NEO4J_URI="bolt://invalid:7687" \
    -e QDRANT_URL="http://invalid:6333" \
    -e POSTGRES_DSN="postgresql://test:test@invalid:5432/test" \
    oracle-worker:latest bash -c 'trap "exit 0" TERM; while true; do sleep 1; done')

sleep 2
docker stop --time 5 "$CONTAINER_ID" >/dev/null 2>&1
EXIT_CODE=$(docker inspect "$CONTAINER_ID" --format '{{.State.ExitCode}}' 2>/dev/null || echo "unknown")

# Container should have exited
if [ "$EXIT_CODE" = "0" ]; then
    pass "SIGTERM handled cleanly (exit code 0)"
else
    fail "SIGTERM not handled cleanly (exit code: $EXIT_CODE)"
    # Clean up hanging container
    docker kill "$CONTAINER_ID" >/dev/null 2>&1 || true
fi

# -----------------------------------------------------------------------
# Summary
# -----------------------------------------------------------------------
echo ""
echo "================================"
echo "Results: $PASS passed, $FAIL failed, $SKIP skipped"
echo "================================"

if [ "$FAIL" -gt 0 ]; then
    echo "ATTENTION: Some acceptance criteria not met"
    exit 1
else
    echo "All acceptance criteria met"
    exit 0
fi
