FROM vllm/vllm-openai:latest

ENV HF_HOME=/cache
ENV VLLM_HOST=0.0.0.0
ENV VLLM_PORT=8002

EXPOSE 8002

HEALTHCHECK --interval=30s --timeout=10s --start-period=180s --retries=5 \
    CMD curl -f http://localhost:8002/health || exit 1

ENTRYPOINT ["python3", "-m", "vllm.entrypoints.openai.api_server"]
CMD ["--host", "0.0.0.0", "--port", "8002", \
     "--model", "openbmb/MiniCPM5-1B", \
     "--dtype", "float16", \
     "--max-model-len", "8192", \
     "--reasoning-parser", "deepseek_r1", \
     "--gpu-memory-utilization", "0.30", \
     "--max-num-seqs", "64", \
     "--enforce-eager"]
