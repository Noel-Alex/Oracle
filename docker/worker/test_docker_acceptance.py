#!/usr/bin/env python3
"""Acceptance tests for docker/worker image verification - parts failing in shell script."""
import subprocess
import json
import sys

def run_docker(*args, timeout=30):
    """Run docker commands and return output."""
    cmd = ["docker"] + list(args)
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return result.stdout + result.stderr, result.returncode

def test_image_exists():
    out, rc = run_docker("image", "inspect", "oracle-worker:latest")
    assert rc == 0, "Image oracle-worker:latest does not exist"
    print("PASS: Docker image exists")

def test_env_vars():
    out, _ = run_docker("inspect", "oracle-worker:latest", "--format", "{{json .Config.Env}}")
    env_list = json.loads(out)
    env_dict = {}
    for e in env_list:
        key, _, val = e.partition("=")
        env_dict[key] = val
    
    required = [
        "ORACLE_WORKER_ID", "ORACLE_NATS_URL", "ORACLE_QDRANT_URL",
        "LITELLM_URL", "NEO4J_URI", "POSTGRES_DSN", "ORACLE_HEALTH_PORT"
    ]
    for key in required:
        if key in env_dict:
            print(f"PASS: Environment var {key} is defined")
        else:
            print(f"FAIL: Environment var {key} is NOT defined")
            return False
    print(f"PASS: All environment variables present: {list(env_dict.keys())}")
    return True

def test_source_code():
    """Verify worker source code exists in image."""
    out, rc = run_docker("run", "--rm", "oracle-worker:latest", "ls", "/app/oracle/worker.py")
    if rc == 0 and "worker.py" in out:
        print("PASS: Worker source code (oracle/worker.py) is in image")
        return True
    else:
        print(f"FAIL: Worker source not found in image: rc={rc}, out={out}")
        return False

def test_entrypoint_executable():
    out, rc = run_docker("run", "--rm", "oracle-worker:latest", "test", "-x", "/entrypoint.sh")
    if rc == 0:
        print("PASS: Entrypoint script is executable")
    else:
        print(f"FAIL: Entrypoint script not executable (rc={rc})")

def test_python_packages():
    packages = [
        "nats", "pydantic", "yaml", "aiohttp", "neo4j", 
        "qdrant_client", "pymupdf", "structlog", "fastapi"
    ]
    for pkg in packages:
        out, rc = run_docker("run", "--rm", "oracle-worker:latest", "python", "-c", f"import {pkg}")
        if rc == 0:
            print(f"PASS: Python package {pkg} installed")
        else:
            print(f"FAIL: Python package {pkg} NOT installed (rc={rc})")

def test_logging_startup():
    """Run with invalid NATS to trigger startup logging, then check output."""
    container_id, _ = run_docker("run", "-d", "--rm",
        "-e", "ORACLE_WORKER_ID=test-log-1",
        "-e", "ORACLE_NATS_URL=nats://invalid-host:4222",
        "-e", "ORACLE_CAPABILITIES=parsing",
        "-e", "ORACLE_HEALTH_PORT=18080",
        "-e", "LITELLM_URL=http://invalid:4000",
        "-e", "NEO4J_URI=bolt://invalid:7687",
        "-e", "QDRANT_URL=http://invalid:6333",
        "-e", "POSTGRES_DSN=postgresql://test:test@invalid:5432/test",
        "oracle-worker:latest", "bash", "timeout", "8", "/entrypoint.sh")
    
    import time
    time.sleep(5)
    
    logs, _ = run_docker("logs", container_id)
    run_docker("stop", container_id, "--time", "2")
    
    for keyword in ["Worker ID:", "Capabilities:", "NATS URL:", "Health port:"]:
        if keyword in logs:
            print(f"PASS: Worker logs include '{keyword}'")
        else:
            print(f"FAIL: Worker logs missing '{keyword}'")
    
    # Check LITELLM_URL, NEO4J_URI, QDRANT_URL, POSTGRES_DSN all appear
    extra_vars = ["LiteLLM URL:", "Neo4j URI:", "Qdrant URL:", "Postgres DSN:"]
    for var in extra_vars:
        if var in logs:
            print(f"PASS: Worker logs include '{var}'")
        else:
            print(f"FAIL: Worker logs missing '{var}'")

def test_sigterm():
    """Test that tini properly handles SIGTERM."""
    container_id, _ = run_docker("run", "-d", "--rm",
        "-e", "ORACLE_WORKER_ID=test-sigterm",
        "-e", "ORACLE_NATS_URL=nats://invalid-host:4222",
        "-e", "ORACLE_CAPABILITIES=parsing",
        "-e", "ORACLE_HEALTH_PORT=18080",
        "-e", "LITELLM_URL=http://invalid:4000",
        "-e", "NEO4J_URI=bolt://invalid:7687",
        "-e", "QDRANT_URL=http://invalid:6333",
        "-e", "POSTGRES_DSN=postgresql://test:test@invalid:5432/test",
        "oracle-worker:latest", "sleep", "300")
    
    import time
    time.sleep(2)
    
    run_docker("stop", "--time", "5", container_id)
    time.sleep(3)
    
    out, _ = run_docker("inspect", container_id, "--format", "{{.State.ExitCode}}")
    exit_code = out.strip()
    
    if exit_code == "0":
        print("PASS: SIGTERM handled cleanly (exit code 0)")
    else:
        print(f"FAIL: SIGTERM not clean (exit code: {exit_code})")
    
    run_docker("kill", container_id)

if __name__ == "__main__":
    test_image_exists()
    test_env_vars()
    test_source_code()
    test_entrypoint_executable()
    test_python_packages()
    test_logging_startup()
    test_sigterm()
    print("\nAll tests completed")
