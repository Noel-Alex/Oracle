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
import concurrent.futures
import json
import logging
import os
import platform
import signal
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from http.server import HTTPServer, BaseHTTPRequestHandler
from threading import Thread
from typing import Any, Callable, Dict, List, Optional, Set
from urllib.parse import urlparse, urlunparse

import nats
from nats.errors import TimeoutError as NatsTimeoutError
from nats.js.api import (
    StreamConfig,
    RetentionPolicy,
    StorageType,
    DiscardPolicy,
)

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
CAPABILITY_JETSTREAM = {
    "embedding": {
        "stream": "oracle_embedding",
        "subject": "oracle.tasks.embedding",
        "stream_subjects": ["oracle.tasks.embedding", "oracle.tasks.embedding.>"],
    },
    "extraction": {
        "stream": "oracle_extraction",
        "subject": "oracle.tasks.extraction",
        "stream_subjects": ["oracle.tasks.extraction", "oracle.tasks.extraction.>"],
    },
    "parsing": {
        "stream": "oracle_ingestion",
        "subject": "oracle.tasks.ingestion.parse",
        "stream_subjects": ["oracle.tasks.ingestion", "oracle.tasks.ingestion.>"],
    },
    "chunking": {
        "stream": "oracle_chunking",
        "subject": "oracle.tasks.chunking",
        "stream_subjects": ["oracle.tasks.chunking", "oracle.tasks.chunking.>"],
    },
    "graph_writes": {
        "stream": "oracle_graph_writes",
        "subject": "oracle.tasks.graph_writes",
        "stream_subjects": ["oracle.tasks.graph_writes", "oracle.tasks.graph_writes.>"],
    },
    # DEPRECATED: Relex now runs inline in ExtractResultHandler.
    # Only registered when ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1.
    "graph_enrichment": {
        "stream": "oracle_enrichment",
        "subject": "oracle.tasks.enrichment.graph",
        "stream_subjects": ["oracle.tasks.enrichment.*"],
    },
}

ALL_CAPABILITIES = set(CAPABILITY_JETSTREAM.keys())

# Map dispatcher capability names (e.g. "ingestion.parse") to executor
# handler names (e.g. "parsing").
_capability_name_map: Dict[str, str] = {
    "ingestion.parse": "parsing",
    "ingestion.chunk": "chunking",  # legacy dispatcher capability name
    "chunking": "chunking",         # current capability name
    "ingestion.embed": "embedding",
    "ingestion.extract": "extraction",
    "ingestion.graph": "graph_writes",
    # Short names (used by dispatcher PipelineRouter)
    "embedding": "embedding",
    "extraction": "extraction",
    "graph_writes": "graph_writes",
}


# ---------------------------------------------------------------------------
# Task/result schemas
# ---------------------------------------------------------------------------

@dataclass
class IngestionTask:
    task_id: str
    capability: str          # "embedding" | "extraction" | "parsing"
    payload: Dict[str, Any]  # capability-specific arguments
    investigation_id: str = ""  # from TaskCommandMessage
    correlation_id: str = ""    # from TaskCommandMessage
    source_stage: str = ""      # from TaskCommandMessage.metadata.source_stage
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

    CPU-bound stages (parsing, chunking) use synchronous handlers dispatched
    through a ThreadPoolExecutor — no asyncio.run() overhead per call.
    Parser / chunker instances are cached per thread so the docling preload
    (and constructor overhead) only fires once per thread, not per file.
    """

    # CPU-bound stages that should run in a thread pool to avoid
    # blocking the asyncio event loop (PyMuPDF / chunking run sync code internally).
    _CPU_BOUND_STAGES = frozenset({"parsing", "chunking"})

    def __init__(self, qdrant_url: str, tei_url: str):
        self.qdrant_url = qdrant_url
        self.tei_url = tei_url
        self._handlers: Dict[str, Callable] = {}
        # Sync handlers for CPU-bound stages — called directly via run_in_executor.
        self._handlers_sync: Dict[str, Callable] = {}
        # Thread-local parser / chunker caches (one instance per thread, not per file).
        self._parser_per_thread: Dict[int, Any] = {}
        self._chunker_per_thread: Dict[int, Any] = {}
        self._cache_lock = threading.Lock()
        self._thread_pool = concurrent.futures.ThreadPoolExecutor(
            max_workers=int(os.getenv("ORACLE_THREAD_POOL_SIZE", "24")),
            thread_name_prefix="oracle-cpu-",
        )
        # Shared GPU workers — created once, reused across all tasks to avoid
        # per-document HTTP/gRPC client setup (~200ms overhead each).
        self._embed_worker: Any = None
        self._extract_worker: Any = None
        # Shared semaphore to bound total concurrent TEI calls across all
        # documents (httpx connection pool is limited to 16 connections).
        self._tei_sem = asyncio.Semaphore(16)
        self._register_defaults()

    def _register_defaults(self) -> None:
        self.register("embedding", self._exec_embedding)
        self.register("extraction", self._exec_extraction)
        self.register("parsing", self._exec_parsing)
        self.register("chunking", self._exec_chunking)
        self.register("graph_writes", self._exec_graph_writes)
        # Sync handlers for CPU-bound stages — called via run_in_executor directly.
        self._handlers_sync["parsing"] = self._exec_parsing_sync
        self._handlers_sync["chunking"] = self._exec_chunking_sync
        # graph_enrichment is DEPRECATED — Relex runs inline in ExtractResultHandler.
        # Gate behind ORACLE_ENABLE_DEPRECATED_ENRICHMENT for backward compat only.
        if os.environ.get("ORACLE_ENABLE_DEPRECATED_ENRICHMENT") == "1":
            logger.warning(
                "deprecated_capability_registered capability=graph_enrichment "
                "reason=Relex_runs_inline_in_ExtractResultHandler_no_post-hoc_task_needed"
            )
            self.register("graph_enrichment", self._exec_graph_enrichment)

    def register(self, capability: str, handler: Callable) -> None:
        self._handlers[capability] = handler

    def _get_parser(self) -> Any:
        """Return a cached DocumentParser for the current thread."""
        tid = threading.get_ident()
        parser = self._parser_per_thread.get(tid)
        if parser is None:
            from oracle.ingestion.parser import DocumentParser
            parser = DocumentParser(preload_models=False)
            with self._cache_lock:
                self._parser_per_thread[tid] = parser
        return parser

    def _get_chunker(self) -> Any:
        """Return a cached SemanticChunker for the current thread."""
        tid = threading.get_ident()
        chunker = self._chunker_per_thread.get(tid)
        if chunker is None:
            from oracle.ingestion.chunking import SemanticChunker
            chunker = SemanticChunker()
            with self._cache_lock:
                self._chunker_per_thread[tid] = chunker
        return chunker

    async def execute(self, capability: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        # Normalize capability names: the dispatcher uses full subject-path
        # names like "ingestion.parse" while the executor registers short
        # names like "parsing".
        normalized = _capability_name_map.get(capability, capability)
        handler = self._handlers.get(capability)
        if handler is None:
            handler = self._handlers.get(normalized)
        if handler is None:
            raise ValueError(f"Unknown capability: {capability}")

        # Route CPU-bound stages through a thread pool using the sync handler
        # directly — no asyncio.run() overhead (which creates/destroys an event
        # loop per call, adding ~50ms per 4ms parse).
        if normalized in self._CPU_BOUND_STAGES:
            handler_sync = self._handlers_sync.get(normalized)
            if handler_sync is not None:
                loop = asyncio.get_running_loop()
                return await loop.run_in_executor(
                    self._thread_pool,
                    handler_sync,
                    payload,
                )

        return await handler(payload)

    # ----- shared GPU workers ----------------------------------------------

    async def _get_embed_worker(self) -> Any:
        """Return a shared EmbeddingWorker (created once, reused across tasks).

        Avoids per-document overhead of creating a new httpx.AsyncClient
        (~100ms) and Qdrant gRPC channel (~100ms).  The worker is safe for
        concurrent use — httpx and Qdrant client are both thread/async-safe.
        """
        if self._embed_worker is None:
            from oracle.ingestion.embedding import EmbeddingWorker
            self._embed_worker = EmbeddingWorker(
                qdrant_url=self.qdrant_url,
                tei_url=self.tei_url,
                qdrant_collection="oracle_embeddings",
            )
        return self._embed_worker

    async def _get_extract_worker(self) -> Any:
        """Return a shared EntityExtractionWorker (created once, reused across tasks)."""
        if self._extract_worker is None:
            from oracle.ingestion.entity_extraction import EntityExtractionWorker
            self._extract_worker = EntityExtractionWorker(
                model_name=os.getenv("ORACLE_GLINER_MODEL", "urchade/gliner_multi-v2.1"),
                min_confidence=float(os.getenv("ORACLE_GLINER_THRESHOLD", "0.3")),
            )
        return self._extract_worker

    # ----- embedding -------------------------------------------------------

    async def _exec_embedding(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        texts: List[str] = payload.get("texts", [])
        chunk_ids: List[str] = payload.get("chunk_ids", [])
        metadatas: List[Dict] = payload.get("metadata", [{} for _ in texts])
        file_path: str = payload.get("file_path", "")

        if not chunk_ids:
            chunk_ids = [str(uuid.uuid4()) for _ in texts]
        while len(metadatas) < len(texts):
            metadatas.append({})

        worker = await self._get_embed_worker()

        stats: Dict[str, Any] = {
            "file_path": file_path,
            "embedded": 0, "stored": 0, "failed": 0, "chunk_ids": [],
        }

        batch_size = 32
        # Build all batches for this document
        batches: List[tuple] = []
        for i in range(0, len(texts), batch_size):
            batches.append((
                texts[i:i + batch_size],
                chunk_ids[i:i + batch_size],
                metadatas[i:i + batch_size],
            ))

        if not batches:
            return stats

        # Process batches concurrently — overlap Qdrant writes of batch N
        # with TEI inference of batch N+1.  Use a shared semaphore to bound
        # total concurrent TEI calls across all documents (avoids overwhelming
        # the httpx connection pool and TEI's internal request queue).

        async def _process_batch(
            bt: List[str], bc: List[str], bm: List[Dict],
        ) -> Dict[str, Any]:
            async with self._tei_sem:
                try:
                    embeddings = await worker.embed_documents(bt)
                    points = []
                    for emb, cid, meta in zip(embeddings, bc, bm):
                        points.append({
                            "id": str(uuid.uuid5(uuid.NAMESPACE_DNS, cid)),
                            "vector": emb,
                            "payload": {**meta, "chunk_id": cid},
                        })
                    ok = await worker._write_batch_to_qdrant(points)
                    return {
                        "embedded": len(embeddings),
                        "stored": len(points) if ok else 0,
                        "failed": len(bt) if not ok else 0,
                        "chunk_ids": bc,
                    }
                except Exception as exc:
                    logger.error(
                        "embedding_batch_error file=%s: %s", file_path, exc,
                    )
                    return {
                        "embedded": 0, "stored": 0, "failed": len(bt),
                        "chunk_ids": [],
                    }

        results = await asyncio.gather(
            *[_process_batch(bt, bc, bm) for bt, bc, bm in batches],
        )

        for r in results:
            stats["embedded"] += r["embedded"]
            stats["stored"] += r["stored"]
            stats["failed"] += r["failed"]
            stats["chunk_ids"].extend(r["chunk_ids"])

        return stats

    # ----- entity extraction -----------------------------------------------

    async def _exec_extraction(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        texts: List[str] = payload.get("texts", [])
        chunk_ids: List[str] = payload.get("chunk_ids", [])
        chunk_texts: Dict[str, str] = payload.get("chunk_texts", {})
        file_path: str = payload.get("file_path", "")
        min_confidence: float = payload.get("min_confidence", 0.3)

        extractor = await self._get_extract_worker()
        # Honour per-task confidence overrides (re-create worker if confidence differs
        # significantly — cheap insurance against stale config).
        if abs(extractor.min_confidence - min_confidence) > 0.01:
            extractor.min_confidence = min_confidence

        # Build (text, chunk_id) pairs for batch extraction, filtering empty texts
        chunks = [
            (texts[i], chunk_ids[i] if i < len(chunk_ids) else str(uuid.uuid4()))
            for i in range(len(texts))
            if texts[i] and texts[i].strip()
        ]

        entities_all: List[dict] = []
        if chunks:
            try:
                results = await extractor.extract_batch(chunks)
                for result in results:
                    if result.success:
                        entities_all.extend([e.to_dict() for e in result.entities])
            except Exception as exc:
                logger.error("extraction_batch_error file=%s: %s", file_path, exc)

        return {
            "file_path": file_path,
            "extracted": len(entities_all),
            "entities": entities_all,
            "chunk_ids": chunk_ids,
            "chunk_texts": chunk_texts,
        }

    # ----- document parsing ------------------------------------------------

    # Sync handler — called from thread pool without asyncio overhead.
    # Uses a cached DocumentParser per thread to avoid per-file constructor
    # cost (docling preload attempts, etc.).
    def _exec_parsing_sync(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        import asyncio as _asyncio

        file_path: str = payload.get("file_path", "")
        if not file_path:
            return {"status": "error", "error": "file_path is required", "chunks": []}

        parser = self._get_parser()

        try:
            # DocumentParser.parse() is async but all its PDF parsing work is
            # synchronous PyMuPDF calls.  We still need an event loop to drive
            # the coroutine — but with a cached parser the constructor overhead
            # (docling preload, etc.) is eliminated.  The one-shot asyncio.run
            # costs ~5ms vs the old per-call overhead of ~2s.
            parsed = _asyncio.run(parser.parse(file_path))
            return {
                "file_path": file_path,
                "content": parsed.content,
                "pages": parsed.pages,
                "tables": parsed.tables,
                "images": parsed.images,
                "status": "success" if parsed.success else "error",
                "content_length": len(parsed.content),
                "num_pages": len(parsed.pages),
                "num_tables": len(parsed.tables),
                "num_images": len(parsed.images),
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

    async def _exec_parsing(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Async wrapper — delegates to the sync handler for consistency."""
        return self._exec_parsing_sync(payload)

    # ----- chunking -------------------------------------------------------

    # Sync handler — called from thread pool without asyncio overhead.
    def _exec_chunking_sync(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Split parsed content into semantic chunks for embedding and extraction.

        Calls _chunk_with_strategy directly — we are already inside a dedicated
        thread so there is zero reason to spin up an event loop (asyncio.run)
        only for chunker.chunk() to call asyncio.to_thread() right back.
        """
        from dataclasses import asdict as _asdict

        file_path: str = payload.get("file_path", "")
        content: str = payload.get("content", "")
        pipeline_ctx = payload.get("pipeline_context", {})

        if not content:
            return {"status": "error", "error": "content is required for chunking", "chunks": [], "file_path": file_path}

        chunker = self._get_chunker()

        try:
            chunks = chunker._chunk_with_strategy(
                content, file_path, chunker.default_strategy,
            )
            chunk_list = []
            for i, chunk in enumerate(chunks):
                meta = getattr(chunk, "metadata", None)
                if meta and not isinstance(meta, dict):
                    meta_dict = {}
                    for k, v in _asdict(meta).items():
                        meta_dict[k] = v.value if hasattr(v, 'value') else v
                else:
                    meta_dict = meta or {}
                chunk_list.append({
                    "chunk_id": getattr(chunk, "chunk_id", f"chunk-{i}") or f"chunk-{i}",
                    "text": getattr(chunk, "text", "") or "",
                    "metadata": meta_dict,
                })
            return {
                "file_path": file_path,
                "chunks": chunk_list,
                "chunk_count": len(chunk_list),
                "status": "success",
                "pipeline_context": pipeline_ctx,
            }
        except Exception as exc:
            logger.error("chunking_error for %s: %s", file_path, exc)
            return {
                "file_path": file_path,
                "status": "error",
                "chunks": [],
                "error": str(exc),
                "pipeline_context": pipeline_ctx,
            }

    async def _exec_chunking(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Async wrapper — delegates to the sync handler for consistency."""
        return self._exec_chunking_sync(payload)

    # ----- graph writes ---------------------------------------------------

    async def _exec_graph_writes(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Write entities, relationships, and chunks to FalkorDB knowledge graph."""
        import os as _os
        from oracle.knowledge_graph import write_graph
        from oracle.knowledge_graph.adapter import FalkorDBAdapter

        file_path = payload.get("file_path", "")
        chunks = payload.get("chunks", [])
        entities = payload.get("entities", [])
        inferred_relationships = payload.get("inferred_relationships", [])

        falkor_host = _os.environ.get("FALKORDB_HOST", "localhost")
        falkor_port = int(_os.environ.get("FALKORDB_PORT", "6379"))
        falkor_password = _os.environ.get("FALKORDB_PASSWORD", "")

        adapter = FalkorDBAdapter(
            host=falkor_host,
            port=falkor_port,
            password=falkor_password,
        )

        try:
            await adapter.connect()
            result = await write_graph(
                driver=adapter,
                file_path=file_path,
                chunks=chunks,
                entities=entities,
                inferred_relationships=inferred_relationships,
            )
            await adapter.close()
            return {
                "file_path": file_path,
                "status": "success",
                "chunks_written": len(chunks),
                "entities_written": len(entities),
                "relationships_written": len(inferred_relationships),
                "graph_result": str(result) if result else None,
            }
        except Exception as exc:
            logger.error("graph_write_error for %s: %s", file_path, exc)
            try:
                await adapter.close()
            except Exception:
                pass
            return {"file_path": file_path, "status": "error", "error": str(exc)}

    # ----- graph enrichment ------------------------------------------------

    async def _exec_graph_enrichment(
        self, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        """DEPRECATED — Relex now runs inline in ExtractResultHandler.

        This method only exists for backward compatibility.
        Requires ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1 to be reachable.
        """
        logger.warning(
            "deprecated_capability_executed capability=graph_enrichment "
            "reason=Relex_now_runs_inline_in_ExtractResultHandler"
        )
        backend = os.environ.get("ORACLE_ENRICHMENT_BACKEND", "relex")

        if backend == "vllm":
            from oracle.enrichment.graph_enricher_vllm_deprecated import (
                GraphEnrichmentWorker,
                EnrichmentConfig,
            )
            config = EnrichmentConfig()
            worker = GraphEnrichmentWorker(config=config)
        else:
            from oracle.enrichment.relex_enricher import (
                RelexEnrichmentWorker,
                RelexEnrichmentConfig,
            )
            config = RelexEnrichmentConfig()
            worker = RelexEnrichmentWorker(config=config)

        try:
            await worker.connect()
            stats = await worker.handle_task(payload)
            return {"status": "ok", "stats": stats}
        except Exception as exc:
            logger.error("graph_enrichment_error: %s", exc)
            return {"status": "error", "error": str(exc)}
        finally:
            await worker.close()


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
        self._telemetry_urls = self._resolve_telemetry_urls()
        # Track in-flight processing tasks so we don't block the fetch loop
        # on slow GPU stages.  Tasks are auto-removed via done callback.
        self._background_tasks: set[asyncio.Task] = set()
        self._max_background = int(os.getenv(
            "ORACLE_MAX_BACKGROUND_TASKS", "200"))

        # Components
        self.nc = None       # nats.NATS connection
        self.js = None       # JetStream context
        self.executor = CapabilityExecutor(
            qdrant_url=qdrant_url, tei_url=tei_url,
        )

        # Per-subscription handles
        self._subscriptions: List = []
        # Per-stage semaphores allow independent concurrency per pipeline stage.
        # CPU-bound stages (parse, chunk) get high concurrency since they're
        # light sync work; GPU stages get moderate concurrency to avoid OOM.
        self._stage_semaphores: Dict[str, asyncio.Semaphore] = {
            "parsing": asyncio.Semaphore(
                int(os.getenv("ORACLE_PARSE_CONCURRENT", "16"))),
            "chunking": asyncio.Semaphore(
                int(os.getenv("ORACLE_CHUNK_CONCURRENT", "8"))),
            "embedding": asyncio.Semaphore(
                int(os.getenv("ORACLE_EMBED_CONCURRENT", "4"))),
            "extraction": asyncio.Semaphore(
                int(os.getenv("ORACLE_EXTRACT_CONCURRENT", "4"))),
            "graph_writes": asyncio.Semaphore(
                int(os.getenv("ORACLE_GRAPH_CONCURRENT", "8"))),
        }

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
        await self._ensure_streams()
        await self._subscribe_to_capabilities()
        HealthHandler.connected = True
        logger.info("worker_connected capabilities=%s", sorted(self.capabilities))

    async def _ensure_streams(self) -> None:
        """Verify canonical per-capability streams exist; create as fallback."""
        seen_streams: set[str] = set()
        for cap in self.capabilities:
            cfg = CAPABILITY_JETSTREAM.get(cap)
            if not cfg:
                logger.warning("unknown_capability %s", cap)
                continue

            stream_name = cfg["stream"]
            if stream_name in seen_streams:
                continue
            seen_streams.add(stream_name)

            try:
                await self.js.stream_info(stream_name)
                logger.info("stream_verified capability=%s stream=%s", cap, stream_name)
                continue
            except Exception:
                pass

            try:
                await self.js.add_stream(
                    config=StreamConfig(
                        name=stream_name,
                        subjects=cfg["stream_subjects"],
                        retention=RetentionPolicy.WORK_QUEUE,
                        storage=StorageType.FILE,
                        max_age=60 * 60 * 24,
                        discard=DiscardPolicy.OLD,
                        max_msgs=50_000,
                        max_msg_size=50 * 1024 * 1024,
                    ),
                )
                logger.info("stream_created capability=%s stream=%s subjects=%s",
                            cap, stream_name, cfg["stream_subjects"])
            except Exception as e:
                # Best-effort stream creation — init script may own canonical setup.
                logger.warning("stream_error non-blocking capability=%s stream=%s detail=%s %s",
                               cap, stream_name, type(e).__name__, e)

    async def _subscribe_to_capabilities(self) -> None:
        """Create a durable pull subscription per capability."""
        for cap in self.capabilities:
            cfg = CAPABILITY_JETSTREAM.get(cap)
            if not cfg:
                logger.warning("unknown_capability %s", cap)
                continue

            subject = cfg["subject"]
            stream_name = cfg["stream"]
            consumer_name = f"{self.worker_id}-{cap}"

            try:
                await self.js.consumer_info(stream_name, consumer_name)
                sub = await self.js.pull_subscribe_bind(
                    durable=consumer_name,
                    stream=stream_name,
                )
            except Exception:
                existing_consumer = await self._find_existing_consumer(stream_name, subject)
                if existing_consumer:
                    sub = await self.js.pull_subscribe_bind(
                        durable=existing_consumer,
                        stream=stream_name,
                    )
                    consumer_name = existing_consumer
                else:
                    sub = await self.js.pull_subscribe(
                        subject=subject,
                        durable=consumer_name,
                        stream=stream_name,
                    )

            self._subscriptions.append((cap, subject, sub))
            logger.info("subscription_created capability=%s stream=%s subject=%s consumer=%s",
                        cap, stream_name, subject, consumer_name)

    async def _find_existing_consumer(self, stream_name: str, subject: str) -> Optional[str]:
        """Reuse existing work-queue consumer for subject if one already exists."""
        try:
            consumers = await self.js.consumers_info(stream_name)
        except Exception:
            return None

        for info in consumers:
            config = getattr(info, "config", None)
            if config is None:
                continue
            filter_subject = getattr(config, "filter_subject", None)
            filter_subjects = getattr(config, "filter_subjects", None) or []
            if filter_subject == subject or subject in filter_subjects:
                durable = getattr(config, "durable_name", None) or getattr(info, "name", None)
                if durable:
                    logger.info("subscription_reusing_consumer stream=%s subject=%s consumer=%s",
                                stream_name, subject, durable)
                    return durable
        return None

    # ----- main loop -------------------------------------------------------

    async def run(self, fetch_batch: int = 20, wait_seconds: int = 30) -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, self._schedule_shutdown)

        logger.info("worker_loop_started worker_id=%s capabilities=%s",
                     self.worker_id, sorted(self.capabilities))

        # Start telemetry loop task
        if self._telemetry_urls:
            self._telemetry_task = asyncio.create_task(self._push_telemetry_loop())
        else:
            logger.info("telemetry_push_disabled reason=no_reachable_coordinator_url_configured")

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

            # Concurrent fetch from all subscriptions instead of sequential blocking
            async def _fetch_one(cap: str, sub) -> List[Any]:
                try:
                    return await sub.fetch(batch=fetch_batch, timeout=1.0)
                except NatsTimeoutError:
                    return []
                except Exception:
                    return []

            # Fire all fetches concurrently — each 1s timeout, no blocking
            fetch_tasks = [
                asyncio.create_task(_fetch_one(cap, sub))
                for cap, _, sub in self._subscriptions
            ]
            results = await asyncio.gather(*fetch_tasks, return_exceptions=True)

            # Collect all messages across subscriptions for concurrent processing
            all_msgs: List[tuple] = []
            for (cap, subject, sub), msgs in zip(self._subscriptions, results):
                if isinstance(msgs, Exception):
                    continue
                if not msgs:
                    continue
                for msg in msgs:
                    all_msgs.append((cap, msg))

            if not all_msgs:
                if not self._shutdown_event.is_set():
                    await asyncio.sleep(1)
                continue

            # Process messages concurrently, gated by per-stage semaphores
            _cap_to_stage_sem: Dict[str, str] = {
                "parsing": "parsing", "chunking": "chunking",
                "embedding": "embedding", "extraction": "extraction",
                "graph_writes": "graph_writes",
                "ingestion.parse": "parsing", "ingestion.chunk": "chunking",
                "ingestion.embed": "embedding", "ingestion.extract": "extraction",
                "ingestion.graph": "graph_writes",
            }

            async def _process_one(cap: str, msg) -> int:
                stage_key = _cap_to_stage_sem.get(cap, "parsing")
                sem = self._stage_semaphores.get(stage_key)
                if sem:
                    await sem.acquire()
                    self.stats.tasks_received += 1
                    self.stats.last_task_at = time.time()
                    self.stats.last_task_type = cap

                    if reg is not None:
                        try:
                            reg.active_tasks_inc(cap)
                        except Exception:
                            pass

                    # Set telemetry context with task info
                    if HAS_TELEMETRY_CONTEXT:
                        try:
                            set_context(
                                trace_id=msg.headers.get("trace_id", "") if msg.headers else "",
                                task_id="",
                                worker_id=self.worker_id,
                                service=cap,
                                stage=cap,
                            )
                        except Exception:
                            pass

                    start = time.time()
                    try:
                        task = self._parse_task(msg.data.decode())
                        self._current_task = task.task_id
                        # Capture these locally to avoid cross-task races when
                        # multiple _process_one coroutines run concurrently.
                        local_investigation_id = task.investigation_id
                        local_correlation_id = task.correlation_id
                        local_source_stage = task.source_stage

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
                        await self._publish_result(
                            result,
                            investigation_id=local_investigation_id,
                            correlation_id=local_correlation_id,
                            source_stage=local_source_stage,
                        )

                        self.stats.tasks_succeeded += 1
                        self.stats.last_task_status = "ok"
                        logger.info("task_completed task_id=%s cap=%s dur=%.3f",
                                     task.task_id, cap, elapsed)

                        if reg is not None:
                            reg.task_completed(cap, True, elapsed)

                        # Record item-level throughput on the ingestion Prometheus gauges
                        _cap_to_stage = {"parsing": "parsing", "extraction": "extraction",
                                         "embedding": "embedding", "graph_writes": "graph_writes"}
                        _stage = _cap_to_stage.get(cap)
                        if _stage:
                            try:
                                from oracle.ingestion.metrics import get_metrics_collector as _get_ingest
                                _item_count = 1
                                if cap == "extraction":
                                    _item_count = result_data.get("extracted", 0)
                                elif cap == "embedding":
                                    _item_count = result_data.get("embedded", 0)
                                _get_ingest().record_throughput(_stage, _item_count, elapsed)
                            except Exception:
                                pass  # best-effort: never fail a task over metrics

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

                        elapsed = time.time() - start
                        result = IngestionResult(
                            task_id=task.task_id,
                            capability=cap,
                            success=False,
                            data={},
                            error=str(exc),
                            worker_id=self.worker_id,
                            started_at=time.time(),
                            finished_at=time.time(),
                            duration_seconds=elapsed,
                        )
                        await self._publish_result(
                            result,
                            investigation_id=getattr(task, 'investigation_id', ''),
                            correlation_id=getattr(task, 'correlation_id', ''),
                            source_stage=getattr(task, 'source_stage', ''),
                        )

                        if reg is not None:
                            error_type = type(exc).__name__
                            reg.task_completed(cap, False, elapsed)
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
                        if sem:
                            sem.release()

                    return 1

            tasks = [asyncio.create_task(_process_one(cap, msg)) for cap, msg in all_msgs]
            for t in tasks:
                self._background_tasks.add(t)
                t.add_done_callback(self._background_tasks.discard)
            processed = len(tasks)

            if processed == 0 and not self._shutdown_event.is_set():
                await asyncio.sleep(1)
            elif len(self._background_tasks) >= self._max_background:
                # Back-pressure: wait briefly for some tasks to drain before
                # fetching more so we don't accumulate unbounded tasks.
                await asyncio.sleep(0.1)

        await self.shutdown()

    # ----- helpers ---------------------------------------------------------

    def _parse_task(self, raw: str) -> IngestionTask:
        data = json.loads(raw)
        metadata = data.get("metadata", {})
        return IngestionTask(
            task_id=data.get("task_id", str(uuid.uuid4())),
            capability=data.get("capability", "unknown"),
            payload=data.get("payload", {}),
            investigation_id=data.get("investigation_id", ""),
            correlation_id=data.get("correlation_id", ""),
            source_stage=metadata.get("source_stage", ""),
            source=data.get("source", "unknown"),
            created_at=data.get("created_at", time.time()),
            priority=data.get("priority", 0),
        )

    async def _publish_result(
        self, result: IngestionResult,
        investigation_id: str = "",
        correlation_id: str = "",
        source_stage: str = "",
    ) -> None:
        """Publish result as TaskResultMessage so PipelineRouter can consume it.

        investigation_id, correlation_id, and source_stage are passed explicitly
        to avoid cross-task races when multiple _process_one coroutines run
        concurrently.
        """
        import time as _time

        capability = result.capability

        # Map capability name to stage name for router routing
        _cap_to_stage = {
            "parsing": "parse", "chunking": "chunk",
            "embedding": "embed", "extraction": "extract",
            "graph_writes": "graph",
            # Long-form names from dispatcher
            "ingestion.parse": "parse", "ingestion.chunk": "chunk",
            "ingestion.embed": "embed", "ingestion.extract": "extract",
            "ingestion.graph": "graph",
        }
        if not source_stage:
            source_stage = _cap_to_stage.get(capability, capability)

        # Extract file_path from result data if present (every stage includes it)
        file_path = result.data.get("file_path", "")
        metadata = {
            "source_stage": source_stage,
            "capability": capability,
            "worker_id": result.worker_id,
            "file_path": file_path,
        }

        trm = {
            "correlation_id": correlation_id,
            "investigation_id": investigation_id,
            "task_id": result.task_id,
            "status": "success" if result.success else "failure",
            "result": result.data,
            "error": result.error,
            "worker_id": result.worker_id,
            "duration_ms": result.duration_seconds * 1000,
            "completed_at": _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime(_time.time())),
            "metadata": metadata,
        }

        # Publish to oracle.results.<investigation_id> so PipelineRouter sees it
        subject = f"oracle.results.{investigation_id}" if investigation_id else f"oracle.results.{result.task_id}"
        payload = json.dumps(trm).encode()
        await self.js.publish(subject=subject, payload=payload, timeout=10)
        logger.debug("result_published task_id=%s subject=%s stage=%s",
                     result.task_id, subject, source_stage)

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

    def _gather_stage_progress(self) -> dict:
        """Gather progress info for active pipeline stages from internal state."""
        try:
            from oracle.ingestion.metrics import get_metrics_collector as _get_ingest
            collector = _get_ingest()
            throughput = collector.get_throughput_rates()
            queue_sizes = getattr(collector, '_queue_sizes', {})
        except Exception:
            throughput = {}
            queue_sizes = {}

        stages = {}
        for stage_name in ("parsing", "chunking", "embedding", "extraction", "graph_writes"):
            stages[stage_name] = {
                "rate_per_sec": throughput.get(f"{stage_name}_per_sec", 0.0),
                "queue_depth": queue_sizes.get(stage_name, 0),
            }
        # Add task totals from stats for done/total estimation
        s = self.stats.as_dict() if hasattr(self.stats, "as_dict") else {}
        stages["_meta"] = {
            "tasks_received": s.get("tasks_received", 0),
            "tasks_succeeded": s.get("tasks_succeeded", 0),
            "tasks_failed": s.get("tasks_failed", 0),
            "current_task": self._current_task,
        }
        return stages

    def _gather_chunk_stats(self) -> dict:
        """Gather aggregated chunk statistics."""
        try:
            from oracle.ingestion.metrics import get_metrics_collector as _get_ingest
            collector = _get_ingest()
            throughput = collector.get_throughput_rates()
        except Exception:
            throughput = {}
        return {
            "chunks_per_sec": throughput.get("chunking_per_sec", 0.0),
            "total_chunks_estimate": 0,  # updated by pipeline stages
        }

    def _gather_entity_stats(self) -> dict:
        """Gather aggregated entity extraction statistics."""
        try:
            from oracle.ingestion.metrics import get_metrics_collector as _get_ingest
            collector = _get_ingest()
            throughput = collector.get_throughput_rates()
        except Exception:
            throughput = {}
        return {
            "entities_per_sec": throughput.get("extraction_per_sec", 0.0),
            "total_entities_estimate": 0,  # updated by pipeline stages
        }

    async def _push_telemetry_loop(self) -> None:
        import httpx
        if not self._telemetry_urls:
            return

        while not self._shutdown_event.is_set():
            delivered = False
            last_error: Optional[str] = None
            consecutive_failures = getattr(self, "_telemetry_failures", 0)
            try:
                host_metrics = self._gather_host_metrics()
                # Gather detailed stage progress and stats
                stage_progress = self._gather_stage_progress()
                chunk_stats = self._gather_chunk_stats()
                entity_stats = self._gather_entity_stats()
                payload = {
                    "worker_id": self.worker_id,
                    "capabilities": sorted(list(self.capabilities)),
                    "current_task": self._current_task,
                    "health_port": self.health_port,
                    "pid": os.getpid(),
                    "stats": self.stats.as_dict(),
                    "host_metrics": host_metrics,
                    "gpu_detailed": host_metrics.get("gpus", []),
                    "stage_progress": stage_progress,
                    "chunk_stats": chunk_stats,
                    "entity_stats": entity_stats,
                }
                # Attach ingestion throughput rates from the Prometheus-backed collector
                try:
                    from oracle.ingestion.metrics import get_metrics_collector as _get_ingest
                    payload["throughput_rates"] = _get_ingest().get_throughput_rates()
                except Exception:
                    pass
                proxy = os.getenv("TAILSCALE_SOCKS5_PROXY", None)
                async with httpx.AsyncClient(proxy=proxy) as client:
                    for url in self._telemetry_urls:
                        try:
                            response = await client.post(url, json=payload, timeout=2.0)
                            if response.status_code == 200:
                                delivered = True
                                self._telemetry_failures = 0
                                break
                            last_error = f"status_code={response.status_code} url={url}"
                        except Exception as e:
                            last_error = f"url={url} detail={e}"
                if not delivered and last_error:
                    consecutive_failures += 1
                    self._telemetry_failures = consecutive_failures
                    if consecutive_failures >= 3:
                        logger.warning(
                            "telemetry_push_disabled reason=coordinator_unreachable attempts=%d last_error=%s",
                            consecutive_failures,
                            last_error,
                        )
                        return
                    logger.warning("push_telemetry_error attempt=%d %s", consecutive_failures, last_error)
            except Exception as e:
                logger.warning("push_telemetry_error detail=%s", str(e))

            try:
                await asyncio.sleep(3.0)
            except asyncio.CancelledError:
                break

    def _resolve_telemetry_urls(self) -> List[str]:
        coordinator_url = os.getenv("ORACLE_COORDINATOR_URL", "").strip()
        if not coordinator_url:
            return []

        primary = f"{coordinator_url.rstrip('/')}/api/v1/workers/heartbeat"
        urls = [primary]

        # Docker fallback only when SOCKS5 proxy isn't available;
        # with the proxy, host.docker.internal won't resolve inside the Tailscale container.
        if os.path.exists("/.dockerenv") and not os.getenv("TAILSCALE_SOCKS5_PROXY"):
            parsed = urlparse(primary)
            if parsed.hostname and parsed.hostname != "host.docker.internal":
                fallback = parsed._replace(netloc=f"host.docker.internal:{parsed.port or 8010}")
                urls.append(urlunparse(fallback))

        # Preserve order, drop duplicates.
        seen: set[str] = set()
        deduped: List[str] = []
        for url in urls:
            if url not in seen:
                seen.add(url)
                deduped.append(url)
        return deduped

    async def shutdown(self) -> None:
        logger.info("worker_shutting_down worker_id=%s background_tasks=%d",
                     self.worker_id, len(self._background_tasks))

        if self._telemetry_task:
            self._telemetry_task.cancel()
            try:
                await self._telemetry_task
            except Exception:
                pass
            self._telemetry_task = None

        # Wait for in-flight processing tasks to complete (with timeout)
        if self._background_tasks:
            # Cancel remaining tasks to speed shutdown
            for t in self._background_tasks:
                if not t.done():
                    t.cancel()
            try:
                await asyncio.wait_for(
                    asyncio.gather(*self._background_tasks, return_exceptions=True),
                    timeout=10,
                )
            except (asyncio.TimeoutError, Exception):
                logger.warning("shutdown_task_drain_timeout remaining=%d",
                              sum(1 for t in self._background_tasks if not t.done()))
            self._background_tasks.clear()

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
    ap.add_argument("--capabilities", default=os.getenv("ORACLE_WORKER_CAPABILITIES") or os.getenv("ORACLE_CAPABILITIES"))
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
