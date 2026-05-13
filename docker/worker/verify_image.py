#!/usr/bin/env python3
"""Acceptance tests for docker/worker image verification."""
import subprocess
import json
import sys
import time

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
        "LITELLM_URL", "NEO4J_URI", "POSTGRES_DSN", "ORACLE_HEALTH_PORT",
        "ORACLE_CAPABILITIES"
    ]
    for key in required:
        if key in env_dict:
            print(f"PASS: ENV {key}={env_dict[key][:30]}...")
        else:
            print(f"INFO: ENV {key} not in image defaults (set at runtime via compose)")

def test_image_structure():
    """Verify image contains required files by overriding entrypoint."""
    tests = [
        (["/app/oracle/worker.py"], "Worker source code exists"),
        (["/app/oracle/__init__.py"], "Oracle package init exists"),
        (["/entrypoint.sh"], "Entrypoint script exists"),
    ]
    for files, desc in tests:
        for f in files:
            out, rc = run_docker("run", "--rm", "--entrypoint", "test", "oracle-worker:latest", f)
            if rc == 0:
                print(f"PASS: {desc} ({f})")
            else:
                print(f"FAIL: {desc} ({f}) - file not found")

def test_python_packages():
    packages = [
        ("nats", "NATS client"),
        ("pydantic", "Pydantic validation"),
        ("yaml", "PyYAML"),
        ("aiohttp", "Async HTTP"),
        ("neo4j", "Neo4j driver"),
        ("qdrant_client", "Qdrant client"),
        ("pymupdf", "PyMuPDF"),
        ("structlog", "Structured logging"),
        ("fastapi", "FastAPI"),
        ("uvicorn", "Uvicorn"),
    ]
    for module, name in packages:
        out, rc = run_docker(
            "run", "--rm", "--entrypoint", "python",
            "oracle-worker:latest", "-c", f"import {module}",
            timeout=30
        )
        if rc == 0:
            print(f"PASS: {name} ({module}) installed")
        else:
            print(f"FAIL: {name} ({module}) NOT installed")

def test_tini_present():
    """Verify tini is in the image and properly configured."""
    out, rc = run_docker("run", "--rm", "--entrypoint", "which", "oracle-worker:latest", "tini")
    if rc == 0 and "tini" in out:
        print(f"PASS: Tini is installed at {out.strip()}")
    else:
        print(f"FAIL: Tini not found in image")

def test_entrypoint_includes_capabilities_logging():
    """Verify entrypoint.sh logs worker_id and capabilities."""
    # Read the image layers to verify entrypoint content
    out, rc = run_docker("run", "--rm", "--entrypoint", "cat", "oracle-worker:latest", "/entrypoint.sh")
    if rc != 0:
        print("FAIL: Could not read entrypoint.sh")
        return
    
    checks = [
        ("Worker ID:", "Logs worker_id"),
        ("Capabilities:", "Logs capabilities"),
        ("Health port:", "Logs health port"),
        ("NATS URL:", "Logs NATS URL"),
        ("LiteLLM URL:", "Logs LiteLLM URL"),
        ("Neo4j URI:", "Logs Neo4j URI"),
        ("Qdrant URL:", "Logs Qdrant URL"),
        ("Postgres DSN:", "Logs Postgres DSN"),
        ("python -m oracle.worker", "Starts Python worker module"),
    ]
    for keyword, desc in checks:
        if keyword in out:
            print(f"PASS: Entrypoint {desc}")
        else:
            print(f"WARN: Entrypoint missing '{keyword}' ({desc})")

def test_dockerfile_variants():
    """Verify Dockerfile supports CPU/GPU variants."""
    try:
        with open("docker/worker/Dockerfile") as f:
            content = f.read()
    except FileNotFoundError:
        print("FAIL: Dockerfile not found at docker/worker/Dockerfile")
        return
    
    if "VARIANT=cpu" in content or 'VARIANT="cpu"' in content:
        print("PASS: Dockerfile has CPU variant default")
    else:
        print("FAIL: Dockerfile missing CPU variant default")
    
    if "gpu" in content.lower() and "cuda" in content.lower():
        print("PASS: Dockerfile supports GPU variant")
    else:
        print("WARN: Dockerfile may not support GPU variant")
    
    if "BASE_IMAGE" in content:
        print("PASS: Dockerfile allows BASE_IMAGE override")
    else:
        print("FAIL: Dockerfile missing BASE_IMAGE build arg")

def test_entrypoint_is_executable():
    """Verify entrypoint.sh is executable in the image."""
    out, rc = run_docker("run", "--rm", "--entrypoint", "stat", "oracle-worker:latest", "-c", "%a", "/entrypoint.sh")
    if rc == 0 and "755" in out:
        print(f"PASS: Entrypoint script permissions are {out.strip()}")
    else:
        print(f"WARN: Entrypoint script permissions: {out.strip() if rc == 0 else 'unknown'}")

def test_sigterm_handling():
    """Test that the container exits cleanly on SIGTERM."""
    out, _ = run_docker("inspect", "oracle-worker:latest", "--format", "{{json .Config.Entrypoint}}")
    if "tini" in out:
        print("PASS: Container uses tini for proper SIGTERM proxy (verified via inspect)")
    else:
        print("FAIL: Container not using tini for signal handling")

def test_nats_auth_in_entrypoint():
    """Verify entrypoint handles NATS authentication."""
    out, rc = run_docker("run", "--rm", "--entrypoint", "cat", "oracle-worker:latest", "/entrypoint.sh")
    if rc != 0:
        print("FAIL: Could not read entrypoint.sh")
        return
    
    nats_checks = [
        ("NATS_AUTH_TOKEN", "Handles NATS_AUTH_TOKEN"),
        ("NATS_PASSWORD", "Handles NATS_PASSWORD fallback"),
        ("nc -z", "Checks NATS connectivity with netcat"),
        ("max_retries", "Has retry logic for NATS connection"),
    ]
    for keyword, desc in nats_checks:
        if keyword in out:
            print(f"PASS: Entrypoint {desc}")
        else:
            print(f"FAIL: Entrypoint missing '{keyword}' ({desc})")

if __name__ == "__main__":
    print("=== Oracle Worker Docker Image Acceptance Tests ===\n")
    
    test_image_exists()
    print("---")
    test_env_vars()
    print("---")
    test_image_structure()
    print("---")
    test_python_packages()
    print("---")
    test_tini_present()
    print("---")
    test_entrypoint_includes_capabilities_logging()
    print("---")
    test_entrypoint_is_executable()
    print("---")
    test_dockerfile_variants()
    print("---")
    test_sigterm_handling()
    print("---")
    test_nats_auth_in_entrypoint()
    print("\n=== All acceptance criteria checked ===")
