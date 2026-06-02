"""ORACLE Command Center -- FastAPI backend entry point."""

import asyncio
import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

# Ensure the oracle package (and its knowledge_graph subpackage) are importable.
# The oracle source tree lives at <repo>/oracle/ relative to the project root.
_project_root = Path(__file__).resolve().parent.parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

# Load .env from project root so FALKORDB_HOST, POSTGRES_PASSWORD, etc. are available.
_env_path = _project_root / ".env"
if _env_path.exists():
    try:
        from dotenv import load_dotenv
        load_dotenv(_env_path)
    except ImportError:
        pass

from collectors.system_collector import SystemCollector
from collectors.ingestion_collector import IngestionCollector
from collectors.worker_collector import WorkerCollector
from config import settings
from routers.system import router as system_router
from routers.ingestion import router as ingestion_router
from routers.workers import router as workers_router
from routers.live import router as live_router
from routers.models import router as models_router, router_analytics
from routers.models import _record_snapshot
from routers.investigations import router as investigations_router, ws_investigations_handler

# Graph routers are optional (require Neo4j)
try:
    from routers.graph import router as graph_router
    _GRAPH_AVAILABLE = True
except ImportError:
    _GRAPH_AVAILABLE = False
    graph_router = None  # type: ignore

try:
    from routers.graph_visualization import router as graph_viz_router
    _GRAPH_VIZ_AVAILABLE = True
except ImportError:
    _GRAPH_VIZ_AVAILABLE = False
    graph_viz_router = None  # type: ignore

from websocket.system import system_metrics_websocket

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
logger = logging.getLogger(__name__)

_system_collector: SystemCollector | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _system_collector

    _system_collector = SystemCollector(poll_interval=settings.poll_interval_sec)
    app.state.system_collector = _system_collector
    await _system_collector.start()

    ingestion_collector = IngestionCollector(
        dsn=settings.ledger_dsn,
        poll_interval=settings.poll_interval_sec
    )
    app.state.ingestion_collector = ingestion_collector
    await ingestion_collector.start()

    worker_collector = WorkerCollector(poll_interval=settings.poll_interval_sec)
    app.state.worker_collector = worker_collector
    await worker_collector.start()

    # Background timer: feed analytics ring-buffer from system collector every 60s
    # so the Analytics page shows data without needing a page visit to trigger snapshots.
    analytics_task: asyncio.Task[None] | None = None
    async def _analytics_history_loop():
        while True:
            try:
                _record_snapshot(_system_collector)
            except Exception:
                pass
            await asyncio.sleep(60)

    analytics_task = asyncio.create_task(_analytics_history_loop())

    # Connect database adapter for knowledge graph page (FalkorDB or Neo4j)
    app.state.neo4j_driver = None

    # Try FalkorDB first as it is the default backend in configuration!
    try:
        from oracle.knowledge_graph.adapter import FalkorDBAdapter
        import os
        falkor_host = os.getenv("FALKORDB_HOST", "localhost")
        falkor_port = int(os.getenv("FALKORDB_PORT", "17379"))
        falkor_password = os.getenv("FALKORDB_PASSWORD", "")
        falkor_graph = os.getenv("FALKORDB_GRAPH_NAME", "oracle")

        falkor_adapter = FalkorDBAdapter(
            host=falkor_host,
            port=falkor_port,
            password=falkor_password,
            graph_name=falkor_graph
        )
        await falkor_adapter.connect()
        app.state.neo4j_driver = falkor_adapter
        logger.info(f"FalkorDB connected successfully at {falkor_host}:{falkor_port}")
    except Exception as falkor_err:
        logger.info(f"FalkorDB not connected: {falkor_err}. Trying Neo4j...")
        try:
            from neo4j import AsyncGraphDatabase
            from oracle.knowledge_graph.adapter import Neo4jAdapter
            driver = AsyncGraphDatabase.driver(
                settings.neo4j_uri,
                auth=(settings.neo4j_user, settings.neo4j_password),
            )
            await driver.verify_connectivity()
            app.state.neo4j_driver = Neo4jAdapter(driver)
            logger.info(f"Neo4j connected at {settings.neo4j_uri}")
        except Exception as e:
            logger.warning(f"Neo4j not available: {e}")

    logger.info("ORACLE Command Center backend starting up")

    yield

    if analytics_task:
        analytics_task.cancel()
    await worker_collector.stop()
    if app.state.neo4j_driver:
        try:
            await app.state.neo4j_driver.close()
        except Exception as close_err:
            logger.warning(f"Error closing graph driver: {close_err}")
    await ingestion_collector.stop()
    await _system_collector.stop()
    logger.info("ORACLE Command Center backend shut down")


app = FastAPI(
    title="ORACLE Command Center",
    description="Real-time system monitoring API with WebSocket support",
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def root_health():
    return {"status": "ok", "service": "oracle-command-center"}


# ---- REST routers ----
app.include_router(system_router)
app.include_router(ingestion_router)
app.include_router(workers_router)
app.include_router(live_router)
app.include_router(models_router)
app.include_router(router_analytics)
app.include_router(investigations_router)

# Graph routers (optional)
if _GRAPH_AVAILABLE and graph_router is not None:
    app.include_router(graph_router)
if _GRAPH_VIZ_AVAILABLE and graph_viz_router is not None:
    app.include_router(graph_viz_router)


# ---- WebSocket endpoints ----
@app.websocket("/ws/system")
async def ws_system(websocket: WebSocket):
    await system_metrics_websocket(websocket, _system_collector)  # type: ignore


@app.websocket("/ws/investigations")
async def ws_investigations(websocket: WebSocket):
    await ws_investigations_handler(websocket)


# ---- Static frontend (mounted + SPA fallback) ----
_frontend_dist = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if _frontend_dist.exists():
    # Mount assets, favicon, etc. at root
    app.mount("/assets", StaticFiles(directory=str(_frontend_dist / "assets")), name="frontend-assets")
    for _static_file in ("favicon.svg", "icons.svg", "graph-demo.html"):
        _sp = _frontend_dist / _static_file
        if _sp.exists():
            app.mount(f"/{_static_file}", StaticFiles(directory=str(_frontend_dist), html=True), name=f"static-{_static_file}")

    # SPA fallback: serve index.html for any non-API, non-static route.
    # Read on every request so a frontend rebuild picks up new asset hashes
    # without requiring an API restart.
    @app.get("/{full_path:path}")
    async def spa_fallback(full_path: str):
        from fastapi.responses import HTMLResponse
        # Don't interfere with API routes (these matched before this catch-all)
        if full_path.startswith("api/") or full_path.startswith("ws/"):
            from fastapi import HTTPException
            raise HTTPException(404)
        index_path = _frontend_dist / "index.html"
        if not index_path.exists():
            from fastapi import HTTPException
            raise HTTPException(404, detail="Frontend not built — run `npm run build`")
        return HTMLResponse(index_path.read_text())

    logger.info("Frontend static files & SPA fallback mounted from %s", _frontend_dist)
else:
    logger.info("Frontend dist not found at %s -- run `npm run build` in the frontend directory", _frontend_dist)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host=settings.host,
        port=settings.port,
        reload=True,
        log_level="info",
    )
