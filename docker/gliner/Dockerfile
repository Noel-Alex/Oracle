FROM pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl && \
    rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    gliner \
    fastapi \
    uvicorn[standard] \
    pydantic \
    transformers

COPY server.py /app/server.py
WORKDIR /app

# Joint-encoder (304M params, ~600MB VRAM at fp16) — 2x faster entity extraction
ENV GLINER_MODEL=urchade/gliner_multi-v2.1
ENV GLINER_HOST=0.0.0.0
ENV GLINER_PORT=8001
# Max context length for entity extraction (mdeberta-v3-base limit is 384 tokens)
ENV GLINER_MAX_LEN=384
ENV HF_HOME=/cache

EXPOSE 8001

HEALTHCHECK --interval=30s --timeout=10s --start-period=600s --retries=5 \
    CMD curl -f http://localhost:8001/health || exit 1

CMD ["python", "server.py"]
