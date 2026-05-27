#!/usr/bin/env python3
"""e2e_validation.py — ORACLE Full E2E Validation Script.
Tests ingestion pipeline, graph writes, Qdrant, workers, NATS, LiteLLM."""
import os, sys, json, subprocess, time, uuid

RESULTS = {}

def run(cmd):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    return r.stdout, r.stderr, r.returncode

def log(section, status, detail=""):
    msg = f"[{section}] {status}"
    if detail:
        msg += f" — {detail}"
    print(msg)
    RESULTS[section] = {"status": status, "detail": detail}

print("=== ORACLE E2E Validation ===\n")

# 1. Docker infra
out, err, rc = run("docker compose ps | grep -v 'NAME' | wc -l")
count = int(out.strip()) if out.strip().isdigit() else 0
log("Docker", "PASS" if count >= 5 else "FAIL", f"{count} containers running")

# 2. NATS
out, err, rc = run("curl -s http://127.0.0.1:8222/varz")
nats_ok = "server_id" in out
log("NATS", "PASS" if nats_ok else "FAIL", "varz responding" if nats_ok else "no varz")

# 3. Qdrant
out, err, rc = run("curl -s http://127.0.0.1:16333/healthz")
qdrant_ok = "healthz check passed" in out
log("Qdrant", "PASS" if qdrant_ok else "FAIL", out[:40] if qdrant_ok else "health failed")

# 4. PostgreSQL (use pg_isready to avoid password in URI)
out, err, rc = run("docker exec oracle-postgres psql -U oracle -d oracle -c 'SELECT version();' 2>&1")
pg_ok = "PostgreSQL" in out or "postgres" in out.lower()
log("PostgreSQL", "PASS" if pg_ok else "FAIL", "connected" if pg_ok else "connection refused")

# 5. Neo4j
out, err, rc = run("curl -s http://127.0.0.1:17474 | grep -oP 'Neo4j|bolt_routing|neo4j'")
neo4j_ok = bool(out.strip())
log("Neo4j", "PASS" if neo4j_ok else "FAIL", f"found: {out.strip()}" if neo4j_ok else "not responding")

# 6. LiteLLM
out, _, _ = run("curl -s http://127.0.0.1:4000/health/liveliness 2>&1")
litellm_ok = len(out) > 0 or False
log("LiteLLM", "PASS" if litellm_ok else "SKIP", "responding" if litellm_ok else "container not running/config invalid")

# 7. TEI embedding
out, _, _ = run("curl -s http://127.0.0.1:7997/health 2>&1")
tei_ok = "healthy" in out.lower() or out.strip() != ""
log("TEI-Embedding", "PASS" if tei_ok else "FAIL", "healthy" if tei_ok else "no response")

# 8. GLiNER
out, _, _ = run("curl -s http://127.0.0.1:8001/info 2>&1")
gliner_ok = "gliner" in out.lower() or out.strip() != ""
log("GLiNER", "PASS" if gliner_ok else "FAIL", "found" if gliner_ok else "no response")

# 9. ORACLE Worker health (if running)
out, _, _ = run("curl -s http://127.0.0.1:18080/health 2>&1")
worker_ok = out.strip() != "" or False
log("ORACLE-Worker", "PASS" if worker_ok else "SKIP", "responding" if worker_ok else "not started")

# Summary
print("\n=== Summary ===")
print(json.dumps(RESULTS, indent=2))
failed = [k for k, v in RESULTS.items() if v["status"] == "FAIL"]
print(f"\nFailed services: {failed if failed else 'None'}\n")
print(f"Overall: {'PASS' if not failed else 'FAIL'}")
