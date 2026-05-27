"""Tests for the ORACLE TUI data store, widgets, and app."""
from __future__ import annotations

import pytest
import asyncio

from oracle.tui.data_store import (
    TUIStore,
    InvestigationSnapshot,
    WorkerSnapshot,
    EventEntry,
    HypothesisView,
    EvidenceView,
    GraphSummary,
)


class TestInvestigationSnapshot:
    def test_runtime_display_seconds(self):
        inv = InvestigationSnapshot(started_at=100.0, updated_at=130.0)
        assert inv.runtime_seconds == 30.0
        assert inv.runtime_display == "30s"

    def test_runtime_display_minutes(self):
        inv = InvestigationSnapshot(started_at=100.0, updated_at=250.0)
        assert inv.runtime_display == "2m30s"

    def test_runtime_display_zero(self):
        inv = InvestigationSnapshot()
        assert inv.runtime_seconds == 0.0


class TestTUIStore:
    @pytest.fixture
    def store(self):
        return TUIStore(poll_interval=0.1)

    def test_initial_state_empty(self, store):
        assert len(store.get_investigations()) == 0
        assert len(store.get_workers()) == 0
        assert len(store.get_evidence()) == 0
        assert len(store.get_hypotheses()) == 0
        assert store.selected_investigation is None

    async def test_command_start_creates_investigation(self, store):
        inv_id = await store.command_start("test question")
        assert inv_id.startswith("inv-")
        assert len(store.get_investigations()) == 1
        assert store.selected_investigation == inv_id
        inv = store.get_investigations()[0]
        assert inv.question == "test question"
        assert inv.status == "planning"

    async def test_command_pause(self, store):
        await store.command_start("test")
        ok = await store.command_pause()
        assert ok is True
        assert store.get_selected_status() == "paused"

    async def test_command_resume(self, store):
        await store.command_start("test")
        await store.command_pause()
        await store.command_stop()  # This should set to 'complete'
        # Reset for resume test
        store2 = TUIStore(poll_interval=0.1)
        inv_id = await store2.command_start("test")
        await store2.command_pause()
        ok = await store2.command_resume()
        assert ok is True

    async def test_command_stop(self, store):
        await store.command_start("test")
        ok = await store.command_stop()
        assert ok is True
        assert store.get_selected_status() == "complete"

    async def test_select_investigation(self, store):
        inv_id = await store.command_start("test")
        # Select it again (idempotent)
        await store.select_investigation(inv_id)
        assert store.selected_investigation == inv_id

    async def test_polling_starts_and_stops(self, store):
        await store.start_polling()
        assert store._poll_task is not None
        await asyncio.sleep(0.3)  # Let one poll cycle happen
        await store.stop_polling()
        assert store._running is False

    def test_seed_demo_creates_investigation(self, store):
        store._seed_demo_investigation()
        assert len(store.get_investigations()) == 1
        assert store.selected_investigation == "inv-demo"
        inv = store.get_investigations()[0]
        assert len(inv.plan) == 5
        assert len(inv.tasks) == 5
        assert len(store.get_hypotheses()) == 2

    async def test_evidence_view(self, store):
        store._seed_demo_investigation()
        # Evidence comes from checkpoint files — demo doesn't populate it
        evidence = store.get_evidence()
        assert isinstance(evidence, list)

    async def test_events_log(self, store):
        await store.command_start("test")
        events = store.get_events()
        assert len(events) > 0
        assert any("Started investigation" in e.message for e in events)

    async def test_commands_no_selection(self, store):
        # Should return False when nothing selected
        assert await store.command_pause() is False
        assert await store.command_resume() is False
        assert await store.command_stop() is False

    def test_get_selected_tasks_no_selection(self, store):
        assert store.get_selected_tasks() == []

    def test_get_selected_plan_no_selection(self, store):
        assert store.get_selected_plan() == []

    def test_get_selected_status_no_selection(self, store):
        assert store.get_selected_status() == ""

    def test_graph_summary_initial(self, store):
        gs = store.get_graph_summary()
        assert isinstance(gs, GraphSummary)

    def test_events_limit(self, store):
        # Add many events and check internal cap at 500
        for i in range(600):
            store._add_event("TEST", "INFO", f"Event {i}")
        # get_events has default limit=200, so call without limit to check internal cap
        raw_events = store._add_event  # check internal list directly
        assert len(store.events) == 500
        # Most recent event is Event 599
        assert store.events[-1].message == "Event 599"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
