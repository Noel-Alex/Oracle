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

# GLiNER-Relex: joint NER+RE, 530M params, ~3GB VRAM at fp16
ENV RELEX_MODEL=knowledgator/gliner-relex-large-v1.0
ENV RELEX_HOST=0.0.0.0
ENV RELEX_PORT=8004
ENV HF_HOME=/cache

EXPOSE 8004

HEALTHCHECK --interval=30s --timeout=10s --start-period=180s --retries=5 \
    CMD curl -f http://localhost:8004/health || exit 1

CMD ["python", "server.py"]
