#!/usr/bin/env python3
"""NVIDIA GPU Prometheus Exporter — exposes GPU metrics via HTTP /metrics."""

import time
import pynvml
from prometheus_client import start_http_server, CollectorRegistry
from prometheus_client.core import Metric
from prometheus_client.registry import Collector

class NvidiaGPUCollector(Collector):
    """Collects NVIDIA GPU metrics and exposes them as Prometheus metrics."""

    def collect(self):
        metric = Metric("go_gpu_temperature_celsius", "GPU temperature", "gauge")
        for i in range(pynvml.nvmlDeviceGetCount()):
            handle = pynvml.nvmlDeviceGetHandleByIndex(i)
            temp = pynvml.nvmlDeviceGetTemperature(handle, pynvml.NVML_TEMPERATURE_GPU)
            name = pynvml.nvmlDeviceGetName(handle)
            metric.add_sample("go_gpu_temperature_celsius", {"gpu": str(i), "name": name}, temp)
        yield metric

        metric = Metric("go_gpu_utilization_ratio", "GPU utilization ratio", "gauge")
        for i in range(pynvml.nvmlDeviceGetCount()):
            handle = pynvml.nvmlDeviceGetHandleByIndex(i)
            util = pynvml.nvmlDeviceGetUtilizationRates(handle)
            metric.add_sample("go_gpu_utilization_ratio", {"gpu": str(i), "component": "gpu"}, util.gpu)
            metric.add_sample("go_gpu_utilization_ratio", {"gpu": str(i), "component": "memory"}, util.memory)
        yield metric

        metric = Metric("go_gpu_memory_used_bytes", "GPU memory used in bytes", "gauge")
        for i in range(pynvml.nvmlDeviceGetCount()):
            handle = pynvml.nvmlDeviceGetHandleByIndex(i)
            mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
            metric.add_sample("go_gpu_memory_used_bytes", {"gpu": str(i), "type": "used"}, mem.used)
            metric.add_sample("go_gpu_memory_used_bytes", {"gpu": str(i), "type": "free"}, mem.free)
            metric.add_sample("go_gpu_memory_used_bytes", {"gpu": str(i), "type": "total"}, mem.total)
            metric.add_sample("go_gpu_memory_used_bytes", {"gpu": str(i), "type": "frame"}, mem.used)
        yield metric

        metric = Metric("go_gpu_power_draw_watts", "GPU power draw in watts", "gauge")
        for i in range(pynvml.nvmlDeviceGetCount()):
            handle = pynvml.nvmlDeviceGetHandleByIndex(i)
            try:
                power = pynvml.nvmlDeviceGetPowerUsage(handle) / 1000.0  # mW to W
            except pynvml.NVMLError:
                power = float("nan")
            metric.add_sample("go_gpu_power_draw_watts", {"gpu": str(i)}, power)
        yield metric

        metric = Metric("go_gpu_count", "Total GPU count", "gauge")
        metric.add_sample("go_gpu_count", {}, pynvml.nvmlDeviceGetCount())
        yield metric

def main():
    pynvml.nvmlInit()
    registry = CollectorRegistry()
    registry.register(NvidiaGPUCollector())
    start_http_server(9400, registry=registry)
    print("NVIDIA GPU exporter running on :9400")
    try:
        while True:
            time.sleep(15)
    except KeyboardInterrupt:
        pynvml.nvmlShutdown()

if __name__ == "__main__":
    main()
