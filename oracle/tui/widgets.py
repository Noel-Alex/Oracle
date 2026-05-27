"""Widgets for the ORACLE Swarm Investigation TUI.

Each widget corresponds to a panel in the multi-panel layout:
- InvestigationListWidget
- PlanWidget
- WorkersWidget
- EvidenceWidget
- HypothesesWidget
- GraphQueryWidget
- LogsWidget
- CommandInput
"""

from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.widgets import (
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    OptionList,
    Pretty,
    RichLog,
    Select,
    Static,
    Tree,
    Digits,
)
from textual.screen import Screen
from textual.message import Message
from datetime import datetime

from oracle.tui.data_store import TUIStore

# ---------------------------------------------------------------------------
# Custom messages
# ---------------------------------------------------------------------------

class InvestigationSelected(Message):
    """Emitted when user selects an investigation from the list."""
    def __init__(self, investigation_id: str) -> None:
        self.investigation_id = investigation_id
        super().__init__()


class CommandIssued(Message):
    """Emitted when user types a command in the command input."""
    def __init__(self, command: str) -> None:
        self.command = command
        super().__init__()


# ---------------------------------------------------------------------------
# Header / Status bar
# ---------------------------------------------------------------------------

class OracleHeader(Header):
    """ORACLE-branded header."""
    def render(self) -> str:
        return "ORACLE Swarm Investigation Dashboard"


class StatusBar(Static):
    """Live status bar showing selected investigation state."""

    def __init__(self, store: TUIStore) -> None:
        super().__init__(id="status-bar")
        self.store = store

    def on_mount(self) -> None:
        self.update_content()
        self.set_interval(2.0, self.update_content)

    def update_content(self) -> None:
        inv_id = self.store.selected_investigation
        if not inv_id:
            self.update("[dim]No investigation selected[/dim]  |  [dim]Commands: start / pause / resume / stop[/dim]")
            return

        status_map = {
            "pending": "⏳ [yellow]PENDING[/yellow]",
            "planning": "🔍 [cyan]PLANNING[/cyan]",
            "running": "▶️  [green]RUNNING[/green]",
            "paused": "⏸️  [yellow]PAUSED[/yellow]",
            "synthesizing": "🧠 [magenta]SYNTHESIZING[/magenta]",
            "challenging": "⚔️  [magenta]CHALLENGING[/magenta]",
            "complete": "✅ [green]COMPLETE[/green]",
            "failed": "❌ [red]FAILED[/red]",
        }
        for inv in self.store.investigations:
            if inv.id == inv_id:
                status_display = status_map.get(inv.status, inv.status.upper())
                self.update(
                    f"[bold]{inv_id}[/bold] | {status_display} | "
                    f"Plan: {len(inv.plan)} steps | "
                    f"Tasks: {len(inv.tasks)} | "
                    f"Evidence: {len(self.store.evidence)} | "
                    f"Runtime: {inv.runtime_display}"
                )
                return


# ---------------------------------------------------------------------------
# Investigation List Panel
# ---------------------------------------------------------------------------

class InvestigationListWidget(Container):
    """Left panel: list of investigations with status."""

    DEFAULT_CSS = """
    InvestigationListWidget {
        height: 100%;
        width: 28;
        border: solid $accent;
        padding: 0 1;
    }
    InvestigationListWidget DataTable {
        width: 100%;
        height: 1fr;
    }
    InvestigationListWidget Label {
        dock: top;
        height: 1;
        text-style: bold;
    }
    """

    BINDINGS = [
        Binding("up", "cursor_up", "Up", show=False),
        Binding("down", "cursor_down", "Down", show=False),
        Binding("enter", "select", "Select", show=True),
    ]

    def __init__(self, store: TUIStore) -> None:
        super().__init__(id="investigation-list")
        self.store = store
        self._table: DataTable | None = None

    def compose(self) -> ComposeResult:
        yield Label("Investigations")
        dt = DataTable(id="inv-table")
        dt.cursor_type = "row"
        dt.zebra_stripes = True
        dt.add_columns("ID", "Status", "Q", "Tasks", "Time")
        self._table = dt
        yield dt

    def on_mount(self) -> None:
        self.refresh_table()
        self.set_interval(3.0, self.refresh_table)

    def refresh_table(self) -> None:
        if not self._table:
            return
        self._table.clear()
        for inv in self.store.investigations:
            status_colors = {
                "pending": "yellow", "planning": "cyan",
                "running": "green", "paused": "yellow",
                "synthesizing": "magenta", "challenging": "magenta",
                "complete": "green", "failed": "red",
            }
            color = status_colors.get(inv.status, "white")
            question_short = inv.question[:18] + ".." if len(inv.question) > 20 else inv.question or "-"
            self._table.add_row(
                inv.id,
                f"[{color}]{inv.status.upper()}[/{color}]",
                question_short,
                str(len(inv.tasks)),
                inv.runtime_display,
                key=inv.id,
            )

    def action_cursor_up(self) -> None:
        if self._table:
            self._table.action_cursor_up()

    def action_cursor_down(self) -> None:
        if self._table:
            self._table.action_cursor_down()

    def action_select(self) -> None:
        if self._table and self._table.cursor_row is not None:
            row_key = self._table.get_row_at(self._table.cursor_row)
            if row_key:
                inv_id = row_key[0]
                self.post_message(InvestigationSelected(inv_id))

    def on_data_table_row_highlighted(self, event) -> None:
        if event.row_key and event.row_key.value:
            self.post_message(InvestigationSelected(event.row_key.value))


# ---------------------------------------------------------------------------
# Plan Panel
# ---------------------------------------------------------------------------

class PlanWidget(Container):
    """Shows current investigation plan steps with completion indicators."""

    DEFAULT_CSS = """
    PlanWidget {
        height: 40%;
        border: solid $accent;
        padding: 0 1;
    }
    PlanWidget Label {
        dock: top;
        height: 1;
        text-style: bold;
    }
    """

    def __init__(self, store: TUIStore) -> None:
        super().__init__(id="plan-panel")
        self.store = store
        self._tree: Tree | None = None

    def compose(self) -> ComposeResult:
        yield Label("Plan")
        tree = Tree("", id="plan-tree")
        self._tree = tree
        yield tree

    def on_mount(self) -> None:
        self.refresh()
        self.set_interval(3.0, self.refresh)

    def refresh(self) -> None:
        if not self._tree:
            return
        tasks = self.store.get_selected_tasks()
        plan = self.store.get_selected_plan()

        root = self._tree.root
        root.clear()

        if not plan and not tasks:
            root.set_label("[dim]No investigation selected[/dim]")
            self._tree.reload()
            return

        # Build task tree from plan + status
        task_status = {t.get("task_id", ""): t.get("status", "pending") for t in tasks}

        status_icons = {
            "pending": " ⏳",
            "assigned": " 📤",
            "running": " ▶️",
            "complete": " ✅",
            "failed": " ❌",
            "timeout": " ⏰",
            "cancelled": " 🚫",
        }

        for i, step in enumerate(plan):
            task_id = f"task-{i:03d}"
            status = task_status.get(task_id, "pending")
            icon = status_icons.get(status, "")
            color = {
                "pending": "yellow", "running": "green",
                "complete": "green", "failed": "red",
                "timeout": "red", "cancelled": "grey",
                "assigned": "cyan",
            }.get(status, "white")
            root.add(f"[{color}]{icon} {step}[/{color}]")

        root.set_label(f"Plan ({len(plan)} steps)")
        self._tree.reload()


# ---------------------------------------------------------------------------
# Workers Panel
# ---------------------------------------------------------------------------

class WorkersWidget(Container):
    """Shows worker pool status with health indicators."""

    DEFAULT_CSS = """
    WorkersWidget {
        height: 35%;
        border: solid $accent;
        padding: 0 1;
    }
    WorkersWidget Label {
        dock: top;
        height: 1;
        text-style: bold;
    }
    WorkersWidget DataTable {
        width: 100%;
        height: 1fr;
    }
    """

    def __init__(self, store: TUIStore) -> None:
        super().__init__(id="workers-panel")
        self.store = store
        self._table: DataTable | None = None

    def compose(self) -> ComposeResult:
        yield Label("Workers")
        dt = DataTable(id="worker-table")
        dt.cursor_type = "row"
        dt.zebra_stripes = True
        dt.add_columns("Worker", "Role", "PID", "Status", "Health", "Caps")
        self._table = dt
        yield dt

    def on_mount(self) -> None:
        self.refresh()
        self.set_interval(5.0, self.refresh)

    def refresh(self) -> None:
        if not self._table:
            return
        self._table.clear()
        workers = self.store.get_workers()
        if not workers:
            self._table.add_row("--", "--", "--", "[dim]No pool manager[/dim]", "", "")
            return
        running = 0
        healthy = 0
        for w in workers:
            if w.status == "running":
                running += 1
            if w.health == "healthy":
                healthy += 1
            health_color = {"healthy": "green", "degraded": "yellow", "unreachable": "red"}.get(w.health, "white")
            status_color = {"running": "green", "stopped": "red", "draining": "yellow"}.get(w.status, "white")
            self._table.add_row(
                w.worker_id[:12],
                w.role,
                str(w.pid),
                f"[{status_color}]{w.status}[/{status_color}]",
                f"[{health_color}]{w.health}[/{health_color}]",
                w.capabilities[:20],
            )
        self.query_one("#workers-panel > Label", Label).update(
            f"Workers ({len(workers)} total, {running} running, {healthy} healthy)"
        )


# ---------------------------------------------------------------------------
# Evidence Panel
# ---------------------------------------------------------------------------

class EvidenceWidget(Container):
    """Evidence feed from investigations."""

    DEFAULT_CSS = """
    EvidenceWidget {
        height: 35%;
        border: solid $accent;
        padding: 0 1;
    }
    EvidenceWidget Label {
        dock: top;
        height: 1;
        text-style: bold;
    }
    EvidenceWidget RichLog {
        width: 100%;
        height: 1fr;
    }
    """

    def __init__(self, store: TUIStore) -> None:
        super().__init__(id="evidence-panel")
        self.store = store
        self._log: RichLog | None = None

    def compose(self) -> ComposeResult:
        yield Label("Evidence")
        rl = RichLog(id="evidence-log", highlight=True, markup=True)
        rl.wrap = True
        self._log = rl
        yield rl

    def on_mount(self) -> None:
        self.refresh()
        self.set_interval(4.0, self.refresh)

    def refresh(self) -> None:
        if not self._log:
            return
        evidence = self.store.get_evidence()
        if not evidence:
            self._log.clear()
            self._log.write("[dim]No evidence collected yet[/dim]")
            return
        # Only refresh if count changed
        current_count = self._log.content.count("\n")
        if len(evidence) > current_count:
            # Re-render all for simplicity
            self._log.clear()
            for ev in evidence:
                conf_color = "green" if ev.confidence > 0.7 else ("yellow" if ev.confidence > 0.4 else "red")
                self._log.write(
                    f"[{conf_color}]●[/{conf_color}] [{ev.time_display}] "
                    f"[bold]{ev.task_id}[/bold] | conf: {ev.confidence:.2f}\n"
                    f"  {ev.content[:120]}"
                )


# ---------------------------------------------------------------------------
# Hypotheses Panel
# ---------------------------------------------------------------------------

class HypothesesWidget(Container):
    """Hypotheses with confidence bars."""

    DEFAULT_CSS = """
    HypothesesWidget {
        height: 35%;
        border: solid $accent;
        padding: 0 1;
    }
    HypothesesWidget Label {
        dock: top;
        height: 1;
        text-style: bold;
    }
    HypothesesWidget RichLog {
        width: 100%;
        height: 1fr;
    }
    """

    def __init__(self, store: TUIStore) -> None:
        super().__init__(id="hypotheses-panel")
        self.store = store
        self._log: RichLog | None = None

    def compose(self) -> ComposeResult:
        yield Label("Hypotheses")
        rl = RichLog(id="hypotheses-log", highlight=True, markup=True)
        rl.wrap = True
        self._log = rl
        yield rl

    def on_mount(self) -> None:
        self.refresh()
        self.set_interval(4.0, self.refresh)

    @staticmethod
    def _confidence_bar(confidence: float, width: int = 20) -> str:
        filled = int(confidence * width)
        bar = "█" * filled + "░" * (width - filled)
        color = "green" if confidence > 0.7 else ("yellow" if confidence > 0.4 else "red")
        return f"[{color}]{bar}[/{color}] {confidence:.0%}"

    def refresh(self) -> None:
        if not self._log:
            return
        hyps = self.store.get_hypotheses()
        if not hyps:
            self._log.clear()
            self._log.write("[dim]No hypotheses generated yet[/dim]")
            return
        self._log.clear()
        for h in hyps:
            status_emoji = {
                "proposed": "💭", "supported": "✅",
                "refuted": "❌", "confirmed": "🎯",
            }.get(h.status, "?")
            self._log.write(
                f"{status_emoji} [bold]{h.statement[:80]}[/bold]\n"
                f"  {self._confidence_bar(h.confidence)} | "
                f"+{h.supporting} / -{h.contradicting}"
            )


# ---------------------------------------------------------------------------
# Graph/Query Panel
# ---------------------------------------------------------------------------

class GraphQueryWidget(Container):
    """Knowledge graph summary and query interface."""

    DEFAULT_CSS = """
    GraphQueryWidget {
        height: 30%;
        border: solid $accent;
        padding: 0 1;
    }
    GraphQueryWidget Label {
        dock: top;
        height: 1;
        text-style: bold;
    }
    GraphQueryWidget #graph-stats {
        height: auto;
        padding: 0 1;
    }
    GraphQueryWidget Input {
        dock: bottom;
        height: 1;
    }
    """

    def __init__(self, store: TUIStore) -> None:
        super().__init__(id="graph-panel")
        self.store = store
        self._stats: Static | None = None

    def compose(self) -> ComposeResult:
        yield Label("Knowledge Graph")
        self._stats = Static(id="graph-stats")
        yield self._stats
        yield Input(id="graph-query", placeholder="Query graph... (e.g. 'entities about transformers')")

    def on_mount(self) -> None:
        self.refresh()
        self.set_interval(10.0, self.refresh)

    def refresh(self) -> None:
        if not self._stats:
            return
        gs = self.store.get_graph_summary()
        self._stats.update(
            f"[dim]Entities: {gs.entities} | Relationships: {gs.relationships}\n"
            f"Collections: {gs.collections} | Vectors: {gs.vectors}\n"
            f"Last updated: {datetime.fromtimestamp(gs.last_updated).strftime('%H:%M:%S') if gs.last_updated else 'never'}[/dim]"
        )

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "graph-query" and event.value.strip():
            query = event.value.strip()
            self.store._add_event("GRAPH", "INFO", f"Query: {query}")
            self.post_message(CommandIssued(f"graph query: {query}"))
            self.query_one("#graph-query", Input).value = ""


# ---------------------------------------------------------------------------
# Logs/Events Panel
# ---------------------------------------------------------------------------

class LogsWidget(Container):
    """Tail of investigation events."""

    DEFAULT_CSS = """
    LogsWidget {
        height: 1fr;
        border: solid $accent;
        padding: 0 1;
    }
    LogsWidget Label {
        dock: top;
        height: 1;
        text-style: bold;
    }
    LogsWidget RichLog {
        width: 100%;
        height: 1fr;
    }
    """

    def __init__(self, store: TUIStore) -> None:
        super().__init__(id="logs-panel")
        self.store = store
        self._log: RichLog | None = None
        self._seen_count = 0

    def compose(self) -> ComposeResult:
        yield Label("Events Log")
        rl = RichLog(id="event-log", highlight=True, markup=True)
        rl.wrap = True
        rl.auto_scroll = True
        self._log = rl
        yield rl

    def on_mount(self) -> None:
        self.refresh()
        self.set_interval(2.0, self.refresh)

    def refresh(self) -> None:
        if not self._log:
            return
        events = self.store.get_events(limit=200)
        if len(events) <= self._seen_count:
            return
        for ev in events[self._seen_count:]:
            level_colors = {"INFO": "cyan", "WARN": "yellow", "ERROR": "red", "DEBUG": "dim"}
            color = level_colors.get(ev.level, "white")
            self._log.write(
                f"[dim]{ev.time_display}[/dim] "
                f"[{color}]{ev.level:7s}[/{color}] "
                f"[bold {color}]{ev.source:6s}[/bold {color}] {ev.message}"
            )
        self._seen_count = len(events)


# ---------------------------------------------------------------------------
# Command Input Panel
# ---------------------------------------------------------------------------

class CommandInput(Container):
    """Command input bar at the bottom."""

    DEFAULT_CSS = """
    CommandInput {
        height: 3;
        dock: bottom;
        border: solid $accent;
        padding: 0 1;
    }
    CommandInput Input {
        width: 1fr;
    }
    """

    def __init__(self, store: TUIStore) -> None:
        super().__init__(id="command-input")
        self.store = store

    def compose(self) -> ComposeResult:
        yield Input(
            id="cmd-input",
            placeholder="Command: start | pause | resume | stop | help",
        )

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "cmd-input":
            return
        cmd = event.value.strip().lower()
        if not cmd:
            return
        self.post_message(CommandIssued(cmd))
        event.input.value = ""
