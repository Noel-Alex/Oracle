FROM python:3.12-slim

RUN pip install --no-cache-dir nvidia-ml-py prometheus-client

COPY gpu_exporter.py /app/gpu_exporter.py

WORKDIR /app
EXPOSE 9400

CMD ["python", "gpu_exporter.py"]
