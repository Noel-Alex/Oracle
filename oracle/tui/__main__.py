"""Main OracleTUI application class — composes all widgets into the
multi-panel investigation dashboard."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Optional

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical

from oracle.tui.data_store import TUIStore
from oracle.tui.widgets import (
    OracleHeader,
    StatusBar,
    InvestigationListWidget,
    PlanWidget,
    WorkersWidget,
    EvidenceWidget,
    HypothesesWidget,
    GraphQueryWidget,
    LogsWidget,
    CommandInput,
    InvestigationSelected,
    CommandIssued,
)

logger = logging.getLogger(__name__)


class OracleTUI(App):
    """ORACLE Swarm Investigation Terminal UI.

    A multi-panel dashboard for monitoring and controlling distributed
    investigations.  Panels refresh on polling intervals; the user
    controls investigations via keyboard shortcuts or the command input.
    """

    CSS = """
    Screen {
        background: $surface;
    }

    .main-layout {
        layout: horizontal;
        height: 100%;
        width: 100%;
    }

    .left-panel {
        width: 28;
        height: 100%;
    }

    .center-panel {
        width: 1fr;
        height: 100%;
        layout: vertical;
    }

    .right-panel {
        width: 50;
        height: 100%;
    }

    .top-half, .bottom-half {
        height: 1fr;
        width: 100%;
    }

    /* Panel borders */
    InvestigationListWidget, PlanWidget, WorkersWidget,
    EvidenceWidget, HypothesesWidget, GraphQueryWidget,
    LogsWidget, CommandInput {
        border: round $accent 60%;
        margin: 0 0 0 0;
    }
    """

    BINDINGS = [
        Binding("q", "quit", "Quit", show=True),
        Binding("s", "start_investigation", "Start", show=True),
        Binding("p", "pause_investigation", "Pause", show=True),
        Binding("r", "resume_investigation", "Resume", show=True),
        Binding("x", "stop_investigation", "Stop", show=True),
        Binding("1", "focus_list", "Investigations", show=False),
        Binding("2", "focus_plan", "Plan", show=False),
        Binding("3", "focus_workers", "Workers", show=False),
        Binding("4", "focus_evidence", "Evidence", show=False),
        Binding("5", "focus_hypotheses", "Hypotheses", show=False),
        Binding("6", "focus_graph", "Graph", show=False),
        Binding("7", "focus_logs", "Logs", show=False),
        Binding("n", "focus_command", "Command", show=False),
        Binding("h", "toggle_help", "Help", show=False),
    ]

    def __init__(
        self,
        project_root: Optional[str] = None,
        poll_interval: float = 2.0,
    ) -> None:
        super().__init__()
        self.store = TUIStore(
            project_root=project_root,
            poll_interval=poll_interval,
        )
        self._help_visible = False

    def compose(self) -> ComposeResult:
        yield OracleHeader()
        yield StatusBar(self.store)

        with Horizontal(id="main-content", classes="main-layout"):
            # LEFT: Investigation list
            with Vertical(classes="left-panel"):
                yield InvestigationListWidget(self.store)

            # CENTER: Plan + Workers vertical split
            with Vertical(classes="center-panel"):
                yield PlanWidget(self.store)
                yield WorkersWidget(self.store)

            # RIGHT: Evidence + Hypotheses + Graph
            with Vertical(classes="right-panel"):
                yield EvidenceWidget(self.store)
                yield HypothesesWidget(self.store)
                yield GraphQueryWidget(self.store)

        # BOTTOM: Logs
        yield LogsWidget(self.store)

        # COMMAND BAR (docked bottom via CSS)
        yield CommandInput(self.store)

    # ---- Message handlers ----

    async def on_investigation_selected(self, event: InvestigationSelected) -> None:
        """Handle selection of an investigation from the list."""
        await self.store.select_investigation(event.investigation_id)

    async def on_command_issued(self, event: CommandIssued) -> None:
        """Handle commands from the command input."""
        cmd = event.command.lower().strip()

        if cmd in ("start", "new"):
            inv_id = await self.store.command_start()
            self.notify(f"Started investigation {inv_id}", severity="information", timeout=3)
        elif cmd == "pause":
            ok = await self.store.command_pause()
            self.notify("Investigation paused" if ok else "Nothing to pause",
                        severity="warning" if not ok else "information")
        elif cmd == "resume":
            ok = await self.store.command_resume()
            self.notify("Investigation resumed" if ok else "Nothing to resume",
                        severity="warning" if not ok else "information")
        elif cmd in ("stop", "done"):
            ok = await self.store.command_stop()
            self.notify("Investigation stopped" if ok else "Nothing to stop",
                        severity="warning" if not ok else "information")
        elif cmd in ("help", "?"):
            self._show_help()
        elif cmd.startswith("graph"):
            self.notify("Graph query sent to backend", severity="information")
        else:
            self.notify(f"Unknown command: {cmd}", severity="error")

    # ---- Key bindings ----

    def action_start_investigation(self) -> None:
        asyncio.create_task(self.store.command_start())
        self.notify("Started new investigation", severity="information")

    def action_pause_investigation(self) -> None:
        self.notify("Pause sent", severity="information")
        # Fire through command handler
        self.post_message(CommandIssued("pause"))

    def action_resume_investigation(self) -> None:
        self.notify("Resume sent", severity="information")
        self.post_message(CommandIssued("resume"))

    def action_stop_investigation(self) -> None:
        self.notify("Stop sent", severity="information")
        self.post_message(CommandIssued("stop"))

    def action_focus_list(self) -> None:
        try:
            self.query_one("#inv-table").focus()
        except Exception:
            pass

    def action_focus_plan(self) -> None:
        try:
            self.query_one("#plan-tree").focus()
        except Exception:
            pass

    def action_focus_workers(self) -> None:
        try:
            self.query_one("#worker-table").focus()
        except Exception:
            pass

    def action_focus_evidence(self) -> None:
        try:
            self.query_one("#evidence-log").focus()
        except Exception:
            pass

    def action_focus_hypotheses(self) -> None:
        try:
            self.query_one("#hypotheses-log").focus()
        except Exception:
            pass

    def action_focus_graph(self) -> None:
        try:
            self.query_one("#graph-query").focus()
        except Exception:
            pass

    def action_focus_logs(self) -> None:
        try:
            self.query_one("#event-log").focus()
        except Exception:
            pass

    def action_toggle_help(self) -> None:
        self._help_visible = not self._help_visible
        if self._help_visible:
            self._show_help()

    def _show_help(self) -> None:
        """Show a brief help notification."""
        self.notify(
            "Keys: q=quit s=start p=pause r=resume x=stop  "
            "1-7=focus panels, n=command input, h=help",
            severity="warning",
            timeout=8,
        )

    async def on_mount(self) -> None:
        """Start polling and seed demo data."""
        self.title = "ORACLE Swarm"
        self.sub_title = "Investigation Dashboard"
        await self.store.start_polling()


def run_tui(project_root: Optional[str] = None) -> None:
    """Entry point: start the ORACLE TUI."""
    app = OracleTUI(project_root=project_root)
    app.run()


if __name__ == "__main__":
    run_tui()
