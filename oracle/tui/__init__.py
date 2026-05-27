"""ORACLE Swarm Investigation TUI — Terminal user interface for controlling
and observing distributed investigations.

Panels:
- Investigation list
- Current plan
- Running workers
- Evidence feed
- Hypotheses
- Graph/query panel
- Logs/events
- Command input

Usage:
    python -m oracle.tui

Or via the TUI class directly:
    from oracle.tui import OracleTUI
    app = OracleTUI()
    app.run()
"""

from oracle.tui.__main__ import OracleTUI, run_tui

__all__ = ["OracleTUI", "run_tui"]
