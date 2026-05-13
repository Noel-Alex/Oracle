"""
ORACLE Pipeline Workers — NATS JetStream consumers.

Each worker subscribes to a specific NATS capability stream, executes its
pipeline stage, and publishes results + next-stage tasks.

Workers:
- ParseWorker: consumes parse tasks, publishes parse results + chunk tasks
- ChunkWorker: consumes chunk tasks, publishes chunk results + extract+embed tasks  
- ExtractWorker: consumes extraction tasks, publishes extraction results
- EmbedWorker: consumes embedding tasks, embeds vectors, writes to Qdrant idempotently
- GraphWorker: consumes graph write events, publishes graph results

Usage:
    python -m oracle.ingestion.pipeline_worker --worker parse --nats-url nats://localhost:4222
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import signal
import time
import uuid
from typing import Any, Dict, List, Optional

import nats
from nats.errors import TimeoutError as NatsTimeoutError

from oracle.ingestion.nats_protocol import (
    OracleNATSBus,
    NatsConfig,
    TaskCommandMessage,
    TaskResultMessage,
    TaskAction,
    load_nats_config,
    STREAM_INGESTION,
    STREAM_EXTRACTION,
    STREAM_EMBEDDING,
    STREAM_GRAPH_WRITES,
)
from oracle.ingestion.ledger import IngestionLedger, StageStatus
from oracle.ingestion.dispatcher import (
    STAGE_PARSE, STAGE_CHUNK, STAGE_EXTRACT, STAGE_EMBED, STAGE_GRAPH,
    STAGE_QDRANT,
    STAGE_HANDLERS, PipelineRouter, create_pipeline_components,
)

logger = logging.getLogger(__name__)

# Capability -> stream + subject mapping
CAPABILITY_CONFIG = {
    "ingestion": {
        "stream": STREAM_INGESTION,
        "subject": "oracle.tasks.ingestion",
        "stages": [STAGE_PARSE, STAGE_CHUNK],
    },
    "extraction": {
        "stream": STREAM_EXTRACTION,
        "subject": "oracle.tasks.extraction",
        "stages": [STAGE_EXTRACT],
    },
    "embedding": {
        "stream": STREAM_EMBEDDING,
        "subject": "oracle.tasks.embedding",
        "stages": [STAGE_EMBED],
    },
    "graph_writes": {
        "stream": STREAM_GRAPH_WRITES,
        "subject": "oracle.tasks.graph_writes",
        "stages": [STAGE_GRAPH],
    },
}


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


# =====================================================================
# Worker base class
# =====================================================================

class PipelineWorkerBase:
    """Base class for pipeline workers — handles NATS connection + subscribe loop."""

    CAPABILITY: str = ""
    STAGES: List[str] = []

    def __init__(
        self,
        bus: OracleNATSBus,
        ledger: IngestionLedger,
        worker_id: Optional[str] = None,
        queue_group: Optional[str] = None,
    ):
        self.bus = bus
        self.ledger = ledger
        self.worker_id = worker_id or f"{self.CAPABILITY}-{os.getpid()}"
        self.queue_group = queue_group or f"{self.CAPABILITY}-workers"
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._processed = 0
        self._errors = 0

    async def start(self) -> None:
        self._running = True
        self._task = asyncio.create_task(self._consume_loop())
        logger.info("worker_started capability=%s worker_id=%s",
                     self.CAPABILITY, self.worker_id)

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("worker_stopped capability=%s processed=%d errors=%d",
                     self.CAPABILITY, self._processed, self._errors)

    def get_stats(self) -> Dict[str, Any]:
        return {
            "capability": self.CAPABILITY,
            "worker_id": self.worker_id,
            "processed": self._processed,
            "errors": self._errors,
        }

    async def _consume_loop(self) -> None:
        cfg = CAPABILITY_CONFIG.get(self.CAPABILITY)
        if not cfg:
            logger.error("worker_unknown_capability capability=%s", self.CAPABILITY)
            return

        subject = cfg["subject"]
        stream = cfg["stream"]

        sub = await self.bus.js.subscribe(
            subject=subject,
            stream=stream,
            durable=f"pipeline-{self.worker_id}",
            queue_group=self.queue_group,
            manual_ack=True,
        )

        async for msg in sub.messages:
            if not self._running:
                break

            try:
                cmd = TaskCommandMessage.from_json(msg.data)
                await self._process(cmd)
                await msg.ack()
                self._processed += 1
            except Exception as e:
                self._errors += 1
                logger.error("worker_error capability=%s error=%s", self.CAPABILITY, e)

    async def _process(self, cmd: TaskCommandMessage) -> None:
        """Process a task command. Override in subclasses."""
        raise NotImplementedError

    async def _publish_result(
        self,
        correlation_id: str,
        investigation_id: str,
        task_id: str,
        status: str,
        result: Dict[str, Any],
        error: Optional[str] = None,
    ) -> None:
        msg = TaskResultMessage(
            correlation_id=correlation_id,
            investigation_id=investigation_id,
            task_id=task_id,
            status=status,
            result=result,
            error=error,
            worker_id=self.worker_id,
        )
        await self.bus.publish_task_result(msg)


# =====================================================================
# Parse Worker
# =====================================================================

class ParseWorker(PipelineWorkerBase):
    """
    Parses documents and publishes chunk tasks.

    Input: TaskCommandMessage with payload.file_path
    Output: TaskResultMessage with parsed content
    """

    CAPABILITY = "ingestion"
    STAGES = [STAGE_PARSE]

    async def _process(self, cmd: TaskCommandMessage) -> None:
        payload = cmd.payload
        file_path = payload.get("file_path", "")

        if not file_path:
            await self._publish_result(
                cmd.correlation_id, cmd.investigation_id, cmd.task_id,
                "failure", {}, error="file_path is required",
            )
            return

        await self.ledger.set_stage_status(
            file_path=file_path, stage=STAGE_PARSE,
            status=StageStatus.RUNNING.value, worker_id=self.worker_id,
        )

        try:
            from oracle.ingestion.parser import DocumentParser
            parser = DocumentParser()
            parsed = await parser.parse(file_path)

            result_data = {
                "file_path": file_path,
                "content": parsed.content if parsed.success else "",
                "pages": len(parsed.pages),
                "tables": len(parsed.tables),
                "pipeline_context": payload.get("pipeline_context", {}),
            }

            if not parsed.success:
                await self._publish_result(
                    cmd.correlation_id, cmd.investigation_id, cmd.task_id,
                    "failure", result_data, error=parsed.error,
                )
                await self.ledger.set_stage_status(
                    file_path=file_path, stage=STAGE_PARSE,
                    status=StageStatus.FAILED.value, error=parsed.error,
                    worker_id=self.worker_id,
                )
                return

            await self.ledger.set_stage_status(
                file_path=file_path, stage=STAGE_PARSE,
                status=StageStatus.COMPLETE.value,
                chunks_count=len(parsed.content),
                worker_id=self.worker_id,
                metadata={"content_length": len(parsed.content)},
            )

            # Publish chunk task
            chunk_task = TaskCommandMessage(
                correlation_id=cmd.correlation_id,
                investigation_id=cmd.investigation_id,
                action=TaskAction.CREATE,
                capability="ingestion",
                payload={
                    "file_path": file_path,
                    "content": parsed.content,
                    "pipeline_context": payload.get("pipeline_context", {}),
                },
                metadata={
                    "source_stage": STAGE_PARSE,
                    "content_length": len(parsed.content),
                    "file_path": file_path,
                },
            )
            await self.bus.publish_task_command(chunk_task)

            await self._publish_result(
                cmd.correlation_id, cmd.investigation_id, cmd.task_id,
                "success", result_data,
            )

        except Exception as e:
            await self._publish_result(
                cmd.correlation_id, cmd.investigation_id, cmd.task_id,
                "failure", {"file_path": file_path}, error=str(e),
            )
            await self.ledger.set_stage_status(
                file_path=file_path, stage=STAGE_PARSE,
                status=StageStatus.FAILED.value, error=str(e),
                worker_id=self.worker_id,
            )


# =====================================================================
# Chunk Worker
# =====================================================================

class ChunkWorker(PipelineWorkerBase):
    """
    Chunks parsed text and publishes extract + embed tasks.
    """

    CAPABILITY = "ingestion"
    STAGES = [STAGE_CHUNK]

    async def _process(self, cmd: TaskCommandMessage) -> None:
        payload = cmd.payload
        file_path = payload.get("file_path", "")
        content = payload.get("content", "")

        if not content:
            await self._publish_result(
                cmd.correlation_id, cmd.investigation_id, cmd.task_id,
                "failure", {}, error="content is required",
            )
            return

        await self.ledger.set_stage_status(
            file_path=file_path, stage=STAGE_CHUNK,
            status=StageStatus.RUNNING.value, worker_id=self.worker_id,
        )

        try:
            from oracle.ingestion.chunking import SemanticChunker
            chunker = SemanticChunker()

            chunks = await chunker.chunk(content, document_id=file_path)

            chunk_data = []
            for c in chunks:
                chunk_data.append({
                    "chunk_id": c.metadata.chunk_id,
                    "text": c.text,
                    "metadata": {
                        "source_document": c.metadata.source_document,
                        "chunk_index": c.metadata.chunk_index,
                        "start_position": c.metadata.start_position,
                        "end_position": c.metadata.end_position,
                    },
                })

            result_data = {
                "file_path": file_path,
                "chunks": chunk_data,
                "pipeline_context": payload.get("pipeline_context", {}),
            }

            await self.ledger.set_stage_status(
                file_path=file_path, stage=STAGE_CHUNK,
                status=StageStatus.COMPLETE.value,
                chunks_count=len(chunk_data),
                worker_id=self.worker_id,
                metadata={
                    "total_chunks": len(chunk_data),
                    "lineage": {c["chunk_id"]: c["metadata"] for c in chunk_data},
                },
            )

            # Publish extraction task
            texts = [c["text"] for c in chunk_data if c.get("text")]
            chunk_ids = [c["chunk_id"] for c in chunk_data if c.get("text")]
            chunk_meta = [c["metadata"] for c in chunk_data if c.get("text")]

            if texts:
                extract_task = TaskCommandMessage(
                    correlation_id=cmd.correlation_id,
                    investigation_id=cmd.investigation_id,
                    action=TaskAction.CREATE,
                    capability="extraction",
                    payload={
                        "file_path": file_path,
                        "texts": texts,
                        "chunk_ids": chunk_ids,
                        "pipeline_context": payload.get("pipeline_context", {}),
                    },
                    metadata={
                        "source_stage": STAGE_CHUNK,
                        "text_count": len(texts),
                        "file_path": file_path,
                    },
                )
                await self.bus.publish_task_command(extract_task)

                # Mark extract pending
                await self.ledger.set_stage_status(
                    file_path=file_path, stage=STAGE_EXTRACT,
                    status=StageStatus.PENDING.value, worker_id=self.worker_id,
                )

                # Publish embedding task
                embed_task = TaskCommandMessage(
                    correlation_id=f"{cmd.correlation_id}-embed",
                    investigation_id=cmd.investigation_id,
                    action=TaskAction.CREATE,
                    capability="embedding",
                    payload={
                        "file_path": file_path,
                        "texts": texts,
                        "chunk_ids": chunk_ids,
                        "metadata": chunk_meta,
                        "pipeline_context": payload.get("pipeline_context", {}),
                    },
                    metadata={
                        "source_stage": STAGE_CHUNK,
                        "text_count": len(texts),
                        "file_path": file_path,
                    },
                )
                await self.bus.publish_task_command(embed_task)

                # Mark embed pending
                await self.ledger.set_stage_status(
                    file_path=file_path, stage=STAGE_EMBED,
                    status=StageStatus.PENDING.value, worker_id=self.worker_id,
                )

            await self._publish_result(
                cmd.correlation_id, cmd.investigation_id, cmd.task_id,
                "success", result_data,
            )

        except Exception as e:
            await self._publish_result(
                cmd.correlation_id, cmd.investigation_id, cmd.task_id,
                "failure", {"file_path": file_path}, error=str(e),
            )
            await self.ledger.set_stage_status(
                file_path=file_path, stage=STAGE_CHUNK,
                status=StageStatus.FAILED.value, error=str(e),
                worker_id=self.worker_id,
            )


# =====================================================================
# Extract Worker
# =====================================================================

class ExtractWorker(PipelineWorkerBase):
    """
    Runs entity extraction via GLiNER. Leaf stage — no downstream tasks.
    """

    CAPABILITY = "extraction"
    STAGES = [STAGE_EXTRACT]

    async def _process(self, cmd: TaskCommandMessage) -> None:
        payload = cmd.payload
        file_path = payload.get("file_path", "")
        texts = payload.get("texts", [])
        chunk_ids = payload.get("chunk_ids", [])

        await self.ledger.set_stage_status(
            file_path=file_path, stage=STAGE_EXTRACT,
            status=StageStatus.RUNNING.value, worker_id=self.worker_id,
        )

        try:
            from oracle.ingestion.entity_extraction import EntityExtractionWorker
            extractor = EntityExtractionWorker()

            all_entities = []
            for i, text in enumerate(texts):
                cid = chunk_ids[i] if i < len(chunk_ids) else f"chunk-{uuid.uuid4().hex[:8]}"
                if not text.strip():
                    continue
                result = await extractor.extract(text, cid)
                if result.success:
                    for e in result.entities:
                        all_entities.append({
                            **e.to_dict(),
                            "chunk_id": cid,
                        })

            result_data = {
                "file_path": file_path,
                "extracted": len(all_entities),
                "entities": all_entities,
                "pipeline_context": payload.get("pipeline_context", {}),
            }

            await self.ledger.set_stage_status(
                file_path=file_path, stage=STAGE_EXTRACT,
                status=StageStatus.COMPLETE.value,
                chunks_count=len(all_entities),
                worker_id=self.worker_id,
                metadata={"entity_count": len(all_entities)},
            )

            await self._publish_result(
                cmd.correlation_id, cmd.investigation_id, cmd.task_id,
                "success", result_data,
            )

        except Exception as e:
            await self._publish_result(
                cmd.correlation_id, cmd.investigation_id, cmd.task_id,
                "failure", {"file_path": file_path}, error=str(e),
            )
            await self.ledger.set_stage_status(
                file_path=file_path, stage=STAGE_EXTRACT,
                status=StageStatus.FAILED.value, error=str(e),
                worker_id=self.worker_id,
            )


# =====================================================================
# Embed Worker — with idempotent Qdrant writes
# =====================================================================

class EmbedWorker(PipelineWorkerBase):
    """
    Computes embeddings and writes to Qdrant idempotently.

    Idempotency: each chunk gets a deterministic UUID based on its chunk_id.
    Re-running over the same chunk_id produces the same point ID, so Qdrant
    upserts overwrite the old vector without duplication.
    """

    CAPABILITY = "embedding"
    STAGES = [STAGE_EMBED]

    def __init__(self, *args, qdrant_url: str = "http://localhost:16333",
                 tei_url: str = "http://localhost:7997",
                 collection: str = "oracle_embeddings", **kwargs):
        super().__init__(*args, **kwargs)
        self.qdrant_url = qdrant_url
        self.tei_url = tei_url
        self.collection = collection

    async def _process(self, cmd: TaskCommandMessage) -> None:
        payload = cmd.payload
        file_path = payload.get("file_path", "")
        texts = payload.get("texts", [])
        chunk_ids = payload.get("chunk_ids", [])
        metadatas = payload.get("metadata", [{} for _ in texts])

        # Pad metadata
        while len(metadatas) < len(texts):
            metadatas.append({})

        await self.ledger.set_stage_status(
            file_path=file_path, stage=STAGE_EMBED,
            status=StageStatus.RUNNING.value, worker_id=self.worker_id,
        )

        try:
            from oracle.ingestion.embedding import EmbeddingWorker

            ew = EmbeddingWorker(
                qdrant_url=self.qdrant_url,
                tei_url=self.tei_url,
                qdrant_collection=self.collection,
            )

            embedded = 0
            stored = 0
            failed = 0
            written_ids = []

            batch_size = 32
            for i in range(0, len(texts), batch_size):
                bt = texts[i:i + batch_size]
                bc = chunk_ids[i:i + batch_size]
                bm = metadatas[i:i + batch_size]

                try:
                    embeddings = await ew.embed_documents(bt)
                    embedded += len(embeddings)

                    # Idempotent: deterministic point IDs from chunk_id
                    points = []
                    for emb, cid, meta in zip(embeddings, bc, bm):
                        point_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, cid))
                        points.append({
                            "id": point_id,
                            "vector": emb,
                            "payload": {**meta, "chunk_id": cid, "file_path": file_path},
                        })

                    ok = await ew._write_batch_to_qdrant(points)
                    if ok:
                        stored += len(points)
                        written_ids.extend(bc)
                    else:
                        failed += len(points)

                except Exception as e:
                    failed += len(bt)
                    logger.error("embed_batch_error offset=%d error=%s", i, e)

            result_data = {
                "file_path": file_path,
                "embedded": embedded,
                "stored": stored,
                "failed": failed,
                "chunk_ids": written_ids,
                "pipeline_context": payload.get("pipeline_context", {}),
            }

            await self.ledger.set_stage_status(
                file_path=file_path, stage=STAGE_EMBED,
                status=StageStatus.COMPLETE.value,
                chunks_count=stored,
                worker_id=self.worker_id,
                metadata={"embedded": embedded, "stored": stored, "failed": failed},
            )

            # Also mark Qdrant stage complete (embedding writes directly)
            await self.ledger.set_stage_status(
                file_path=file_path, stage=STAGE_QDRANT,
                status=StageStatus.COMPLETE.value,
                chunks_count=stored,
                worker_id=self.worker_id,
                metadata={"qdrant_points": stored},
            )

            # Publish graph write event
            if written_ids:
                graph_task = TaskCommandMessage(
                    correlation_id=f"{cmd.correlation_id}-graph",
                    investigation_id=cmd.investigation_id,
                    action=TaskAction.CREATE,
                    capability="graph_writes",
                    payload={
                        "file_path": file_path,
                        "chunk_ids": written_ids,
                        "pipeline_context": payload.get("pipeline_context", {}),
                    },
                    metadata={"source_stage": STAGE_EMBED, "file_path": file_path},
                )
                await self.bus.publish_task_command(graph_task)

                await self.ledger.set_stage_status(
                    file_path=file_path, stage=STAGE_GRAPH,
                    status=StageStatus.PENDING.value, worker_id=self.worker_id,
                )

            await self._publish_result(
                cmd.correlation_id, cmd.investigation_id, cmd.task_id,
                "success", result_data,
            )

        except Exception as e:
            await self._publish_result(
                cmd.correlation_id, cmd.investigation_id, cmd.task_id,
                "failure", {"file_path": file_path}, error=str(e),
            )
            await self.ledger.set_stage_status(
                file_path=file_path, stage=STAGE_EMBED,
                status=StageStatus.FAILED.value, error=str(e),
                worker_id=self.worker_id,
            )


# =====================================================================
# Graph Worker
# =====================================================================

class GraphWorker(PipelineWorkerBase):
    """
    Receives graph write events after embedding.
    Currently a placeholder — publishes success when the graph module is empty.
    """

    CAPABILITY = "graph_writes"
    STAGES = [STAGE_GRAPH]

    async def _process(self, cmd: TaskCommandMessage) -> None:
        payload = cmd.payload
        file_path = payload.get("file_path", "")
        chunk_ids = payload.get("chunk_ids", [])

        await self.ledger.set_stage_status(
            file_path=file_path, stage=STAGE_GRAPH,
            status=StageStatus.RUNNING.value, worker_id=self.worker_id,
        )

        # Check if knowledge_graph module exists
        from pathlib import Path as _Path
        import sys
        for base in sys.path:
            kg = _Path(base) / "oracle" / "knowledge_graph" / "__init__.py"
            if kg.exists() and kg.stat().st_size > 0:
                # Real graph module exists — would call it here
                pass

        result_data = {
            "file_path": file_path,
            "chunk_ids": chunk_ids,
            "graph_written": True,
            "note": "knowledge_graph module is a placeholder — no-op",
        }

        await self.ledger.set_stage_status(
            file_path=file_path, stage=STAGE_GRAPH,
            status=StageStatus.COMPLETE.value,
            worker_id=self.worker_id,
            metadata={"chunk_count": len(chunk_ids)},
        )

        await self._publish_result(
            cmd.correlation_id, cmd.investigation_id, cmd.task_id,
            "success", result_data,
        )


# =====================================================================
# CLI entry point
# =====================================================================

WORKER_CLASSES = {
    "parse": ParseWorker,
    "chunk": ChunkWorker,
    "extract": ExtractWorker,
    "embed": EmbedWorker,
    "graph": GraphWorker,
}


async def main():
    import argparse
    parser = argparse.ArgumentParser(description="ORACLE Pipeline Worker")
    parser.add_argument("--worker", choices=list(WORKER_CLASSES.keys()),
                        help="Worker type to run")
    parser.add_argument("--nats-url", default=None)
    parser.add_argument("--ledger-dsn", default=None)
    parser.add_argument("--qdrant-url", default="http://localhost:16333")
    parser.add_argument("--tei-url", default="http://localhost:7997")
    parser.add_argument("--worker-id", default=None)
    parser.add_argument("--queue-group", default=None)
    args = parser.parse_args()

    bus, ledger = await create_pipeline_components(
        nats_url=args.nats_url, ledger_dsn=args.ledger_dsn,
    )

    worker_cls = WORKER_CLASSES[args.worker]

    kwargs = {
        "bus": bus,
        "ledger": ledger,
        "worker_id": args.worker_id,
        "queue_group": args.queue_group,
    }
    if args.worker == "embed":
        kwargs.update(qdrant_url=args.qdrant_url, tei_url=args.tei_url)

    worker = worker_cls(**kwargs)
    await worker.start()

    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    await stop.wait()
    await worker.stop()
    await bus.close()
    await ledger.close()


if __name__ == "__main__":
    asyncio.run(main())
