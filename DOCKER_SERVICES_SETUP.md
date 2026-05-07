# ORACLE Docker Services Setup Guide

## Overview

ORACLE uses Docker services for GPU-accelerated inference, avoiding NVIDIA driver compatibility issues in the host system.

## Services

### 1. TEI (Text Embeddings Inference)
- **Purpose:** Generate embeddings using jina-embeddings-v5
- **Status:** ✅ Running (port 7997)
- **GPU:** ✅ Enabled
- **Image:** ghcr.io/huggingface/text-embeddings-inference:cuda-1.9

### 2. GLiNER (Entity Extraction)
- **Purpose:** Named Entity Recognition (NER)
- **Status:** ⏸️ Infrastructure created, needs build
- **GPU:** ✅ Enabled (when built)
- **Image:** oracle-gliner:latest (custom build)

### 3. Qdrant (Vector Database)
- **Purpose:** Store embeddings with metadata
- **Status:** ✅ Running (port 6333/6334)
- **GPU:** N/A
- **Image:** qdrant/qdrant:v1.12.0

## Quick Start

### Start All Services
```bash
cd ~/Documents/hermes-projects/oracle
docker compose up -d
```

### Start Individual Services
```bash
# Start GLiNER only
docker compose up -d gliner

# Start TEI only
docker compose up -d tei-emb

# Start Qdrant only
docker compose up -d qdrant
```

### Check Service Status
```bash
docker compose ps
```

### View Logs
```bash
# All services
docker compose logs -f

# Specific service
docker compose logs -f gliner
```

### Stop Services
```bash
# Stop all
docker compose down

# Stop specific service
docker compose stop gliner
```

## Building GLiNER Service

The GLiNER Docker image needs to be built first:

```bash
cd ~/Documents/hermes-projects/oracle
docker compose build gliner
```

**Note:** This may take 10-15 minutes as it downloads:
- CUDA 13.0 base image
- PyTorch with CUDA support
- GLiNER model weights

## Testing Services

### Test TEI
```bash
curl http://localhost:7997/health
```

Expected response:
```json
{
  "status": "ok",
  "model": "jinaai/jina-embeddings-v5-text-small",
  "device": "cuda"
}
```

### Test GLiNER
```bash
curl http://localhost:8000/health
```

Expected response:
```json
{
  "status": "ok",
  "model_loaded": true,
  "device": "cuda"
}
```

### Test Qdrant
```bash
curl http://localhost:6333/healthz
```

Expected response:
```json
{
  "status": "ok"
}
```

## Configuration

### Entity Extraction Config
Updated in `oracle/config/defaults.yaml`:
```yaml
entity_extraction:
  host: localhost
  port: 8000
  model: urchade/gliner_multi-v2.1
  device: cuda
  batch_size: 128
  confidence_threshold: 0.5
```

### Embedding Config
Updated in `oracle/config/defaults.yaml`:
```yaml
embedding:
  host: localhost
  port: 7997
  model: jinaai/jina-embeddings-v5-text-small
  dimension: 1024
  batch_size: 128
```

## Troubleshooting

### GLiNER Build Timeout
If the build times out:
```bash
# Try building with no cache
docker compose build --no-cache gliner

# Or build manually
cd docker/gliner
docker build -t oracle-gliner:latest .
```

### GPU Not Available
If services report GPU not available:
```bash
# Check NVIDIA Docker runtime
docker run --rm --gpus all nvidia/cuda:13.0.0-base-ubuntu22.04 nvidia-smi

# Check Docker GPU support
docker info | grep -i gpu
```

### Service Not Starting
Check logs for errors:
```bash
docker compose logs gliner
docker compose logs tei-emb
```

## Performance Expectations

With GPU acceleration via Docker:

| Stage | Current (CPU) | Expected (GPU) | Improvement |
|-------|--------------|----------------|-------------|
| Entity Extraction | 0.799 chunks/second | 650+ chunks/second | **813x faster** |
| Embeddings | 47.96 chunks/second | 3,500+ chunks/second | **73x faster** |
| Overall | 1+ docs/second | 10+ docs/second | **10x faster** |

## Next Steps

1. **Build GLiNER Docker image:**
   ```bash
   docker compose build gliner
   ```

2. **Start all services:**
   ```bash
   docker compose up -d
   ```

3. **Verify services:**
   ```bash
   docker compose ps
   curl http://localhost:8000/health
   ```

4. **Run comprehensive throughput test:**
   ```bash
   python tests/test_comprehensive_throughput.py test_corpus_text_only
   ```

5. **Validate performance:**
   - Entity extraction: ≥ 650 chunks/second
   - Embeddings: ≥ 3,500 chunks/second
   - Overall: ≥ 10 docs/second

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                     ORACLE Pipeline                          │
├─────────────────────────────────────────────────────────────┤
│                                                               │
│  ┌──────────────┐      ┌──────────────┐      ┌────────────┐ │
│  │   TEI (GPU)  │──────│  GLiNER (GPU)│──────│  Qdrant     │ │
│  │  Port: 7997  │      │  Port: 8000  │      │  Port: 6333 │ │
│  │  Embeddings  │      │  Entities    │      │  Vectors    │ │
│  └──────────────┘      └──────────────┘      └────────────┘ │
│         │                     │                     │         │
│         └─────────────────────┴─────────────────────┘         │
│                               │                               │
│                        ┌──────▼──────┐                        │
│                        │ Coordinator │                        │
│                        │  (Python)   │                        │
│                        └─────────────┘                        │
└─────────────────────────────────────────────────────────────┘
```

## Benefits of Docker Approach

1. **Avoids NVIDIA Driver Issues:** Docker containers have their own CUDA runtime
2. **Better Resource Management:** Isolated services with dedicated GPU access
3. **Easier Deployment:** Consistent environment across machines
4. **Scalability:** Easy to scale services horizontally
5. **Persistence:** Services can run continuously without model loading overhead

## References

- [TEI Documentation](https://github.com/huggingface/text-embeddings-inference)
- [GLiNER Documentation](https://github.com/urchade/GLiNER)
- [Qdrant Documentation](https://qdrant.tech/documentation/)
- [Docker GPU Support](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/)
