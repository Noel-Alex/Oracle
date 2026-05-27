"""
ORACLE Distributed Dispatch Pipeline — NATS-backed.

Replaces the monolithic IngestionCoordinator with a distributed pipeline:

  file_discovery -> publish(parse tasks) -> NATS ingestion stream
  parse worker publishes -> chunk tasks -> NATS ingestion stream
  chunk worker publishes -> extract tasks (extraction stream) + embed tasks (embedding stream)
  extract workers + embed workers run independently
  embed workers write to Qdrant (idempotent via UUID point IDs)
  graph write events published to graph_writes stream
  every stage updates the PostgreSQL ledger

This module provides:
- FileDiscoveryDispatcher: discovers files, hashes them, registers in ledger, publishes to NATS
- PipelineStageHandler: base class for stage handlers that consume results and publish next-stage tasks
- NATS dispatch functions for each pipeline stage
- Idempotency guarantees at each hop
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from oracle.ingestion.nats_protocol import (
    OracleNATSBus,
    NatsConfig,
    TaskCommandMessage,
    TaskResultMessage,
    TaskAction,
    STREAM_INGESTION,
    STREAM_EXTRACTION,
    STREAM_EMBEDDING,
    STREAM_GRAPH_WRITES,
    STREAM_RESULTS,
    STREAM_EXTRACTION_RESULTS,
    load_nats_config,
)
from oracle.ingestion.ledger import IngestionLedger, LedgerEntry, StageStatus
from oracle.ingestion.file_discovery import (
    FileDiscoveryWorker,
    FileFilter,
    DiscoveredFile,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Pipeline stage constants
# ---------------------------------------------------------------------------
STAGE_PARSE = "parse"
STAGE_CHUNK = "chunk"
STAGE_EXTRACT = "extract"
STAGE_EMBED = "embed"
STAGE_QDRANT = "qdrant"
STAGE_GRAPH = "graph"

CAPABILITY_PARSE = "ingestion.parse"
CAPABILITY_CHUNK = "ingestion.chunk"
CAPABILITY_EXTRACT = "extraction"
CAPABILITY_EMBED = "embedding"
CAPABILITY_QDRANT = "embedding"
CAPABILITY_GRAPH = "graph_writes"

# ---------------------------------------------------------------------------
# Task payload schemas (typed via payload dict)
# ---------------------------------------------------------------------------

def _new_id() -> str:
    return uuid.uuid4().hex[:16]


def _file_hash(path: Path, chunk_size: int = 8192) -> str:
    """Compute SHA-256 hash of file contents."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


@dataclass
class PipelineContext:
    """Shared context for a file's journey through the pipeline."""
    file_path: str
    file_hash: str
    file_size: int
    file_type: str
    investigation_id: str
    ledger_id: str = ""
    correlation_id: str = field(default_factory=_new_id)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "PipelineContext":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


# =====================================================================
# File Discovery Dispatcher
# =====================================================================

class FileDiscoveryDispatcher:
    """
    Discovers files in a corpus, registers them in the ledger,
    and publishes parse tasks to NATS JetStream.

    Usage:
        dispatcher = FileDiscoveryDispatcher(
            corpus_path=Path("/data/corpus"),
            ledger=my_ledger,  # IngestionLedger instance
            bus=my_bus,        # OracleNATSBus instance
            investigation_id="inv-001",
        )
        result = await dispatcher.dispatch()
    """

    def __init__(
        self,
        corpus_path: Path,
        ledger: IngestionLedger,
        bus: OracleNATSBus,
        investigation_id: str,
        file_filter: FileFilter = FileFilter.ALL,
        max_depth: int = 10,
        max_files: int = 100_000,
        worker_id: Optional[str] = None,
    ):
        self.corpus_path = corpus_path
        self.ledger = ledger
        self.bus = bus
        self.investigation_id = investigation_id
        self.file_filter = file_filter
        self.max_depth = max_depth
        self.max_files = max_files
        self.worker_id = worker_id or f"dispatcher-{os.getpid()}"
        self._cancelled = False

        # Stats
        self._discovered = 0
        self._published = 0
        self._skipped = 0  # already in ledger with same hash
        self._errors = 0

    def cancel(self) -> None:
        self._cancelled = True

    async def dispatch(self) -> Dict[str, Any]:
        """Run file discovery and publish parse tasks to NATS."""
        logger.info("dispatch_start corpus=%s investigation=%s",
                     self.corpus_path, self.investigation_id)

        discovery = FileDiscoveryWorker(
            corpus_path=self.corpus_path,
            file_filter=self.file_filter,
            max_depth=self.max_depth,
            max_files=self.max_files,
        )

        discovered_files = await discovery.discover_files()
        self._discovered = len(discovered_files)

        for df in discovered_files:
            if self._cancelled:
                logger.info("dispatch_cancelled after %d files", self._published)
                break

            await self._process_discovered_file(df)

        stats = {
            "discovered": self._discovered,
            "published": self._published,
            "skipped": self._skipped,
            "errors": self._errors,
            "investigation_id": self.investigation_id,
        }
        logger.info("dispatch_complete stats=%s", json.dumps(stats))
        return stats

    async def _process_discovered_file(self, df: DiscoveredFile) -> None:
        """Hash file, check ledger, publish parse task if needed."""
        try:
            fhash = _file_hash(Path(df.path))
        except Exception as e:
            self._errors += 1
            logger.error("dispatch_hash_error path=%s error=%s", df.path, e)
            return

        # Idempotency: skip if already processed with same hash
        if await self.ledger.should_skip(fhash):
            self._skipped += 1
            logger.debug("dispatch_skip_already_processed path=%s hash=%s", df.path, fhash)
            return

        # Upsert into ledger
        try:
            entry = await self.ledger.upsert_file(
                file_path=str(df.path),
                file_hash=fhash,
                file_size=df.size,
                file_type=df.file_type.value if hasattr(df.file_type, 'value') else str(df.file_type),
                source="dispatcher",
            )
        except Exception as e:
            self._errors += 1
            logger.error("dispatch_ledger_upsert_error path=%s error=%s", df.path, e)
            return

        # Build pipeline context
        ctx = PipelineContext(
            file_path=str(df.path),
            file_hash=fhash,
            file_size=df.size,
            file_type=df.file_type.value if hasattr(df.file_type, 'value') else str(df.file_type),
            investigation_id=self.investigation_id,
            ledger_id=entry.id,
        )

        # Publish parse task to NATS
        task = TaskCommandMessage(
            correlation_id=ctx.correlation_id,
            investigation_id=self.investigation_id,
            action=TaskAction.CREATE,
            capability=CAPABILITY_PARSE,
            payload={
                "file_path": ctx.file_path,
                "pipeline_context": ctx.to_dict(),
            },
            metadata={
                "file_hash": fhash,
                "file_size": df.size,
                "ledger_id": entry.id,
            },
        )

        ack = await self.bus.publish_task_command(task)
        if ack:
            self._published += 1
            await self.ledger.set_stage_status(
                file_path=ctx.file_path,
                stage=STAGE_PARSE,
                status=StageStatus.PENDING.value,
                worker_id=self.worker_id,
                metadata={"correlation_id": ctx.correlation_id},
            )
            logger.debug("dispatch_published task_id=%s path=%s", task.task_id, ctx.file_path)
        else:
            self._errors += 1
            logger.error("dispatch_publish_failed path=%s", ctx.file_path)


# =====================================================================
# Pipeline Stage Handlers
# =====================================================================
# Each handler consumes a TaskResultMessage from one stage and publishes
# TaskCommandMessages for the next stage(s).

class PipelineStageHandler:
    """Base class for pipeline stage handlers."""

    STAGE_NAME: str = "unknown"
    NEXT_CAPABILITY: str = ""
    NEXT_STAGE: str = ""

    def __init__(
        self,
        bus: OracleNATSBus,
        ledger: IngestionLedger,
        worker_id: Optional[str] = None,
    ):
        self.bus = bus
        self.ledger = ledger
        self.worker_id = worker_id or f"stage-{self.STAGE_NAME}-{os.getpid()}"

    async def handle_result(self, result: TaskResultMessage) -> List[TaskCommandMessage]:
        """
        Given a TaskResultMessage from the previous stage,
        return TaskCommandMessages for the next stage(s).

        Must be overridden by subclasses.
        """
        raise NotImplementedError

    async def _publish_next_tasks(self, tasks: List[TaskCommandMessage]) -> int:
        """Publish next-stage tasks to NATS. Returns count of successful publishes."""
        published = 0
        for task in tasks:
            ack = await self.bus.publish_task_command(task)
            if ack:
                published += 1
            else:
                logger.error("handler_publish_failed stage=%s task_id=%s",
                            self.STAGE_NAME, task.task_id)
        return published

    async def _update_ledger(
        self, file_path: str, status: str, stage: str, **kwargs
    ) -> None:
        try:
            await self.ledger.set_stage_status(
                file_path=file_path,
                stage=stage,
                status=status,
                worker_id=self.worker_id,
                **kwargs,
            )
        except Exception as e:
            logger.error("handler_ledger_error stage=%s path=%s error=%s",
                         stage, file_path, e)


class ParseResultHandler(PipelineStageHandler):
    """
    Consumes parse results, publishes chunk tasks.

    Parse result payload contains:
      - file_path
      - content (text extracted from document)
      - pages (optional)
      - pipeline_context
    """

    STAGE_NAME = STAGE_PARSE
    NEXT_CAPABILITY = CAPABILITY_CHUNK
    NEXT_STAGE = STAGE_CHUNK

    async def handle_result(self, result: TaskResultMessage) -> List[TaskCommandMessage]:
        tasks = []

        if result.status not in ("success",):
            await self._update_ledger(
                file_path=result.metadata.get("file_path", ""),
                status=StageStatus.FAILED.value,
                stage=STAGE_PARSE,
                error=result.error,
            )
            return tasks

        payload = result.result
        file_path = payload.get("file_path", "")
        content = payload.get("content", "")
        pipeline_ctx = payload.get("pipeline_context", {})

        if not content:
            logger.warning("parse_empty path=%s", file_path)
            return tasks

        correlation_id = result.correlation_id
        investigation_id = result.investigation_id

        # Update parse stage complete
        await self._update_ledger(
            file_path=file_path,
            status=StageStatus.COMPLETE.value,
            stage=STAGE_PARSE,
            chunks_count=len(content) if content else 0,
            metadata={"content_length": len(content), "pages": payload.get("pages", 0)},
        )

        # Mark chunk stage pending
        if pipeline_ctx:
            await self._update_ledger(
                file_path=file_path,
                status=StageStatus.PENDING.value,
                stage=STAGE_CHUNK,
                metadata={"correlation_id": correlation_id},
            )

        # Publish chunk task
        task = TaskCommandMessage(
            correlation_id=correlation_id,
            investigation_id=investigation_id,
            action=TaskAction.CREATE,
            capability=CAPABILITY_CHUNK,
            payload={
                "file_path": file_path,
                "content": content,
                "pipeline_context": pipeline_ctx,
            },
            metadata={
                "source_stage": STAGE_PARSE,
                "content_length": len(content),
            },
        )
        tasks.append(task)
        return tasks


class ChunkResultHandler(PipelineStageHandler):
    """
    Consumes chunk results, publishes extraction + embedding tasks in parallel.

    Chunk result payload contains:
      - file_path
      - chunks: [{chunk_id, text, metadata}]
      - pipeline_context
    """

    STAGE_NAME = STAGE_CHUNK
    NEXT_STAGE = STAGE_EXTRACT  # and embed

    async def handle_result(self, result: TaskResultMessage) -> List[TaskCommandMessage]:
        tasks = []

        if result.status != "success":
            await self._update_ledger(
                file_path=result.metadata.get("file_path", ""),
                status=StageStatus.FAILED.value,
                stage=STAGE_CHUNK,
                error=result.error,
            )
            return tasks

        payload = result.result
        file_path = payload.get("file_path", "")
        chunks = payload.get("chunks", [])
        pipeline_ctx = payload.get("pipeline_context", {})
        correlation_id = result.correlation_id
        investigation_id = result.investigation_id

        if not chunks:
            logger.warning("chunk_empty path=%s", file_path)
            return tasks

        # Update chunk stage complete
        await self._update_ledger(
            file_path=file_path,
            status=StageStatus.COMPLETE.value,
            stage=STAGE_CHUNK,
            chunks_count=len(chunks),
            metadata={"total_chunks": len(chunks)},
        )

        # Build chunk texts for extraction and embedding
        chunk_texts = []
        chunk_ids = []
        chunk_metadata = []
        for c in chunks:
            text = c.get("text", "")
            cid = c.get("chunk_id", f"chunk-{_new_id()}")
            meta = c.get("metadata", {})
            if text.strip():
                chunk_texts.append(text)
                chunk_ids.append(cid)
                chunk_metadata.append(meta)

        if not chunk_texts:
            return tasks

        # Publish embedding task (independent stage) — also passes chunk texts
        embed_task = TaskCommandMessage(
            correlation_id=f"{correlation_id}-embed",
            investigation_id=investigation_id,
            action=TaskAction.CREATE,
            capability=CAPABILITY_EMBED,
            payload={
                "file_path": file_path,
                "texts": chunk_texts,
                "chunk_ids": chunk_ids,
                "metadata": chunk_metadata,
                "pipeline_context": pipeline_ctx,
            },
            metadata={
                "source_stage": STAGE_CHUNK,
                "text_count": len(chunk_texts),
            },
        )
        tasks.append(embed_task)

        # Mark embed stage pending
        await self._update_ledger(
            file_path=file_path,
            status=StageStatus.PENDING.value,
            stage=STAGE_EMBED,
            metadata={"correlation_id": f"{correlation_id}-embed"},
        )

        return tasks


class EmbedResultHandler(PipelineStageHandler):
    """
    Consumes embedding results (which include Qdrant writes as idempotent upserts).

    Embed result payload contains:
      - file_path
      - embedded: count
      - stored: count
      - chunk_ids: list
      - pipeline_context
    """

    STAGE_NAME = STAGE_EMBED
    NEXT_STAGE = STAGE_GRAPH

    async def handle_result(self, result: TaskResultMessage) -> List[TaskCommandMessage]:
        tasks = []

        if result.status != "success":
            await self._update_ledger(
                file_path=result.metadata.get("file_path", ""),
                status=StageStatus.FAILED.value,
                stage=STAGE_EMBED,
                error=result.error,
            )
            return tasks

        payload = result.result
        file_path = payload.get("file_path", "")
        pipeline_ctx = payload.get("pipeline_context", {})
        correlation_id = result.correlation_id
        investigation_id = result.investigation_id

        # Update embed stage complete
        await self._update_ledger(
            file_path=file_path,
            status=StageStatus.COMPLETE.value,
            stage=STAGE_EMBED,
            chunks_count=payload.get("stored", 0),
            metadata={
                "embedded": payload.get("embedded", 0),
                "stored": payload.get("stored", 0),
                "failed": payload.get("failed", 0),
            },
        )

        # Mark qdrant stage complete (embedding worker writes directly to Qdrant)
        await self._update_ledger(
            file_path=file_path,
            status=StageStatus.COMPLETE.value,
            stage=STAGE_QDRANT,
            chunks_count=payload.get("stored", 0),
            metadata={
                "qdrant_points": payload.get("stored", 0),
            },
        )

        # Publish extraction task
        texts = payload.get("texts", [])
        chunk_ids = payload.get("chunk_ids", [])
        extract_task = TaskCommandMessage(
            correlation_id=correlation_id.replace("-embed", ""),
            investigation_id=investigation_id,
            action=TaskAction.CREATE,
            capability=CAPABILITY_EXTRACT,
            payload={
                "file_path": file_path,
                "texts": texts,
                "chunk_ids": chunk_ids,
                "pipeline_context": pipeline_ctx,
            },
            metadata={
                "source_stage": STAGE_EMBED,
                "text_count": len(texts),
            },
        )
        tasks.append(extract_task)

        await self._update_ledger(
            file_path=file_path,
            status=StageStatus.PENDING.value,
            stage=STAGE_EXTRACT,
            metadata={"correlation_id": correlation_id.replace("-embed", "")},
        )

        return tasks


class ExtractResultHandler(PipelineStageHandler):
    """
    Consumes entity extraction results and publishes graph write events
    with extracted entities so they reach Neo4j.

    Extract result payload contains:
      - file_path
      - extracted: count
      - entities: list of {name, type/entity_type, chunk_id, confidence, ...}
      - pipeline_context
    """

    STAGE_NAME = STAGE_EXTRACT

    async def handle_result(self, result: TaskResultMessage) -> List[TaskCommandMessage]:
        if result.status != "success":
            await self._update_ledger(
                file_path=result.metadata.get("file_path", ""),
                status=StageStatus.FAILED.value,
                stage=STAGE_EXTRACT,
                error=result.error,
            )
            return []

        payload = result.result
        file_path = payload.get("file_path", "")
        pipeline_ctx = payload.get("pipeline_context", {})
        correlation_id = result.correlation_id
        investigation_id = result.investigation_id

        await self._update_ledger(
            file_path=file_path,
            status=StageStatus.COMPLETE.value,
            stage=STAGE_EXTRACT,
            chunks_count=payload.get("extracted", 0),
            metadata={
                "extracted_entities": payload.get("extracted", 0),
            },
        )

        # Publish graph write event with extracted entities and chunk IDs.
        entities = payload.get("entities", [])
        chunk_ids = payload.get("chunk_ids", [])

        graph_task = TaskCommandMessage(
            correlation_id=f"{correlation_id}-graph",
            investigation_id=investigation_id,
            action=TaskAction.CREATE,
            capability=CAPABILITY_GRAPH,
            payload={
                "file_path": file_path,
                "chunk_ids": chunk_ids,
                "entities": entities,
                "pipeline_context": pipeline_ctx,
            },
            metadata={
                "source_stage": STAGE_EXTRACT,
                "entity_count": len(entities),
                "chunk_count": len(chunk_ids),
            },
        )
        await self._update_ledger(
            file_path=file_path,
            status=StageStatus.PENDING.value,
            stage=STAGE_GRAPH,
            metadata={"correlation_id": f"{correlation_id}-graph"},
        )
        return [graph_task]


class GraphResultHandler(PipelineStageHandler):
    """
    Consumes graph write results. Final stage in the pipeline.
    """

    STAGE_NAME = STAGE_GRAPH

    async def handle_result(self, result: TaskResultMessage) -> List[TaskCommandMessage]:
        if result.status != "success":
            await self._update_ledger(
                file_path=result.metadata.get("file_path", ""),
                status=StageStatus.FAILED.value,
                stage=STAGE_GRAPH,
                error=result.error,
            )
            return []

        file_path = result.metadata.get("file_path", "")
        await self._update_ledger(
            file_path=file_path,
            status=StageStatus.COMPLETE.value,
            stage=STAGE_GRAPH,
            metadata={"graph_written": True},
        )

        # No further stages — pipeline complete for this file.
        return []


# =====================================================================
# Pipeline Router — central handler that routes results to next stages
# =====================================================================

STAGE_HANDLERS: Dict[str, type] = {
    STAGE_PARSE: ParseResultHandler,
    STAGE_CHUNK: ChunkResultHandler,
    STAGE_EXTRACT: ExtractResultHandler,
    STAGE_EMBED: EmbedResultHandler,
    STAGE_GRAPH: GraphResultHandler,
}


class PipelineRouter:
    """
    Subscribes to NATS result streams and routes results through the pipeline.

    This is the central orchestrator that:
    1. Listens for task results on oracle.results.<investigation_id>
    2. Determines which stage completed
    3. Calls the appropriate PipelineStageHandler
    4. Publishes next-stage tasks

    Usage:
        router = PipelineRouter(
            bus=my_bus,
            ledger=my_ledger,
            investigation_id="inv-001",
        )
        await router.start()
        ... run until stopped ...
        await router.stop()
    """

    def __init__(
        self,
        bus: OracleNATSBus,
        ledger: IngestionLedger,
        investigation_id: str,
        worker_id: Optional[str] = None,
    ):
        self.bus = bus
        self.ledger = ledger
        self.investigation_id = investigation_id
        self.worker_id = worker_id or f"router-{os.getpid()}"
        self._running = False
        self._task: Optional[asyncio.Task] = None

        # Instantiate handlers
        self.handlers: Dict[str, PipelineStageHandler] = {}
        for stage_name, handler_cls in STAGE_HANDLERS.items():
            self.handlers[stage_name] = handler_cls(
                bus=bus, ledger=ledger, worker_id=self.worker_id,
            )

        # Stats
        self._processed = 0
        self._errors = 0

    async def start(self) -> None:
        """Start listening for results and routing them through the pipeline."""
        self._running = True
        self._task = asyncio.create_task(self._consume_loop())
        logger.info("pipeline_router_started investigation=%s", self.investigation_id)

    async def stop(self) -> None:
        """Stop the router."""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("pipeline_router_stopped processed=%d errors=%d",
                     self._processed, self._errors)

    def get_stats(self) -> Dict[str, Any]:
        return {"processed": self._processed, "errors": self._errors}

    async def _consume_loop(self) -> None:
        """Main consume loop — reads results from multiple streams and routes them."""
        # 1. Subject for general results
        sub_results = f"oracle.results.{self.investigation_id}"
        # 2. Subject for extraction results
        sub_extraction = f"oracle.results.extraction.{self.investigation_id}"

        # We will create a queue to merge messages from both subscriptions
        queue = asyncio.Queue()

        async def _reader(sub_obj):
            try:
                async for msg in sub_obj.messages:
                    if not self._running:
                        break
                    await queue.put((msg, sub_obj))
            except asyncio.CancelledError:
                pass
            except Exception as e:
                logger.error("pipeline_router_reader_error", error=str(e))

        # Subscribe to general results on STREAM_RESULTS
        sub1 = await self.bus.js.subscribe(
            subject=sub_results,
            stream=STREAM_RESULTS,
            durable=f"pipeline-router-{self.investigation_id}",
            manual_ack=True,
        )

        # Subscribe to extraction results on STREAM_EXTRACTION_RESULTS
        sub2 = await self.bus.js.subscribe(
            subject=sub_extraction,
            stream=STREAM_EXTRACTION_RESULTS,
            durable=f"pipeline-router-extract-{self.investigation_id}",
            manual_ack=True,
        )

        # Start background reader tasks
        task1 = asyncio.create_task(_reader(sub1))
        task2 = asyncio.create_task(_reader(sub2))

        try:
            while self._running:
                try:
                    # Get next message from queue with timeout so we can check running status
                    msg, sub_obj = await asyncio.wait_for(queue.get(), timeout=1.0)
                    try:
                        result = TaskResultMessage.from_json(msg.data)
                        await self._handle_result(result)
                        await msg.ack()
                    except Exception as e:
                        self._errors += 1
                        logger.error("pipeline_router_process_error", error=str(e))
                        # Nak the message on failure so it can be retried
                        try:
                            await msg.nak()
                        except Exception:
                            pass
                    finally:
                        queue.task_done()
                except asyncio.TimeoutError:
                    continue
        except asyncio.CancelledError:
            pass
        finally:
            # Cancel reader tasks
            task1.cancel()
            task2.cancel()
            await asyncio.gather(task1, task2, return_exceptions=True)

    async def _handle_result(self, result: TaskResultMessage) -> None:
        """Route a single result through the pipeline."""
        # Determine source stage from metadata
        stage = result.metadata.get("source_stage", STAGE_PARSE)

        handler = self.handlers.get(stage)
        if not handler:
            logger.warning("pipeline_no_handler stage=%s", stage)
            return

        next_tasks = await handler.handle_result(result)
        published = await handler._publish_next_tasks(next_tasks)

        # Publish a result message for the current stage completion
        result_msg = TaskResultMessage(
            correlation_id=result.correlation_id,
            investigation_id=result.investigation_id,
            task_id=result.task_id,
            status="success" if result.status == "success" else "failure",
            result=result.result,
            error=result.error,
            worker_id=self.worker_id,
            metadata={
                **result.metadata,
                "next_tasks_published": published,
            },
        )
        await self.bus.publish_task_result(result_msg)

        self._processed += 1


# =====================================================================
# Connection helpers
# =====================================================================

async def create_pipeline_components(
    nats_url: Optional[str] = None,
    ledger_dsn: Optional[str] = None,
) -> tuple:
    """
    Create and connect all pipeline components.

    Returns: (bus, ledger) tuple.
    """
    bus_cfg = load_nats_config()
    if nats_url:
        bus_cfg.url = nats_url
    bus = OracleNATSBus(cfg=bus_cfg)
    await bus.connect()

    ledger = IngestionLedger(dsn=ledger_dsn)
    await ledger.initialize()

    return bus, ledger


async def close_pipeline_components(bus: OracleNATSBus, ledger: IngestionLedger) -> None:
    """Close all pipeline components."""
    await bus.close()
    await ledger.close()
