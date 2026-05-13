# ============================================================================
# ORACLE Ingestion Worker -- Docker Image
# ============================================================================
# Python 3.12 runtime with all ORACLE worker dependencies.
# Multi-stage build with uv for fast, reproducible installs.
#
# Variants (build args):
#   default (CPU):  docker build -f docker/worker/Dockerfile -t oracle-worker:cpu .
#   GPU-capable:    docker build -f docker/worker/Dockerfile \
#                     --build-arg VARIANT=gpu \
#                     --build-arg BASE_IMAGE=nvidia/cuda:12.4.1-runtime-ubuntu24.04 \
#                     -t oracle-worker:gpu .
#
# Entrypoint reads these env vars (set by docker-compose or orchestrator):
#   ORACLE_WORKER_ID, ORACLE_NATS_URL, ORACLE_QDRANT_URL, ORACLE_TEI_URL,
#   ORACLE_CAPABILITIES, ORACLE_HEALTH_PORT
#   LITELLM_URL, NEO4J_URI, POSTGRES_DSN (passed through to worker config)
# ============================================================================

# ---- Base image (CPU-default or GPU override via build arg) ----------------
ARG BASE_IMAGE=python:3.12-slim
FROM ${BASE_IMAGE} AS base

# Prevent Python from writing .pyc, enable unbuffered output
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=off

# ---- Install tini (signal proxy), uv, and system deps ---------------------
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        tini \
        curl \
        netcat-openbsd && \
    curl -LsSf https://astral.sh/uv/install.sh | sh && \
    rm -rf /var/lib/apt/lists/*

ENV PATH="/root/.local/bin:$PATH"

# ---- Install Python dependencies via uv -----------------------------------
ARG VARIANT=cpu
ENV ORACLE_VARIANT=${VARIANT}

WORKDIR /install

# Copy project metadata first (layer cache for unchanged deps)
COPY pyproject.toml ./

# Install dependencies with uv
#   CPU variant: uses CPU-only PyTorch to avoid 2GB+ of CUDA libs
#   GPU variant: uses CUDA 12.4 PyTorch
RUN if [ "$ORACLE_VARIANT" = "gpu" ]; then \
        uv pip install --system --no-deps \
            torch --index-url https://download.pytorch.org/whl/cu124 && \
        uv pip install --system \
            nats-py pydantic pydantic-settings pyyaml python-dotenv \
            aiohttp aiofiles neo4j qdrant-client \
            docling pymupdf python-docx pillow \
            gliner structlog tqdm rich click typer \
            fastapi uvicorn httpx \
            langgraph langchain langchain-core \
            infinity-emb groq google-generativeai openai \
            jinja2 markdown websockets texttable; \
    else \
        uv pip install --system --no-deps \
            "torch" \
            --index-url https://download.pytorch.org/whl/cpu && \
        uv pip install --system \
            nats-py pydantic pydantic-settings pyyaml python-dotenv \
            aiohttp aiofiles neo4j qdrant-client \
            docling pymupdf python-docx pillow \
            gliner structlog tqdm rich click typer \
            fastapi uvicorn httpx \
            langgraph langchain langchain-core \
            "infinity-emb" \
            groq google-generativeai openai \
            jinja2 markdown websockets texttable; \
    fi

# ---- Final runtime image ---------------------------------------------------
FROM base AS runtime

WORKDIR /app

# Copy installed packages (from base stage uv pip --system)
# Already in /usr/local because uv pip install --system puts them there.

# Copy ORACLE source
COPY oracle/ ./oracle/

# Copy entrypoint script
COPY docker/worker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# Create non-root user
RUN useradd -m -u 1000 oracle && \
    chown -R oracle:oracle /app && \
    chown oracle:oracle /entrypoint.sh

# Health check port
EXPOSE 8080

# Default env vars (override at runtime)
ENV ORACLE_WORKER_ID="" \
    ORACLE_NATS_URL="nats://nats:4222" \
    ORACLE_QDRANT_URL="http://qdrant:6333" \
    ORACLE_TEI_URL="http://tei-emb:80" \
    ORACLE_CAPABILITIES="parsing,embedding,extraction" \
    ORACLE_HEALTH_PORT="8080" \
    LITELLM_URL="http://litellm:4000" \
    NEO4J_URI="bolt://neo4j:7687" \
    POSTGRES_DSN="postgresql://oracle:oracle_secret@postgres:5432/oracle"

# Run as non-root with tini for proper signal handling
USER oracle
ENTRYPOINT ["tini", "--", "/entrypoint.sh"]

# ---- Development overlay (tests + dev tools) -------------------------------
FROM runtime AS dev

USER root
COPY tests/ ./tests/
RUN uv pip install --system pytest pytest-asyncio pytest-cov pytest-mock
USER oracle
