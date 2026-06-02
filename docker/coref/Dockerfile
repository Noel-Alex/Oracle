FROM pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl && \
    rm -rf /var/lib/apt/lists/*

# Pin transformers 4.x for fastcoref compatibility
RUN pip install --no-cache-dir \
    transformers==4.48.3 \
    fastcoref \
    fastapi \
    uvicorn[standard] \
    pydantic

COPY server.py /app/server.py
WORKDIR /app

# F-COREF: ~500MB VRAM, good accuracy/memory trade-off
ENV COREF_MODEL=biu-nlp/f-coref
ENV COREF_PORT=8003
ENV COREF_HOST=0.0.0.0
ENV HF_HOME=/cache

EXPOSE 8003

HEALTHCHECK --interval=30s --timeout=10s --start-period=180s --retries=5 \
    CMD curl -f http://localhost:8003/health || exit 1

CMD ["python", "server.py"]
