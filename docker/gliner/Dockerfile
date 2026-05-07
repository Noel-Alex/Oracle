# GLiNER2 GPU Service
# Dockerfile optimized for NVIDIA GPU inference
# Uses nvidia/cuda base image for CUDA 13.0 compatibility

FROM nvidia/cuda:13.0.0-runtime-ubuntu22.04

# Set environment variables
ENV PYTHONUNBUFFERED=1
ENV DEBIAN_FRONTEND=noninteractive
ENV PIP_NO_CACHE_DIR=1
ENV GLINER_MODEL=urchade/gliner_multi-v2.1
ENV GLINER_HOST=0.0.0.0
ENV GLINER_PORT=8000

# Install system dependencies
RUN apt-get update && apt-get install -y \
    python3 \
    python3-pip \
    git \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Create symlinks for python3 -> python compatibility
RUN ln -sf /usr/bin/python3 /usr/bin/python

# Create working directory
WORKDIR /app

# Copy requirements first (better caching)
COPY requirements-gliner.txt .

# Install Python dependencies
RUN pip install --no-cache-dir -r requirements-gliner.txt \
    && pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cu130

# Pre-download the GLiNER model weights (so they're baked into the image)
RUN python -c "from gliner import GLiNER; GLiNER.from_pretrained('urchade/gliner_multi-v2.1')" || echo "Model pre-download attempted"

# Copy application code
COPY gliner_service.py .

# Health check
HEALTHCHECK --interval=30s --timeout=10s --retries=3 \
    CMD curl -f http://localhost:${GLINER_PORT}/health || exit 1

# Expose port
EXPOSE ${GLINER_PORT}

# Run the service
CMD ["python", "gliner_service.py"]