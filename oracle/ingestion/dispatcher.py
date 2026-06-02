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
    STREAM_CHUNKING,
    STREAM_EXTRACTION,
    STREAM_EMBEDDING,
    STREAM_GRAPH_WRITES,
    STREAM_RESULTS,
    STREAM_EXTRACTION_RESULTS,
    load_nats_config,
)
from nats.js.api import DeliverPolicy
from oracle.ingestion.ledger import IngestionLedger, LedgerEntry, StageStatus
from oracle.ingestion.file_discovery import (
    FileDiscoveryWorker,
    FileFilter,
    DiscoveredFile,
    DocumentType,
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
CAPABILITY_CHUNK = "chunking"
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


def _merge_relationships(
    pattern_rels: List[Dict[str, Any]],
    relex_rels: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Merge pattern-inferred and Relex-scored relationships with deduplication.

    Strategy:
    - Key each relationship by (source_entity_id, target_entity_id, relationship_type)
    - Pattern relationships take priority when confidence >= 0.7 (high-precision word rules)
    - Relex relationships win when pattern confidence < 0.5 (generic :RELATES_TO fallbacks)
    - In the ambiguous range (0.5-0.7), prefer higher confidence
    - Both sources are kept when they score *different* relationship types for same pair

    Returns merged list suitable for _merge_typed_relations().
    """
    if not pattern_rels and not relex_rels:
        return []

    if not relex_rels:
        return pattern_rels

    if not pattern_rels:
        return relex_rels

    # Build indexes keyed by: (source, target) for cross-type lookup
    # and (source, target, type) for same-type dedup
    pair_index: Dict[tuple, Dict[str, Any]] = {}        # (source, target) → best pattern entry
    type_index: Dict[tuple, Dict[str, Any]] = {}         # (source, target, type) → entry

    for r in pattern_rels:
        pair_key = (r.get("source_entity_id", ""), r.get("target_entity_id", ""))
        type_key = (
            pair_key[0],
            pair_key[1],
            r.get("relationship_type", "RELATED_TO"),
        )
        type_index[type_key] = r
        # Track best (highest-confidence) pattern entry per entity pair
        if pair_key not in pair_index or r.get("confidence", 0) > pair_index[pair_key].get("confidence", 0):
            pair_index[pair_key] = r

    merged: List[Dict[str, Any]] = list(pattern_rels)
    covered_type_keys = set(type_index.keys())

    for r in relex_rels:
        pair_key = (r.get("source_entity_id", ""), r.get("target_entity_id", ""))
        type_key = (
            pair_key[0],
            pair_key[1],
            r.get("relationship_type", "RELATED_TO"),
        )

        if type_key in covered_type_keys:
            # Same relation type scored by both. Resolve by confidence.
            pattern_conf = type_index[type_key].get("confidence", 0)
            relex_conf = r.get("confidence", 0)

            if pattern_conf < 0.5 and relex_conf > pattern_conf:
                merged = [m for m in merged if (
                    m.get("source_entity_id") != r.get("source_entity_id") or
                    m.get("target_entity_id") != r.get("target_entity_id") or
                    m.get("relationship_type") != r.get("relationship_type")
                )]
                merged.append(r)
                covered_type_keys.add(type_key)
        elif pair_key in pair_index:
            # Same entity pair, DIFFERENT relation type.
            # If pattern only has generic RELATES_TO at low confidence,
            # Relex's specific type supersedes it.
            pattern_best = pair_index[pair_key]
            pattern_conf = pattern_best.get("confidence", 0)
            pattern_type = pattern_best.get("relationship_type", "RELATED_TO")
            relex_type = r.get("relationship_type", "RELATED_TO")

            if pattern_conf < 0.5 and pattern_type == "RELATED_TO" and relex_type != "RELATED_TO":
                # Replace generic low-conf pattern edge with specific Relex type
                merged = [m for m in merged if not (
                    m.get("source_entity_id") == pair_key[0] and
                    m.get("target_entity_id") == pair_key[1] and
                    m.get("relationship_type") == "RELATED_TO"
                )]
                merged.append(r)
                covered_type_keys.add(type_key)
            else:
                # Both kept — different types both valid
                merged.append(r)
                covered_type_keys.add(type_key)
        else:
            # Relex found a new entity pair or relation type pattern didn't have
            merged.append(r)
            covered_type_keys.add(type_key)

    return merged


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
        file_list: Optional[List[Path]] = None,
    ):
        self.corpus_path = corpus_path
        self.ledger = ledger
        self.bus = bus
        self.investigation_id = investigation_id
        self.file_filter = file_filter
        self.max_depth = max_depth
        self.max_files = max_files
        self.worker_id = worker_id or f"dispatcher-{os.getpid()}"
        self._file_list = file_list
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

        if self._file_list is not None:
            # Build DiscoveredFile objects from the provided path list
            discovered_files: List[DiscoveredFile] = []
            import stat
            for fp in self._file_list:
                try:
                    st = fp.stat()
                    discovered_files.append(DiscoveredFile(
                        path=fp.resolve(),
                        file_type=DocumentType.PDF,
                        size=st.st_size,
                        modified_time=st.st_mtime,
                        created_time=st.st_ctime,
                        is_symlink=fp.is_symlink(),
                        permissions=st.st_mode,
                    ))
                except OSError as exc:
                    logger.warning("file_list_stat_error path=%s error=%s", fp, exc)
        else:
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
                "source_stage": STAGE_PARSE,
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
                "source_stage": STAGE_CHUNK,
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
        chunk_texts_dict = {}  # chunk_id → text mapping for relationship inference
        for c in chunks:
            text = c.get("text", "")
            cid = c.get("chunk_id", f"chunk-{_new_id()}")
            meta = c.get("metadata", {})
            if text.strip():
                chunk_texts.append(text)
                chunk_ids.append(cid)
                chunk_metadata.append(meta)
                chunk_texts_dict[cid] = text

        if not chunk_texts:
            return tasks

        # Publish extraction task alongside embedding (independent stages)
        extract_task = TaskCommandMessage(
            correlation_id=f"{correlation_id}-extract",
            investigation_id=investigation_id,
            action=TaskAction.CREATE,
            capability=CAPABILITY_EXTRACT,
            payload={
                "file_path": file_path,
                "texts": chunk_texts,
                "chunk_ids": chunk_ids,
                "chunk_texts": chunk_texts_dict,
                "pipeline_context": pipeline_ctx,
            },
            metadata={
                "source_stage": STAGE_EXTRACT,
                "text_count": len(chunk_texts),
            },
        )
        tasks.append(extract_task)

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
                "source_stage": STAGE_EMBED,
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

        # Extraction task now published by ChunkResultHandler directly
        # (alongside the embed task). Embed result does not carry texts,
        # so publishing from here would result in empty extraction.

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
        entities = payload.get("entities", [])
        import sys
        print(f"DIAG-EXTRACT: file={file_path} entities={len(entities)} status={result.status}", file=sys.stderr, flush=True)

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
        merged_relationships: List[Dict[str, Any]] = []

        # --- Entity classification & relationship inference ---
        # Enrich raw GLiNER entities with typed graph labels and properties
        # before they hit the graph writer, so MERGE creates multi-label nodes.
        if entities:
            try:
                from oracle.ingestion.entity_classifier import enrich_entities_for_graph
                chunk_texts = payload.get("chunk_texts", {})
                entities = enrich_entities_for_graph(entities, chunk_texts=chunk_texts)
                logger.debug(
                    "entities_classified count=%d file=%s",
                    len(entities), file_path,
                )
            except Exception as exc:
                logger.warning("entity_classification_skipped error=%s", exc)

            # Run pattern-based relationship inference on co-occurring entities
            all_inferred: List[Dict[str, Any]] = []
            try:
                from oracle.ingestion.relationship_inference import RelationshipInferenceEngine
                engine = RelationshipInferenceEngine()

                # Group entities by chunk_id for per-chunk inference
                entities_by_chunk: Dict[str, List[dict]] = {}
                for e in entities:
                    cid = e.get("chunk_id", "")
                    if cid:
                        entities_by_chunk.setdefault(cid, []).append(e)

                chunk_texts = payload.get("chunk_texts", {})
                for cid, chunk_entities in entities_by_chunk.items():
                    chunk_text = chunk_texts.get(cid, "") if isinstance(chunk_texts, dict) else ""
                    result = engine.infer_all_from_chunk(
                        chunk_entities, chunk_text=chunk_text, chunk_id=cid,
                    )
                    all_inferred.extend(result.typed_relationships)

                import sys
                print(f"DIAG: file={file_path} all_inferred={len(all_inferred)}", file=sys.stderr, flush=True)

                # Map pattern inference entity names → entity IDs for FalkorDB matching.
                # Pattern inference produces source_entity_name / target_entity_name,
                # but _merge_typed_relations matches on source_entity_id / target_entity_id.
                if all_inferred:
                    import sys
                    print(f"DIAG-MAP: file={file_path} entering name->id mapping all_inferred={len(all_inferred)}", file=sys.stderr, flush=True)
                    # Build lookup: (name, chunk_id) → entity_id  (primary, chunk-scoped)
                    # and           name           → entity_id  (fallback, cross-chunk)
                    # Generate entity_ids using the same deterministic hash as write_graph()
                    from oracle.knowledge_graph import _entity_id as _kg_entity_id

                    _name_cid_to_id: Dict[tuple, str] = {}
                    _name_to_id: Dict[str, str] = {}
                    for e in entities:
                        # Match _resolve_name() precedence: name > canonical_name > text
                        name = e.get("name") or e.get("canonical_name") or e.get("text", "")
                        cid = e.get("chunk_id", "")
                        # Must match write_graph() field precedence: type > entity_type > "Unknown"
                        etype = e.get("type", e.get("entity_type", "Unknown"))
                        if name and cid:
                            eid = _kg_entity_id(name, etype, cid)
                            _name_cid_to_id[(name, cid)] = eid
                            _name_to_id.setdefault(name, eid)

                    _mapped: List[Dict[str, Any]] = []
                    for rel in all_inferred:
                        src_name = rel.pop("source_entity_name", "")
                        tgt_name = rel.pop("target_entity_name", "")
                        src_cid = rel.pop("source_entity_chunk_id", "") or rel.get("evidence_chunk_id", "")
                        tgt_cid = rel.pop("target_entity_chunk_id", "") or rel.get("evidence_chunk_id", "")

                        # Try (name, chunk_id) first (precise), then name-only (fallback)
                        src_id = _name_cid_to_id.get((src_name, src_cid)) or _name_to_id.get(src_name, "")
                        tgt_id = _name_cid_to_id.get((tgt_name, tgt_cid)) or _name_to_id.get(tgt_name, "")

                        if src_id and tgt_id:
                            rel["source_entity_id"] = src_id
                            rel["target_entity_id"] = tgt_id
                            _mapped.append(rel)

                    all_inferred = _mapped

                    logger.debug(
                        "relationships_inferred count=%d file=%s mapped=%d",
                        len(all_inferred), file_path, len(_mapped),
                    )
            except Exception as exc:
                logger.warning("relationship_inference_skipped error=%s", exc)

            # ── Relex inline relation scoring (encoder-based joint NER+RE) ──
            relex_relationships: List[Dict[str, Any]] = []
            try:
                from oracle.ingestion.relex_inline import score_relations_inline
                chunk_texts_for_relex = payload.get("chunk_texts", {})
                relex_relationships = await score_relations_inline(
                    entities=entities,
                    chunk_texts=chunk_texts_for_relex if isinstance(chunk_texts_for_relex, dict) else {},
                )
                if relex_relationships:
                    logger.debug(
                        "relex_inline_scored count=%d file=%s",
                        len(relex_relationships), file_path,
                    )
            except Exception as exc:
                logger.warning("relex_inline_skipped error=%s", exc)

            # Merge pattern + Relex relationships with deduplication
            try:
                merged_relationships = _merge_relationships(all_inferred, relex_relationships)
            except Exception as exc:
                logger.error("merge_relationships_failed file=%s err=%s — using pattern-only", file_path, exc)
                merged_relationships = all_inferred
            if merged_relationships:
                logger.info(
                    "relationships_merged total=%d pattern=%d relex=%d file=%s",
                    len(merged_relationships), len(all_inferred),
                    len(relex_relationships), file_path,
                )

        # ── Batch graph tasks by chunk groups to stay under NATS max_msg_size ──
        # Entity dicts can be large after enrichment (500+ bytes each), and
        # relationship inference produces thousands of typed edges per document.
        # Batching by chunk_id keeps each NATS message under ~1MB.
        graph_tasks: List[TaskCommandMessage] = []
        MAX_CHUNKS_PER_BATCH = 20

        # Group entities by chunk_id
        entities_by_cid: Dict[str, List[dict]] = {}
        for e in entities:
            cid = e.get("chunk_id", "") or "__no_chunk__"
            entities_by_cid.setdefault(cid, []).append(e)

        # Group relationships by chunk_id (evidence_chunk_id from pattern
        # inference, source_chunk from Relex inline scoring)
        rels_by_cid: Dict[str, List[dict]] = {}
        for rel in merged_relationships:
            cid = (
                rel.get("evidence_chunk_id", "")
                or rel.get("source_chunk", "")
                or rel.get("chunk_id", "")
                or "__no_chunk__"
            )
            rels_by_cid.setdefault(cid, []).append(rel)

        # Build batches
        cids = list(entities_by_cid.keys())
        for batch_idx in range(0, len(cids), MAX_CHUNKS_PER_BATCH):
            batch_cids = cids[batch_idx:batch_idx + MAX_CHUNKS_PER_BATCH]
            batch_entities: List[dict] = []
            batch_rels: List[dict] = []
            for cid in batch_cids:
                batch_entities.extend(entities_by_cid.get(cid, []))
                batch_rels.extend(rels_by_cid.get(cid, []))

            batch_num = (batch_idx // MAX_CHUNKS_PER_BATCH) + 1
            total_batches = max(1, (len(cids) + MAX_CHUNKS_PER_BATCH - 1) // MAX_CHUNKS_PER_BATCH)

            # Build chunk dicts for graph writer (need chunk_id + text)
            chunk_texts = payload.get("chunk_texts", {})
            if isinstance(chunk_texts, dict):
                batch_chunks = [
                    {"chunk_id": cid, "text": chunk_texts.get(cid, ""), "metadata": {}}
                    for cid in batch_cids
                ]
            else:
                batch_chunks = []

            graph_task = TaskCommandMessage(
                correlation_id=f"{correlation_id}-graph-b{batch_num}",
                investigation_id=investigation_id,
                action=TaskAction.CREATE,
                capability=CAPABILITY_GRAPH,
                payload={
                    "file_path": file_path,
                    "chunks": batch_chunks,
                    "chunk_ids": batch_cids,
                    "entities": batch_entities,
                    "inferred_relationships": batch_rels,
                    "batch_num": batch_num,
                    "total_batches": total_batches,
                    "pipeline_context": pipeline_ctx,
                },
                metadata={
                    "source_stage": STAGE_GRAPH,
                    "entity_count": len(batch_entities),
                    "chunk_count": len(batch_cids),
                    "batch_num": batch_num,
                    "total_batches": total_batches,
                },
            )
            graph_tasks.append(graph_task)

        if len(graph_tasks) > 1:
            logger.info(
                "graph_tasks_batched total=%d entities=%d rels=%d file=%s",
                len(graph_tasks), len(entities), len(merged_relationships), file_path,
            )

        await self._update_ledger(
            file_path=file_path,
            status=StageStatus.PENDING.value,
            stage=STAGE_GRAPH,
            metadata={
                "correlation_id": f"{correlation_id}-graph",
                "batches": len(graph_tasks),
            },
        )
        return graph_tasks


class GraphResultHandler(PipelineStageHandler):
    """
    Consumes graph write results. Final stage in the pipeline.

    Relex relation scoring now runs inline during extract stage
    (see ExtractResultHandler), so no post-hoc enrichment trigger.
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
            handler = handler_cls(
                bus=bus, ledger=ledger, worker_id=self.worker_id,
            )
            self.handlers[stage_name] = handler

        # Stats
        self._processed = 0
        self._errors = 0
        # Per-stage completion counters for benchmark visibility
        self._stage_completed: Dict[str, int] = {s: 0 for s in STAGE_HANDLERS}
        # Track subscriptions for cleanup
        self._subscriptions: list = []

    async def start(self) -> None:
        """Start listening for results and routing them through the pipeline."""
        self._running = True
        self._task = asyncio.create_task(self._consume_loop())
        logger.info("pipeline_router_started investigation=%s", self.investigation_id)

    async def stop(self) -> None:
        """Stop the router and clean up durable NATS consumers."""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

        # Unsubscribe and delete durable consumers so the next router
        # instance can subscribe with the same names
        for sub in self._subscriptions:
            try:
                await sub.unsubscribe()
            except Exception:
                pass

        # Delete durable consumers from the stream
        if hasattr(self, "bus") and self.bus and self.bus.js:
            for durable_name in [
                f"pipeline-router-{self.investigation_id}",
                f"pipeline-router-extract-{self.investigation_id}",
            ]:
                try:
                    await self.bus.js.delete_consumer(
                        STREAM_RESULTS, durable_name,
                    )
                except Exception:
                    pass

        self._subscriptions.clear()
        logger.info("pipeline_router_stopped processed=%d errors=%d",
                     self._processed, self._errors)

    def get_stats(self) -> Dict[str, Any]:
        return {
            "processed": self._processed,
            "errors": self._errors,
            "stages": {
                s: {"completed": c}
                for s, c in self._stage_completed.items()
            },
        }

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
        sub1 = None
        try:
            sub1 = await self.bus.js.subscribe(
                subject=sub_results,
                stream=STREAM_RESULTS,
                durable=f"pipeline-router-{self.investigation_id}",
                deliver_policy=DeliverPolicy.ALL,
                manual_ack=True,
            )
            logger.info("pipeline_router_subscribed stream=%s subject=%s",
                        STREAM_RESULTS, sub_results)
            self._subscriptions.append(sub1)
        except Exception as e:
            logger.error("pipeline_router_subscribe_failed stream=%s error=%s",
                         STREAM_RESULTS, e)

        # Subscribe to extraction results on the general results stream
        # (STREAM_EXTRACTION_RESULTS overlaps with STREAM_RESULTS subjects,
        # so we use STREAM_RESULTS for both subscriptions)
        sub2 = None
        try:
            sub2 = await self.bus.js.subscribe(
                subject=sub_extraction,
                stream=STREAM_RESULTS,
                durable=f"pipeline-router-extract-{self.investigation_id}",
                deliver_policy=DeliverPolicy.ALL,
                manual_ack=True,
            )
            logger.info("pipeline_router_subscribed stream=%s subject=%s",
                        STREAM_RESULTS, sub_extraction)
            self._subscriptions.append(sub2)
        except Exception as e:
            logger.error("pipeline_router_subscribe_failed stream=%s error=%s",
                         STREAM_RESULTS, e)

        if sub1 is None and sub2 is None:
            logger.error("pipeline_router_no_streams — cannot consume results")
            return

        # Start background reader tasks
        reader_tasks: list[asyncio.Task] = []
        if sub1 is not None:
            reader_tasks.append(asyncio.create_task(_reader(sub1)))
        if sub2 is not None:
            reader_tasks.append(asyncio.create_task(_reader(sub2)))

        # Process messages concurrently to avoid blocking on slow handlers
        # (e.g., ExtractResultHandler does pattern inference + Relex inline).
        max_concurrent = 8
        semaphore = asyncio.Semaphore(max_concurrent)
        pending: set[asyncio.Task] = set()

        async def _process_one(msg, sub_obj) -> None:
            async with semaphore:
                try:
                    result = TaskResultMessage.from_json(msg.data)
                    await self._handle_result(result)
                    await msg.ack()
                except Exception as e:
                    self._errors += 1
                    logger.error("pipeline_router_process_error", error=str(e))
                    try:
                        await msg.nak()
                    except Exception:
                        pass
                finally:
                    queue.task_done()

        try:
            while self._running:
                try:
                    # Get next message from queue with timeout so we can check running status
                    msg, sub_obj = await asyncio.wait_for(queue.get(), timeout=1.0)
                    task = asyncio.create_task(_process_one(msg, sub_obj))
                    pending.add(task)
                    task.add_done_callback(pending.discard)
                except asyncio.TimeoutError:
                    continue
        except asyncio.CancelledError:
            pass
        finally:
            # Wait for pending handlers to finish, then cancel reader tasks
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            for t in reader_tasks:
                t.cancel()
            if reader_tasks:
                await asyncio.gather(*reader_tasks, return_exceptions=True)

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

        # Stage completion logged; no publish-back (avoids infinite loop
        # on oracle.results.<investigation_id> that we listen on).
        self._processed += 1
        if stage in self._stage_completed:
            self._stage_completed[stage] += 1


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
