"""PostgreSQL checkpoint backend for LangGraph.

Provides AsyncPostgresSaver initialization with connection pooling,
per-investigation thread-id management, and pause/resume utilities.

Usage:

    from oracle.checkpoint import CheckpointerPool

    pool = await CheckpointerPool.from_dsn(
        "postgresql://oracle:oracle_secret@localhost:15432/oracle",
        max_size=10,
    )

    # Get a saver for a specific investigation
    uuid_key = uuid_key_for("inv-001", thread_label="main")
    async with pool.saver() as saver:
        await graph.ainvoke(
            {"question": "What is X?"},
            config={"configurable": {"thread_id": uuid_key}},
        )

    # Resume later from the same checkpoint
    async with pool.saver() as saver:
        result = await graph.ainvoke(None, config={"configurable": {"thread_id": uuid_key}})
