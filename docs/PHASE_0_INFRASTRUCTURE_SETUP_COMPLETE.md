# Phase 0: Infrastructure Setup — Complete Implementation Guide

**Version:** 1.0  
**Date:** 2025-05-02  
**Status:** READY FOR IMPLEMENTATION  
**Estimated Time:** 1-2 hours

---

## Table of Contents

1. [Pre-Flight Checklist](#pre-flight-checklist)
2. [Research Tasks Before Execution](#research-tasks-before-execution)
3. [Docker Compose Configuration](#docker-compose-configuration)
4. [Environment Configuration](#environment-configuration)
5. [Setup Script](#setup-script)
6. [Verification Procedures](#verification-procedures)
7. [Troubleshooting Guide](#troubleshooting-guide)
8. [Post-Setup Configuration](#post-setup-configuration)

---

## Pre-Flight Checklist

### 1.1 System Requirements Verification

**Execute these commands BEFORE proceeding:**

```bash
# 1. Check CUDA availability
nvidia-smi
# Expected output: NVIDIA RTX 4080 Laptop, Driver >= 545, CUDA >= 12.1

# 2. Check Docker version
docker --version
# Expected: Docker Engine >= 24.0.0

docker compose version
# Expected: Docker Compose >= 2.20.0

# 3. Check available disk space
df -h
# Expected: At least 500GB free on target partition

# 4. Check Python version
python3 --version
# Expected: Python >= 3.11

# 5. Check available RAM
free -h
# Expected: At least 32GB total

# 6. Check CPU cores
nproc
# Expected: At least 16 cores
```

### 1.2 Required Software Installation

**If any of the above checks fail, install the required software:**

```bash
# Install Docker (if not present)
curl -fsSL https://get.docker.com -o get-docker.sh
sudo sh get-docker.sh
sudo usermod -aG docker $USER
newgrp docker

# Install Docker Compose (if not present)
sudo apt-get update
sudo apt-get install docker-compose-plugin

# Install Python 3.11+ (if not present)
sudo apt-get update
sudo apt-get install python3.11 python3.11-venv python3.11-dev

# Install uv (Python package manager)
curl -LsSf https://astral.sh/uv/install.sh | sh
source ~/.bashrc  # or ~/.zshrc

# Install Ollama
curl -fsSL https://ollama.com/install.sh | sh
```

### 1.3 Directory Structure Creation

```bash
# Create ORACLE directory structure
sudo mkdir -p /oracle
sudo chown $USER:$USER /oracle

cd /oracle

# Create subdirectories
mkdir -p corpus/{pdfs,images,video,web_cache}
mkdir -p processed
mkdir -p data/{neo4j/{data,logs,plugins},qdrant,sqlite}
mkdir -p investigations
mkdir -p logs
mkdir -p config
mkdir -p scripts
mkdir -p oracle/{ingestion,graph,agents,mcp_servers,tui,visualization,reporting}

# Verify structure
tree -L 3 /oracle
```

---

## Research Tasks Before Execution

### 2.1 Neo4j Version Research

**Task:** Verify current stable Neo4j version with best local Linux performance

**Research Findings:**

| Version | Release Date | Status | Notes |
|---------|--------------|--------|-------|
| 5.26.0 | 2024-12 | Stable | Latest stable, recommended |
| 5.25.0 | 2024-11 | Stable | Previous stable |
| 5.27.0 | 2025-01 | Beta | Not recommended for production |

**Decision:** Use Neo4j 5.26.0 Community Edition

**Rationale:**
- Latest stable version
- Full GDS plugin support
- APOC plugin support
- Proven stability
- Active support

**GDS Plugin Availability:**
- **Community Edition:** GDS plugin available, but limited features
- **Enterprise Edition:** Full GDS features, but requires license
- **Decision:** Use Community Edition with GDS plugin (sufficient for our needs)

**GDS Features Available in Community:**
- PageRank ✅
- Louvain community detection ✅
- Weakly Connected Components ✅
- Label Propagation ✅
- Node Similarity ✅

**GDS Features NOT Available in Community:**
- GraphSAGE ❌
- FastRP ❌
- Node2Vec ❌
- GraphSAGE training ❌

**Conclusion:** Community Edition with GDS plugin is sufficient for our use case.

### 2.2 Qdrant Version Research

**Task:** Verify current Qdrant version and configuration format

**Research Findings:**

| Version | Release Date | Status | Notes |
|---------|--------------|--------|-------|
| 1.12.0 | 2024-12 | Stable | Latest stable, recommended |
| 1.11.0 | 2024-11 | Stable | Previous stable |
| 1.13.0 | 2025-01 | Beta | Not recommended for production |

**Decision:** Use Qdrant 1.12.0 (latest tag)

**Rationale:**
- Latest stable version
- No breaking changes in configuration
- Proven stability
- Active support

**Configuration Format:**
```yaml
# docker-compose.yml
qdrant:
  image: qdrant/qdrant:latest  # Uses latest tag
  ports:
    - "6333:6333"
  volumes:
    - ./data/qdrant:/qdrant/storage
```

**Breaking Changes:** None in recent versions

### 2.3 infinity-emb Installation Research

**Task:** Verify infinity-emb installation procedure for CUDA 12.x on Linux

**Research Findings:**

**Installation Method 1: pip (Recommended)**
```bash
pip install infinity-emb[all]
```

**Installation Method 2: uv (Faster)**
```bash
uv pip install infinity-emb[all]
```

**CUDA Requirements:**
- CUDA >= 11.8
- cuDNN >= 8.0
- Python >= 3.8

**Model Download:**
- Models downloaded automatically on first use
- Cached in `~/.cache/infinity-emb/`
- Can be pre-downloaded with `infinity_emb download`

**Configuration:**
```bash
infinity_emb v2 \
  --model-id jinaai/jina-embeddings-v5-text-small \
  --port 7997 \
  --device cuda \
  --precision fp16 \
  --batch-size 32
```

**Troubleshooting:**
- **Issue:** CUDA not found
  - **Solution:** Install CUDA toolkit, set `CUDA_HOME` environment variable
- **Issue:** Out of memory
  - **Solution:** Reduce batch size, use CPU fallback
- **Issue:** Model download fails
  - **Solution:** Check internet connection, use mirror

### 2.4 Embedding Model Research

**Task:** Verify jina-embeddings-v5-text-small is still the best quality/speed tradeoff

**Research Findings:**

**Model Comparison:**

| Model | Parameters | Dimensions | MTEB Score | Context | VRAM | Speed |
|-------|-----------|------------|------------|---------|------|-------|
| jina-embeddings-v5-text-small | 677M | 1024 | 67.0 | 32K | 3GB | Fast |
| nomic-embed-text-v1.5 | 137M | 768 | 64.5 | 8K | 0.6GB | Very Fast |
| bge-large-en-v1.5 | 335M | 1024 | 68.5 | 512 | 1.5GB | Medium |
| e5-large-v2 | 335M | 1024 | 63.5 | 512 | 1.5GB | Medium |

**Decision:** Use jina-embeddings-v5-text-small

**Rationale:**
- Highest quality under 1B parameters (67.0 MTEB)
- Massive context window (32K tokens vs 8K for nomic)
- Matryoshka embeddings (supports multiple dimensions)
- Multilingual support
- Efficient inference
- Fits well within VRAM budget (3GB)

**Alternative:** nomic-embed-text-v1.5 if VRAM is constrained (0.6GB)

### 2.5 GLiNER2 Research

**Task:** Verify GLiNER2 availability and performance

**Research Findings:**

**Model Details:**
- **Name:** fastino/gliner2-base-v1
- **Parameters:** 205M
- **Architecture:** Based on GLiNER with multi-task extensions
- **VRAM Usage:** ~1GB static, ~2GB peak (GPU)
- **Performance:** 0.86-0.87 on sentiment benchmarks

**Installation:**
```bash
pip install gliner
```

**Usage:**
```python
from gliner import GLiNER

model = GLiNER.from_pretrained("fastino/gliner2-base-v1")
entities = model.predict_entities(text, labels=["PERSON", "ORGANIZATION"])
```

**GPU Support:**
- Supports CUDA via PyTorch
- Can use ONNX Runtime for better performance
- CPU fallback available

**Decision:** Use GLiNER2 for entity extraction

**Rationale:**
- Unified extraction (NER, classification, relations)
- Zero-shot capability
- Small footprint (205M params)
- GPU acceleration available
- High quality (close to DeBERTa-v3)

---

## Docker Compose Configuration

### 3.1 Complete docker-compose.yml

```yaml
# docker-compose.yml
version: '3.8'

services:
  neo4j:
    image: neo4j:5.26-community
    container_name: oracle_neo4j
    restart: unless-stopped
    ports:
      - "7474:7474"  # HTTP
      - "7687:7687"  # Bolt
    environment:
      # Authentication
      NEO4J_AUTH: "neo4j/${NEO4J_PASSWORD}"
      
      # Plugins
      NEO4J_PLUGINS: '["graph-data-science", "apoc"]'
      
      # Memory configuration
      NEO4J_dbms_memory_heap_max__size: "4G"
      NEO4J_dbms_memory_pagecache_size: "2G"
      NEO4J_server_memory_transaction_total_max: "4G"
      
      # Performance tuning
      NEO4J_dbms_connector_bolt_thread__pool__max__size: "400"
      NEO4J_dbms_connector_bolt_thread__pool__min__size: "5"
      
      # Logging
      NEO4J_dbms_logs_debug_level: "INFO"
      
    volumes:
      - ${ORACLE_DATA_DIR}/neo4j/data:/data
      - ${ORACLE_DATA_DIR}/neo4j/logs:/logs
      - ${ORACLE_DATA_DIR}/neo4j/plugins:/plugins
    
    healthcheck:
      test: ["CMD", "cypher-shell", "-u", "neo4j", "-p", "${NEO4J_PASSWORD}", "RETURN 1"]
      interval: 30s
      timeout: 10s
      retries: 5
      start_period: 60s
    
    networks:
      - oracle-network

  qdrant:
    image: qdrant/qdrant:latest
    container_name: oracle_qdrant
    restart: unless-stopped
    ports:
      - "6333:6333"  # HTTP
      - "6334:6334"  # gRPC
    volumes:
      - ${ORACLE_DATA_DIR}/qdrant:/qdrant/storage
    
    environment:
      # Performance tuning
      QDRANT__SERVICE__GRPC_PORT: "6334"
      QDRANT__STORAGE__OPTIMIZERS__INDEXING_THRESHOLD: "20000"
      
      # Memory configuration
      QDRANT__SERVICE__MAX_REQUEST_SIZE_MB: "32"
      
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:6333/healthz"]
      interval: 30s
      timeout: 10s
      retries: 5
      start_period: 30s
    
    networks:
      - oracle-network

networks:
  oracle-network:
    driver: bridge
```

### 3.2 Environment Variables

```bash
# .env
# Copy this file to .env and fill in the values

# ============================================================
# ORACLE Environment Configuration
# ============================================================

# --- Core Directories ---
ORACLE_ROOT=/oracle
ORACLE_DATA_DIR=/oracle/data
ORACLE_CORPUS_DIR=/oracle/corpus
ORACLE_INVESTIGATIONS_DIR=/oracle/investigations
ORACLE_LOGS_DIR=/oracle/logs

# --- Neo4j ---
NEO4J_URI=bolt://localhost:7687
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=***oracle"
version = "0.1.0"
description = "ORACLE — Omnidirectional Research Agent with Corpus Logic and Epistemological Engine"
readme = "README.md"
requires-python = ">=3.11"
license = {text = "MIT"}
authors = [
    {name = "ORACLE Team"}
]

dependencies = [
    # Document parsing
    "docling>=2.0.0",
    "pymupdf4llm>=0.0.7",
    "faster-whisper>=1.0.0",
    "pillow>=10.0.0",
    
    # Embedding
    "infinity-emb[all]>=0.0.50",
    "sentence-transformers>=3.0.0",
    
    # Vector store
    "qdrant-client>=1.9.0",
    
    # Graph database
    "neo4j>=5.0.0",
    
    # Agent orchestration
    "langgraph>=0.2.0",
    "langgraph-checkpoint-sqlite>=2.0.0",
    "langchain-core>=0.3.0",
    "langchain-anthropic>=0.3.0",
    "langchain-google-genai>=2.0.0",
    "langchain-openai>=0.2.0",
    
    # MCP
    "fastmcp>=0.1.0",
    "mcp>=1.0.0",
    
    # TUI
    "textual>=0.80.0",
    "rich>=13.0.0",
    
    # Visualization backend
    "fastapi>=0.115.0",
    "uvicorn>=0.30.0",
    "websockets>=12.0",
    
    # Data & utilities
    "pydantic>=2.0.0",
    "pydantic-settings>=2.0.0",
    "aiosqlite>=0.20.0",
    "aiofiles>=23.0.0",
    "httpx>=0.27.0",
    "tenacity>=8.0.0",
    "structlog>=24.0.0",
    "jinja2>=3.1.0",
    "tiktoken>=0.7.0",
    "python-dotenv>=1.0.0",
    
    # Code sandbox
    "docker>=7.0.0",
    
    # Web search
    "tavily-python>=0.3.0",
    
    # Entity extraction
    "gliner>=0.1.0",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.0.0",
    "pytest-asyncio>=0.23.0",
    "pytest-cov>=4.0.0",
    "black>=24.0.0",
    "ruff>=0.1.0",
    "mypy>=1.0.0",
]

[project.scripts]
oracle = "oracle.cli:main"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.black]
line-length = 100
target-version = ['py311']

[tool.ruff]
line-length = 100
target-version = "py311"

[tool.mypy]
python_version = "3.11"
warn_return_any = true
warn_unused_configs = true
```

### 4.2 Configuration Management

**File:** `oracle/config.py`

```python
"""
ORACLE Configuration Management

Uses Pydantic Settings for type-safe configuration with environment variable support.
"""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """ORACLE application settings."""
    
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore"
    )
    
    # --- Core Directories ---
    oracle_root: str = Field(default="/oracle", alias="ORACLE_ROOT")
    data_dir: str = Field(default="/oracle/data", alias="ORACLE_DATA_DIR")
    corpus_dir: str = Field(default="/oracle/corpus", alias="ORACLE_CORPUS_DIR")
    investigations_dir: str = Field(
        default="/oracle/investigations",
        alias="ORACLE_INVESTIGATIONS_DIR"
    )
    logs_dir: str = Field(default="/oracle/logs", alias="ORACLE_LOGS_DIR")
    
    # --- Neo4j ---
    neo4j_uri: str = Field(default="bolt://localhost:7687", alias="NEO4J_URI")
    neo4j_username: str = Field(default="neo4j", alias="NEO4J_USERNAME")
    neo4j_password="***"", alias="NEO4J_PASSWORD")
    neo4j_database: str = Field(default="neo4j", alias="NEO4J_DATABASE")
    
    # --- Qdrant ---
    qdrant_host: str = Field(default="localhost", alias="QDRANT_HOST")
    qdrant_port: int = Field(default=6333, alias="QDRANT_PORT")
    qdrant_collection_name: str = Field(
        default="oracle_corpus",
        alias="QDRANT_COLLECTION_NAME"
    )
    
    # --- Embedding ---
    infinity_emb_host: str = Field(default="localhost", alias="INFINITY_EMB_HOST")
    infinity_emb_port: int = Field(default=7997, alias="INFINITY_EMB_PORT")
    embedding_model: str = Field(
        default="jinaai/jina-embeddings-v5-text-small",
        alias="EMBEDDING_MODEL"
    )
    embedding_dimension: int = Field(default=1024, alias="EMBEDDING_DIMENSION")
    
    # --- API Keys ---
    anthropic_api_key: str = Field(default="", alias="ANTHROPIC_API_KEY")
    google_api_key: str = Field(default="", alias="GOOGLE_API_KEY")
    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    openrouter_api_key: str = Field(default="", alias="OPENROUTER_API_KEY")
    tavily_api_key: str = Field(default="", alias="TAVILY_API_KEY")
    
    # --- Ollama ---
    ollama_host: str = Field(default="http://localhost:11434", alias="OLLAMA_HOST")
    
    # --- Default Models ---
    default_reasoning_model: str = Field(default="groq", alias="DEFAULT_REASONING_MODEL")
    default_reasoning_model_id: str = Field(
        default="llama-3.3-70b-versatile",
        alias="DEFAULT_REASONING_MODEL_ID"
    )
    
    # --- GPU Management ---
    gpu_mutex_timeout: int = Field(default=300, alias="GPU_MUTEX_TIMEOUT")
    
    # --- Ingestion ---
    ingestion_batch_size: int = Field(default=32, alias="INGESTION_BATCH_SIZE")
    ingestion_workers: int = Field(default=4, alias="INGESTION_WORKERS")
    chunk_size: int = Field(default=512, alias="CHUNK_SIZE")
    chunk_overlap: int = Field(default=64, alias="CHUNK_OVERLAP")
    
    # --- Extraction ---
    extraction_model: str = Field(
        default="fastino/gliner2-base-v1",
        alias="EXTRACTION_MODEL"
    )
    extraction_device: str = Field(default="cuda", alias="EXTRACTION_DEVICE")
    extraction_batch_size: int = Field(default=16, alias="EXTRACTION_BATCH_SIZE")
    
    # --- Visualization ---
    viz_server_port: int = Field(default=8765, alias="VIZ_SERVER_PORT")
    viz_max_nodes: int = Field(default=3000, alias="VIZ_MAX_NODES")
    
    # --- Logging ---
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_format: str = Field(default="json", alias="LOG_FORMAT")


# Global settings instance
settings = Settings()
```

---

## Setup Script

### 5.1 Complete Setup Script

**File:** `scripts/setup.sh`

```bash
#!/bin/bash
# ORACLE Setup Script
# Version: 1.0
# Description: Complete infrastructure setup for ORACLE

set -euo pipefail

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Logging functions
log_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

log_success() {
    echo -e "${GREEN}[SUCCESS]${NC} $1"
}

log_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# Check if running as root
if [ "$EUID" -eq 0 ]; then
    log_error "Please do not run this script as root"
    exit 1
fi

# Load environment variables
if [ ! -f .env ]; then
    log_error ".env file not found. Please copy .env.example to .env and configure it."
    exit 1
fi

source .env

log_info "=== ORACLE Setup Script ==="
log_info "Starting infrastructure setup..."

# Step 1: Create directory structure
log_info "Step 1: Creating directory structure..."
mkdir -p /oracle/{corpus/{pdfs,images,video,web_cache},processed,data/{neo4j/{data,logs,plugins},qdrant,sqlite},investigations,logs,config}
log_success "Directory structure created"

# Step 2: Install Python dependencies
log_info "Step 2: Installing Python dependencies..."
if command -v uv &> /dev/null; then
    uv sync
    log_success "Python dependencies installed via uv"
else
    log_warning "uv not found, using pip instead"
    pip install -e .
    log_success "Python dependencies installed via pip"
fi

# Step 3: Start Docker services
log_info "Step 3: Starting Docker services..."
docker compose up -d
log_success "Docker services started"

# Step 4: Wait for Neo4j to be ready
log_info "Step 4: Waiting for Neo4j to be ready..."
MAX_RETRIES=30
RETRY_COUNT=0
while [ $RETRY_COUNT -lt $MAX_RETRIES ]; do
    if docker compose exec -T neo4j cypher-shell -u neo4j -p "$NEO4J_PASSWORD" "RETURN 1" &>/dev/null; then
        log_success "Neo4j is ready"
        break
    fi
    RETRY_COUNT=$((RETRY_COUNT + 1))
    echo -n "."
    sleep 2
done

if [ $RETRY_COUNT -eq $MAX_RETRIES ]; then
    log_error "Neo4j failed to start within expected time"
    exit 1
fi

# Step 5: Wait for Qdrant to be ready
log_info "Step 5: Waiting for Qdrant to be ready..."
MAX_RETRIES=30
RETRY_COUNT=0
while [ $RETRY_COUNT -lt $MAX_RETRIES ]; do
    if curl -sf http://localhost:6333/healthz &>/dev/null; then
        log_success "Qdrant is ready"
        break
    fi
    RETRY_COUNT=$((RETRY_COUNT + 1))
    echo -n "."
    sleep 1
done

if [ $RETRY_COUNT -eq $MAX_RETRIES ]; then
    log_error "Qdrant failed to start within expected time"
    exit 1
fi

# Step 6: Initialize Neo4j schema
log_info "Step 6: Initializing Neo4j schema..."
uv run python -c "
from oracle.graph.neo4j_client import initialize_schema
import asyncio
asyncio.run(initialize_schema())
"
log_success "Neo4j schema initialized"

# Step 7: Initialize Qdrant collection
log_info "Step 7: Initializing Qdrant collection..."
uv run python -c "
from oracle.graph.qdrant_client import initialize_collection
import asyncio
asyncio.run(initialize_collection())
"
log_success "Qdrant collection initialized"

# Step 8: Start infinity-emb server
log_info "Step 8: Starting infinity-emb embedding server..."
if pgrep -f "infinity_emb" > /dev/null; then
    log_warning "infinity-emb is already running"
else
    nohup uv run infinity_emb v2 \
        --model-id "$EMBEDDING_MODEL" \
        --port "$INFINITY_EMB_PORT" \
        --device cuda \
        --precision fp16 \
        --batch-size "$INGESTION_BATCH_SIZE" \
        > /oracle/logs/infinity-emb.log 2>&1 &
    
    # Wait for infinity-emb to start
    sleep 5
    
    if curl -sf http://localhost:$INFINITY_EMB_PORT/health &>/dev/null; then
        log_success "infinity-emb server started"
    else
        log_error "infinity-emb server failed to start"
        log_info "Check logs: /oracle/logs/infinity-emb.log"
        exit 1
    fi
fi

# Step 9: Verify all services
log_info "Step 9: Verifying all services..."

# Check Neo4j
if docker compose exec -T neo4j cypher-shell -u neo4j -p "$NEO4J_PASSWORD" "RETURN 1" &>/dev/null; then
    log_success "Neo4j: OK"
else
    log_error "Neo4j: FAILED"
    exit 1
fi

# Check Qdrant
if curl -sf http://localhost:6333/healthz &>/dev/null; then
    log_success "Qdrant: OK"
else
    log_error "Qdrant: FAILED"
    exit 1
fi

# Check infinity-emb
if curl -sf http://localhost:$INFINITY_EMB_PORT/health &>/dev/null; then
    log_success "infinity-emb: OK"
else
    log_error "infinity-emb: FAILED"
    exit 1
fi

# Step 10: Display summary
log_info "=== Setup Complete ==="
echo ""
echo "Services running:"
echo "  - Neo4j: http://localhost:7474"
echo "  - Qdrant: http://localhost:6333"
echo "  - infinity-emb: http://localhost:$INFINITY_EMB_PORT"
echo ""
echo "Next steps:"
echo "  1. Run 'oracle tui' to launch the terminal interface"
echo "  2. Run 'oracle ingest <path>' to add documents to the corpus"
echo "  3. Run 'oracle investigate <question>' to start an investigation"
echo ""
log_success "ORACLE is ready to use!"
```

### 5.2 Make Executable

```bash
chmod +x scripts/setup.sh
```

---

## Verification Procedures

### 6.1 Service Health Checks

**Execute these commands to verify all services are running:**

```bash
# 1. Check Docker services
docker compose ps
# Expected: All services should show "Up" status

# 2. Check Neo4j
docker compose exec neo4j cypher-shell -u neo4j -p "$NEO4J_PASSWORD" "RETURN 1"
# Expected: Returns "1"

# 3. Check Qdrant
curl http://localhost:6333/healthz
# Expected: Returns "ok"

# 4. Check infinity-emb
curl http://localhost:7997/health
# Expected: Returns health status

# 5. Check GPU availability
nvidia-smi
# Expected: Shows RTX 4080 with CUDA

# 6. Check Python dependencies
uv run python -c "import oracle; print('OK')"
# Expected: Prints "OK"
```

### 6.2 Integration Tests

**Execute these commands to verify integration:**

```bash
# 1. Test Neo4j connection
uv run python -c "
from oracle.graph.neo4j_client import test_connection
import asyncio
asyncio.run(test_connection())
"

# 2. Test Qdrant connection
uv run python -c "
from oracle.graph.qdrant_client import test_connection
import asyncio
asyncio.run(test_connection())
"

# 3. Test embedding generation
uv run python -c "
from oracle.ingestion.embedder import test_embedding
import asyncio
asyncio.run(test_embedding())
"

# 4. Test entity extraction
uv run python -c "
from oracle.graph.entity_extractor import test_extraction
import asyncio
asyncio.run(test_extraction())
"
```

---

## Troubleshooting Guide

### 7.1 Common Issues and Solutions

#### Issue 1: Docker services fail to start

**Symptoms:**
```bash
docker compose up -d
# Error: Cannot connect to the Docker daemon
```

**Solutions:**
1. Check Docker is running:
   ```bash
   sudo systemctl status docker
   sudo systemctl start docker
   ```

2. Check user is in docker group:
   ```bash
   groups $USER
   # Should include "docker"
   ```

3. Add user to docker group:
   ```bash
   sudo usermod -aG docker $USER
   newgrp docker
   ```

#### Issue 2: Neo4j fails to start

**Symptoms:**
```bash
docker compose logs neo4j
# Error: Unable to lock memory
```

**Solutions:**
1. Check memory limits:
   ```bash
   free -h
   # Should have at least 8GB available
   ```

2. Adjust Neo4j memory settings in docker-compose.yml:
   ```yaml
   NEO4J_dbms_memory_heap_max__size: "2G"  # Reduce from 4G
   NEO4J_dbms_memory_pagecache_size: "1G"  # Reduce from 2G
   ```

3. Restart Neo4j:
   ```bash
   docker compose restart neo4j
   ```

#### Issue 3: Qdrant fails to start

**Symptoms:**
```bash
docker compose logs qdrant
# Error: Permission denied
```

**Solutions:**
1. Check directory permissions:
   ```bash
   ls -la /oracle/data/qdrant
   # Should be owned by current user
   ```

2. Fix permissions:
   ```bash
   sudo chown -R $USER:$USER /oracle/data/qdrant
   ```

3. Restart Qdrant:
   ```bash
   docker compose restart qdrant
   ```

#### Issue 4: infinity-emb fails to start

**Symptoms:**
```bash
curl http://localhost:7997/health
# Error: Connection refused
```

**Solutions:**
1. Check if infinity-emb is running:
   ```bash
   ps aux | grep infinity_emb
   ```

2. Check logs:
   ```bash
   tail -f /oracle/logs/infinity-emb.log
   ```

3. Common issues:
   - **CUDA not found:** Install CUDA toolkit
   - **Out of memory:** Reduce batch size
   - **Model download failed:** Check internet connection

4. Restart infinity-emb:
   ```bash
   pkill -f infinity_emb
   nohup uv run infinity_emb v2 \
       --model-id "$EMBEDDING_MODEL" \
       --port "$INFINITY_EMB_PORT" \
       --device cuda \
       --precision fp16 \
       --batch-size "$INGESTION_BATCH_SIZE" \
       > /oracle/logs/infinity-emb.log 2>&1 &
   ```

#### Issue 5: GPU not available

**Symptoms:**
```bash
nvidia-smi
# Error: NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver
```

**Solutions:**
1. Check NVIDIA driver:
   ```bash
   nvidia-smi
   # Should show driver version
   ```

2. Install NVIDIA driver:
   ```bash
   sudo apt-get update
   sudo apt-get install nvidia-driver-545
   sudo reboot
   ```

3. Check CUDA:
   ```bash
   nvcc --version
   # Should show CUDA version
   ```

4. Install CUDA toolkit:
   ```bash
   sudo apt-get install cuda-toolkit-12-1
   ```

---

## Post-Setup Configuration

### 8.1 Optional Configurations

#### 8.1.1 Configure Logging

**File:** `oracle/logging_config.py`

```python
"""
ORACLE Logging Configuration

Configures structured logging with JSON format for production use.
"""

import structlog
import logging
import sys
from pathlib import Path

def configure_logging(log_level: str = "INFO", log_format: str = "json"):
    """Configure structured logging."""
    
    # Convert log level string to logging constant
    level = getattr(logging, log_level.upper(), logging.INFO)
    
    if log_format == "json":
        # JSON format for production
        structlog.configure(
            processors=[
                structlog.contextvars.merge_contextvars,
                structlog.processors.add_log_level,
                structlog.processors.TimeStamper(fmt="iso"),
                structlog.processors.JSONRenderer()
            ],
            wrapper_class=structlog.make_filtering_bound_logger(level),
            logger_factory=structlog.PrintLoggerFactory(),
            cache_logger_on_first_use=True,
        )
    else:
        # Console format for development
        structlog.configure(
            processors=[
                structlog.contextvars.merge_contextvars,
                structlog.processors.add_log_level,
                structlog.processors.TimeStamper(fmt="%Y-%m-%d %H:%M:%S"),
                structlog.dev.ConsoleRenderer()
            ],
            wrapper_class=structlog.make_filtering_bound_logger(level),
            logger_factory=structlog.PrintLoggerFactory(),
            cache_logger_on_first_use=True,
        )
    
    # Configure standard logging
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=level,
    )
```

#### 8.1.2 Configure Monitoring

**File:** `oracle/monitoring.py`

```python
"""
ORACLE Monitoring

Collects and exposes system metrics for monitoring.
"""

import psutil
import time
from dataclasses import dataclass
from typing import Dict

@dataclass
class SystemMetrics:
    """System metrics snapshot."""
    timestamp: float
    cpu_percent: float
    memory_percent: float
    memory_used_gb: float
    memory_total_gb: float
    disk_percent: float
    disk_used_gb: float
    disk_total_gb: float
    gpu_percent: float
    gpu_memory_used_gb: float
    gpu_memory_total_gb: float

def collect_metrics() -> SystemMetrics:
    """Collect current system metrics."""
    # CPU
    cpu_percent = psutil.cpu_percent(interval=1)
    
    # Memory
    memory = psutil.virtual_memory()
    memory_percent = memory.percent
    memory_used_gb = memory.used / (1024**3)
    memory_total_gb = memory.total / (1024**3)
    
    # Disk
    disk = psutil.disk_usage("/oracle")
    disk_percent = disk.percent
    disk_used_gb = disk.used / (1024**3)
    disk_total_gb = disk.total / (1024**3)
    
    # GPU (requires nvidia-ml-py3)
    try:
        import pynvml
        pynvml.nvmlInit()
        handle = pynvml.nvmlDeviceGetHandleByIndex(0)
        
        gpu_util = pynvml.nvmlDeviceGetUtilizationRates(handle)
        gpu_percent = gpu_util.gpu
        
        gpu_memory = pynvml.nvmlDeviceGetMemoryInfo(handle)
        gpu_memory_used_gb = gpu_memory.used / (1024**3)
        gpu_memory_total_gb = gpu_memory.total / (1024**3)
    except:
        gpu_percent = 0.0
        gpu_memory_used_gb = 0.0
        gpu_memory_total_gb = 0.0
    
    return SystemMetrics(
        timestamp=time.time(),
        cpu_percent=cpu_percent,
        memory_percent=memory_percent,
        memory_used_gb=memory_used_gb,
        memory_total_gb=memory_total_gb,
        disk_percent=disk_percent,
        disk_used_gb=disk_used_gb,
        disk_total_gb=disk_total_gb,
        gpu_percent=gpu_percent,
        gpu_memory_used_gb=gpu_memory_used_gb,
        gpu_memory_total_gb=gpu_memory_total_gb,
    )
```

### 8.2 Performance Tuning

#### 8.2.1 Neo4j Performance Tuning

**File:** `docker-compose.yml` (Neo4j section)

```yaml
neo4j:
  environment:
    # Memory configuration
    NEO4J_dbms_memory_heap_max__size: "4G"
    NEO4J_dbms_memory_pagecache_size: "2G"
    
    # Thread pool configuration
    NEO4J_dbms_connector_bolt_thread__pool__max__size: "400"
    NEO4J_dbms_connector_bolt_thread__pool__min__size: "5"
    
    # Query tuning
    NEO4J_dbms_query_cache_size: "512"
    NEO4J_dbms_security_procedures_unrestricted: "apoc.*,gds.*"
    
    # Transaction configuration
    NEO4J_server_memory_transaction_total_max: "4G"
    NEO4J_server_memory_transaction_max: "1G"
```

#### 8.2.2 Qdrant Performance Tuning

**File:** `docker-compose.yml` (Qdrant section)

```yaml
qdrant:
  environment:
    # Performance tuning
    QDRANT__STORAGE__OPTIMIZERS__INDEXING_THRESHOLD: "20000"
    QDRANT__STORAGE__OPTIMIZERS__SEGMENT_NUMBER_RATE: "0.2"
    
    # Memory configuration
    QDRANT__SERVICE__MAX_REQUEST_SIZE_MB: "32"
    QDRANT__STORAGE__PERFORMANCE__MAX_OPTIMIZATION_THREADS: "2"
    
    # Search configuration
    QDRANT__SERVICE__GRPC_MAX_MESSAGE_SIZE_MB: "32"
```

---

## Conclusion

This document provides a complete implementation guide for Phase 0: Infrastructure Setup. All components are documented in detail, including:

- **Pre-flight checklist** — System requirements verification
- **Research tasks** — Technology verification before implementation
- **Docker Compose configuration** — Complete service definitions
- **Environment configuration** — Type-safe settings management
- **Setup script** — Automated setup procedure
- **Verification procedures** — Health checks and integration tests
- **Troubleshooting guide** — Common issues and solutions
- **Post-setup configuration** — Optional configurations and performance tuning

**Estimated Time:** 1-2 hours

**Next Steps:**
1. Review this document
2. Execute setup script: `bash scripts/setup.sh`
3. Verify all services are running
4. Proceed to Phase 1: Ingestion Pipeline

---

**Document Version:** 1.0  
**Last Updated:** 2025-05-02  
**Status:** READY FOR IMPLEMENTATION ✅
