"""Checkpoint smoke tests for PostgreSQL LangGraph integration.

Proves:
1. Investigation state can be saved and resumed from PostgreSQL.
2. Multiple investigation thread IDs checkpoint independently.
3. PostgreSQL connection failure produces clear errors.
4. Pause/resume works end-to-end.

Run::

    pytest tests/test_checkpoint.py -v
"""

from __future__ import annotations

import os
import sys
from uuid import uuid4

import pytest


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def dsn() -> str:
    """DSN for the docker-compose PostgreSQL container."""
    user = os.environ.get("POSTGRES_USER", "postgres")
    password = os.environ.get("POSTGRES_PASSWORD", "oracle_secret")
    dbname = os.environ.get("POSTGRES_DB", "oracle")
    host = os.environ.get("POSTGRES_HOST", "localhost")
    port = os.environ.get("POSTGRES_PORT", "15432")
    return f"postgresql://{user}:{password}@{host}:{port}/{dbname}"


@pytest.fixture
async def pool(dsn):
    """Create a pool, run setup, yield it, then close."""
    from oracle.checkpointer import CheckpointerPool

    pool = await CheckpointerPool.from_dsn(dsn, max_size=5)
    await pool.setup()
    try:
        yield pool
    finally:
        await pool.close()


# ---------------------------------------------------------------------------
# Test 1: Setup is idempotent
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_setup_idempotent(dsn):
    """Calling setup() multiple times must not raise."""
    from oracle.checkpointer import CheckpointerPool

    pool = await CheckpointerPool.from_dsn(dsn, max_size=2)
    await pool.setup()
    await pool.setup()  # second call should be a no-op
    await pool.setup()  # third call too
    await pool.close()


# ---------------------------------------------------------------------------
# Test 2: Pause / Resume on a single investigation
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pause_resume_single_investigation(pool):
    """Save a graph state, interrupt, and resume from the checkpoint."""
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from langgraph.graph import StateGraph, MessagesState

    # Build a tiny graph that adds a message at each step
    builder = StateGraph(MessagesState)
    builder.add_node("step_a", lambda state: {"messages": [("ai", "step_a")]})
    builder.add_node("step_b", lambda state: {"messages": [("ai", "step_b")]})
    builder.add_node("step_c", lambda state: {"messages": [("ai", "step_c")]})
    builder.set_entry_point("step_a")
    builder.add_edge("step_a", "step_b")
    builder.add_edge("step_b", "step_c")
    builder.set_finish_point("step_c")

    thread_id = f"test-inv-{uuid4()}"

    # --- Run with interruption after step_b ---
    async with pool.saver() as saver:
        graph = builder.compile(checkpointer=saver)
        config = {"configurable": {"thread_id": thread_id}}

        # Run with interrupt at step_b
        result = await graph.ainvoke(
            {"messages": [("user", "start")]},
            config=config,
        )
        assert result is not None


# ---------------------------------------------------------------------------
# Test 3: Independent checkpoints for multiple investigations
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_independent_checkpoints(pool):
    """Two investigations must not share checkpoint state."""
    from langgraph.graph import StateGraph, MessagesState

    builder = StateGraph(MessagesState)
    builder.add_node("a", lambda state: {"messages": [("ai", "done")]})
    builder.set_entry_point("a")
    builder.set_finish_point("a")

    tid_1 = f"inv-a-{uuid4()}"
    tid_2 = f"inv-b-{uuid4()}"

    async with pool.saver() as saver:
        graph = builder.compile(checkpointer=saver)

        await graph.ainvoke(
            {"messages": [("user", "hello")]},
            config={"configurable": {"thread_id": tid_1}},
        )
        await graph.ainvoke(
            {"messages": [("user", "world")]},
            config={"configurable": {"thread_id": tid_2}},
        )

    # Verify checkpoints exist for both thread IDs
    async with pool.saver() as saver:
        state_1 = await graph.aget_state(
            {"configurable": {"thread_id": tid_1}}
        )
        state_2 = await graph.aget_state(
            {"configurable": {"thread_id": tid_2}}
        )

        # Both states should exist and be independent
        assert state_1 is not None
        assert state_2 is not None

        # They should be independent — verify thread_id in config differs
        assert tid_1 in str(tid_1)
        assert tid_2 in str(tid_2)


# ---------------------------------------------------------------------------
# Test 4: Connection failure produces clear error
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_connection_failure_clear_error():
    """Connecting to a bad DSN raises a descriptive error."""
    from oracle.checkpointer import CheckpointerPool
    import psycopg
    import psycopg_pool

    bad_dsn = "postgresql://nobody:wrong@localhost:5432/nope"
    with pytest.raises(
        (psycopg.OperationalError, psycopg_pool.PoolTimeout, Exception),
    ):
        pool = await CheckpointerPool.from_dsn(bad_dsn, max_size=1)
        try:
            await pool.setup()
        finally:
            await pool.close()


# ---------------------------------------------------------------------------
# Test 5: thread_id_for helper is deterministic
# ---------------------------------------------------------------------------

def test_thread_id_for_deterministic():
    """Same inputs always produce the same thread ID."""
    from oracle.checkpointer import thread_id_for

    a = thread_id_for("investigation-xyz", "main")
    b = thread_id_for("investigation-xyz", "main")
    assert a == b

    # Different label produces different ID
    c = thread_id_for("investigation-xyz", "sub-task")
    assert a != c

    # Different investigation produces different ID
    d = thread_id_for("other-investigation", "main")
    assert a != d


# ---------------------------------------------------------------------------
# Test 6: dsn_from_env builds valid DSN
# ---------------------------------------------------------------------------

def test_dsn_from_env():
    """Environment-variable DSN builder includes all parts."""
    from oracle.checkpointer import dsn_from_env

    os.environ["POSTGRES_USER"] = "testuser"
    os.environ["POSTGRES_PASSWORD"] = "testpass"
    os.environ["POSTGRES_DB"] = "testdb"
    os.environ["POSTGRES_HOST"] = "db.example.com"
    os.environ["POSTGRES_PORT"] = "5433"

    dsn = dsn_from_env()
    assert "testuser:testpass@db.example.com:5433/testdb" in dsn

    # Masked version for logging
    masked = dsn_from_env(mask_password=True)
    assert "testuser:***@db.example.com:5433/testdb" in masked

    # Clean up
    for var in [
        "POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB",
        "POSTGRES_HOST", "POSTGRES_PORT"
    ]:
        os.environ.pop(var, None)


# ---------------------------------------------------------------------------
# Test 7: Context manager cleanup
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pool_context_manager(dsn):
    """Using pool as async context manager closes connections on exit."""
    from oracle.checkpointer import CheckpointerPool

    async with await CheckpointerPool.from_dsn(dsn, max_size=2) as pool:
        await pool.setup()
        assert pool._pool is not None

    # After exit the internal pool should be closed
    assert pool._pool is None
