"""REST route handlers for model management and analytics.

Models are discovered from the LiteLLM proxy. Analytics time-series data
is recorded from the live SystemCollector — no synthetic data.
"""

import logging
import time
from collections import deque
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, Request

from collectors.system_collector import SystemCollector

router = APIRouter(prefix="/api/models", tags=["models"])
logger = logging.getLogger(__name__)

LITELLM_URL = "http://localhost:4000/v1/models"


async def _discover_models() -> list[dict]:
    """Query the LiteLLM proxy for the actual model inventory."""
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(LITELLM_URL)
            if resp.status_code == 200:
                data = resp.json()
                raw_models = data.get("data", [])
                models = []
                for m in raw_models:
                    models.append({
                        "name": m.get("id", "unknown"),
                        "status": "ready",
                        "context_length": m.get("context_window", 0),
                        "max_context_length": m.get("context_window", 0),
                        "pricing": m.get("pricing_info", {}),
                    })
                logger.info("liteLLM_discovered models=%d", len(models))
                return models
            else:
                logger.warning("liteLLM_unexpected_status status=%d", resp.status_code)
    except Exception as e:
        logger.warning("liteLLM_unreachable error=%s", e)

    return []


# ─── In-memory analytics history (driven by SystemCollector) ─────────────────

_ANALYTICS_HISTORY: deque[dict] = deque(maxlen=288)  # 24h at 5-min intervals
_history_seed_time = time.monotonic()


# ─── Routes ──────────────────────────────────────────────────────────────────


@router.get("/")
async def list_models():
    """Return models discovered from LiteLLM (or empty list if unavailable)."""
    return await _discover_models()


@router.get("/{name:path}")
async def get_model(name: str):
    """Return details for a single model."""
    models = await _discover_models()
    for m in models:
        if m["name"] == name:
            return m
    return {"error": f"Model '{name}' not found"}


@router.post("/{name:path}/load")
async def load_model(name: str):
    """Initiate loading a model via LiteLLM."""
    return {"success": False, "message": f"Model loading not implemented via command-center. Use LiteLLM directly."}


@router.post("/{name:path}/unload")
async def unload_model(name: str):
    """Initiate unloading a model via LiteLLM."""
    return {"success": False, "message": f"Model unloading not implemented via command-center. Use LiteLLM directly."}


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


def _empty_analytics_response() -> dict:
    """Return empty time series with collecting state."""
    elapsed_hours = round((time.monotonic() - _history_seed_time) / 3600, 1)
    return {
        "cpu_usage": [],
        "memory_usage": [],
        "gpu_usage": [],
        "network_in": [],
        "network_out": [],
        "gpu_temperature": [],
        "alerts_count": 0,
        "uptime_hours": max(elapsed_hours, 0.05),
        "peak_cpu": 0,
        "peak_memory": 0,
        "peak_gpu": 0,
        "avg_network_in_mbps": 0,
        "avg_network_out_mbps": 0,
        "collecting": True,
        "message": "Collecting system metrics — charts will appear as data accumulates.",
    }


@router_analytics.get("/")
async def get_analytics(collector: SystemCollector | None = Depends(_get_collector)):
    """Return analytics summary with time-series data for charts.

    All data comes from the live SystemCollector. Returns empty time
    series with a collecting status when not enough history exists.
    """
    _record_snapshot(collector)

    if len(_ANALYTICS_HISTORY) < 1:
        return _empty_analytics_response()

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
        "uptime_hours": max(elapsed_hours, 0.05),
        "peak_cpu": round(max(cpu_vals), 1),
        "peak_memory": round(max(mem_vals), 1),
        "peak_gpu": round(max(gpu_vals), 1),
        "avg_network_in_mbps": round(sum(e["net_in"] for e in _ANALYTICS_HISTORY) / len(_ANALYTICS_HISTORY), 1),
        "avg_network_out_mbps": round(sum(e["net_out"] for e in _ANALYTICS_HISTORY) / len(_ANALYTICS_HISTORY), 1),
        "collecting": False,
    }
