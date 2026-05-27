"""
Distributed Ingestion Ledger for ORACLE -- PostgreSQL-backed.

Tracks every file through the full ingestion pipeline (parse, chunk,
embed, extract, graph-write) with distributed-safe claiming, retry
logic, and content-hash idempotency.

Schema
------
  ingestion_ledger       -- one row per unique (file_path, source_hash)
  ledger_stage_status    -- per-stage progress tracking
  ledger_locks           -- distributed claim locks (worker_id + expiry)
  ledger_retry_queue     -- failed-file retry tracking

Locking strategy
----------------
  Claims use FOR UPDATE SKIP LOCKED so concurrent workers don't fight.
  Each claimed file gets a row in ledger_locks with an expiry based on
  claim_timeout.  A worker that dies without releasing a lock will have
  it automatically reclaimed after the timeout.

Usage
-----
    from oracle.ingestion.ledger import IngestionLedger

    ledger = IngestionLedger(dsn="postgresql://...", claim_timeout=300)
    await ledger.initialize()

    items = await ledger.claim_pending(limit=50, worker_id="worker-3")
    for item in items:
        await ledger.set_stage_status(item.path, "parse", "complete")
        ...
    await ledger.close()
"""
from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class StageStatus(str, Enum):
    """Status of a single pipeline stage for a file."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETE = "complete"
    FAILED = "failed"
    SKIPPED = "skipped"


class FileStatus(str, Enum):
    """Overall status of a file in the ledger."""
    NEW = "new"
    QUEUED = "queued"
    IN_PROGRESS = "in_progress"
    COMPLETE = "complete"
    FAILED = "failed"
    RETRY_PENDING = "retry_pending"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class LedgerEntry:
    """One row from the ingestion_ledger table."""
    id: str
    file_path: str
    file_hash: str
    file_size: int
    file_type: str
    source: str
    worker_id: Optional[str]
    status: str
    retries: int
    max_retries: int
    last_error: Optional[str]
    created_at: str
    updated_at: str

    @property
    def path(self) -> str:
        return self.file_path


@dataclass
class StageRecord:
    """Status of one pipeline stage for a file."""
    ledger_id: str
    stage: str
    status: str
    started_at: Optional[str]
    completed_at: Optional[str]
    error: Optional[str]
    worker_id: Optional[str]
    chunks_count: Optional[int]
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_complete(self) -> bool:
        return self.status == StageStatus.COMPLETE.value


@dataclass
class FailedEntry:
    """A file that failed processing and optionally needs retry."""
    ledger_id: str
    file_path: str
    file_hash: str
    last_error: str
    retries: int
    max_retries: int
    failed_at: str
    can_retry: bool


# ---------------------------------------------------------------------------
# Low-level wrapper: gives us fetchrow/fetch/fetchval API on async psycopg
# ---------------------------------------------------------------------------

class _AsyncConn:
    """Convenience wrapper around psycopg 3 async connection + cursor.

    psycopg 3 doesn't expose fetchrow/fetch/fetchval directly on the
    AsyncConnection; they live on AsyncCursor.  This tiny wrapper lets
    callers use a Django/asyncpg-style API.
    """

    def __init__(self, conn: Any):
        self._conn = conn

    async def _cur(self) -> Any:
        import psycopg  # type: ignore[import-untyped]
        cur = self._conn.cursor(row_factory=psycopg.rows.dict_row)
        await cur.__aenter__()
        return cur

    async def fetchrow(self, query: str, params: Optional[tuple] = None) -> Optional[dict]:
        cur = await self._cur()
        try:
            await cur.execute(query, params)
            return await cur.fetchone()
        finally:
            await cur.__aexit__(None, None, None)

    async def fetch(self, query: str, params: Optional[tuple] = None) -> List[dict]:
        cur = await self._cur()
        try:
            await cur.execute(query, params)
            return await cur.fetchall()
        finally:
            await cur.__aexit__(None, None, None)

    async def fetchval(self, query: str, params: Optional[tuple] = None) -> Optional[Any]:
        cur = await self._cur()
        try:
            await cur.execute(query, params)
            row = await cur.fetchone()
            return row[list(row.keys())[0]] if row else None
        finally:
            await cur.__aexit__(None, None, None)

    async def execute(self, query: str, params: Optional[tuple] = None) -> str:
        cur = await self._cur()
        try:
            await cur.execute(query, params)
            return cur.statusmessage or ""
        finally:
            await cur.__aexit__(None, None, None)

    async def executemany(self, query: str, params_seq: List[tuple]) -> None:
        cur = await self._cur()
        try:
            async with self._conn.transaction():
                for params in params_seq:
                    await cur.execute(query, params)
        finally:
            await cur.__aexit__(None, None, None)


# ---------------------------------------------------------------------------
# IngestionLedger
# ---------------------------------------------------------------------------

class IngestionLedger:
    """PostgreSQL-backed ingestion ledger for distributed workers.

    Thread-safe and worker-safe: uses FOR UPDATE SKIP LOCKED and
    row-level locks with timeout expiry to ensure exactly-once
    claiming across concurrent processes.

    Parameters
    ----------
    pool : psycopg_pool.AsyncConnectionPool or None
        If provided, it must already be open.
    dsn : str
        PostgreSQL connection string (used when *pool* is None).
    claim_timeout : int
        Seconds before an unreleased claim expires (default 300).
    pool_max_size : int
        Max connections in the auto-created pool (default 10).
    """

    STAGES = ["parse", "chunk", "extract", "embed", "qdrant", "graph"]

    def __init__(
        self,
        *,
        pool: Any = None,
        dsn: Optional[str] = None,
        claim_timeout: int = 300,
        pool_max_size: int = 10,
    ):
        if pool is None and dsn is None:
            raise ValueError("Provide either pool or dsn")
        if pool is not None and dsn is not None:
            raise ValueError("Provide pool XOR dsn, not both")

        self._external_pool = pool is not None
        self._pool: Any = pool
        self._dsn = dsn
        self.claim_timeout = claim_timeout
        self._pool_max_size = pool_max_size
        self._owns_pool = not self._external_pool and pool is None

    # -- lifecycle ----------------------------------------------------------

    async def initialize(self) -> None:
        """Open the pool and create all tables if missing."""
        if self._pool is None:
            await self._create_pool()
        await self._create_tables()

    async def close(self) -> None:
        """Close the pool only if we own it."""
        if self._owns_pool and self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def _create_pool(self) -> None:
        import psycopg_pool  # type: ignore[import-untyped]
        self._pool = psycopg_pool.AsyncConnectionPool(
            conninfo=self._dsn,  # type: ignore[arg-type]
            min_size=1,
            max_size=self._pool_max_size,
        )
        await self._pool.open()
        async with self._pool.connection() as conn:
            c = _AsyncConn(conn)
            await c.execute("SELECT 1")

    # -- DDL ----------------------------------------------------------------

    async def _create_tables(self) -> None:
        """Idempotent table creation. Safe to call on every startup."""
        async with self._pool.connection() as conn:
            c = _AsyncConn(conn)
            # Check if table already exists to avoid concurrent DDL locks (AccessExclusiveLock)
            exists = await c.fetchval(
                "SELECT EXISTS (SELECT FROM pg_tables WHERE schemaname = 'public' AND tablename = 'ingestion_ledger')"
            )
            if exists:
                return

        ddl = """
        CREATE TABLE IF NOT EXISTS ingestion_ledger (
            id              TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
            file_path       TEXT NOT NULL,
            file_hash       TEXT NOT NULL,
            file_size       BIGINT NOT NULL DEFAULT 0,
            file_type       TEXT NOT NULL DEFAULT 'text',
            source          TEXT NOT NULL DEFAULT 'discovery',
            worker_id       TEXT,
            status          TEXT NOT NULL DEFAULT 'new'
                            CHECK (status IN ('new','queued','in_progress','complete','failed','retry_pending')),
            retries         INT NOT NULL DEFAULT 0,
            max_retries     INT NOT NULL DEFAULT 3,
            last_error      TEXT,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (file_path, file_hash)
        );

        CREATE INDEX IF NOT EXISTS idx_ledger_status ON ingestion_ledger(status);
        CREATE INDEX IF NOT EXISTS idx_ledger_path   ON ingestion_ledger(file_path);
        CREATE INDEX IF NOT EXISTS idx_ledger_hash   ON ingestion_ledger(file_hash);
        CREATE INDEX IF NOT EXISTS idx_ledger_worker ON ingestion_ledger(worker_id);

        CREATE TABLE IF NOT EXISTS ledger_stage_status (
            id              TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
            ledger_id       TEXT NOT NULL REFERENCES ingestion_ledger(id) ON DELETE CASCADE,
            stage           TEXT NOT NULL,
            status          TEXT NOT NULL DEFAULT 'pending'
                            CHECK (status IN ('pending','running','complete','failed','skipped')),
            started_at      TIMESTAMPTZ,
            completed_at    TIMESTAMPTZ,
            error           TEXT,
            worker_id       TEXT,
            chunks_count    INT,
            metadata        JSONB NOT NULL DEFAULT '{}',
            UNIQUE (ledger_id, stage)
        );

        CREATE INDEX IF NOT EXISTS idx_stage_ledger ON ledger_stage_status(ledger_id);
        CREATE INDEX IF NOT EXISTS idx_stage_status ON ledger_stage_status(status);

        CREATE TABLE IF NOT EXISTS ledger_locks (
            id              TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
            ledger_id       TEXT NOT NULL REFERENCES ingestion_ledger(id) ON DELETE CASCADE,
            worker_id       TEXT NOT NULL,
            claimed_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            heartbeat_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            expires_at      TIMESTAMPTZ NOT NULL DEFAULT (NOW() + interval '5 minutes'),
            UNIQUE (ledger_id)
        );

        CREATE INDEX IF NOT EXISTS idx_lock_worker ON ledger_locks(worker_id);
        CREATE INDEX IF NOT EXISTS idx_lock_expires  ON ledger_locks(expires_at);

        CREATE TABLE IF NOT EXISTS ledger_retry_queue (
            id              TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
            ledger_id       TEXT NOT NULL REFERENCES ingestion_ledger(id) ON DELETE CASCADE,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            retry_after     TIMESTAMPTZ NOT NULL,
            attempts        INT NOT NULL DEFAULT 0,
            UNIQUE (ledger_id)
        );

        CREATE INDEX IF NOT EXISTS idx_retry_after ON ledger_retry_queue(retry_after);

        CREATE OR REPLACE FUNCTION update_ledger_updated_at()
        RETURNS TRIGGER AS $$
        BEGIN
            NEW.updated_at = NOW();
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;

        DROP TRIGGER IF EXISTS trigger_ledger_updated_at ON ingestion_ledger;
        CREATE TRIGGER trigger_ledger_updated_at
            BEFORE UPDATE ON ingestion_ledger
            FOR EACH ROW
            EXECUTE FUNCTION update_ledger_updated_at();
        """
        async with self._pool.connection() as conn:
            c = _AsyncConn(conn)
            await c.execute(ddl)
        await self._ensure_stage_rows()
        logger.info("ingestion_ledger_initialized")

    async def _ensure_stage_rows(self) -> None:
        """Insert missing stage rows for every ledger entry."""
        async with self._pool.connection() as conn:
            c = _AsyncConn(conn)
            for stage in self.STAGES:
                await c.execute(
                    """
                    INSERT INTO ledger_stage_status (ledger_id, stage, status)
                    SELECT id, %s, 'pending'
                    FROM ingestion_ledger
                    WHERE id NOT IN (
                        SELECT ledger_id FROM ledger_stage_status WHERE stage = %s
                    )
                    """,
                    (stage, stage),
                )

    # -- public API ---------------------------------------------------------

    async def upsert_file(
        self,
        file_path: str,
        file_hash: str,
        file_size: int = 0,
        file_type: str = "text",
        source: str = "discovery",
    ) -> LedgerEntry:
        """Add or update a file. Idempotent on (path, hash)."""
        async with self._pool.connection() as conn:
            c = _AsyncConn(conn)
            row = await c.fetchrow(
                """
                INSERT INTO ingestion_ledger
                    (file_path, file_hash, file_size, file_type, source, status)
                VALUES (%s, %s, %s, %s, %s, 'new')
                ON CONFLICT (file_path, file_hash) DO UPDATE
                    SET updated_at = NOW()
                RETURNING *
                """,
                (file_path, file_hash, file_size, file_type, source),
            )
            # Ensure per-stage rows exist for this entry
            for stage in self.STAGES:
                await c.execute(
                    """
                    INSERT INTO ledger_stage_status (ledger_id, stage, status)
                    VALUES (%s, %s, 'pending')
                    ON CONFLICT (ledger_id, stage) DO NOTHING
                    """,
                    (row["id"], stage),
                )
        return self._row_to_entry(row)

    async def delete_file(self, file_path: str) -> bool:
        """Remove a file and all associated rows."""
        async with self._pool.connection() as conn:
            c = _AsyncConn(conn)
            result = await c.execute(
                "DELETE FROM ingestion_ledger WHERE file_path = %s",
                (file_path,),
            )
        deleted = result.split()[-1] != "0" if result else False
        if deleted:
            logger.info("ledger_file_deleted: file_path=%s", file_path)
        return deleted

    async def get_entry(self, file_path: str) -> Optional[LedgerEntry]:
        """Look up a ledger entry by file path."""
        async with self._pool.connection() as conn:
            c = _AsyncConn(conn)
            row = await c.fetchrow(
                "SELECT * FROM ingestion_ledger WHERE file_path = %s",
                (file_path,),
            )
        return self._row_to_entry(row) if row else None

    async def get_entry_by_hash(self, file_hash: str) -> Optional[LedgerEntry]:
        """Look up a complete ledger entry by content hash."""
        async with self._pool.connection() as conn:
            c = _AsyncConn(conn)
            row = await c.fetchrow(
                "SELECT * FROM ingestion_ledger WHERE file_hash = %s AND status = 'complete'",
                (file_hash,),
            )
        return self._row_to_entry(row) if row else None

    async def should_skip(self, file_hash: str) -> bool:
        """Check if a file with this hash has already been ingested."""
        entry = await self.get_entry_by_hash(file_hash)
        return entry is not None and entry.status == FileStatus.COMPLETE.value

    async def claim_pending(
        self,
        limit: int = 50,
        worker_id: str = "worker-unknown",
    ) -> List[LedgerEntry]:
        """Atomically claim *limit* eligible files using SKIP LOCKED.

        Priority: retry_pending > new > queued, then oldest first.
        """
        now = datetime.now(timezone.utc)

        async with self._pool.connection() as conn:
            c = _AsyncConn(conn)
            rows = await c.fetch(
                """
                WITH candidates AS (
                    SELECT id FROM ingestion_ledger
                    WHERE status IN ('new', 'queued', 'retry_pending')
                    ORDER BY
                        CASE status
                            WHEN 'retry_pending' THEN 0
                            WHEN 'new' THEN 1
                            WHEN 'queued' THEN 2
                        END,
                        created_at ASC
                    LIMIT %s
                    FOR UPDATE SKIP LOCKED
                )
                UPDATE ingestion_ledger
                SET status = 'in_progress', worker_id = %s, updated_at = NOW()
                WHERE id IN (SELECT id FROM candidates)
                RETURNING *
                """,
                (limit, worker_id),
            )

            if not rows:
                return []

            ids = [r["id"] for r in rows]
            expires_ts = now.timestamp() + self.claim_timeout
            await c.executemany(
                """
                INSERT INTO ledger_locks
                    (ledger_id, worker_id, claimed_at, heartbeat_at, expires_at)
                VALUES (%s, %s, NOW(), NOW(), to_timestamp(%s))
                ON CONFLICT (ledger_id) DO UPDATE
                    SET worker_id = %s, heartbeat_at = NOW(), expires_at = to_timestamp(%s)
                """,
                [(lid, worker_id, expires_ts, worker_id, expires_ts) for lid in ids],
            )

        entries = [self._row_to_entry(r) for r in rows]
        logger.info("ledger_claimed: worker_id=%s, count=%d", worker_id, len(entries))
        return entries

    async def release_claim(self, file_path: str, worker_id: str) -> bool:
        """Release a lock and mark the file complete."""
        async with self._pool.connection() as conn:
            c = _AsyncConn(conn)
            await c.execute(
                "DELETE FROM ledger_locks WHERE ledger_id = ("
                "    SELECT id FROM ingestion_ledger WHERE file_path = %s"
                ")",
                (file_path,),
            )
            await c.execute(
                """
                UPDATE ingestion_ledger
                SET status = 'complete', worker_id = %s, updated_at = NOW()
                WHERE file_path = %s AND status != 'complete'
                """,
                (worker_id, file_path),
            )
        return True

    async def mark_failed(
        self,
        file_path: str,
        error: str,
        worker_id: str = "worker-unknown",
    ) -> Optional[FailedEntry]:
        """Mark a file as failed, release its lock, and queue retry if possible."""
        async with self._pool.connection() as conn:
            c = _AsyncConn(conn)
            row = await c.fetchrow(
                """
                UPDATE ingestion_ledger
                SET status = 'failed',
                    worker_id = %s,
                    last_error = %s,
                    retries = retries + 1,
                    updated_at = NOW()
                WHERE file_path = %s
                RETURNING *
                """,
                (worker_id, error, file_path),
            )

            if row is None:
                return None

            # Release lock
            await c.execute(
                "DELETE FROM ledger_locks WHERE ledger_id = %s",
                (row["id"],),
            )

            can_retry = row["retries"] < row["max_retries"]

            if can_retry:
                retry_after_min = 2 ** row["retries"]
                await c.execute(
                    """
                    INSERT INTO ledger_retry_queue
                        (ledger_id, retry_after, attempts)
                    VALUES (%s, NOW() + (%s || ' minutes')::interval, %s)
                    ON CONFLICT (ledger_id) DO UPDATE
                        SET attempts = ledger_retry_queue.attempts + 1,
                            retry_after = NOW() + (%s || ' minutes')::interval
                    """,
                    (row["id"], retry_after_min, row["retries"], retry_after_min),
                )
                await c.execute(
                    "UPDATE ingestion_ledger SET status = 'retry_pending', updated_at = NOW() WHERE id = %s",
                    (row["id"],),
                )

        entry = self._row_to_entry(row)
        return FailedEntry(
            ledger_id=entry.id,
            file_path=entry.file_path,
            file_hash=entry.file_hash,
            last_error=error,
            retries=entry.retries,
            max_retries=entry.max_retries,
            failed_at=entry.updated_at,
            can_retry=can_retry,
        )

    async def release_expired_claims(self) -> int:
        """Release claims whose expiry has passed, returning files to 'queued'."""
        async with self._pool.connection() as conn:
            c = _AsyncConn(conn)
            result = await c.execute(
                """
                UPDATE ingestion_ledger
                SET status = 'queued', worker_id = NULL, updated_at = NOW()
                WHERE id IN (
                    SELECT ledger_id FROM ledger_locks WHERE expires_at < NOW()
                )
                """
            )
            await c.execute(
                "DELETE FROM ledger_locks WHERE expires_at < NOW()"
            )
        return int(result.split()[-1]) if result else 0

    async def heartbeat(self, worker_id: str) -> int:
        """Extend expiry for all claims held by *worker_id*."""
        expires_ts = datetime.now(timezone.utc).timestamp() + self.claim_timeout
        async with self._pool.connection() as conn:
            c = _AsyncConn(conn)
            result = await c.execute(
                """
                UPDATE ledger_locks
                SET heartbeat_at = NOW(), expires_at = to_timestamp(%s)
                WHERE worker_id = %s
                """,
                (expires_ts, worker_id),
            )
        return int(result.split()[-1]) if result else 0

    # -- Stage tracking -----------------------------------------------------

    async def set_stage_status(
        self,
        file_path: str,
        stage: str,
        status: str,
        error: Optional[str] = None,
        worker_id: Optional[str] = None,
        chunks_count: Optional[int] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> StageRecord:
        """Update the status of one pipeline stage for a file."""
        async with self._pool.connection() as conn:
            c = _AsyncConn(conn)
            ledger_row = await c.fetchrow(
                "SELECT id FROM ingestion_ledger WHERE file_path = %s",
                (file_path,),
            )
            if ledger_row is None:
                raise ValueError("No ledger entry for %s" % file_path)

            ledger_id = ledger_row["id"]

            # Ensure stage row exists
            await c.execute(
                """
                INSERT INTO ledger_stage_status (ledger_id, stage, status)
                VALUES (%s, %s, 'pending')
                ON CONFLICT (ledger_id, stage) DO NOTHING
                """,
                (ledger_id, stage),
            )

            meta_json = json.dumps(metadata or {})

            if status == StageStatus.RUNNING.value:
                query = """
                    UPDATE ledger_stage_status
                    SET status = %s, started_at = NOW(),
                        error = NULL, worker_id = %s, metadata = %s
                    WHERE ledger_id = %s AND stage = %s
                    RETURNING *
                """
                vals = (status, worker_id, meta_json, ledger_id, stage)
            elif status in (StageStatus.COMPLETE.value, StageStatus.FAILED.value):
                query = """
                    UPDATE ledger_stage_status
                    SET status = %s, completed_at = NOW(),
                        error = %s, worker_id = %s, chunks_count = %s, metadata = %s
                    WHERE ledger_id = %s AND stage = %s
                    RETURNING *
                """
                vals = (status, error, worker_id, chunks_count, meta_json, ledger_id, stage)
            else:
                query = """
                    UPDATE ledger_stage_status
                    SET status = %s, metadata = %s
                    WHERE ledger_id = %s AND stage = %s
                    RETURNING *
                """
                vals = (status, meta_json, ledger_id, stage)

            row = await c.fetchrow(query, vals)

            if row:
                # Update overall ingestion_ledger status based on stage updates
                if status == StageStatus.RUNNING.value:
                    await c.execute(
                        """
                        UPDATE ingestion_ledger
                        SET status = 'in_progress', updated_at = NOW()
                        WHERE id = %s AND status NOT IN ('complete', 'failed')
                        """,
                        (ledger_id,),
                    )
                elif status == StageStatus.FAILED.value:
                    await c.execute(
                        """
                        UPDATE ingestion_ledger
                        SET status = 'failed', last_error = %s, worker_id = %s, updated_at = NOW()
                        WHERE id = %s
                        """,
                        (error, worker_id, ledger_id),
                    )
                elif status == StageStatus.COMPLETE.value and stage == 'graph':
                    await c.execute(
                        """
                        UPDATE ingestion_ledger
                        SET status = 'complete', worker_id = %s, updated_at = NOW()
                        WHERE id = %s
                        """,
                        (worker_id, ledger_id),
                    )

        return self._row_to_stage(row)

    async def get_stage_status(
        self, file_path: str, stage: str
    ) -> Optional[StageRecord]:
        """Get one pipeline stage status for a file."""
        async with self._pool.connection() as conn:
            c = _AsyncConn(conn)
            row = await c.fetchrow(
                """
                SELECT ls.* FROM ledger_stage_status ls
                JOIN ingestion_ledger l ON l.id = ls.ledger_id
                WHERE l.file_path = %s AND ls.stage = %s
                """,
                (file_path, stage),
            )
        return self._row_to_stage(row) if row else None

    async def get_all_stages(self, file_path: str) -> Dict[str, StageRecord]:
        """Get all stage statuses keyed by stage name."""
        async with self._pool.connection() as conn:
            c = _AsyncConn(conn)
            rows = await c.fetch(
                """
                SELECT ls.* FROM ledger_stage_status ls
                JOIN ingestion_ledger l ON l.id = ls.ledger_id
                WHERE l.file_path = %s
                ORDER BY
                    CASE ls.stage
                        WHEN 'parse' THEN 1
                        WHEN 'chunk' THEN 2
                        WHEN 'extract' THEN 3
                        WHEN 'embed' THEN 4
                        WHEN 'qdrant' THEN 5
                        WHEN 'graph' THEN 6
                    END
                """,
                (file_path,),
            )
        return {r["stage"]: self._row_to_stage(r) for r in rows}

    async def are_all_stages_complete(self, file_path: str) -> bool:
        """Check if every pipeline stage is complete."""
        async with self._pool.connection() as conn:
            c = _AsyncConn(conn)
            row = await c.fetchrow(
                """
                SELECT COUNT(*) as total,
                       SUM(CASE WHEN ls.status = 'complete' THEN 1 ELSE 0 END) as done
                FROM ledger_stage_status ls
                JOIN ingestion_ledger l ON l.id = ls.ledger_id
                WHERE l.file_path = %s
                """,
                (file_path,),
            )
        if row is None:
            return False
        return bool(row["total"] == row["done"] and row["total"] > 0)

    # -- Retry & queue management -------------------------------------------

    async def get_retry_queue(self, limit: int = 100) -> List[FailedEntry]:
        """Get retryable files whose backoff period has expired."""
        async with self._pool.connection() as conn:
            c = _AsyncConn(conn)
            rows = await c.fetch(
                """
                SELECT l.*, rq.created_at, rq.retry_after, rq.attempts
                FROM ledger_retry_queue rq
                JOIN ingestion_ledger l ON l.id = rq.ledger_id
                WHERE l.status = 'retry_pending'
                  AND rq.retry_after <= NOW()
                ORDER BY rq.retry_after ASC
                LIMIT %s
                """,
                (limit,),
            )
        return [
            FailedEntry(
                ledger_id=r["id"],
                file_path=r["file_path"],
                file_hash=r["file_hash"],
                last_error=r["last_error"] or "",
                retries=r["retries"],
                max_retries=r["max_retries"],
                failed_at=str(r["updated_at"]),
                can_retry=r["retries"] < r["max_retries"],
            )
            for r in rows
        ]

    async def clear_retry_queue(self, file_path: str) -> bool:
        """Remove a file from the retry queue."""
        async with self._pool.connection() as conn:
            c = _AsyncConn(conn)
            result = await c.execute(
                "DELETE FROM ledger_retry_queue WHERE ledger_id = ("
                "    SELECT id FROM ingestion_ledger WHERE file_path = %s"
                ")",
                (file_path,),
            )
        return result.split()[-1] != "0" if result else False

    # -- Stats & reporting --------------------------------------------------

    async def stats(self) -> Dict[str, Any]:
        """Aggregate statistics across the ledger."""
        async with self._pool.connection() as conn:
            c = _AsyncConn(conn)
            total = await c.fetchval("SELECT COUNT(*) FROM ingestion_ledger")
            failed = await c.fetchval(
                "SELECT COUNT(*) FROM ingestion_ledger WHERE status = 'failed'"
            )
            retry = await c.fetchval(
                "SELECT COUNT(*) FROM ledger_retry_queue"
            )
            locks = await c.fetchval("SELECT COUNT(*) FROM ledger_locks")
            status_rows = await c.fetch(
                "SELECT status, COUNT(*) as cnt FROM ingestion_ledger GROUP BY status"
            )
            by_status = {r["status"]: r["cnt"] for r in status_rows}

        return {
            "total_files": total or 0,
            "by_status": by_status,
            "failed_files": failed or 0,
            "retry_queue_size": retry or 0,
            "active_claims": locks or 0,
        }

    # -- helpers ------------------------------------------------------------

    def _row_to_entry(self, row) -> LedgerEntry:
        created = row["created_at"]
        updated = row["updated_at"]
        return LedgerEntry(
            id=row["id"],
            file_path=row["file_path"],
            file_hash=row["file_hash"],
            file_size=row["file_size"],
            file_type=row["file_type"],
            source=row["source"],
            worker_id=row["worker_id"],
            status=row["status"],
            retries=row["retries"],
            max_retries=row["max_retries"],
            last_error=row["last_error"],
            created_at=created.isoformat() if hasattr(created, "isoformat") else str(created),
            updated_at=updated.isoformat() if hasattr(updated, "isoformat") else str(updated),
        )

    def _row_to_stage(self, row) -> StageRecord:
        started = row.get("started_at")
        completed = row.get("completed_at")
        return StageRecord(
            ledger_id=row["ledger_id"],
            stage=row["stage"],
            status=row["status"],
            started_at=started.isoformat() if started and hasattr(started, "isoformat") else (str(started) if started else None),
            completed_at=completed.isoformat() if completed and hasattr(completed, "isoformat") else (str(completed) if completed else None),
            error=row.get("error"),
            worker_id=row.get("worker_id"),
            chunks_count=row.get("chunks_count"),
            metadata=row.get("metadata", {}),
        )

    @staticmethod
    def compute_hash(content: bytes) -> str:
        """SHA-256 of file content for idempotency checks."""
        return hashlib.sha256(content).hexdigest()

    @staticmethod
    def compute_file_hash(file_path: str) -> str:
        """SHA-256 of a file on disk."""
        h = hashlib.sha256()
        with open(file_path, "rb") as f:
            while True:
                chunk = f.read(8192)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()
