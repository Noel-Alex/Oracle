"""PostgreSQL checkpoint backend for LangGraph.

Provides AsyncPostgresSaver initialization with connection pooling,
per-investigation thread-id management, and pause/resume utilities.

Usage::

    from oracle.checkpoint import CheckpointerPool, thread_id_for

    pool = await CheckpointerPool.from_dsn(
        "postgresql://oracle:***@localhost:15432/oracle",
        max_size=10,
    )
    await pool.setup()

    # Get a saver for a specific investigation
    tid = thread_id_for("inv-001", thread_label="main")
    async with pool.saver() as saver:
        await graph.ainvoke(
            {"question": "What is X?"},
            config={"configurable": {"thread_id": tid}},
        )

    # Resume later from the same checkpoint
    async with pool.saver() as saver:
        result = await graph.ainvoke(None, config={"configurable": {"thread_id": tid}})

    await pool.close()

For the full investigation state schema, see oracle.investigation_state.
"""

# Re-export so that downstream imports from oracle.checkpoint still work.
from oracle.checkpointer import (
    CheckpointerPool,
    dsn_from_env,
    thread_id_for,
)

__all__ = ["CheckpointerPool", "dsn_from_env", "thread_id_for"]
