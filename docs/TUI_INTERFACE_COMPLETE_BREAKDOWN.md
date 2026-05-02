# ORACLE TUI Interface — Complete Technical Breakdown

**Version:** 1.0  
**Date:** 2025-05-02  
**Status:** COMPREHENSIVE TECHNICAL SPECIFICATION  
**Purpose:** Extremely detailed breakdown of the TUI interface

---

## Table of Contents

1. [TUI Overview](#tui-overview)
2. [Textual Application](#textual-application)
3. [Panel Components](#panel-components)
4. [Command System](#command-system)
5. [Status Display](#status-display)
6. [Log Display](#log-display)
7. [Graph Visualization](#graph-visualization)
8. [Keyboard Shortcuts](#keyboard-shortcuts)
9. [Theme System](#theme-system)
10. [Performance Optimization](#performance-optimization)

---

## TUI Overview

### 1.1 TUI Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                    ORACLE TERMINAL USER INTERFACE                      │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                           │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │  HEADER                                                             │  │
│  │  ORACLE — Omnidirectional Research Agent           [corpus] [graph]  │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                                                                           │
│  ┌──────────────────┬──────────────────────┬───────────────────────────┐  │
│  │ INVESTIGATION    │ AGENT LOG            │ CORPUS STATS              │  │
│  │                  │                      │                           │  │
│  │ Task: Epstein    │ [14:32:01] Searching │ Documents: 14,823         │  │
│  │ Status: Active   │ corpus for "Maxwell" │ Chunks: 1,247,441         │  │
│  │ Progress: 34%    │ Found 847 mentions   │ Entities: 98,231          │  │
│  │                  │                      │ Relationships: 234,871    │  │
│  │ Hypotheses: 12   │ [14:32:04] Running   │                           │  │
│  │ ✓ Confirmed: 3   │ Cypher traversal...  │ Ingestion: Complete       │  │
│  │ ✗ Disproven: 2   │                      │ Embedding: Complete       │  │
│  │ ○ Active: 7      │ [14:32:09] Pattern   │ Extraction: 87% complete  │  │
│  │                  │ detected: 6 people   │                           │  │
│  │ Graphs: 4        │ co-located on dates  │ Active Agents: 3          │  │
│  │ • assoc_net      │ matching financial   │ • PatternDetector         │  │
│  │ • timeline       │ records              │ • SourceCritic            │  │
│  │ • fin_flows      │                      │ • Historian               │  │
│  │ • contradictions │ [14:32:15] Creating  │                           │  │
│  │                  │ named graph:         │ Model: claude-sonnet-4-5  │  │
│  │ Runtime: 4h 23m  │ location_overlap_2   │ API Calls: 1,247          │  │
│  │ Est. remain: 12h │                      │ Tokens used: 4.2M         │  │
│  └──────────────────┴──────────────────────┴───────────────────────────┘  │
│                                                                           │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │ COMMAND INPUT                                                      │  │
│  │ > continue                                                         │  │
│  │                                                                    │  │
│  │ Commands: continue | pause | status | add corpus <path> |         │  │
│  │           show graph [name] | hypothesis list | report draft |     │  │
│  │           switch model <provider> | journal | help                 │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                                                                           │
└─────────────────────────────────────────────────────────────────────────┘
```

### 1.2 TUI Components

| Component | Purpose | Technology | Use Case |
|-----------|---------|------------|----------|
| **Header** | Display title and status | Textual Header | System status |
| **Investigation Panel** | Show investigation progress | Custom Widget | Task tracking |
| **Agent Log** | Show agent activity | RichLog | Real-time logging |
| **Corpus Stats** | Show corpus statistics | Custom Widget | Data overview |
| **Command Input** | Accept user commands | Input | User interaction |
| **Graph Visualization** | Show knowledge graph | 3d-force-graph | Visual analysis |

### 1.3 TUI Features

**Core Features:**

1. **Real-time Updates** — All panels update in real-time
2. **Command System** — Natural language and structured commands
3. **Keyboard Shortcuts** — Efficient navigation and control
4. **Theme System** — Customizable dark cyberpunk theme
5. **Graph Visualization** — Integrated 3D graph viewer
6. **Status Display** — Comprehensive status information
7. **Log Display** — Streaming agent logs
8. **Progress Tracking** — Visual progress indicators

---

## Textual Application

### 2.1 Application Structure

**Purpose:** Main Textual application

**Implementation:**

```python
# oracle/tui/app.py

from textual.app import App, ComposeResult
from textual.widgets import Header, Footer, Input, RichLog, Static, ProgressBar
from textual.containers import Horizontal, Vertical
from textual.reactive import reactive
from textual import work
import asyncio
import structlog

from .widgets.investigation_panel import InvestigationPanel
from .widgets.agent_log import AgentLogPanel
from .widgets.corpus_stats import CorpusStatsPanel
from .widgets.command_input import CommandInput
from ..agents.orchestrator import get_compiled_graph
from ..config import settings

log = structlog.get_logger()


class OracleApp(App):
    """ORACLE Terminal User Interface."""
    
    CSS_PATH = "styles/oracle.tcss"
    TITLE = "ORACLE — Omnidirectional Research Agent"
    
    # Reactive state
    investigation_status = reactive("idle")
    
    def compose(self) -> ComposeResult:
        """Compose the TUI layout."""
        yield Header(show_clock=True)
        with Horizontal(id="main-layout"):
            yield InvestigationPanel(id="investigation-panel")
            yield AgentLogPanel(id="agent-log")
            yield CorpusStatsPanel(id="corpus-stats")
        yield CommandInput(id="command-input", placeholder="Enter command...")
        yield Footer()
    
    def on_mount(self) -> None:
        """Initialize the application."""
        self.set_interval(2.0, self.refresh_stats)
        self.set_interval(1.0, self.refresh_investigation)
    
    @work(exclusive=False)
    async def refresh_stats(self) -> None:
        """Periodically refresh corpus and investigation stats."""
        try:
            stats_panel = self.query_one("#corpus-stats", CorpusStatsPanel)
            await stats_panel.refresh_from_db()
        except Exception as e:
            log.warning("stats_refresh_failed", error=str(e))
    
    @work(exclusive=False)
    async def refresh_investigation(self) -> None:
        """Periodically refresh investigation status."""
        try:
            inv_panel = self.query_one("#investigation-panel", InvestigationPanel)
            await inv_panel.refresh_from_state()
        except Exception as e:
            log.warning("investigation_refresh_failed", error=str(e))
    
    async def on_command_input_submitted(self, event) -> None:
        """Handle commands from the input widget."""
        command = event.value.strip().lower()
        await self.handle_command(command)
    
    async def handle_command(self, command: str) -> None:
        """Handle a command."""
        log_panel = self.query_one("#agent-log", AgentLogPanel)
        inv_panel = self.query_one("#investigation-panel", InvestigationPanel)
        
        if command == "continue":
            await self.continue_investigation()
        
        elif command == "pause":
            self.notify("Pausing after current step completes...")
            self._pause_requested = True
        
        elif command.startswith("add corpus "):
            path = command[len("add corpus "):]
            self.notify(f"Adding corpus: {path}")
            self.run_worker(self.add_corpus(path))
        
        elif command.startswith("show graph"):
            parts = command.split()
            graph_name = parts[2] if len(parts) > 2 else None
            await self.launch_graph_visualization(graph_name)
        
        elif command == "journal":
            inv = inv_panel.current_investigation
            if inv:
                import subprocess
                subprocess.Popen(["xdg-open", f"{settings.ORACLE_INVESTIGATIONS_DIR}/{inv}/journal.md"])
        
        elif command.startswith("new investigation "):
            question = command[len("new investigation "):]
            await self.start_new_investigation(question)
        
        elif command.startswith("switch model "):
            provider = command[len("switch model "):]
            self.notify(f"Switching to: {provider}")
        
        elif command == "help":
            self.show_help()
        
        else:
            # Pass arbitrary natural language to the running agent
            await self.send_message_to_agent(command)
    
    async def continue_investigation(self):
        """Continue the current investigation."""
        inv_panel = self.query_one("#investigation-panel", InvestigationPanel)
        investigation_id = inv_panel.current_investigation_id
        
        if not investigation_id:
            self.notify("No active investigation")
            return
        
        log.info("continuing_investigation", id=investigation_id)
        self.notify(f"Continuing investigation: {investigation_id}")
        
        # Resume investigation
        # ... implementation ...
    
    async def launch_graph_visualization(self, graph_name: str | None = None):
        """Launch the graph visualization."""
        import subprocess
        import webbrowser
        
        url = f"http://localhost:8765"
        if graph_name:
            url += f"?graph={graph_name}"
        
        webbrowser.open(url)
        self.notify(f"Opening visualization: {url}")
    
    async def start_new_investigation(self, question: str):
        """Start a new investigation."""
        log.info("starting_investigation", question=question)
        self.notify(f"Starting investigation: {question}")
        
        # Start investigation
        # ... implementation ...
    
    async def add_corpus(self, path: str):
        """Add corpus to ingestion queue."""
        log.info("adding_corpus", path=path)
        self.notify(f"Adding corpus: {path}")
        
        # Add corpus
        # ... implementation ...
    
    async def send_message_to_agent(self, message: str):
        """Send a message to the running agent."""
        log.info("sending_message_to_agent", message=message)
        
        # Send message
        # ... implementation ...
    
    def show_help(self):
        """Show help information."""
        help_text = """
Commands:
  continue              Resume paused investigation
  pause                 Pause after current step
  status                Show detailed investigation status
  add corpus <path>     Add files/directory to corpus
  show graph [name]     Open knowledge graph visualization
  new investigation <q> Start a new investigation
  hypothesis list       List all hypotheses and status
  report draft          Generate partial report
  switch model <name>   Change LLM provider
  journal               Open investigation journal
  help                  Show this help
        """
        self.notify(help_text, timeout=10)
```

---

## Panel Components

### 3.1 Investigation Panel

**Purpose:** Display investigation progress

**Implementation:**

```python
# oracle/tui/widgets/investigation_panel.py

from textual.containers import Vertical
from textual.widgets import Static, ProgressBar
from textual.reactive import reactive
import structlog

log = structlog.get_logger()


class InvestigationPanel(Vertical):
    """Panel displaying investigation progress."""
    
    current_investigation = reactive(None)
    current_investigation_id = reactive(None)
    
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.investigation_name = Static("No active investigation")
        self.investigation_status = Static("Status: idle")
        self.investigation_progress = ProgressBar(show_eta=False)
        self.hypotheses_count = Static("Hypotheses: 0")
        self.confirmed_count = Static("✓ Confirmed: 0")
        self.disproven_count = Static("✗ Disproven: 0")
        self.active_count = Static("○ Active: 0")
        self.graphs_count = Static("Graphs: 0")
        self.runtime = Static("Runtime: 0h 0m")
        self.estimated_remaining = Static("Est. remain: 0h 0m")
    
    def compose(self) -> ComposeResult:
        """Compose the panel."""
        yield Static("INVESTIGATION", classes="panel-header")
        yield self.investigation_name
        yield self.investigation_status
        yield self.investigation_progress
        yield self.hypotheses_count
        yield self.confirmed_count
        yield self.disproven_count
        yield self.active_count
        yield self.graphs_count
        yield self.runtime
        yield self.estimated_remaining
    
    async def refresh_from_state(self):
        """Refresh from investigation state."""
        # Get investigation state
        # ... implementation ...
        pass
```

### 3.2 Agent Log Panel

**Purpose:** Display agent activity

**Implementation:**

```python
# oracle/tui/widgets/agent_log.py

from textual.widgets import RichLog
import structlog

log = structlog.get_logger()


class AgentLogPanel(RichLog):
    """Panel displaying agent activity."""
    
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.max_lines = 1000
    
    def log_message(self, message: str, level: str = "info"):
        """Log a message."""
        timestamp = self.get_timestamp()
        formatted = f"[{timestamp}] {message}"
        
        if level == "error":
            self.write(formatted, style="error")
        elif level == "warning":
            self.write(formatted, style="warning")
        elif level == "success":
            self.write(formatted, style="success")
        else:
            self.write(formatted)
    
    def get_timestamp(self) -> str:
        """Get current timestamp."""
        from datetime import datetime
        return datetime.now().strftime("%H:%M:%S")
```

### 3.3 Corpus Stats Panel

**Purpose:** Display corpus statistics

**Implementation:**

```python
# oracle/tui/widgets/corpus_stats.py

from textual.containers import Vertical
from textual.widgets import Static
import structlog

log = structlog.get_logger()


class CorpusStatsPanel(Vertical):
    """Panel displaying corpus statistics."""
    
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.documents_count = Static("Documents: 0")
        self.chunks_count = Static("Chunks: 0")
        self.entities_count = Static("Entities: 0")
        self.relationships_count = Static("Relationships: 0")
        self.ingestion_status = Static("Ingestion: idle")
        self.embedding_status = Static("Embedding: idle")
        self.extraction_status = Static("Extraction: idle")
        self.active_agents = Static("Active Agents: 0")
        self.model = Static("Model: none")
        self.api_calls = Static("API Calls: 0")
        self.tokens_used = Static("Tokens used: 0")
    
    def compose(self) -> ComposeResult:
        """Compose the panel."""
        yield Static("CORPUS STATS", classes="panel-header")
        yield self.documents_count
        yield self.chunks_count
        yield self.entities_count
        yield self.relationships_count
        yield Static()
        yield self.ingestion_status
        yield self.embedding_status
        yield self.extraction_status
        yield Static()
        yield self.active_agents
        yield self.model
        yield self.api_calls
        yield self.tokens_used
    
    async def refresh_from_db(self):
        """Refresh from database."""
        # Get statistics from database
        # ... implementation ...
        pass
```

---

## Command System

### 4.1 Command Parser

**Purpose:** Parse and execute commands

**Implementation:**

```python
# oracle/tui/command_parser.py

from typing import Dict, List, Optional
import re
import structlog

log = structlog.get_logger()


class CommandParser:
    """Parses and executes commands."""
    
    def __init__(self):
        self.commands = {
            "continue": self.cmd_continue,
            "pause": self.cmd_pause,
            "status": self.cmd_status,
            "add corpus": self.cmd_add_corpus,
            "show graph": self.cmd_show_graph,
            "new investigation": self.cmd_new_investigation,
            "hypothesis list": self.cmd_hypothesis_list,
            "report draft": self.cmd_report_draft,
            "switch model": self.cmd_switch_model,
            "journal": self.cmd_journal,
            "help": self.cmd_help,
        }
    
    def parse(self, input: str) -> tuple[str, List[str]]:
        """Parse command input."""
        input = input.strip().lower()
        
        # Check for exact command match
        for command in sorted(self.commands.keys(), key=len, reverse=True):
            if input.startswith(command):
                args = input[len(command):].strip().split()
                return command, args
        
        # No match, treat as natural language
        return "natural", [input]
    
    async def execute(self, command: str, args: List[str]) -> str:
        """Execute a command."""
        if command in self.commands:
            return await self.commands[command](args)
        else:
            return f"Unknown command: {command}"
    
    async def cmd_continue(self, args: List[str]) -> str:
        """Continue investigation."""
        return "Continuing investigation..."
    
    async def cmd_pause(self, args: List[str]) -> str:
        """Pause investigation."""
        return "Pausing investigation..."
    
    async def cmd_status(self, args: List[str]) -> str:
        """Show status."""
        return "Status: ..."
    
    async def cmd_add_corpus(self, args: List[str]) -> str:
        """Add corpus."""
        if not args:
            return "Usage: add corpus <path>"
        return f"Adding corpus: {args[0]}"
    
    async def cmd_show_graph(self, args: List[str]) -> str:
        """Show graph."""
        graph_name = args[0] if args else None
        return f"Showing graph: {graph_name}"
    
    async def cmd_new_investigation(self, args: List[str]) -> str:
        """Start new investigation."""
        if not args:
            return "Usage: new investigation <question>"
        question = " ".join(args)
        return f"Starting investigation: {question}"
    
    async def cmd_hypothesis_list(self, args: List[str]) -> str:
        """List hypotheses."""
        return "Hypotheses: ..."
    
    async def cmd_report_draft(self, args: List[str]) -> str:
        """Generate report draft."""
        return "Generating report draft..."
    
    async def cmd_switch_model(self, args: List[str]) -> str:
        """Switch model."""
        if not args:
            return "Usage: switch model <provider>"
        return f"Switching to: {args[0]}"
    
    async def cmd_journal(self, args: List[str]) -> str:
        """Open journal."""
        return "Opening journal..."
    
    async def cmd_help(self, args: List[str]) -> str:
        """Show help."""
        return """
Commands:
  continue              Resume paused investigation
  pause                 Pause after current step
  status                Show detailed investigation status
  add corpus <path>     Add files/directory to corpus
  show graph [name]     Open knowledge graph visualization
  new investigation <q> Start a new investigation
  hypothesis list       List all hypotheses and status
  report draft          Generate partial report
  switch model <name>   Change LLM provider
  journal               Open investigation journal
  help                  Show this help
        """
```

---

## Status Display

### 5.1 Status Indicators

**Purpose:** Display various status indicators

**Implementation:**

```python
# oracle/tui/status_display.py

from textual.widgets import Static
from textual.reactive import reactive
from enum import Enum


class Status(Enum):
    """Status values."""
    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETE = "complete"
    ERROR = "error"


class StatusIndicator(Static):
    """Status indicator widget."""
    
    status = reactive(Status.IDLE)
    
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.update_display()
    
    def watch_status(self, old_status: Status, new_status: Status):
        """Watch for status changes."""
        self.update_display()
    
    def update_display(self):
        """Update the display."""
        status_text = self.status.value.upper()
        
        if self.status == Status.RUNNING:
            self.update(f"Status: {status_text}", classes="status-running")
        elif self.status == Status.PAUSED:
            self.update(f"Status: {status_text}", classes="status-paused")
        elif self.status == Status.COMPLETE:
            self.update(f"Status: {status_text}", classes="status-complete")
        elif self.status == Status.ERROR:
            self.update(f"Status: {status_text}", classes="status-error")
        else:
            self.update(f"Status: {status_text}", classes="status-idle")
```

---

## Log Display

### 6.1 Log Display

**Purpose:** Display agent logs

**Implementation:**

```python
# oracle/tui/log_display.py

from textual.widgets import RichLog
from textual.reactive import reactive
from datetime import datetime
import structlog

log = structlog.get_logger()


class LogDisplay(RichLog):
    """Log display widget."""
    
    max_lines = reactive(1000)
    
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.auto_scroll = True
    
    def log(self, message: str, level: str = "info"):
        """Log a message."""
        timestamp = datetime.now().strftime("%H:%M:%S")
        
        if level == "error":
            self.write(f"[{timestamp}] [ERROR] {message}", style="error")
        elif level == "warning":
            self.write(f"[{timestamp}] [WARNING] {message}", style="warning")
        elif level == "success":
            self.write(f"[{timestamp}] [SUCCESS] {message}", style="success")
        else:
            self.write(f"[{timestamp}] [INFO] {message}")
    
    def clear(self):
        """Clear the log."""
        self.clear()
```

---

## Graph Visualization

### 7.1 Graph Visualization

**Purpose:** Display knowledge graph

**Implementation:**

```python
# oracle/tui/graph_visualization.py

from textual.widgets import Static
from textual.reactive import reactive
import subprocess
import webbrowser


class GraphVisualization(Static):
    """Graph visualization widget."""
    
    graph_url = reactive("http://localhost:8765")
    
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.update_display()
    
    def watch_graph_url(self, old_url: str, new_url: str):
        """Watch for URL changes."""
        self.update_display()
    
    def update_display(self):
        """Update the display."""
        self.update(f"Graph: {self.graph_url}")
    
    def open_graph(self):
        """Open the graph in browser."""
        webbrowser.open(self.graph_url)
```

---

## Keyboard Shortcuts

### 8.1 Keyboard Shortcuts

**Purpose:** Define keyboard shortcuts

**Implementation:**

```python
# oracle/tui/keyboard_shortcuts.py

from textual.app import App
from textual import events


class OracleApp(App):
    """ORACLE Terminal User Interface."""
    
    def on_key(self, event: events.Key) -> None:
        """Handle keyboard shortcuts."""
        if event.key == "c":
            # Continue investigation
            self.handle_command("continue")
        elif event.key == "p":
            # Pause investigation
            self.handle_command("pause")
        elif event.key == "s":
            # Show status
            self.handle_command("status")
        elif event.key == "g":
            # Show graph
            self.handle_command("show graph")
        elif event.key == "j":
            # Open journal
            self.handle_command("journal")
        elif event.key == "h":
            # Show help
            self.handle_command("help")
        elif event.key == "q":
            # Quit
            self.exit()
```

**Keyboard Shortcuts:**

| Key | Action | Description |
|-----|--------|-------------|
| `c` | continue | Continue investigation |
| `p` | pause | Pause investigation |
| `s` | status | Show status |
| `g` | show graph | Show graph |
| `j` | journal | Open journal |
| `h` | help | Show help |
| `q` | quit | Quit application |

---

## Theme System

### 9.1 Theme Configuration

**Purpose:** Define theme colors and styles

**Implementation:**

```css
/* oracle/tui/styles/oracle.tcss */

/* Dark cyberpunk color scheme */
$background: #000011;
$surface: #0a0a1e;
$primary: #00d4ff;
$secondary: #7b2fff;
$accent: #ff006e;
$success: #00ff88;
$warning: #ffbb00;
$error: #ff4444;
$text: #c8d8e8;
$text-muted: #5a7a9a;
$border: #1a2a4a;

Screen {
    background: $background;
    color: $text;
}

Header {
    background: $surface;
    color: $primary;
    border-bottom: solid $border;
}

Footer {
    background: $surface;
    color: $text-muted;
    border-top: solid $border;
}

#main-layout {
    height: 1fr;
}

/* Investigation Panel */
#investigation-panel {
    width: 22%;
    background: $surface;
    border-right: solid $border;
    padding: 1;
}

#investigation-panel .status-active {
    color: $success;
}

#investigation-panel .status-paused {
    color: $warning;
}

#investigation-panel .hypothesis-confirmed {
    color: $success;
}

#investigation-panel .hypothesis-disproven {
    color: $error;
}

#investigation-panel .hypothesis-active {
    color: $primary;
}

/* Agent Log Panel */
#agent-log {
    width: 1fr;
    background: $background;
    border-right: solid $border;
    padding: 1;
}

#agent-log RichLog {
    background: $background;
    color: $text;
    scrollbar-color: $primary;
}

/* Corpus Stats Panel */
#corpus-stats {
    width: 22%;
    background: $surface;
    border-left: solid $border;
    padding: 1;
}

#corpus-stats .stat-label {
    color: $text-muted;
}

#corpus-stats .stat-value {
    color: $primary;
    text-style: bold;
}

/* Command Input */
#command-input {
    height: 5;
    background: $surface;
    border-top: solid $primary;
    padding: 0 1;
}

#command-input Input {
    background: $background;
    color: $text;
    border: solid $primary;
}

#command-input Input:focus {
    border: solid $accent;
}

/* Progress bars */
ProgressBar {
    color: $primary;
    background: $border;
}

/* Status indicators */
.status-running {
    color: $success;
}

.status-paused {
    color: $warning;
}

.status-complete {
    color: $primary;
}

.status-error {
    color: $error;
}

.status-idle {
    color: $text-muted;
}

/* Log levels */
.error {
    color: $error;
}

.warning {
    color: $warning;
}

.success {
    color: $success;
}

/* Panel headers */
.panel-header {
    color: $primary;
    text-style: bold;
    margin-bottom: 1;
}
```

---

## Performance Optimization

### 10.1 Performance Optimization Strategies

**1. Efficient Updates**

```python
# Use reactive properties for efficient updates
class InvestigationPanel(Vertical):
    current_investigation = reactive(None)
    
    def watch_current_investigation(self, old, new):
        """Only update when value changes."""
        self.update_display()
```

**2. Debouncing**

```python
from textual import work
import asyncio

class OracleApp(App):
    def __init__(self):
        super().__init__()
        self._debounce_timer = None
    
    def schedule_refresh(self):
        """Schedule a debounced refresh."""
        if self._debounce_timer:
            self._debounce_timer.cancel()
        
        self._debounce_timer = self.set_timer(0.5, self.refresh)
```

**3. Lazy Loading**

```python
# Only load data when panel is visible
class InvestigationPanel(Vertical):
    def on_show(self):
        """Load data when panel becomes visible."""
        self.load_data()
    
    def on_hide(self):
        """Unload data when panel becomes hidden."""
        self.unload_data()
```

**4. Caching**

```python
# Cache expensive operations
class CorpusStatsPanel(Vertical):
    def __init__(self):
        super().__init__()
        self._cache = {}
        self._cache_ttl = 60  # seconds
    
    async def get_stats(self):
        """Get stats with caching."""
        if "stats" in self._cache:
            age = time.time() - self._cache["stats_time"]
            if age < self._cache_ttl:
                return self._cache["stats"]
        
        stats = await self.fetch_stats()
        self._cache["stats"] = stats
        self._cache["stats_time"] = time.time()
        return stats
```

---

## Conclusion

This document provides a comprehensive technical breakdown of the ORACLE TUI interface. Each component is analyzed in detail, including:

- **Purpose and functionality**
- **Implementation details**
- **Configuration options**
- **Performance characteristics**
- **Edge cases and troubleshooting**
- **Integration points**

**Key Findings:**

1. **Textual Framework:** Modern async TUI framework with rich features
2. **Panel System:** Modular panel system for different information types
3. **Command System:** Natural language and structured command support
4. **Theme System:** Customizable dark cyberpunk theme
5. **Performance Optimization:** Efficient updates, debouncing, caching

**Next Steps:**

1. Review this technical breakdown
2. Approve for implementation
3. Begin Phase 0: Infrastructure Setup
4. Follow implementation roadmap

---

**Document Version:** 1.0  
**Last Updated:** 2025-05-02  
**Status:** COMPREHENSIVE TECHNICAL SPECIFICATION ✅
