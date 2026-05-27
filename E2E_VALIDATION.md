# ORACLE E2E Validation Guide

> Run end-to-end validation against a fresh install before declaring it ready.

---

## What to validate

A single host install should pass all items before moving into production.

---

## Prerequisites

Before starting, ensure:

1. All services are running: `docker compose ps` shows all containers `running` or `healthy`.
2. Your `.env` is filled in with real keys.
3. Postman or `curl` is available.

---

## Step 1: Smoke test infrastructure

Run the smoke test script:

```bash
./tests/smoke_test.sh
```

Expected output:

```
[PASS] PostgreSQL listening on 15432
[PASS] NATS listening on 4222
[PASS] Qdrant listening on 16333
[PASS] Neo4j listening on 17474
[PASS] LiteLLM listening on 4000
[PASS] All ORACLE infrastructure services are running
```

If any service is marked `[FAIL]`, investigate with `docker compose logs <service>`.

---

## Step 2: Run the E2E test suite

### Option A: Without LiteLLM (fastest, only tests the pipeline)

```bash
pytest tests/test_e2e_without_litellm.py -xvs
```

This validates ingestion, chunking, and basic vector store operations without calling any LLM. It is the recommended first-run check.

**Expected result:** All tests pass. `tests/e2e_results_no_litellm.json` should have `failed: 0`.

### Option B: Full E2E with LiteLLM

```bash
pytest tests/test_complete_e2e.py -xvs
```

This runs the full investigation loop and talks to the LiteLLM gateway. Requires:

- Working LLM provider (OpenRouter, Groq, or Gemini)
- LiteLLM proxy is healthy
- GPU services may be needed for embedding + extraction

**Expected result:** Investigation completes and produces a report.

### Option C: Distributed validation

```bash
pytest tests/test_e2e_distributed_validation.py -xvs
```

This validates the multi-worker, multi-node setup. Requires at least 2 workers running on different hosts.

---

## Step 3: Manual verification checklist

### Verify LiteLLM proxy

```bash
curl -s http://localhost:4000/health
```

Expected: `{"status":"ok","model":"..."}`

### Verify embedding generation

```bash
curl -X POST http://localhost:7997/embed \
  -H "Content-Type: application/json" \
  -d '{"inputs": ["This is a test sentence."]}'
```

Expected: A JSON object with a float32 vector array.

### Verify entity extraction

```bash
curl -X POST http://localhost:8001/extract \
  -H "Content-Type: application/json" \
  -d '{"text": "Apple Inc. is headquartered in Cupertino, California."}'
```

Expected: A JSON array of entities with `label` and `text`. At minimum, an `ORG` and a `LOC` entity.

### Verify graph writes

```bash
# Connect to Neo4j
psql -h localhost -p 15432 -U oracle -d oracle
# or using the Neo4j browser at http://localhost:17474
# Check if any nodes exist after ingestion
MATCH (n) RETURN count(n)
```

If the pipeline ran successfully, you should see `count(n) > 0`.

---

## Step 4: Performance sanity check

Run the throughput benchmark:

```bash
pytest tests/test_comprehensive_throughput.py -xvs
```

Expected: All tests pass within a reasonable time (<120 seconds total).

---

## Step 5: Error resilience test

Simulate a worker crash during ingestion:

```bash
# Start a pipeline run
# In another terminal, kill a worker during the run
docker kill oracle-worker
# Check if the task gets re-queued and picked up by another worker
```

This validates: recovery, JetStream redelivery, and that tasks do not silently disappear.

---

## Checklist summary

| # | Step | Command / Expected |
|---|------|-------------------|
| 1 | Smoke test | `./tests/smoke_test.sh` — all pass |
| 2 | E2E (no LLM) | `pytest tests/test_e2e_without_litellm.py` — all pass |
| 3 | E2E (full) | `pytest tests/test_complete_e2e.py` — investigation completes |
| 4 | Manual LiteLLM | `curl localhost:4000/health` — OK |
| 5 | Manual TEI | `curl localhost:7997/embed` — returns vectors |
| 6 | Manual GLiNER | `curl localhost:8001/extract` — returns entities |
| 7 | Manual Neo4j | `MATCH (n) RETURN count(n)` — count > 0 |
| 8 | Throughput | `pytest tests/test_comprehensive_throughput.py` — pass |
| 9 | Resilience | Kill worker, verify re-delivery — task completes |

---

*Last updated: 2026-05-17*
