"""
ORACLE Ingestion Worker — NATS JetStream subscriber with capability-based routing.

Runs as a long-lived process that:
1. Connects to NATS JetStream
2. Subscribes to capability streams (extraction, embedding, parsing)
3. Executes ingestion tasks by dispatching to the appropriate oracle.ingestion module
4. ACKs processed messages
5. Publishes results to oracle.results.*
6. Exposes an HTTP health check endpoint on port 8080

Usage:
    python -m oracle.worker                    # default capabilities
    python -m oracle.worker --capabilities parsing,embedding  # subset
    python -m oracle.worker --nats-url nats://nats:4222

Environment variables (override defaults):
    ORACLE_NATS_URL        — NATS server URL (default: nats://localhost:4222)
    ORACLE_WORKER_ID       — Unique worker identifier (default: hostname + PID)
    ORACLE_CAPABILITIES    — Comma-separated capability list (default: all)
    ORACLE_HEALTH_PORT     — Health check HTTP port (default: 8080)
    ORACLE_QDRANT_URL      — Qdrant server URL (default: http://localhost:16333)
    ORACLE_TEI_URL         — TEI embedding server URL (default: http://localhost:7997)
    ORACLE_GLINER_URL      — GLiNER entity extraction server URL (default: http://localhost:8001)
"""

import asyncio
import httpx
import json
import logging
import os
import platform
import signal
import sys
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from http.server import HTTPServer, BaseHTTPRequestHandler
from threading import Thread
from typing import Any, Callable, Coroutine, Dict, List, Optional, Set

import nats
from nats.errors import TimeoutError as NatsTimeoutError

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
# Constants / defaults
# ---------------------------------------------------------------------------

DEFAULT_NATS_URL = os.getenv("ORACLE_NATS_URL", "nats://localhost:4222")
DEFAULT_HEALTH_PORT = int(os.getenv("ORACLE_HEALTH_PORT", "8080"))
DEFAULT_QDRANT_URL = os.getenv("ORACLE_QDRANT_URL", "http://localhost:16333")
DEFAULT_TEI_URL = os.getenv("ORACLE_TEI_URL", "http://localhost:7997")
DEFAULT_GLINER_URL = os.getenv("ORACLE_GLINER_URL", "http://localhost:8001")

NATS_STREAM = "oracle_ingestion_tasks"
NATS_SUBJECT_PREFIX = "oracle.tasks."
NATS_RESULTS_SUBJECT = "oracle.results."
NATS_DRAIN_TIMEOUT = 5  # seconds

# Capabilities → subject mapping
#   oracle.tasks.embedding   → EmbeddingWorker.embed_documents() + Qdrant write
#   oracle.tasks.extraction  → entity_extraction.extract_entities()
#   oracle.tasks.parsing     → parser_v2.parse_document()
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
    """Standard task envelope published to oracle.tasks.<capability>."""
    task_id: str
    capability: str          # "embedding" | "extraction" | "parsing"
    payload: Dict[str, Any]  # capability-specific arguments
    source: str = "coordinator"
    created_at: float = 0.0
    priority: int = 0        # 0 = normal, 1 = high


@dataclass
class IngestionResult:
    """Standard result envelope published to oracle.results.<task_id>."""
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
    """Accumulated statistics for a worker instance."""
    started_at: float = field(default_factory=time.time)
    tasks_received: int = 0
    tasks_succeeded: int = 0
    tasks_failed: int = 0
    tasks_skipped: int = 0
    last_task_at: float = 0.0
    last_task_type: str = ""
    last_task_status: str = ""
    uptime_seconds: float = 0.0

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
# Capability executors — thin wrappers around oracle.ingestion modules
# ---------------------------------------------------------------------------

class CapabilityExecutor:
    """
    Registry of capability → async callable mapping.

    Each executor receives the task payload dict and returns a result dict.
    New capabilities are added by registering a handler here.
    """

    def __init__(self, qdrant_url: str, tei_url: str, gliner_url: str):
        self.qdrant_url = qdrant_url
        self.tei_url = tei_url
        self.gliner_url = gliner_url
        self._handlers: Dict[str, Callable] = {}
        self._register_defaults()

    # ----- handlers --------------------------------------------------------

    def _register_defaults(self) -> None:
        """Register built-in capability handlers."""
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

    async def _exec_embedding(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """
        Execute embedding task.

        Expected payload:
            texts: [str, ...]
            chunk_ids: [str, ...]    optional — generated if missing
            metadata: [dict, ...]    optional — per-chunk metadata
            collection: str          Qdrant collection name

        Returns:
            { "embedded": N, "stored": N, "failed": N, "chunk_ids": [...] }
        """
        from oracle.ingestion.embedding import EmbeddingWorker

        texts: List[str] = payload.get("texts", [])
        chunk_ids: List[str] = payload.get("chunk_ids", [])
        metadatas: List[Dict] = payload.get("metadata", [{} for _ in texts])
        collection: str = payload.get("collection", "oracle_embeddings")

        if not chunk_ids:
            chunk_ids = [str(uuid.uuid4()) for _ in texts]
        if len(metadatas) < len(texts):
            metadatas.extend([{} for _ in range(len(texts) - len(metadatas))])

        worker = EmbeddingWorker(
            qdrant_url=self.qdrant_url,
            tei_url=self.tei_url,
            qdrant_collection=collection,
        )

        stats = {"embedded": 0, "stored": 0, "failed": 0, "chunk_ids": []}

        # Process in batches
        batch_size = 32
        for i in range(0, len(texts), batch_size):
            batch_texts = texts[i:i + batch_size]
            batch_ids = chunk_ids[i:i + batch_size]
            batch_meta = metadatas[i:i + batch_size]

            try:
                embeddings = await worker.embed_documents(batch_texts)
                stats["embedded"] += len(embeddings)

                # Write to Qdrant
                points = []
                for emb, cid, meta in zip(embeddings, batch_ids, batch_meta):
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

                stats["chunk_ids"].extend(batch_ids)

            except Exception as e:
                logger.error("embedding_batch_error", batch_start=i, error=str(e))
                stats["failed"] += len(batch_texts)

        return stats

    async def _exec_extraction(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """
        Execute entity extraction task.

        Expected payload:
            texts: [str, ...]
            entity_types: [str, ...]   GLiNER entity labels
            model: str                 optional GLiNER model override

        Returns:
            { "extracted": N, "entities": [...] }
        """
        from oracle.ingestion.entity_extraction import EntityExtractor

        texts: List[str] = payload.get("texts", [])
        entity_types: List[str] = payload.get("entity_types", ["Person", "Organization", "Location"])
        model: Optional[str] = payload.get("model")

        extractor = EntityExtractor(model_name=model) if model else EntityExtractor()
        entities_all = []

        for text in texts:
            try:
                entities = await extractor.extract(text, entity_types)
                entities_all.extend(entities)
            except Exception as e:
                logger.error("extraction_error", error=str(e))

        return {
            "extracted": len(entities_all),
            "entities": entities_all,
        }

    async def _exec_parsing(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """
        Execute document parsing task.

        Expected payload:
            file_path: str    absolute path to document
            parser: str       "docling" | "liteparse" (default: docling)

        Returns:
            { "file_path": str, "status": "ok"|"error", "chunks": [...], "error": str }
        """
        from oracle.ingestion.parser_v2 import DocumentParser

        file_path: str = payload.get("file_path", "")
        parser_type: str = payload.get("parser", "docling")

        if not file_path:
            return {"status": "error", "error": "file_path is required", "chunks": []}

        parser = DocumentParser(parser_type=parser_type)

        try:
            result = await parser.parse(file_path)
            return {
                "file_path": file_path,
                "status": "ok",
                "chunks": result.get("chunks", []),
                "metadata": result.get("metadata", {}),
            }
        except Exception as e:
            logger.error("parsing_error", file=file_path, error=str(e))
            return {
                "file_path": file_path,
                "status": "error",
                "chunks": [],
                "error": str(e),
            }


# ---------------------------------------------------------------------------
# Health check HTTP server
# ---------------------------------------------------------------------------

class HealthHandler(BaseHTTPRequestHandler):
    """Minimal HTTP GET handler for /health, /ready, /stats endpoints."""

    stats: WorkerStats = WorkerStats()
    capabilities: Set[str] = set()
    connected: bool = False

    def log_message(self, format, *args):
        # suppress default HTTP logging
        pass

    def do_GET(self):
        if self.path == "/health":
            self._json_response(200, {"status": "ok"})
        elif self.path == "/ready":
            status = "ready" if self.connected else "connecting"
            code = 200 if self.connected else 503
            self._json_response(code, {"status": status})
        elif self.path == "/stats":
            self._json_response(200, {
                **self.stats.as_dict(),
                "capabilities": sorted(self.capabilities),
                "connected": self.connected,
            })
        else:
            self._json_response(404, {"error": "not found"})

    def _json_response(self, code: int, body: dict):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())


def start_health_server(port: int, stats: WorkerStats, capabilities: Set[str]) -> Thread:
    """Start health check HTTP server in a background daemon thread."""
    HealthHandler.stats = stats
    HealthHandler.capabilities = capabilities
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    logger.info("health_server_started", port=port)
    return thread


# ---------------------------------------------------------------------------
# Main worker
# ---------------------------------------------------------------------------

class IngestionWorker:
    """
    NATS JetStream worker that subscribes to capability streams and executes
    ingestion tasks.

    Lifecycle:
        1. connect()          — open NATS connection, ensure stream, create consumers
        2. run()              — enter fetch/execute/ACK/publish loop
        3. shutdown()         — drain and close
    """

    def __init__(
        self,
        nats_url: str = DEFAULT_NATS_URL,
        capabilities: Optional[Set[str]] = None,
        worker_id: Optional[str] = None,
        health_port: int = DEFAULT_HEALTH_PORT,
        qdrant_url: str = DEFAULT_QDRANT_URL,
        tei_url: str = DEFAULT_TEI_URL,
        gliner_url: str = DEFAULT_GLINER_URL,
    ):
        self.nats_url = nats_url
        self.capabilities = capabilities or ALL_CAPABILITIES
        self.worker_id = worker_id or f"{platform.node()}-{os.getpid()}"
        self.health_port = health_port
        self.stats = WorkerStats()
        self._shutdown_event = asyncio.Event()

        # Components
        self.nc = None       # nats.NATS connection
        self.js = None       # JetStream context
        self.executor = CapabilityExecutor(
            qdrant_url=qdrant_url, tei_url=tei_url, gliner_url=gliner_url,
        )

        # Per-consumer subscription handles for graceful drain
        self._subscriptions: List = []

    # ----- connection ------------------------------------------------------

    async def connect(self) -> None:
        """Connect to NATS and ensure the ingestion task stream exists."""
        logger.info("worker_connecting", url=self.nats_url, worker_id=self.worker_id)
        self.nc = await nats.connect(
            self.nats_url,
            name=self.worker_id,
            reconnect_time_wait=2,
            max_reconnect_attempts=-1,  # keep trying forever
        )
        self.js = self.nc.jetstream()
        await self._ensure_stream()
        await self._subscribe_to_capabilities()
        HealthHandler.connected = True
        logger.info("worker_connected", capabilities=sorted(self.capabilities))

    async def _ensure_stream(self) -> None:
        """Create or verify the oracle_ingestion_tasks stream."""
        try:
            await self.js.stream_info(NATS_STREAM)
            logger.info("stream_verified", name=NATS_STREAM)
        except Exception:
            from nats.js.api import (
                StreamConfig, RetentionPolicy, StorageType, DiscardPolicy
            )
            subjects = [f"{NATS_SUBJECT_PREFIX}*" for _ in self.capabilities]
            await self.js.add_stream(
                config=StreamConfig(
                    name=NATS_STREAM,
                    subjects=subjects,
                    retention=RetentionPolicy.WORK_QUEUE,
                    storage=StorageType.FILE,
                    max_age=60 * 60 * 24,  # 1 day
                    discard=DiscardPolicy.OLD,
                    max_msgs=50_000,
                    max_msg_size=50 * 1024 * 1024,  # 50 MB
                ),
            )
            logger.info("stream_created", name=NATS_STREAM)

    async def _subscribe_to_capabilities(self) -> None:
        """
        Create a durable pull subscription per capability.

        Each consumer is named {worker_id}-{capability} so that restarting
        the worker picks up where it left off.
        """
        for cap in self.capabilities:
            subject = CAPABILITY_SUBJECTS.get(cap)
            if not subject:
                logger.warning("unknown_capability", capability=cap)
                continue

            consumer_name = f"{self.worker_id}-{cap}"

            try:
                # Try to bind existing consumer first
                sub = await self.js.pull_subscribe(
                    subject=subject,
                    durable=consumer_name,
                )
            except Exception:
                # Consumer probably doesn't exist yet — create it
                sub = await self.js.pull_subscribe_bind(
                    durable=consumer_name,
                    stream=NATS_STREAM,
                )

            self._subscriptions.append((cap, subject, sub))
            logger.info("subscription_created", capability=cap, subject=subject, consumer=consumer_name)

    # ----- main loop -------------------------------------------------------

    async def run(self, fetch_batch: int = 5, wait_seconds: int = 30) -> None:
        """
        Main processing loop.

        For each capability subscription:
        1. Fetch up to fetch_batch messages (with wait_seconds timeout)
        2. Execute each task via the capability executor
        3. ACK on success / NAK on failure
        4. Publish result to oracle.results.{task_id}

        Exits cleanly on SIGTERM / SIGINT.
        """
        # Register signal handlers
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, self._schedule_shutdown)

        logger.info(
            "worker_loop_started",
            worker_id=self.worker_id,
            capabilities=sorted(self.capabilities),
            fetch_batch=fetch_batch,
        )

        while not self._shutdown_event.is_set():
            processed = 0

            for cap, subject, sub in self._subscriptions:
                if self._shutdown_event.is_set():
                    break

                try:
                    msgs = await sub.fetch(
                        batch=fetch_batch,
                        timeout=wait_seconds,
                    )
                except NatsTimeoutError:
                    # No messages available right now — loop back
                    continue
                except Exception as e:
                    logger.error("fetch_error", capability=cap, error=str(e))
                    await asyncio.sleep(2)
                    continue

                for msg in msgs:
                    self.stats.tasks_received += 1
                    self.stats.last_task_at = time.time()
                    self.stats.last_task_type = cap

                    try:
                        task = self._parse_task(msg.data.decode())
                        start = time.time()

                        # Execute the capability
                        result_data = await self.executor.execute(
                            capability=task.capability,
                            payload=task.payload,
                        )

                        elapsed = time.time() - start

                        # Build result envelope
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

                        # ACK the message
                        await msg.ack()

                        # Publish result
                        await self._publish_result(result)

                        self.stats.tasks_succeeded += 1
                        self.stats.last_task_status = "ok"
                        logger.info(
                            "task_completed",
                            task_id=task.task_id,
                            capability=cap,
                            duration=round(elapsed, 3),
                        )

                    except Exception as e:
                        logger.error(
                            "task_failed",
                            capability=cap,
                            error=str(e),
                            exc_info=True,
                        )
                        self.stats.tasks_failed += 1
                        self.stats.last_task_status = "error"

                        # Publish error result
                        try:
                            task = self._parse_task(msg.data.decode())
                        except Exception:
                            task = IngestionTask(
                                task_id=str(uuid.uuid4()),
                                capability=cap,
                                payload={},
                            )

                        result = IngestionResult(
                            task_id=task.task_id,
                            capability=cap,
                            success=False,
                            data={},
                            error=str(e),
                            worker_id=self.worker_id,
                            started_at=time.time(),
                            finished_at=time.time(),
                            duration_seconds=0,
                        )
                        await self._publish_result(result)

                        # NAK with delay so it can be retried by another worker
                        try:
                            await msg.nak(delay=10)
                        except Exception:
                            pass

                    processed += 1

            # If nothing was processed, sleep briefly before re-fetching
            if processed == 0 and not self._shutdown_event.is_set():
                await asyncio.sleep(1)

        await self.shutdown()

    # ----- helpers ---------------------------------------------------------

    def _parse_task(self, raw: str) -> IngestionTask:
        """Deserialize a task JSON blob."""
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
        """Publish a result to oracle.results.<task_id>."""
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
        logger.debug("result_published", task_id=result.task_id, subject=subject)

    def _schedule_shutdown(self) -> None:
        """Signal handler for SIGTERM/SIGINT."""
        logger.info("shutdown_signalled")
        self._shutdown_event.set()

    async def shutdown(self) -> None:
        """Gracefully drain and exit."""
        logger.info("worker_shutting_down", worker_id=self.worker_id)

        # Drain NATS subscriptions
        for _, _, sub in self._subscriptions:
            try:
                await sub.drain()
            except Exception:
                pass

        # Close NATS connection
        if self.nc:
            await self.nc.drain()
            try:
                await asyncio.wait_for(self.nc.close(), timeout=NATS_DRAIN_TIMEOUT)
            except Exception:
                pass

        HealthHandler.connected = False
        logger.info(
            "worker_shutdown_complete",
            worker_id=self.worker_id,
            stats=self.stats.as_dict(),
        )


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def _parse_capabilities(raw: Optional[str]) -> Set[str]:
    """Parse comma-separated capability string, validating against known set."""
    if not raw:
        return ALL_CAPABILITIES
    caps = {c.strip().lower() for c in raw.split(",") if c.strip()}
    invalid = caps - ALL_CAPABILITIES
    if invalid:
        logger.warning("unknown_capabilities", invalid=sorted(invalid), falling_back_to=ALL_CAPABILITIES)
        caps &= ALL_CAPABILITIES
    return caps or ALL_CAPABILITIES


async def main_async() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="ORACLE Ingestion Worker")
    parser.add_argument("--nats-url", default=DEFAULT_NATS_URL, help="NATS server URL")
    parser.add_argument("--capabilities", default=os.getenv("ORACLE_CAPABILITIES"),
                        help="Comma-separated list (embedding,extraction,parsing)")
    parser.add_argument("--worker-id", default=None, help="Unique worker identifier")
    parser.add_argument("--health-port", type=int, default=DEFAULT_HEALTH_PORT,
                        help="Health check HTTP port")
    parser.add_argument("--qdrant-url", default=DEFAULT_QDRANT_URL)
    parser.add_argument("--tei-url", default=DEFAULT_TEI_URL)
    parser.add_argument("--gliner-url", default=DEFAULT_GLINER_URL)
    parser.add_argument("--fetch-batch", type=int, default=5,
                        help="Max messages per fetch cycle")
    parser.add_argument("--wait-seconds", type=int, default=30,
                        help="Pull subscribe timeout (seconds)")

    args = parser.parse_args()

    capabilities = _parse_capabilities(args.capabilities)

    worker = IngestionWorker(
        nats_url=args.nats_url,
        capabilities=capabilities,
        worker_id=args.worker_id,
        health_port=args.health_port,
        qdrant_url=args.qdrant_url,
        tei_url=args.tei_url,
        gliner_url=args.gliner_url,
    )

    # Start health server
    start_health_server(args.health_port, worker.stats, capabilities)

    # Connect and enter main loop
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
