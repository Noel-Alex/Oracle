"""PostgreSQL checkpoint backend for LangGraph.

Provides AsyncPostgresSaver initialization with connection pooling,
per-investigation thread-id management, and pause/resume utilities.

Usage::

    from oracle.checkpoint import CheckpointerPool

    pool = await CheckpointerPool.from_dsn(
        "postgresql://oracle:oracle_secret@localhost:15432/oracle",
        max_size=10,
    )

    # Get a saver for a specific investigation
    uid = thread_id_for("inv-001", "main")
    async with pool.saver() as saver:
        await graph.ainvoke(
            {"question": "What is X?"},
            config={"configurable": {"thread_id": uid}},
        )

    # Resume later from the same checkpoint
    async with pool.saver() as saver:
        result = await graph.aininvoke(None, config={"configurable": {"thread_id": uid}})
"""

from __future__ import annotations

import hashlib
import logging
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import AsyncGenerator

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def thread_id_for(investigation_id: str, thread_label: str = "main") -> str:
    """Deterministic thread key for a given investigation.

    Returns a hex string like ``inv-a1b2c3d4-main`` that can be passed as
    the LangGraph ``thread_id`` configurable key.
    """
    raw = hashlib.sha256(f"{investigation_id}:{thread_label}".encode()).hexdigest()[:12]
    return f"{investigation_id}-{raw}-{thread_label}"


# ---------------------------------------------------------------------------
# CheckpointerPool
# ---------------------------------------------------------------------------

@dataclass
class CheckpointerPool:
    """Owns a psycopg.AsyncConnectionPool and produces AsyncPostgresSaver
    instances inside an ``async with`` context manager.

    Parameters
    ----------
    dsn : str
        A PostgreSQL connection string in libpq format.
    max_size : int
        Maximum number of connections in the pool.
    kwargs : dict
        Extra keyword arguments forwarded to ``AsyncConnectionPool``.
    """

    dsn: str
    max_size: int = 10
    _pool: object = field(default=None, repr=False)

    @classmethod
    async def from_dsn(
        cls,
        dsn: str,
        *,
        max_size: int = 10,
        **pool_kwargs,
    ) -> "CheckpointerPool":
        """Factory that opens the underlying pool immediately."""
        import psycopg_pool  # type: ignore[import-untyped]

        pool = cls(dsn=dsn, max_size=max_size)
        pool._pool = psycopg_pool.AsyncConnectionPool(
            conninfo=dsn,
            max_size=max_size,
            min_size=1,
            **pool_kwargs,
        )
        # Warm the pool — open at least one connection so that early
        # failures surface right away instead of during first graph invoke.
        async with pool._pool.connection() as conn:
            ver = await conn.execute("SELECT version()")
            ver = (await ver.fetchone())[0]
            logger.info("PostgreSQL checkpointer connected — %s", ver[:60])
        return pool

    async def setup(self) -> None:
        """Run AsyncPostgresSaver's table-creation SQL if not already present.

        Must be called once after construction (before the first graph invoke).
        Idempotent — safe to call multiple times.
        """
        _pool = self._ensure()
        async with _pool.connection() as conn:
            saver = AsyncPostgresSaver(conn)
            await saver.setup()

    @asynccontextmanager
    async def saver(self) -> AsyncGenerator[AsyncPostgresSaver, None]:
        """Yield an AsyncPostgresSaver bound to a checked-out connection."""
        _pool = self._ensure()
        async with _pool.connection() as conn:
            yield AsyncPostgresSaver(conn)

    async def close(self) -> None:
        """Close all connections in the pool."""
        if self._pool is not None:
            await self._pool.close()  # type: ignore[attr-defined]
            self._pool = None

    # -- internals ----------------------------------------------------------

    def _ensure(self):
        if self._pool is None:
            raise RuntimeError(
                "CheckpointerPool has no open pool — "
                "use CheckpointerPool.from_dsn(...) or call .setup() first"
            )
        return self._pool

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.close()


# ---------------------------------------------------------------------------
# Convenience: load from env vars
# ---------------------------------------------------------------------------

def dsn_from_env() -> str:
    """Build a DSN from typical environment variables.

    Reads: ``POSTGRES_USER``, ``POSTGRES_PASSWORD``, ``POSTGRES_DB``,
           ``POSTGRES_HOST``, ``POSTGRES_PORT``
    """
    user = os.environ.get("POSTGRES_USER", "oracle")
    password = os.environ.get("POSTGRES_PASSWORD", "oracle_secret")
    dbname = os.environ.get("POSTGRES_DB", "oracle")
    host = os.environ.get("POSTGRES_HOST", "localhost")
    port = os.environ.get("POSTGRES_PORT", "15432")
    return f"postgresql://{user}:{password}@{host}:{port}/{dbname}"
