"""REST route handlers for system metrics."""

from fastapi import APIRouter, Depends
from fastapi import Request

from models.system import HealthCheck, SystemMetrics

router = APIRouter(prefix="/api/system", tags=["system"])


def _get_collector(request: Request):
    """Dependency that retrieves the SystemCollector from app state."""
    return request.app.state.system_collector


@router.get("/health", response_model=HealthCheck)
async def health_check() -> HealthCheck:
    """Return a simple health status."""
    return HealthCheck(status="ok")


@router.get("/metrics", response_model=SystemMetrics)
async def get_metrics(collector=Depends(_get_collector)) -> dict:
    """Return the latest system metrics snapshot."""
    snapshot = collector.get_latest()
    if snapshot is None:
        return {"error": "No data yet, collector still starting"}
    return snapshot
