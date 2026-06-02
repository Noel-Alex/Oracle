"""ORACLE ingestion pipeline metrics collector.

Reads from the PostgreSQL ledger and provides a live snapshot of
ingestion pipeline health: stage throughput, document ledger, errors,
queue depths, and bottleneck analysis.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger(__name__)


class IngestionCollector:
    """Collects ingestion pipeline snapshots for the command center.

    Queries PostgreSQL database for real-time ingestion status and stage execution.
    Falls back to a structural default zero-snapshot if connection fails.
    """

    # Pipeline stage labels matching dispatcher constants
    STAGES = ["parse", "chunk", "extract", "relex", "embed", "qdrant", "graph"]

    def __init__(self, dsn: Optional[str] = None, poll_interval: float = 10.0):
        self._interval = poll_interval
        self._dsn = dsn
        self._pool = None
        self._latest: dict | None = None
        self._task: asyncio.Task | None = None
        self._started_at: float | None = None
        # Keep last non-zero snapshot indefinitely (clears on restart only)
        self._last_nonzero_snapshot: dict | None = None

    # ---- lifecycle ----------------------------------------------------------

    async def start(self) -> None:
        if self._task is not None:
            return
        self._started_at = time.time()

        # Initialize connection pool if DSN is provided
        if self._dsn:
            try:
                import psycopg_pool
                self._pool = psycopg_pool.AsyncConnectionPool(
                    conninfo=self._dsn,
                    min_size=1,
                    max_size=5,
                    kwargs={"autocommit": True},
                )
                await self._pool.open()
                logger.info("IngestionCollector: PostgreSQL connection pool opened successfully")
            except Exception as e:
                logger.warning(f"IngestionCollector: Failed to initialize PostgreSQL pool: {e}. Falling back to default empty state.")
                self._pool = None

        # Prime an initial snapshot
        self._latest = await self._collect_snapshot_async()
        self._task = asyncio.create_task(self._poll_loop(), name="ingestion-collector")
        logger.info("IngestionCollector started (poll interval %.1fs)", self._interval)

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

        if self._pool:
            try:
                await self._pool.close()
                logger.info("IngestionCollector: PostgreSQL connection pool closed")
            except Exception as e:
                logger.warning(f"IngestionCollector: Error closing pool: {e}")
            self._pool = None

        logger.info("IngestionCollector stopped")

    def get_latest(self) -> dict | None:
        return self._latest

    async def get_latest_async(self) -> dict | None:
        return self._latest

    async def get_document_detail(self, file_hash: str) -> dict | None:
        """Look up a single document by file_hash with full stage detail."""
        if self._pool is None:
            return None
        try:
            import psycopg
            async with self._pool.connection() as conn:
                async with conn.cursor(row_factory=psycopg.rows.dict_row) as cur:
                    # 1. Document row from ledger
                    await cur.execute(
                        """
                        SELECT id, file_path, file_hash, file_size, file_type,
                               status, created_at, updated_at
                        FROM ingestion_ledger
                        WHERE file_hash = %s
                        LIMIT 1
                        """,
                        (file_hash,),
                    )
                    row = await cur.fetchone()
                    if not row:
                        return None

                    doc = {
                        "id": row["id"],
                        "file_path": row["file_path"],
                        "file_hash": row["file_hash"],
                        "file_size": int(row["file_size"] or 0),
                        "file_type": row["file_type"],
                        "status": row["status"],
                        "created_at": row["created_at"].isoformat() if row["created_at"] else "",
                        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else "",
                        "stages": {},
                    }

                    # 2. All stage status rows
                    await cur.execute(
                        """
                        SELECT stage, status, started_at, completed_at,
                               metadata, worker_id, error
                        FROM ledger_stage_status
                        WHERE ledger_id = %s
                        ORDER BY stage
                        """,
                        (row["id"],),
                    )
                    stage_rows = await cur.fetchall()
                    for sr in stage_rows:
                        stage_data = {
                            "status": sr["status"],
                            "worker_id": sr["worker_id"] or "",
                        }
                        if sr["started_at"]:
                            stage_data["started_at"] = sr["started_at"].isoformat()
                        if sr["completed_at"]:
                            stage_data["completed_at"] = sr["completed_at"].isoformat()
                        if sr["started_at"] and sr["completed_at"]:
                            stage_data["elapsed_ms"] = round(
                                (sr["completed_at"] - sr["started_at"]).total_seconds() * 1000, 1
                            )
                        if sr["error"]:
                            stage_data["error"] = str(sr["error"])[:500]
                        if sr["metadata"]:
                            try:
                                meta = sr["metadata"]
                                if isinstance(meta, str):
                                    import json
                                    meta = json.loads(meta)
                                stage_data["metadata"] = meta
                            except Exception:
                                pass
                        doc["stages"][sr["stage"]] = stage_data

                    return doc

        except Exception as e:
            logger.warning(f"IngestionCollector: Failed to get document detail for {file_hash}: {e}")
            return None

    # Re-export get_document_path for the download endpoint
    async def get_document_path(self, file_hash: str) -> str | None:
        """Look up the original file path on disk for a given file_hash."""
        if self._pool is None:
            return None
        try:
            import psycopg
            async with self._pool.connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        "SELECT file_path FROM ingestion_ledger WHERE file_hash = %s LIMIT 1",
                        (file_hash,),
                    )
                    row = await cur.fetchone()
                    if not row:
                        return None
                    return row[0]
        except Exception as e:
            logger.warning(f"IngestionCollector: Failed to get document path for {file_hash}: {e}")
            return None

    # ---- internals ----------------------------------------------------------

    async def _poll_loop(self) -> None:
        while True:
            try:
                raw = await self._collect_snapshot_async()
                total = raw.get("total_docs", 0)
                if total > 0:
                    self._last_nonzero_snapshot = raw
                    self._latest = raw
                elif self._last_nonzero_snapshot is not None:
                    # Keep last run data until a new run starts — never clear
                    self._latest = {
                        **self._last_nonzero_snapshot,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "pipeline_status": "idle",
                        "docs_processing": 0,
                    }
                else:
                    # No data ever seen — show empty state
                    self._latest = raw
            except Exception:
                logger.exception("Error during ingestion metrics collection")
            await asyncio.sleep(self._interval)

    async def _collect_snapshot_async(self) -> dict:
        if self._pool is None:
            return self._get_fallback_snapshot()

        try:
            import psycopg

            now = datetime.now(timezone.utc).isoformat()
            elapsed = time.time() - self._started_at if self._started_at else 0

            async with self._pool.connection() as conn:
                async with conn.cursor(row_factory=psycopg.rows.dict_row) as cur:
                    # 1. Summary counts
                    await cur.execute(
                        """
                        SELECT
                            COUNT(*) as total,
                            COUNT(CASE WHEN status = 'complete' THEN 1 END) as complete,
                            COUNT(CASE WHEN status = 'failed' THEN 1 END) as failed,
                            COUNT(CASE WHEN status IN ('new', 'queued', 'in_progress', 'retry_pending') THEN 1 END) as processing
                        FROM ingestion_ledger
                        """
                    )
                    summary_row = await cur.fetchone()
                    total_docs = summary_row["total"] or 0
                    docs_complete = summary_row["complete"] or 0
                    docs_failed = summary_row["failed"] or 0
                    docs_processing = summary_row["processing"] or 0

                    # Count docs with at least one pending/running stage (incremental tracking)
                    await cur.execute(
                        """
                        SELECT COUNT(DISTINCT ledger_id) as docs_with_pending
                        FROM ledger_stage_status
                        WHERE status IN ('pending', 'running')
                        """
                    )
                    pending_row = await cur.fetchone()
                    docs_pending_stages = pending_row["docs_with_pending"] if pending_row else 0

                    # 2. Stage breakdowns
                    await cur.execute(
                        """
                        SELECT
                            stage,
                            COUNT(CASE WHEN status = 'complete' THEN 1 END) as processed_count,
                            COUNT(CASE WHEN status = 'failed' THEN 1 END) as error_count,
                            COUNT(CASE WHEN status = 'pending' THEN 1 END) as queue_depth,
                            AVG(CASE WHEN status = 'complete' AND completed_at IS NOT NULL AND started_at IS NOT NULL
                                     THEN EXTRACT(EPOCH FROM (completed_at - started_at)) * 1000 END) as avg_latency_ms,
                            COUNT(CASE WHEN status = 'complete' AND completed_at >= NOW() - interval '1 minute' THEN 1 END) as throughput_per_min,
                            COUNT(CASE WHEN status = 'running' THEN 1 END) as running_count
                        FROM ledger_stage_status
                        GROUP BY stage
                        """
                    )
                    stage_rows = await cur.fetchall()
                    stage_map = {row["stage"]: row for row in stage_rows}

                    stages = []
                    for stage_name in self.STAGES:
                        row = stage_map.get(stage_name)
                        if row:
                            status = "running" if (row["running_count"] or 0) > 0 else "idle"
                            avg_latency = float(row["avg_latency_ms"]) if row["avg_latency_ms"] is not None else None
                            stages.append({
                                "name": stage_name,
                                "status": status,
                                "throughput_per_min": int(row["throughput_per_min"] or 0),
                                "processed_count": int(row["processed_count"] or 0),
                                "error_count": int(row["error_count"] or 0),
                                "avg_latency_ms": avg_latency,
                                "queue_depth": int(row["queue_depth"] or 0),
                            })
                        else:
                            stages.append({
                                "name": stage_name,
                                "status": "idle",
                                "throughput_per_min": 0,
                                "processed_count": 0,
                                "error_count": 0,
                                "avg_latency_ms": None,
                                "queue_depth": 0,
                            })

                    # 3. Ledger entries (paginated sample)
                    await cur.execute(
                        """
                        SELECT
                            l.id,
                            l.file_path,
                            l.file_hash,
                            l.file_size,
                            l.file_type,
                            l.created_at,
                            l.updated_at,
                            ls.stage,
                            ls.status as stage_status,
                            ls.worker_id as stage_worker_id
                        FROM ingestion_ledger l
                        LEFT JOIN ledger_stage_status ls ON l.id = ls.ledger_id
                        ORDER BY l.updated_at DESC, l.id
                        LIMIT 200
                        """
                    )
                    ledger_rows = await cur.fetchall()

                    entries_map = {}
                    for r in ledger_rows:
                        lid = r["id"]
                        if lid not in entries_map:
                            entries_map[lid] = {
                                "id": lid,
                                "file_path": r["file_path"],
                                "file_hash": r["file_hash"],
                                "file_size": int(r["file_size"] or 0),
                                "file_type": r["file_type"],
                                "created_at": r["created_at"].isoformat() if r["created_at"] else "",
                                "updated_at": r["updated_at"].isoformat() if r["updated_at"] else "",
                                "stages": {}
                            }
                        if r["stage"]:
                            entries_map[lid]["stages"][r["stage"]] = {
                                "status": r["stage_status"],
                                "worker_id": r["stage_worker_id"] or ""
                            }
                    ledger_entries = list(entries_map.values())[:100]

                    # 4. Recent errors
                    await cur.execute(
                        """
                        SELECT
                            ls.stage,
                            l.file_path,
                            ls.error,
                            ls.completed_at as timestamp,
                            ls.metadata->>'correlation_id' as correlation_id
                        FROM ledger_stage_status ls
                        JOIN ingestion_ledger l ON l.id = ls.ledger_id
                        WHERE ls.status = 'failed' AND ls.error IS NOT NULL
                        ORDER BY ls.completed_at DESC
                        LIMIT 20
                        """
                    )
                    error_rows = await cur.fetchall()
                    errors = []
                    for r in error_rows:
                        errors.append({
                            "stage": r["stage"],
                            "file_path": r["file_path"],
                            "error": r["error"],
                            "timestamp": r["timestamp"].isoformat() if r["timestamp"] else "",
                            "correlation_id": r["correlation_id"] or ""
                        })

                    # 5. Smart Bottleneck Detection — throughput-ratio analysis
                    bottlenecks = []
                    pipeline_stages = ["parse", "chunk", "extract", "relex", "embed"]

                    # Collect per-stage metrics from pipeline stages
                    stage_metrics: dict[str, dict] = {}
                    for s in stages:
                        if s["name"] in pipeline_stages:
                            stage_metrics[s["name"]] = s

                    # Ratio-based bottleneck: find slowest vs fastest stage
                    if stage_metrics and total_docs > 0:
                        max_proc = max(sm["processed_count"] for sm in stage_metrics.values())
                        min_proc = min(sm["processed_count"] for sm in stage_metrics.values())
                        max_stage = next(k for k, v in stage_metrics.items() if v["processed_count"] == max_proc)
                        min_stage = next(k for k, v in stage_metrics.items() if v["processed_count"] == min_proc)

                        if max_proc > 0 and min_proc < max_proc:
                            gap_pct = (1 - min_proc / max_proc) * 100

                            if gap_pct > 70:
                                bottlenecks.append({
                                    "stage": min_stage,
                                    "severity": "critical",
                                    "description": f"Stage '{min_stage}' severely bottlenecking — {gap_pct:.0f}% behind '{max_stage}' ({min_proc} vs {max_proc} docs). Downstream stages starved.",
                                    "impact_estimate": f"Pipeline throughput limited to {(total_docs / max(total_docs - min_proc, 1)):.1f}x instead of linear scaling.",
                                })
                            elif gap_pct > 30:
                                bottlenecks.append({
                                    "stage": min_stage,
                                    "severity": "medium",
                                    "description": f"Stage '{min_stage}' lagging {gap_pct:.0f}% behind '{max_stage}' ({min_proc} vs {max_proc} docs).",
                                    "impact_estimate": "Minor imbalance; monitor if gap widens.",
                                })

                        # Latency outlier: single stage > 5x average of others
                        latencies = [(k, v.get("avg_latency_ms", 0) or 0) for k, v in stage_metrics.items()]
                        valid_lats = [(k, l) for k, l in latencies if l > 0]
                        if len(valid_lats) >= 2:
                            avg_lat = sum(l for _, l in valid_lats) / len(valid_lats)
                            for sname, lat in valid_lats:
                                if avg_lat > 0 and lat > 5 * avg_lat:
                                    bottlenecks.append({
                                        "stage": sname,
                                        "severity": "critical",
                                        "description": f"Stage '{sname}' latency {lat/1000:.1f}s is {lat/avg_lat:.0f}x higher than pipeline average ({avg_lat/1000:.1f}s).",
                                        "impact_estimate": f"Stage '{sname}' dominates end-to-end processing time.",
                                    })

                        # Queue depth warnings (existing logic, refined)
                        for sdata in stages:
                            q_depth = sdata["queue_depth"]
                            if q_depth > 50:
                                bottlenecks.append({
                                    "stage": sdata["name"],
                                    "severity": "critical",
                                    "description": f"Stage '{sdata['name']}' has {q_depth} files queued — backlog growing.",
                                    "impact_estimate": "Critical pipeline delays; downstream tasks are starved.",
                                })
                            elif q_depth > 10:
                                bottlenecks.append({
                                    "stage": sdata["name"],
                                    "severity": "medium",
                                    "description": f"Stage '{sdata['name']}' queue depth rising ({q_depth} files).",
                                    "impact_estimate": "Minor queue latency accumulating.",
                                })

                    # Deduplicate — keep only most severe bottleneck per stage
                    seen_stages: set[str] = set()
                    deduped: list[dict] = []
                    severity_order = {"critical": 3, "high": 2, "medium": 1}
                    bottlenecks.sort(key=lambda b: severity_order.get(b["severity"], 0), reverse=True)
                    for b in bottlenecks:
                        if b["stage"] not in seen_stages:
                            seen_stages.add(b["stage"])
                            deduped.append(b)
                    bottlenecks = deduped

                    # 6. Throughput history bucketed by minute for the last 15 minutes
                    await cur.execute(
                        """
                        SELECT
                            stage,
                            date_trunc('minute', completed_at) as bucket,
                            COUNT(*) as rate
                        FROM ledger_stage_status
                        WHERE status = 'complete' AND completed_at >= NOW() - interval '15 minutes'
                        GROUP BY stage, bucket
                        ORDER BY bucket ASC
                        """
                    )
                    throughput_rows = await cur.fetchall()
                    throughput = []
                    for r in throughput_rows:
                        throughput.append({
                            "timestamp": r["bucket"].isoformat() if r["bucket"] else "",
                            "stage": r["stage"],
                            "rate_per_min": int(r["rate"] or 0)
                        })

                    # 7. Per-stage doc counts (how many docs completed each stage)
                    await cur.execute(
                        """
                        SELECT
                            stage,
                            COUNT(DISTINCT ledger_id) as doc_count
                        FROM ledger_stage_status
                        WHERE status = 'complete'
                        GROUP BY stage
                        """
                    )
                    stage_doc_rows = await cur.fetchall()
                    stage_doc_counts: dict[str, int] = {}
                    for r in stage_doc_rows:
                        stage_doc_counts[r["stage"]] = int(r["doc_count"] or 0)
                    # Ensure all stages are represented
                    for s in self.STAGES:
                        if s not in stage_doc_counts:
                            stage_doc_counts[s] = 0

                    # 8. Average document processing time and ETA
                    await cur.execute(
                        """
                        SELECT
                            AVG(EXTRACT(EPOCH FROM (updated_at - created_at)) * 1000) as avg_doc_time_ms
                        FROM ingestion_ledger
                        WHERE status = 'complete'
                        """
                    )
                    avg_row = await cur.fetchone()
                    avg_doc_time_ms = float(avg_row["avg_doc_time_ms"]) if avg_row and avg_row["avg_doc_time_ms"] else None

                    remaining_docs = total_docs - docs_complete
                    estimated_time_remaining_ms = None
                    if avg_doc_time_ms and remaining_docs > 0:
                        estimated_time_remaining_ms = avg_doc_time_ms * remaining_docs

                    pipeline_status = "idle"
                    if docs_processing > 0 or docs_pending_stages > 0:
                        pipeline_status = "running"
                    elif docs_failed > 0 and total_docs == docs_failed:
                        pipeline_status = "error"

                    return {
                        "timestamp": now,
                        "pipeline_status": pipeline_status,
                        "uptime_seconds": round(elapsed, 1),
                        "stages": stages,
                        "total_docs": total_docs,
                        "docs_complete": docs_complete,
                        "docs_processing": docs_processing,
                        "docs_failed": docs_failed,
                        "docs_pending_stages": docs_pending_stages,
                        "throughput": throughput,
                        "ledger_entries": ledger_entries,
                        "errors": errors,
                        "bottlenecks": bottlenecks,
                        "stage_doc_counts": stage_doc_counts,
                        "avg_doc_time_ms": avg_doc_time_ms,
                        "estimated_time_remaining_ms": estimated_time_remaining_ms,
                    }

        except Exception as e:
            logger.warning(f"IngestionCollector: Failed to collect DB snapshot: {e}. Falling back to default.")
            return self._get_fallback_snapshot()

    def _get_fallback_snapshot(self) -> dict:
        now = datetime.now(timezone.utc).isoformat()
        elapsed = time.time() - self._started_at if self._started_at else 0
        stages = []
        for stage in self.STAGES:
            stages.append({
                "name": stage,
                "status": "idle",
                "throughput_per_min": 0,
                "processed_count": 0,
                "error_count": 0,
                "avg_latency_ms": None,
                "queue_depth": 0,
            })
        return {
            "timestamp": now,
            "pipeline_status": "idle",
            "uptime_seconds": round(elapsed, 1),
            "stages": stages,
            "total_docs": 0,
            "docs_complete": 0,
            "docs_processing": 0,
            "docs_failed": 0,
            "docs_pending_stages": 0,
            "throughput": [],
            "ledger_entries": [],
            "errors": [],
            "bottlenecks": [],
            "stage_doc_counts": {s: 0 for s in self.STAGES},
            "avg_doc_time_ms": None,
            "estimated_time_remaining_ms": None,
        }
