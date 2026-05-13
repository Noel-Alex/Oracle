# ---------------------------------------------------------------------------
# ORACLE Ingestion Worker -- Docker Image
# ---------------------------------------------------------------------------
# Python 3.12 runtime with all Oracle ingestion dependencies.
#
# Build:
#   docker build -f docker/worker/Dockerfile -t oracle-worker:latest .
#
# Run (standalone):
#   docker run --rm -e ORACLE_NATS_URL=nats://nats:4222 oracle-worker:latest
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS base

# Prevent Python from writing .pyc, enable unbuffered output
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Install system tools and netcat for health checks
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        netcat-openbsd \
        curl \
        && \
    rm -rf /var/lib/apt/lists/*

# Install Python dependencies first (layer caching)
# nats-py is added here since it's not in pyproject.toml dependencies
WORKDIR /install
COPY pyproject.toml ./
RUN pip install --prefix=/install nats-py pydantic pydantic-settings \
        pyyaml python-dotenv aiohttp aiofiles neo4j qdrant-client \
        docling pymupdf python-docx pillow gliner structlog tqdm \
        rich click typer fastapi uvicorn httpx

# Copy oracle/ source code
WORKDIR /app
COPY --from=install /usr/local /usr/local
COPY --from=install /usr/lib/python*/site-packages \
    /usr/local/lib/python*/site-packages

COPY oracle/ /app/oracle/

# Create non-root user
RUN useradd -m -u 1000 oracle && \
    chown -R oracle:oracle /app
USER oracle

# Health check port exposed by the worker
EXPOSE 8080

ENTRYPOINT ["/app/docker/worker/entrypoint.sh"]

# ---------------------------------------------------------------------------
# Development image -- includes test dependencies and dev tools
# ---------------------------------------------------------------------------
FROM base AS dev

USER root
RUN pip install --prefix=/install pytest pytest-asyncio pytest-cov pytest-mock
COPY tests/ /app/tests/
USER oracle
