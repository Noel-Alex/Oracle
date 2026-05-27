"""
ORACLE Ingestion Worker -- NATS JetStream subscriber with capability-based routing.

Integrates with oracle.config for connection parameters, secrets, and worker identity.
CLI args still work but defaults now come from the config system.

Usage:
    python -m oracle.worker                    # config-driven defaults
    python -m oracle.worker --capabilities parsing,embedding  # subset
    python -m oracle.worker --nats-url nats://nats:4222       # override

Environment variables (override defaults and config):
    ORACLE_NATS_URL        -- NATS server URL
    ORACLE_WORKER_ID       -- Unique worker identifier
    ORACLE_CAPABILITIES    -- Comma-separated capability list
    ORACLE_HEALTH_PORT     -- Health check HTTP port
    ORACLE_QDRANT_URL      -- Qdrant server URL
    ORACLE_TEI_URL         -- TEI embedding server URL
"""

import asyncio
import json
import logging
import os
import platform
import signal
import sys
import time
import uuid
from dataclasses import dataclass, field
from http.server import HTTPServer, BaseHTTPRequestHandler
from threading import Thread
from typing import Any, Callable, Dict, List, Optional, Set

import nats
from nats.errors import TimeoutError as NatsTimeoutError

# Load config defaults first (also reads .env)
try:
    from oracle.config import get_config, reload_config, OracleConfig
    _cfg = get_config()
    HAS_CONFIG = True
except Exception:
    HAS_CONFIG = False
    _cfg = None

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
logger = logging.getLogger("oracle.worker")

# ---------------------------------------------------------------------------
# Defaults: config if available, fallback to env/inline values
# ---------------------------------------------------------------------------

def _cfg_val(*path, fallback):
    """Walk nested dicts/dataclasses safely."""
    obj = _cfg
    for key in path:
        if obj is None:
            break
        if hasattr(obj, key):
            obj = getattr(obj, key)
        elif isinstance(obj, dict):
            obj = obj.get(key)
        else:
            obj = None
    if obj is None:
        return fallback
    if hasattr(obj, "value"):
        return obj.value
    return obj


if HAS_CONFIG:
    DEFAULT_NATS_URL = _cfg_val("nats", "url", fallback="nats://localhost:4222")
    DEFAULT_HEALTH_PORT = _cfg_val("worker", "health_port", fallback=8080)
    DEFAULT_QDRANT_URL = _cfg_val("qdrant", "url", fallback="http://localhost:16333")
    DEFAULT_TEI_URL = _cfg_val("embedding", "url", fallback="http://localhost:7997")
    DEFAULT_CAPABILITIES = _cfg_val("worker", "capabilities",
                                     fallback=["parsing", "embedding", "extraction"])
    DEFAULT_WORKER_ID = _cfg_val("worker", "worker_id", fallback="")
    DEFAULT_MAX_CONCURRENT = _cfg_val("worker", "max_concurrent_tasks", fallback=4)
    DEFAULT_RESULT_PREFIX = _cfg_val("worker", "result_subject_prefix",
                                      fallback="oracle.results.")
    DEFAULT_QUEUES = _cfg_val("worker", "queues", fallback=["oracle.tasks.*"])
else:
    DEFAULT_NATS_URL = "nats://localhost:4222"
    DEFAULT_HEALTH_PORT = 8080
    DEFAULT_QDRANT_URL = "http://localhost:16333"
    DEFAULT_TEI_URL = "http://localhost:7997"
    DEFAULT_CAPABILITIES = ["parsing", "embedding", "extraction"]
    DEFAULT_WORKER_ID = ""
    DEFAULT_MAX_CONCURRENT = 4
    DEFAULT_RESULT_PREFIX = "oracle.results."
    DEFAULT_QUEUES = ["oracle.tasks.*"]

# Override with OS env if explicitly set
DEFAULT_NATS_URL = os.getenv("ORACLE_NATS_URL", DEFAULT_NATS_URL)
DEFAULT_HEALTH_PORT = int(os.getenv("ORACLE_HEALTH_PORT", str(DEFAULT_HEALTH_PORT)))
DEFAULT_QDRANT_URL = os.getenv("ORACLE_QDRANT_URL", DEFAULT_QDRANT_URL)
DEFAULT_TEI_URL = os.getenv("ORACLE_TEI_URL", DEFAULT_TEI_URL)

NATS_STREAM = "oracle_ingestion_tasks"
NATS_SUBJECT_PREFIX = "oracle.tasks."
NATS_DRAIN_TIMEOUT = 5  # seconds

# ---------------------------------------------------------------------------
# Telemetry / Metrics integration
# ---------------------------------------------------------------------------
try:
    from oracle.telemetry.metrics import get_registry, MetricsRegistry
    HAS_TELEMETRY_METRICS = True
except ImportError:
    HAS_TELEMETRY_METRICS = False
    get_registry = None  # type: ignore[misc]
    MetricsRegistry = None  # type: ignore[misc]

try:
    from oracle.telemetry import set_context, get_context, get_logger as get_telemetry_logger
    HAS_TELEMETRY_CONTEXT = True
except ImportError:
    HAS_TELEMETRY_CONTEXT = False
    set_context = None  # type: ignore[misc]
    get_context = None  # type: ignore[misc]
    get_telemetry_logger = None  # type: ignore[misc]

try:
    from oracle.telemetry.timing import async_timed
    HAS_ASYNC_TIMED = True
except ImportError:
    async_timed = None  # type: ignore[misc]
    HAS_ASYNC_TIMED = False

# Capabilities -> subject mapping
CAPABILITY_SUBJECTS = {
    "embedding": "oracle.tasks.embedding",
    "extraction": "oracle.tasks.extraction",
    "parsing": "oracle.tasks.parsing",
}

ALL_CAPABILITIES = set(CAPABILITY_SUBJECTS.keys())


# ---------------------------------------------------------------------------
# Task/result schemas
# ---------------------------------------------------------------------------

@dataclass
class IngestionTask:
    task_id: str
    capability: str          # "embedding" | "extraction" | "parsing"
    payload: Dict[str, Any]  # capability-specific arguments
    source: str = "coordinator"
    created_at: float = 0.0
    priority: int = 0


@dataclass
class IngestionResult:
    task_id: str
    capability: str
    success: bool
    data: Dict[str, Any]
    error: Optional[str] = None
    worker_id: str = ""
    started_at: float = 0.0
    finished_at: float = 0.0
    duration_seconds: float = 0.0


# ---------------------------------------------------------------------------
# Worker stats
# ---------------------------------------------------------------------------

@dataclass
class WorkerStats:
    started_at: float = field(default_factory=time.time)
    tasks_received: int = 0
    tasks_succeeded: int = 0
    tasks_failed: int = 0
    tasks_skipped: int = 0
    last_task_at: float = 0.0
    last_task_type: str = ""
    last_task_status: str = ""

    def as_dict(self) -> Dict[str, Any]:
        now = time.time()
        return {
            "started_at": self.started_at,
            "uptime_seconds": now - self.started_at,
            "tasks_received": self.tasks_received,
            "tasks_succeeded": self.tasks_succeeded,
            "tasks_failed": self.tasks_failed,
            "tasks_skipped": self.tasks_skipped,
            "last_task_at": self.last_task_at,
            "last_task_type": self.last_task_type,
            "last_task_status": self.last_task_status,
        }


# ---------------------------------------------------------------------------
# Capability executors
# ---------------------------------------------------------------------------

class CapabilityExecutor:
    """
    Registry of capability -> async callable mapping.
    Each executor receives the task payload dict and returns a result dict.
    """

    def __init__(self, qdrant_url: str, tei_url: str):
        self.qdrant_url = qdrant_url
        self.tei_url = tei_url
        self._handlers: Dict[str, Callable] = {}
        self._register_defaults()

    def _register_defaults(self) -> None:
        self.register("embedding", self._exec_embedding)
        self.register("extraction", self._exec_extraction)
        self.register("parsing", self._exec_parsing)

    def register(self, capability: str, handler: Callable) -> None:
        self._handlers[capability] = handler

    async def execute(self, capability: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        handler = self._handlers.get(capability)
        if handler is None:
            raise ValueError(f"Unknown capability: {capability}")
        return await handler(payload)

    # ----- embedding -------------------------------------------------------

    async def _exec_embedding(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        from oracle.ingestion.embedding import EmbeddingWorker

        texts: List[str] = payload.get("texts", [])
        chunk_ids: List[str] = payload.get("chunk_ids", [])
        metadatas: List[Dict] = payload.get("metadata", [{} for _ in texts])
        collection: str = payload.get("collection", "oracle_embeddings")

        if not chunk_ids:
            chunk_ids = [str(uuid.uuid4()) for _ in texts]
        while len(metadatas) < len(texts):
            metadatas.append({})

        worker = EmbeddingWorker(
            qdrant_url=self.qdrant_url,
            tei_url=self.tei_url,
            qdrant_collection=collection,
        )

        stats: Dict[str, Any] = {
            "embedded": 0, "stored": 0, "failed": 0, "chunk_ids": [],
        }

        batch_size = 32
        for i in range(0, len(texts), batch_size):
            bt = texts[i:i + batch_size]
            bc = chunk_ids[i:i + batch_size]
            bm = metadatas[i:i + batch_size]

            try:
                embeddings = await worker.embed_documents(bt)
                stats["embedded"] += len(embeddings)

                points = []
                for emb, cid, meta in zip(embeddings, bc, bm):
                    points.append({
                        "id": str(uuid.uuid5(uuid.NAMESPACE_DNS, cid)),
                        "vector": emb,
                        "payload": {**meta, "chunk_id": cid},
                    })
                ok = await worker._write_batch_to_qdrant(points)
                if ok:
                    stats["stored"] += len(points)
                else:
                    stats["failed"] += len(points)
                stats["chunk_ids"].extend(bc)

            except Exception as exc:
                logger.error("embedding_batch_error at offset %d: %s", i, exc)
                stats["failed"] += len(bt)

        return stats

    # ----- entity extraction -----------------------------------------------

    async def _exec_extraction(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        from oracle.ingestion.entity_extraction import EntityExtractionWorker

        texts: List[str] = payload.get("texts", [])
        model: Optional[str] = payload.get("model")
        min_confidence: float = payload.get("min_confidence", 0.5)

        extractor = EntityExtractionWorker(
            model_name=model if model else "urchade/gliner_multi-v2.1",
            min_confidence=min_confidence,
        )
        entities_all = []

        for i, text in enumerate(texts):
            cid = payload.get("chunk_ids", [])[i] if i < len(payload.get("chunk_ids", [])) else str(uuid.uuid4())
            if not text or not text.strip():
                continue
            try:
                result = await extractor.extract(text, cid)
                if result.success:
                    entities_all.extend([e.to_dict() for e in result.entities])
                else:
                    logger.warning("extraction failed for chunk %s: %s", cid, result.error)
            except Exception as exc:
                logger.error("extraction_error for chunk %s: %s", cid, exc)

        return {
            "extracted": len(entities_all),
            "entities": entities_all,
        }

    # ----- document parsing ------------------------------------------------

    async def _exec_parsing(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        from oracle.ingestion.parser import DocumentParser

        file_path: str = payload.get("file_path", "")
        if not file_path:
            return {"status": "error", "error": "file_path is required", "chunks": []}

        parser = DocumentParser()

        try:
            parsed = await parser.parse(file_path)
            return {
                "file_path": file_path,
                "status": "ok" if parsed.success else "error",
                "content_length": len(parsed.content),
                "pages": len(parsed.pages),
                "tables": len(parsed.tables),
                "images": len(parsed.images),
                "warnings": parsed.warnings[:5],
                "error": parsed.error if not parsed.success else None,
            }
        except Exception as exc:
            logger.error("parsing_error for %s: %s", file_path, exc)
            return {
                "file_path": file_path,
                "status": "error",
                "chunks": [],
                "error": str(exc),
            }


# ---------------------------------------------------------------------------
# Health check HTTP server
# ---------------------------------------------------------------------------

class HealthHandler(BaseHTTPRequestHandler):
    """Minimal HTTP GET handler for /health, /ready, /stats, /metrics endpoints."""

    stats: WorkerStats = WorkerStats()
    capabilities: Set[str] = set()
    connected: bool = False
    registry: Any = None  # MetricsRegistry instance

    def log_message(self, format, *args):
        pass  # suppress default HTTP logging

    def do_GET(self):
        if self.path == "/health":
            self._json(200, {"status": "ok"})
        elif self.path == "/ready":
            code = 200 if self.connected else 503
            self._json(code, {"status": "ready" if self.connected else "connecting"})
        elif self.path == "/stats":
            self._json(200, {
                **self.stats.as_dict(),
                "capabilities": sorted(self.capabilities),
                "connected": self.connected,
            })
        elif self.path == "/metrics":
            self._prometheus_metrics()
        else:
            self._json(404, {"error": "not found"})

    def _json(self, code: int, body: dict):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def _prometheus_metrics(self):
        """Serve Prometheus-format metrics on /metrics."""
        try:
            from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
            metrics = generate_latest()
            self.send_response(200)
            self.send_header("Content-Type", CONTENT_TYPE_LATEST)
            self.end_headers()
            self.wfile.write(metrics)
        except ImportError:
            # No prometheus-client — return a minimal text-based metric snapshot
            fallback = _text_metrics(self.stats, sorted(self.capabilities))
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4")
            self.end_headers()
            self.wfile.write(fallback.encode())


def _text_metrics(stats: "WorkerStats", caps: list) -> str:
    """Fallback /metrics output when prometheus-client is unavailable."""
    lines = [
        f"worker_tasks_received_total {stats.tasks_received}",
        f"worker_tasks_succeeded_total {stats.tasks_succeeded}",
        f"worker_tasks_failed_total {stats.tasks_failed}",
        f"worker_tasks_skipped_total {stats.tasks_skipped}",
        f"worker_uptime_seconds {time.time() - stats.started_at:.1f}",
    ]
    for cap in caps:
        lines.append(f'worker_capability_info{{capability="{cap}"}} 1')
    return "\n".join(lines) + "\n"


def start_health_server(port: int, stats: WorkerStats, capabilities: Set[str]) -> Thread:
    """Start health check HTTP server in a background daemon thread."""
    HealthHandler.stats = stats
    HealthHandler.capabilities = capabilities
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    logger.info("health_server_started port=%d", port)
    return thread


# ---------------------------------------------------------------------------
# Main worker
# ---------------------------------------------------------------------------

class IngestionWorker:
    """
    NATS JetStream worker that subscribes to capability streams and executes
    ingestion tasks.

    Lifecycle:
        1. connect()          -- open NATS connection, ensure stream, create consumers
        2. run()              -- enter fetch/execute/ACK/publish loop
        3. shutdown()         -- drain and close
    """

    def __init__(
        self,
        nats_url: str = DEFAULT_NATS_URL,
        capabilities: Optional[Set[str]] = None,
        worker_id: Optional[str] = None,
        health_port: int = DEFAULT_HEALTH_PORT,
        qdrant_url: str = DEFAULT_QDRANT_URL,
        tei_url: str = DEFAULT_TEI_URL,
    ):
        self.nats_url = nats_url
        self.capabilities = capabilities or ALL_CAPABILITIES
        self.worker_id = worker_id or f"{platform.node()}-{os.getpid()}"
        self.health_port = health_port
        self.stats = WorkerStats()
        self._shutdown_event = asyncio.Event()
        self._current_task: Optional[str] = None
        self._telemetry_task: Optional[asyncio.Task] = None

        # Components
        self.nc = None       # nats.NATS connection
        self.js = None       # JetStream context
        self.executor = CapabilityExecutor(
            qdrant_url=qdrant_url, tei_url=tei_url,
        )

        # Per-subscription handles
        self._subscriptions: List = []

    # ----- connection ------------------------------------------------------

    async def connect(self) -> None:
        logger.info("worker_connecting url=%s worker_id=%s", self.nats_url, self.worker_id)
        self.nc = await nats.connect(
            self.nats_url,
            name=self.worker_id,
            reconnect_time_wait=2,
            max_reconnect_attempts=-1,
        )
        self.js = self.nc.jetstream()
        await self._ensure_stream()
        await self._subscribe_to_capabilities()
        HealthHandler.connected = True
        logger.info("worker_connected capabilities=%s", sorted(self.capabilities))

    async def _ensure_stream(self) -> None:
        """Create or verify the oracle_ingestion_tasks stream."""
        from nats.js.api import (
            StreamConfig, RetentionPolicy, StorageType, DiscardPolicy,
        )
        subjects = [f"{NATS_SUBJECT_PREFIX}*" for _ in self.capabilities]

        try:
            await self.js.stream_info(NATS_STREAM)
            logger.info("stream_verified name=%s", NATS_STREAM)
            return
        except Exception:
            pass

        try:
            await self.js.add_stream(
                config=StreamConfig(
                    name=NATS_STREAM,
                    subjects=subjects,
                    retention=RetentionPolicy.WORK_QUEUE,
                    storage=StorageType.FILE,
                    max_age=60 * 60 * 24,  # 1 day
                    discard=DiscardPolicy.OLD,
                    max_msgs=50_000,
                    max_msg_size=50 * 1024 * 1024,
                ),
            )
            logger.info("stream_created name=%s", NATS_STREAM)
        except Exception as e:
            # Best-effort stream creation — existing streams (init script) or
            # config conflicts shouldn't crash the worker
            logger.warning("stream_error non-blocking detail=%s %s", type(e).__name__, e)

    async def _subscribe_to_capabilities(self) -> None:
        """Create a durable pull subscription per capability."""
        for cap in self.capabilities:
            subject = CAPABILITY_SUBJECTS.get(cap)
            if not subject:
                logger.warning("unknown_capability %s", cap)
                continue

            consumer_name = f"{self.worker_id}-{cap}"

            try:
                sub = await self.js.pull_subscribe(
                    subject=subject,
                    durable=consumer_name,
                )
            except Exception:
                sub = await self.js.pull_subscribe_bind(
                    durable=consumer_name,
                    stream=NATS_STREAM,
                )

            self._subscriptions.append((cap, subject, sub))
            logger.info("subscription_created capability=%s subject=%s consumer=%s",
                        cap, subject, consumer_name)

    # ----- main loop -------------------------------------------------------

    async def run(self, fetch_batch: int = 5, wait_seconds: int = 30) -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, self._schedule_shutdown)

        logger.info("worker_loop_started worker_id=%s capabilities=%s",
                     self.worker_id, sorted(self.capabilities))

        # Start telemetry loop task
        self._telemetry_task = asyncio.create_task(self._push_telemetry_loop())

        # Initialize telemetry metrics registry
        reg: Any = None
        if HAS_TELEMETRY_METRICS:
            try:
                from oracle.telemetry.metrics import get_metrics_collector
                reg = get_metrics_collector()
            except Exception:
                reg = None  # graceful fallback

        while not self._shutdown_event.is_set():
            processed = 0

            # Update queue depth gauge if registry available
            if reg is not None:
                try:
                    # Approximate depth from fetch timeout — better than nothing
                    for cap, _, _ in self._subscriptions:
                        reg.queue_depth(cap, 0)  # reset between fetches
                except Exception:
                    pass

            for cap, subject, sub in self._subscriptions:
                if self._shutdown_event.is_set():
                    break

                fetch_start = time.monotonic()
                try:
                    msgs = await sub.fetch(batch=fetch_batch, timeout=wait_seconds)
                except NatsTimeoutError:
                    continue
                except Exception as exc:
                    logger.error("fetch_error capability=%s: %s", cap, exc)
                    if reg is not None:
                        reg.task_failed(cap, "fetch_error")
                    await asyncio.sleep(2)
                    continue
                finally:
                    if reg is not None:
                        fetch_ms = (time.monotonic() - fetch_start) * 1000
                        # Record latency on the ingestion metrics if available
                        try:
                            from oracle.ingestion.metrics import get_metrics_collector, PROMETHEUS_AVAILABLE
                            if PROMETHEUS_AVAILABLE:
                                get_metrics_collector().record_latency_ms(
                                    "nats_consume_latency_ms", fetch_ms,
                                )
                        except Exception:
                            pass

                for msg in msgs:
                    self.stats.tasks_received += 1
                    self.stats.last_task_at = time.time()
                    self.stats.last_task_type = cap

                    if reg is not None:
                        try:
                            reg.active_tasks_inc(cap)
                        except Exception:
                            pass

                    # Set telemetry context with task info
                    ctx_entered = False
                    if HAS_TELEMETRY_CONTEXT:
                        try:
                            set_context(
                                trace_id=msg.headers.get("trace_id", "") if msg.headers else "",
                                task_id="",
                                worker_id=self.worker_id,
                                service=cap,
                                stage=cap,
                            )
                            ctx_entered = True
                        except Exception:
                            pass

                    try:
                        task = self._parse_task(msg.data.decode())
                        self._current_task = task.task_id
                        start = time.time()

                        result_data = await self.executor.execute(
                            capability=task.capability,
                            payload=task.payload,
                        )
                        elapsed = time.time() - start

                        result = IngestionResult(
                            task_id=task.task_id,
                            capability=task.capability,
                            success=True,
                            data=result_data,
                            worker_id=self.worker_id,
                            started_at=task.created_at,
                            finished_at=time.time(),
                            duration_seconds=elapsed,
                        )

                        await msg.ack()
                        await self._publish_result(result)

                        self.stats.tasks_succeeded += 1
                        self.stats.last_task_status = "ok"
                        logger.info("task_completed task_id=%s cap=%s dur=%.3f",
                                     task.task_id, cap, elapsed)

                        if reg is not None:
                            reg.task_completed(cap, True, elapsed)

                    except Exception as exc:
                        logger.error("task_failed cap=%s: %s", cap, exc, exc_info=True)
                        self.stats.tasks_failed += 1
                        self.stats.last_task_status = "error"

                        try:
                            task = self._parse_task(msg.data.decode())
                        except Exception:
                            task = IngestionTask(
                                task_id=str(uuid.uuid4()),
                                capability=cap,
                                payload={},
                            )

                        elapsed_failed = time.time() - start if 'start' in dir() else 0
                        result = IngestionResult(
                            task_id=task.task_id,
                            capability=cap,
                            success=False,
                            data={},
                            error=str(exc),
                            worker_id=self.worker_id,
                            started_at=time.time(),
                            finished_at=time.time(),
                            duration_seconds=elapsed_failed,
                        )
                        await self._publish_result(result)

                        if reg is not None:
                            error_type = type(exc).__name__
                            reg.task_completed(cap, False, elapsed_failed)
                            reg.task_failed(cap, error_type)

                        try:
                            await msg.nak(delay=10)
                        except Exception:
                            pass

                    finally:
                        self._current_task = None
                        if reg is not None:
                            try:
                                reg.active_tasks_dec(cap)
                            except Exception:
                                pass

                    processed += 1

            if processed == 0 and not self._shutdown_event.is_set():
                await asyncio.sleep(1)

        await self.shutdown()

    # ----- helpers ---------------------------------------------------------

    def _parse_task(self, raw: str) -> IngestionTask:
        data = json.loads(raw)
        return IngestionTask(
            task_id=data.get("task_id", str(uuid.uuid4())),
            capability=data.get("capability", "unknown"),
            payload=data.get("payload", {}),
            source=data.get("source", "unknown"),
            created_at=data.get("created_at", time.time()),
            priority=data.get("priority", 0),
        )

    async def _publish_result(self, result: IngestionResult) -> None:
        payload = json.dumps({
            "task_id": result.task_id,
            "capability": result.capability,
            "success": result.success,
            "data": result.data,
            "error": result.error,
            "worker_id": result.worker_id,
            "started_at": result.started_at,
            "finished_at": result.finished_at,
            "duration_seconds": result.duration_seconds,
        }).encode()

        subject = f"{NATS_RESULTS_SUBJECT}{result.task_id}"
        await self.js.publish(subject=subject, payload=payload, timeout=10)
        logger.debug("result_published task_id=%s subject=%s", result.task_id, subject)

    def _schedule_shutdown(self) -> None:
        logger.info("shutdown_signalled")
        self._shutdown_event.set()

    def _gather_host_metrics(self) -> dict:
        import psutil

        cpu_percent = psutil.cpu_percent(interval=None)

        mem = psutil.virtual_memory()
        ram_used = mem.used
        ram_total = mem.total

        try:
            disk = psutil.disk_usage("/")
            disk_used = disk.used
            disk_total = disk.total
        except Exception:
            disk_used = 0
            disk_total = 0

        gpus = []
        try:
            import pynvml
            pynvml.nvmlInit()
            try:
                device_count = pynvml.nvmlDeviceGetCount()
                for i in range(device_count):
                    handle = pynvml.nvmlDeviceGetHandleByIndex(i)

                    try:
                        name = pynvml.nvmlDeviceGetName(handle)
                        if isinstance(name, bytes):
                            name = name.decode("utf-8")
                    except Exception:
                        name = f"GPU-{i}"

                    try:
                        util = pynvml.nvmlDeviceGetUtilizationRates(handle)
                        gpu_util = util.gpu
                    except Exception:
                        gpu_util = 0

                    try:
                        mem_info = pynvml.nvmlDeviceGetMemoryInfo(handle)
                        vram_used = mem_info.used
                        vram_total = mem_info.total
                    except Exception:
                        vram_used = 0
                        vram_total = 0

                    try:
                        temp = pynvml.nvmlDeviceGetTemperature(handle, pynvml.NVML_TEMPERATURE_GPU)
                    except Exception:
                        temp = 0

                    gpus.append({
                        "name": name,
                        "utilization": gpu_util,
                        "vram_used": vram_used,
                        "vram_total": vram_total,
                        "temperature": temp,
                    })
            finally:
                pynvml.nvmlShutdown()
        except Exception:
            pass

        return {
            "cpu_percent": cpu_percent,
            "ram_used": ram_used,
            "ram_total": ram_total,
            "disk_used": disk_used,
            "disk_total": disk_total,
            "gpus": gpus,
        }

    async def _push_telemetry_loop(self) -> None:
        import httpx
        coordinator_url = os.getenv("ORACLE_COORDINATOR_URL", "http://localhost:8010")
        url = f"{coordinator_url.rstrip('/')}/api/v1/workers/heartbeat"

        while not self._shutdown_event.is_set():
            try:
                host_metrics = self._gather_host_metrics()
                payload = {
                    "worker_id": self.worker_id,
                    "capabilities": sorted(list(self.capabilities)),
                    "current_task": self._current_task,
                    "health_port": self.health_port,
                    "pid": os.getpid(),
                    "stats": self.stats.as_dict(),
                    "host_metrics": host_metrics,
                }
                async with httpx.AsyncClient() as client:
                    response = await client.post(url, json=payload, timeout=2.0)
                    if response.status_code != 200:
                        logger.warning("push_telemetry_failed status_code=%d", response.status_code)
            except Exception as e:
                logger.warning("push_telemetry_error detail=%s", str(e))

            try:
                await asyncio.sleep(3.0)
            except asyncio.CancelledError:
                break

    async def shutdown(self) -> None:
        logger.info("worker_shutting_down worker_id=%s", self.worker_id)

        if self._telemetry_task:
            self._telemetry_task.cancel()
            try:
                await self._telemetry_task
            except Exception:
                pass
            self._telemetry_task = None

        for _, _, sub in self._subscriptions:
            try:
                await sub.drain()
            except Exception:
                pass

        if self.nc:
            await self.nc.drain()
            try:
                await asyncio.wait_for(self.nc.close(), timeout=NATS_DRAIN_TIMEOUT)
            except Exception:
                pass

        HealthHandler.connected = False
        logger.info("worker_shutdown_complete worker_id=%s stats=%s",
                     self.worker_id, self.stats.as_dict())


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

NATS_RESULTS_SUBJECT = DEFAULT_RESULT_PREFIX


def _parse_capabilities(raw: Optional[str]) -> Set[str]:
    if not raw:
        if HAS_CONFIG and isinstance(DEFAULT_CAPABILITIES, list):
            return set(DEFAULT_CAPABILITIES) & ALL_CAPABILITIES or ALL_CAPABILITIES
        return ALL_CAPABILITIES
    caps = {c.strip().lower() for c in raw.split(",") if c.strip()}
    invalid = caps - ALL_CAPABILITIES
    if invalid:
        logger.warning("unknown_capabilities invalid=%s falling_back_to=%s",
                        sorted(invalid), ALL_CAPABILITIES)
        caps &= ALL_CAPABILITIES
    return caps or ALL_CAPABILITIES


async def main_async() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="ORACLE Ingestion Worker")
    ap.add_argument("--nats-url", default=DEFAULT_NATS_URL)
    ap.add_argument("--capabilities", default=os.getenv("ORACLE_CAPABILITIES"))
    ap.add_argument("--worker-id", default=DEFAULT_WORKER_ID or None)
    ap.add_argument("--health-port", type=int, default=DEFAULT_HEALTH_PORT)
    ap.add_argument("--qdrant-url", default=DEFAULT_QDRANT_URL)
    ap.add_argument("--tei-url", default=DEFAULT_TEI_URL)
    ap.add_argument("--fetch-batch", type=int, default=5)
    ap.add_argument("--wait-seconds", type=int, default=30)

    if HAS_CONFIG:
        ap.add_argument("--config-path", help="Explicit config YAML path")

    args = ap.parse_args()
    capabilities = _parse_capabilities(args.capabilities)

    worker = IngestionWorker(
        nats_url=args.nats_url,
        capabilities=capabilities,
        worker_id=args.worker_id or None,
        health_port=args.health_port,
        qdrant_url=args.qdrant_url,
        tei_url=args.tei_url,
    )

    if HAS_CONFIG:
        logger.info("config_loaded env=%s role=%s nats=%s",
                     get_config().environment.value if _cfg else "n/a",
                     get_config().worker.role if _cfg else "n/a",
                     args.nats_url)

    start_health_server(args.health_port, worker.stats, capabilities)

    await worker.connect()
    await worker.run(
        fetch_batch=args.fetch_batch,
        wait_seconds=args.wait_seconds,
    )


def main() -> None:
    try:
        asyncio.run(main_async())
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
