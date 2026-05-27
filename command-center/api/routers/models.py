"""REST route handlers for model management and analytics."""

import logging
import time
from collections import deque
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request

from collectors.system_collector import SystemCollector

router = APIRouter(prefix="/api/models", tags=["models"])
logger = logging.getLogger(__name__)

# ─── Mock model registry ─────────────────────────────────────────────────────

_MODELS = [
    {
        "name": "qwen/qwen3-8b",
        "version": "v1.2",
        "status": "ready",
        "memory_mb": 6144,
        "max_memory_mb": 8192,
        "requests_handled": 14203,
        "avg_latency_ms": 45,
        "p99_latency_ms": 120,
        "device": "gpu",
        "gpu_index": 0,
        "quantization": "GGUF-Q5_K_M",
        "context_length": 16384,
        "max_context_length": 32768,
        "loaded_at": "2026-05-13T16:00:00Z",
        "last_used": "2026-05-13T22:30:00Z",
        "throughput_rps": 12.5,
        "error_rate": 0.001,
    },
    {
        "name": "meta-llama/llama-3.1-70b",
        "version": "v2.0",
        "status": "sleeping",
        "memory_mb": 0,
        "max_memory_mb": 40960,
        "requests_handled": 8942,
        "avg_latency_ms": 180,
        "p99_latency_ms": 450,
        "device": "gpu",
        "quantization": "GPTQ-4bit",
        "context_length": 8192,
        "max_context_length": 131072,
        "last_used": "2026-05-13T18:30:00Z",
        "throughput_rps": 3.2,
        "error_rate": 0.003,
    },
    {
        "name": "openai/whisper-large-v3",
        "version": "v1.0",
        "status": "ready",
        "memory_mb": 4096,
        "max_memory_mb": 4096,
        "requests_handled": 2841,
        "avg_latency_ms": 320,
        "p99_latency_ms": 890,
        "device": "gpu",
        "gpu_index": 0,
        "quantization": "FP16",
        "context_length": 448,
        "max_context_length": 448,
        "loaded_at": "2026-05-13T12:00:00Z",
        "last_used": "2026-05-13T22:18:00Z",
        "throughput_rps": 0.8,
        "error_rate": 0.002,
    },
    {
        "name": "sentence-transformers/all-MiniLM-L6-v2",
        "version": "v1.1",
        "status": "ready",
        "memory_mb": 256,
        "max_memory_mb": 256,
        "requests_handled": 45023,
        "avg_latency_ms": 8,
        "p99_latency_ms": 22,
        "device": "cpu",
        "context_length": 512,
        "max_context_length": 512,
        "loaded_at": "2026-05-11T00:00:00Z",
        "last_used": "2026-05-13T22:27:00Z",
        "throughput_rps": 85.0,
        "error_rate": 0.0001,
    },
    {
        "name": "google/gemma-2-27b",
        "version": "v1.0",
        "status": "error",
        "memory_mb": 0,
        "max_memory_mb": 20480,
        "requests_handled": 127,
        "avg_latency_ms": 0,
        "p99_latency_ms": 0,
        "device": "gpu",
        "gpu_index": 0,
        "quantization": "GGUF-Q4_K_M",
        "context_length": 8192,
        "max_context_length": 32768,
        "last_used": "2026-05-12T00:00:00Z",
        "throughput_rps": 0,
        "error_rate": 1.0,
    },
]


def _generate_time_series(base: float, variance: float, count: int, min_val: float = 0) -> list[dict]:
    """Generate random time series points."""
    now = datetime.now(timezone.utc)
    return [
        {
            "timestamp": (
                datetime.fromtimestamp(now.timestamp() - (count - i) * 300, tz=timezone.utc)
            ).isoformat(),
            "value": round(max(min_val, base + (i % 7 - 3) * variance / 3), 2),
        }
        for i in range(count)
    ]


# ─── In-memory analytics history (driven by SystemCollector) ─────────────────

# Stores snapshots keyed by wall-clock time for time-series analytics.
# Each entry: {"timestamp": iso, "cpu": pct, "memory": pct, "gpu": pct, "gpu_temp": C, "net_in": Mbps, "net_out": Mbps}
_ANALYTICS_HISTORY: deque[dict] = deque(maxlen=288)  # 24h at 5-min intervals
_history_seed_time = time.monotonic()


# ─── Routes ──────────────────────────────────────────────────────────────────

@router.get("/")
async def list_models():
    """Return all registered models and their current status."""
    return _MODELS


@router.get("/{name:path}")
async def get_model(name: str):
    """Return details for a single model."""
    for m in _MODELS:
        if m["name"] == name:
            return m
    return {"error": f"Model '{name}' not found"}


@router.post("/{name:path}/load")
async def load_model(name: str):
    """Initiate loading a model."""
    for m in _MODELS:
        if m["name"] == name:
            if m["status"] == "ready":
                return {"success": True, "message": f"Model '{name}' is already loaded"}
            m["status"] = "loading"
            return {"success": True, "message": f"Model '{name}' load initiated"}
    return {"error": f"Model '{name}' not found", "success": False}


@router.post("/{name:path}/unload")
async def unload_model(name: str):
    """Initiate unloading a model."""
    for m in _MODELS:
        if m["name"] == name:
            if m["status"] == "sleeping":
                return {"success": True, "message": f"Model '{name}' is not loaded"}
            m["status"] = "sleeping"
            return {"success": True, "message": f"Model '{name}' unload initiated"}
    return {"error": f"Model '{name}' not found", "success": False}


# ─── Analytics endpoint ──────────────────────────────────────────────────────

router_analytics = APIRouter(prefix="/api/analytics", tags=["analytics"])


def _record_snapshot(system_collector: SystemCollector | None) -> dict | None:
    """Record a snapshot from the system collector into analytics history."""
    if not system_collector:
        return None
    snap = system_collector.get_latest()
    if not snap:
        return None

    gpus = snap.get("gpus", [])
    gpu_util = gpus[0]["utilization_gpu"] if gpus else 0
    gpu_temp = gpus[0]["temperature_c"] if gpus else 0
    net = snap.get("network", {})
    net_in_mbps = round(net.get("recv_rate_bytes_per_sec", 0) / 1e6, 2)
    net_out_mbps = round(net.get("send_rate_bytes_per_sec", 0) / 1e6, 2)

    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "cpu": snap["cpu"]["percent"],
        "memory": snap["memory"]["percent"],
        "gpu": gpu_util,
        "gpu_temp": gpu_temp,
        "net_in": net_in_mbps,
        "net_out": net_out_mbps,
    }
    _ANALYTICS_HISTORY.append(entry)
    return entry


def _get_collector(request: Request) -> SystemCollector | None:
    """Retrieve the system collector from app state."""
    return getattr(request.app.state, "system_collector", None)


@router_analytics.get("/")
async def get_analytics(collector: SystemCollector | None = Depends(_get_collector)):
    """Return analytics summary with time-series data for charts."""
    # Record current snapshot if collector is available
    _record_snapshot(collector)

    if len(_ANALYTICS_HISTORY) < 2:
        # Fallback to synthetic data if not enough history yet
        synthetic = _generate_synthetic_analytics()
        return synthetic

    # Build time series from history
    cpu_series = [{"timestamp": e["timestamp"], "value": e["cpu"]} for e in _ANALYTICS_HISTORY]
    mem_series = [{"timestamp": e["timestamp"], "value": e["memory"]} for e in _ANALYTICS_HISTORY]
    gpu_series = [{"timestamp": e["timestamp"], "value": e["gpu"]} for e in _ANALYTICS_HISTORY]
    net_in_series = [{"timestamp": e["timestamp"], "value": e["net_in"]} for e in _ANALYTICS_HISTORY]
    net_out_series = [{"timestamp": e["timestamp"], "value": e["net_out"]} for e in _ANALYTICS_HISTORY]
    gpu_temp_series = [{"timestamp": e["timestamp"], "value": e["gpu_temp"]} for e in _ANALYTICS_HISTORY]

    cpu_vals = [e["cpu"] for e in _ANALYTICS_HISTORY]
    mem_vals = [e["memory"] for e in _ANALYTICS_HISTORY]
    gpu_vals = [e["gpu"] for e in _ANALYTICS_HISTORY]

    elapsed_hours = round((time.monotonic() - _history_seed_time) / 3600, 1)

    return {
        "cpu_usage": cpu_series,
        "memory_usage": mem_series,
        "gpu_usage": gpu_series,
        "network_in": net_in_series,
        "network_out": net_out_series,
        "gpu_temperature": gpu_temp_series,
        "alerts_count": 0,
        "uptime_hours": max(elapsed_hours, 0.1),
        "peak_cpu": round(max(cpu_vals), 1),
        "peak_memory": round(max(mem_vals), 1),
        "peak_gpu": round(max(gpu_vals), 1),
        "avg_network_in_mbps": round(sum(e["net_in"] for e in _ANALYTICS_HISTORY) / max(len(_ANALYTICS_HISTORY), 1), 1),
        "avg_network_out_mbps": round(sum(e["net_out"] for e in _ANALYTICS_HISTORY) / len(_ANALYTICS_HISTORY), 1),
    }


def _generate_synthetic_analytics() -> dict:
    """Generate synthetic analytics data when no real history exists."""
    count = 24
    now = datetime.now(timezone.utc)

    def series(base, var, min_v=0):
        return [
            {
                "timestamp": datetime.fromtimestamp(
                    now.timestamp() - (count - i) * 300, tz=timezone.utc
                ).isoformat(),
                "value": round(max(min_v, base + ((i * 7) % 11 - 5) * var / 5), 1),
            }
            for i in range(count)
        ]

    cpu = series(40, 30)
    mem = series(60, 15, 30)
    gpu = series(25, 50)
    net_in = series(15, 20, 1)
    net_out = series(5, 8, 0.5)
    gpu_temp = series(55, 25, 35)

    return {
        "cpu_usage": cpu,
        "memory_usage": mem,
        "gpu_usage": gpu,
        "network_in": net_in,
        "network_out": net_out,
        "gpu_temperature": gpu_temp,
        "alerts_count": 7,
        "uptime_hours": 168,
        "peak_cpu": 94,
        "peak_memory": 82,
        "peak_gpu": 99,
        "avg_network_in_mbps": 15.3,
        "avg_network_out_mbps": 4.7,
    }
