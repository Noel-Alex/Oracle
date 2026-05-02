# ORACLE Hermes Integration — Complete Technical Breakdown

**Version:** 1.0  
**Date:** 2025-05-02  
**Status:** COMPREHENSIVE TECHNICAL SPECIFICATION  
**Purpose:** Extremely detailed breakdown of Hermes integration

---

## Table of Contents

1. [Hermes Integration Overview](#hermes-integration-overview)
2. [Integration Architecture](#integration-architecture)
3. [ACP Communication](#acp-communication)
4. [CLI Interface](#cli-interface)
5. [Memory Integration](#memory-integration)
6. [Skill Integration](#skill-integration)
7. [Configuration Management](#configuration-management)
8. [Error Handling](#error-handling)
9. [Testing Strategy](#testing-strategy)
10. [Deployment Guide](#deployment-guide)

---

## Hermes Integration Overview

### 1.1 Integration Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                    ORACLE HERMES INTEGRATION                             │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                           │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    USER INTERFACE LAYER                            │  │
│  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐          │  │
│  │  │   Hermes     │  │   ORACLE     │  │   ORACLE     │          │  │
│  │  │   TUI        │  │   TUI        │  │   CLI        │          │  │
│  │  └──────────────┘  └──────────────┘  └──────────────┘          │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                              │                                          │
│                              ▼                                          │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    ACP COMMUNICATION LAYER                        │  │
│  │  ┌──────────────────────────────────────────────────────────────┐ │  │
│  │  │  Agent Communication Protocol (ACP)                         │ │  │
│  │  │  - JSON-RPC over STDIO                                       │ │  │
│  │  │  - Bidirectional communication                                │ │  │
│  │  │  - Tool invocation                                           │ │  │
│  │  │  - Result streaming                                         │ │  │
│  │  └──────────────────────────────────────────────────────────────┘ │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                              │                                          │
│                              ▼                                          │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    ORACLE CORE LAYER                              │  │
│  │  ┌──────────────────────────────────────────────────────────────┐ │  │
│  │  │  ORACLE Services                                             │ │  │
│  │  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐     │ │  │
│  │  │  │  Ingestion   │  │  Research    │  │  Report      │     │ │  │
│  │  │  │  Pipeline    │  │  Agent      │  │  Generation  │     │ │  │
│  │  │  └──────────────┘  └──────────────┘  └──────────────┘     │ │  │
│  │  └──────────────────────────────────────────────────────────────┘ │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                              │                                          │
│                              ▼                                          │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    HERMES MEMORY LAYER                            │  │
│  │  ┌──────────────────────────────────────────────────────────────┐ │  │
│  │  │  Hermes Memory                                              │ │  │
│  │  │  - Investigation IDs                                         │ │  │
│  │  │  - Investigation names                                      │ │  │
│  │  │  - User preferences                                        │ │  │
│  │  │  - Configuration settings                                   │ │  │
│  │  └──────────────────────────────────────────────────────────────┘ │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                              │                                          │
│                              ▼                                          │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    HERMES SKILL LAYER                             │  │
│  │  ┌──────────────────────────────────────────────────────────────┐ │  │
│  │  │  ORACLE Skill                                                │ │  │
│  │  │  - CLI commands                                              │ │  │
│  │  │  - Usage instructions                                       │ │  │
│  │  │  - Troubleshooting guide                                    │ │  │
│  │  └──────────────────────────────────────────────────────────────┘ │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                                                                           │
└─────────────────────────────────────────────────────────────────────────┘
```

### 1.2 Integration Components

| Component | Purpose | Technology | Use Case |
|-----------|---------|------------|----------|
| **ACP Communication** | Communicate with Hermes | ACP (JSON-RPC) | Tool invocation |
| **CLI Interface** | Command-line interface | Typer | User interaction |
| **Memory Integration** | Store investigation IDs | Hermes Memory | State persistence |
| **Skill Integration** | ORACLE skill for Hermes | Hermes Skill | Usage documentation |
| **Configuration Management** | Manage configuration | YAML | Settings management |

### 1.3 Integration Features

**Core Features:**

1. **ACP Communication** — Bidirectional communication via ACP
2. **CLI Interface** — Command-line interface for Hermes
3. **Memory Integration** — Store investigation IDs in Hermes memory
4. **Skill Integration** — ORACLE skill for Hermes
5. **Configuration Management** — Manage configuration via YAML
6. **Error Handling** — Graceful error handling and recovery
7. **Testing Strategy** — Comprehensive testing approach
8. **Deployment Guide** — Step-by-step deployment instructions

---

## Integration Architecture

### 2.1 Integration Architecture

**Purpose:** Define integration architecture

**Implementation:**

```python
# oracle/hermes/integration.py

from typing import Dict, List, Optional
import structlog

log = structlog.get_logger()


class HermesIntegration:
    """Manages integration with Hermes."""
    
    def __init__(self):
        self.acp_client = None
        self.memory_client = None
        self.skill_client = None
        self.config = {}
    
    async def initialize(self):
        """Initialize Hermes integration."""
        log.info("hermes_integration_initialize")
        
        # Initialize ACP client
        self.acp_client = ACPClient()
        
        # Initialize memory client
        self.memory_client = MemoryClient()
        
        # Load configuration
        self.config = self._load_config()
        
        log.info("hermes_integration_initialized")
    
    def _load_config(self) -> Dict:
        """Load configuration from file."""
        import yaml
        
        config_path = "/oracle/config/hermeses_integration.yaml"
        
        try:
            with open(config_path, 'r') as f:
                config = yaml.safe_load(f)
            return config
        except Exception as e:
            log.warning("config_load_failed", error=str(e))
            return {}
    
    async def handle_acp_request(self, request: Dict) -> Dict:
        """Handle ACP request from Hermes."""
        log.info("acp_request_received", request=request)
        
        # Parse request
        method = request.get("method")
        params = request.get("params", {})
        
        # Route to appropriate handler
        if method == "start_investigation":
            return await self._start_investigation(params)
        elif method == "continue_investigation":
            return await self._continue_investigation(params)
        elif method == "add_corpus":
            return await self._add_corpus(params)
        elif method == "get_status":
            return await self._get_status(params)
        elif method == "show_graph":
            return await self._show_graph(params)
        elif method == "generate_report":
            return await self._generate_report(params)
        else:
            return {
                "error": f"Unknown method: {method}"
            }
    
    async def _start_investigation(self, params: Dict) -> Dict:
        """Start a new investigation."""
        question = params.get("question")
        model = params.get("model", "claude")
        name = params.get("name")
        
        log.info("starting_investigation", question=question, model=model)
        
        # Start investigation
        investigation_id = await self._oracle_start_investigation(
            question=question,
            model=model,
            name=name
        )
        
        # Store in Hermes memory
        await self.memory_client.store(
            key="oracle_investigations",
            value={
                investigation_id: {
                    "name": name,
                    "question": question,
                    "model": model,
                    "created_at": datetime.now().isoformat()
                }
            }
        )
        
        return {
            "investigation_id": investigation_id,
            "status": "started"
        }
    
    async def _continue_investigation(self, params: Dict) -> Dict:
        """Continue an investigation."""
        investigation_id = params.get("investigation_id")
        steps = params.get("steps", 0)
        
        log.info("continuing_investigation", id=investigation_id, steps=steps)
        
        # Continue investigation
        result = await self._oracle_continue_investigation(
            investigation_id=investigation_id,
            steps=steps
        )
        
        return result
    
    async def _add_corpus(self, params: Dict) -> Dict:
        """Add corpus to ingestion queue."""
        path = params.get("path")
        watch = params.get("watch", False)
        
        log.info("adding_corpus", path=path, watch=watch)
        
        # Add corpus
        result = await self._oracle_add_corpus(
            path=path,
            watch=watch
        )
        
        return result
    
    async def _get_status(self, params: Dict) -> Dict:
        """Get investigation status."""
        investigation_id = params.get("investigation_id")
        summary = params.get("summary", False)
        
        log.info("getting_status", id=investigation_id, summary=summary)
        
        # Get status
        result = await self._oracle_get_status(
            investigation_id=investigation_id,
            summary=summary
        )
        
        return result
    
    async def _show_graph(self, params: Dict) -> Dict:
        """Show graph visualization."""
        investigation_id = params.get("investigation_id")
        graph_name = params.get("graph_name")
        
        log.info("showing_graph", investigation_id=investigation_id, graph_name=graph_name)
        
        # Show graph
        result = await self._oracle_show_graph(
            investigation_id=investigation_id,
            graph_name=graph_name
        )
        
        return result
    
    async def _generate_report(self, params: Dict) -> Dict:
        """Generate investigation report."""
        investigation_id = params.get("investigation_id")
        output = params.get("output")
        
        log.info("generating_report", investigation_id=investigation_id, output=output)
        
        # Generate report
        result = await self._oracle_generate_report(
            investigation_id=investigation_id,
            output=output
        )
        
        return result
    
    async def _oracle_start_investigation(self, question: str, model: str, name: str) -> str:
        """Start investigation via ORACLE."""
        # Call ORACLE to start investigation
        # ... implementation ...
        return "inv_abc123"
    
    async def _oracle_continue_investigation(self, investigation_id: str, steps: int) -> Dict:
        """Continue investigation via ORACLE."""
        # Call ORACLE to continue investigation
        # ... implementation ...
        return {}
    
    async def _oracle_add_corpus(self, path: str, watch: bool) -> Dict:
        """Add corpus via ORACLE."""
        # Call ORACLE to add corpus
        # ... implementation ...
        return {}
    
    async def _oracle_get_status(self, investigation_id: str, summary: bool) -> Dict:
        """Get status via ORACLE."""
        # Call ORACLE to get status
        # ... implementation ...
        return {}
    
    async def _oracle_show_graph(self, investigation_id: str, graph_name: str) -> Dict:
        """Show graph via ORACLE."""
        # Call ORACLE to show graph
        # ... implementation ...
        return {}
    
    async def _oracle_generate_report(self, investigation_id: str, output: str) -> Dict:
        """Generate report via ORACLE."""
        # Call ORACLE to generate report
        # ... implementation ...
        return {}
```

---

## ACP Communication

### 3.1 ACP Client

**Purpose:** Communicate with Hermes via ACP

**Implementation:**

```python
# oracle/hermes/acp_client.py

import asyncio
import json
import sys
import structlog

log = structlog.get_logger()


class ACPClient:
    """ACP client for Hermes communication."""
    
    def __init__(self):
        self.reader = asyncio.StreamReader()
        self.writer = None
    
    async def connect(self):
        """Connect to Hermes via ACP."""
        log.info("acp_connecting")
        
        # ACP uses STDIO for communication
        self.reader = asyncio.StreamReader(sys.stdin)
        self.writer = asyncio.StreamWriter(sys.stdout)
        
        log.info("acp_connected")
    
    async def send_request(self, method: str, params: dict) -> dict:
        """Send a request to Hermes."""
        request = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
            "id": 1
        }
        
        # Send request
        request_json = json.dumps(request)
        self.writer.write(request_json.encode())
        self.writer.write(b"\n")
        await self.writer.drain()
        
        log.info("acp_request_sent", method=method)
        
        # Wait for response
        response = await self._read_response()
        
        return response
    
    async def _read_response(self) -> dict:
        """Read response from Hermes."""
        # Read line
        line = await self.reader.readline()
        
        if not line:
            raise Exception("No response from Hermes")
        
        # Parse JSON
        response = json.loads(line.decode())
        
        log.info("acp_response_received", response=response)
        return response
    
    async def send_notification(self, method: str, params: dict):
        """Send a notification to Hermes."""
        notification = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params
        }
        
        # Send notification
        notification_json = json.dumps(notification)
        self.writer.write(notification_json.encode())
        self.writer.write(b"\n")
        await self.writer.drain()
        
        log.info("acp_notification_sent", method=method)
    
    async def close(self):
        """Close ACP connection."""
        if self.writer:
            await self.writer.close()
        
        log.info("acp_closed")
```

---

## CLI Interface

### 4.1 CLI Interface

**Purpose:** Command-line interface for Hermes

**Implementation:**

```python
# oracle/hermes/cli.py

import typer
import asyncio
import json
from pathlib import Path

app = typer.Typer(name="oracle", help="ORACLE Research Agent")


@app.command()
def tui():
    """Launch the full TUI interface."""
    from oracle.tui.app import OracleApp
    OracleApp().run()


@app.command()
def investigate(
    question: str = typer.Argument(..., help="The research question"),
    model: str = typer.Option("claude", help="LLM provider: claude|gemini|ollama|openrouter"),
    name: str = typer.Option(None, help="Investigation name (auto-generated if not provided)"),
):
    """Start a new investigation. Returns investigation_id."""
    result = asyncio.run(_start_investigation(question, model, name))
    print(json.dumps(result))


@app.command()
def resume(
    investigation_id: str = typer.Argument(..., help="Investigation ID to resume"),
    steps: int = typer.Option(0, help="Number of steps to run (0 = run until complete or paused)"),
):
    """Resume a paused investigation."""
    result = asyncio.run(_resume_investigation(investigation_id, steps))
    print(json.dumps(result))


@app.command()
def ingest(
    path: Path = typer.Argument(..., help="Path to file or directory to ingest"),
    watch: bool = typer.Option(False, help="Watch directory for new files"),
):
    """Add documents to the corpus."""
    result = asyncio.run(_run_ingestion(path, watch))
    print(json.dumps(result))


@app.command()
def status(
    investigation_id: str = typer.Argument(None, help="Investigation ID (lists all if not provided)"),
    summary: bool = typer.Option(False, help="Include AI-generated summary"),
):
    """Get investigation status."""
    result = asyncio.run(_get_status(investigation_id, summary))
    print(json.dumps(result))


@app.command()
def visualize(
    investigation_id: str = typer.Argument(None, help="Investigation to visualize"),
    graph_name: str = typer.Option(None, help="Specific named graph"),
    port: int = typer.Option(8765, help="Visualization server port"),
):
    """Launch the graph visualization server and open browser."""
    asyncio.run(_launch_visualization(investigation_id, graph_name, port))


@app.command()
def report(
    investigation_id: str = typer.Argument(..., help="Investigation ID"),
    output: Path = typer.Option(None, help="Output path for report"),
):
    """Generate the final investigation report."""
    result = asyncio.run(_generate_report(investigation_id, output))
    print(json.dumps(result))


async def _start_investigation(question: str, model: str, name: str) -> dict:
    """Start a new investigation."""
    from oracle.agents.orchestrator import get_compiled_graph
    from oracle.agents.state import initialize_state
    
    # Generate investigation ID
    investigation_id = f"inv_{int(datetime.now().timestamp())}"
    
    # Initialize state
    state = initialize_state(
        investigation_id=investigation_id,
        investigation_name=name or f"Investigation {investigation_id}",
        question=question,
        config={"model": model}
    )
    
    # Get compiled graph
    graph, conn = await get_compiled_graph(f"/oracle/investigations/{investigation_id}/checkpoint.db")
    
    # Start investigation
    result = await graph.ainvoke(
        state,
        config={"recursion_limit": 100}
    )
    
    return {
        "investigation_id": investigation_id,
        "status": "started",
        "question": question,
        "model": model
    }


async def _resume_investigation(investigation_id: str, steps: int) -> dict:
    """Resume a paused investigation."""
    from oracle.agents.orchestrator import get_compiled_graph
    
    # Get compiled graph
    graph, conn = await get_compiled_graph(f"/oracle/investigations/{investigation_id}/checkpoint.db")
    
    # Resume investigation
    result = await graph.ainvoke(
        None,  # State will be loaded from checkpoint
        config={"recursion_limit": steps if steps > 0 else 1000}
    )
    
    return {
        "investigation_id": investigation_id,
        "status": "resumed",
        "steps": steps
    }


async def _run_ingestion(path: Path, watch: bool) -> dict:
    """Run ingestion on corpus."""
    from oracle.ingestion.pipeline import IngestionPipeline
    
    pipeline = IngestionPipeline()
    
    if watch:
        # Watch mode
        await pipeline.run_watch(path)
    else:
        # One-time ingestion
        await pipeline.run(path)
    
    return {
        "status": "complete",
        "path": str(path),
        "watch": watch
    }


async def _get_status(investigation_id: str, summary: bool) -> dict:
    """Get investigation status."""
    from oracle.agents.journal import InvestigationJournal
    
    if investigation_id:
        # Get specific investigation status
        journal_path = f"/oracle/investigations/{investigation_id}/journal.md"
        journal = InvestigationJournal(journal_path)
        
        if summary:
            summary_text = await journal.generate_summary()
        else:
            summary_text = ""
        
        return {
            "investigation_id": investigation_id,
            "summary": summary_text
        }
    else:
        # List all investigations
        # ... implementation ...
        return {}


async def _launch_visualization(investigation_id: str, graph_name: str, port: int):
    """Launch visualization."""
    import subprocess
    import webbrowser
    
    url = f"http://localhost:{port}"
    if investigation_id:
        url += f"?investigation={investigation_id}"
    if graph_name:
        url += f"&graph={graph_name}"
    
    webbrowser.open(url)
    
    print(f"Visualization launched: {url}")


async def _generate_report(investigation_id: str, output: Path) -> dict:
    """Generate investigation report."""
    from oracle.reporting.compiler import ReportCompiler
    
    compiler = ReportCompiler("/oracle/reporting/templates")
    
    # Get investigation state
    # ... implementation ...
    
    # Compile report
    report = await compiler.compile_report(investigation_id, {})
    
    # Write report
    output_path = output or f"/oracle/investigations/{investigation_id}/report.md"
    
    with open(output_path, 'w') as f:
        f.write(report)
    
    return {
        "investigation_id": investigation_id,
        "output_path": output_path,
        "status": "complete"
    }


if __name__ == "__main__":
    app()
```

---

## Memory Integration

### 5.1 Memory Integration

**Purpose:** Store investigation IDs in Hermes memory

**Implementation:**

```python
# oracle/hermes/memory_client.py

from typing import Dict, Any
import structlog

log = structlog.get_logger()


class MemoryClient:
    """Client for Hermes memory operations."""
    
    def __init__(self):
        self.memory = {}
    
    async def store(self, key: str, value: Any):
        """Store a value in memory."""
        self.memory[key] = value
        log.info("memory_stored", key=key)
    
    async def retrieve(self, key: str) -> Any:
        """Retrieve a value from memory."""
        value = self.memory.get(key)
        log.info("memory_retrieved", key=key, found=value is not None)
        return value
    
    async def delete(self, key: str):
        """Delete a value from memory."""
        if key in self.memory:
            del self.memory[key]
            log.info("memory_deleted", key=key)
    
    async def list_keys(self) -> list[str]:
        """List all keys in memory."""
        return list(self.memory.keys())
    
    async def get_investigation_id(self, investigation_name: str) -> str | None:
        """Get investigation ID by name."""
        investigations = await self.retrieve("oracle_investigations")
        
        if investigations:
            for inv_id, inv_data in investigations.items():
                if inv_data.get("name") == investigation_name:
                    return inv_id
        
        return None
    
    async def store_investigation(
        self,
        investigation_id: str,
        investigation_name: str,
        question: str,
        model: str
    ):
        """Store investigation in memory."""
        investigations = await self.retrieve("oracle_investigations") or {}
        
        investigations[investigation_id] = {
            "name": investigation_name,
            "question": question,
            "model": model,
            "created_at": datetime.now().isoformat()
        }
        
        await self.store("oracle_investigations", investigations)
```

---

## Skill Integration

### 6.1 ORACLE Skill

**Purpose:** ORACLE skill for Hermes

**Implementation:**

```markdown
# ORACLE Research Agent Skill

## Overview
ORACLE is a local hyperscale research agent installed on this system.
It can ingest massive document corpora, build knowledge graphs, and conduct
deep autonomous investigations that persist across sessions.

## When to Use
- User asks to research a complex topic in depth
- User provides documents/files to analyze
- User asks to continue a previous investigation
- User wants to visualize connections between entities

## CLI Commands

### Start investigation
```bash
oracle investigate "your research question here" --model claude
```

Returns JSON with investigation_id. Save this ID in memory.

### Resume investigation

```bash
oracle resume <investigation_id>
```

Picks up exactly where it left off, even after laptop restart.

### Add corpus

```bash
oracle ingest /path/to/documents
```

Supports: PDF, DOCX, images, video, audio, web pages.

### Check status

```bash
oracle status <investigation_id> --summary
```

Returns progress, key findings, hypothesis status.

### Open visualization

```bash
oracle visualize <investigation_id>
```

Opens browser with 3D knowledge graph.

### Generate report

```bash
oracle report <investigation_id> --output ~/reports/my_report.md
```

## Memory Notes

- Always store investigation_id when starting a new investigation
- Store the investigation name alongside the ID for user-friendly reference
- When user says "continue [topic]", look up the investigation_id from memory

## Investigation IDs Storage Format

Store as: oracle_investigations = { "epstein": "inv_abc123", "bible_historicity": "inv_def456", }
```

---

## Configuration Management

### 7.1 Configuration Management

**Purpose:** Manage configuration via YAML

**Implementation:**

```yaml
# oracle/config/hermeses_integration.yaml

# Hermes Integration Configuration
hermes:
  # ACP Configuration
  acp:
    enabled: true
    timeout: 300
    max_retries: 3
  
  # Memory Configuration
  memory:
    enabled: true
    key_prefix: "oracle_"
    ttl: 86400  # 24 hours
  
  # Skill Configuration
  skill:
    enabled: true
    path: "/oracle/skills/oracle.md"
    auto_update: false
  
  # CLI Configuration
  cli:
    enabled: true
    path: "/usr/local/bin/oracle"
    auto_install: false
  
  # Model Configuration
  models:
    default: "claude"
    fallback: "gemini"
    tertiary: "openrouter"
  
  # Visualization Configuration
  visualization:
    enabled: true
    port: 8765
    auto_open: true
  
  # Report Configuration
  reporting:
    enabled: true
    default_format: "markdown"
    pdf_export: true
```

---

## Error Handling

### 8.1 Error Handling

**Purpose:** Handle errors gracefully

**Implementation:**

```python
# oracle/hermes/error_handler.py

from typing import Dict, Any
import structlog

log = structlog.get_logger()


class ErrorHandler:
    """Handles errors in Hermes integration."""
    
    def __init__(self):
        self.errors = []
    
    def handle_error(self, error: Exception, context: Dict) -> Dict:
        """Handle an error."""
        log.error("hermes_integration_error",
                 error_type=type(error).__name__,
                 error_message=str(error),
                 context=context)
        
        error_info = {
            "error_type": type(error).__name__,
            "error_message": str(error),
            "context": context,
            "timestamp": datetime.now().isoformat()
        }
        
        self.errors.append(error_info)
        
        # Return user-friendly error message
        return {
            "error": error_info["error_message"],
            "error_type": error_info["error_type"],
            "context": context
        }
    
    def get_errors(self) -> list[Dict]:
        """Get all errors."""
        return self.errors
    
    def clear_errors(self):
        """Clear all errors."""
        self.errors = []
```

---

## Testing Strategy

### 9.1 Testing Strategy

**Purpose:** Define testing approach

**Implementation:**

```python
# oracle/hermes/tests/test_integration.py

import pytest
import asyncio
from oracle.hermes.integration import HermesIntegration
from oracle.hermes.acp_client import ACPClient
from oracle.hermes.memory_client import MemoryClient


@pytest.mark.asyncio
async def test_hermes_integration():
    """Test Hermes integration."""
    integration = HermesIntegration()
    await integration.initialize()
    
    # Test ACP request
    request = {
        "method": "start_investigation",
        "params": {
            "question": "Test question",
            "model": "claude"
        }
    }
    
    response = await integration.handle_acp_request(request)
    
    assert "investigation_id" in response
    assert response["status"] == "started"


@pytest.mark.asyncio
async def test_acp_client():
    """Test ACP client."""
    client = ACPClient()
    await client.connect()
    
    # Test request
    response = await client.send_request(
        method="test_method",
        params={"test": "value"}
    )
    
    assert response is not None


@pytest.mark.asyncio
async def test_memory_client():
    """Test memory client."""
    client = MemoryClient()
    
    # Test store
    await client.store("test_key", "test_value")
    
    # Test retrieve
    value = await client.retrieve("test_key")
    
    assert value == "test_value"
    
    # Test delete
    await client.delete("test_key")
    
    # Test retrieve after delete
    value = await client.retrieve("test_key")
    
    assert value is None
```

---

## Deployment Guide

### 10.1 Deployment Guide

**Purpose:** Step-by-step deployment instructions

**Implementation:**

```markdown
# ORACLE Hermes Integration Deployment Guide

## Prerequisites

- Hermes Agent installed and configured
- Python 3.11+
- Docker and Docker Compose
- Neo4j and Qdrant running
- ORACLE installed

## Installation

### 1. Install ORACLE

```bash
# Clone repository
git clone <repo_url> oracle
cd oracle

# Install dependencies
uv sync

# Install CLI
uv run pip install -e .
```

### 2. Configure Hermes Integration

```bash
# Copy configuration
cp oracle/config/hermeses_integration.yaml.example oracle/config/hermeses_integration.yaml

# Edit configuration
vim oracle/config/hermeses_integration.yaml
```

### 3. Install ORACLE Skill

```bash
# Copy skill to Hermes skills directory
cp oracle/skills/oracle.md ~/.hermes/skills/
```

### 4. Test Integration

```bash
# Test CLI
oracle --help

# Test investigation
oracle investigate "Test question" --model claude

# Test visualization
oracle visualize <investigation_id>
```

## Usage

### Starting an Investigation

```bash
# Via Hermes
User: "Start an investigation into the Epstein files"
Hermes: [calls oracle investigate "Epstein files" --model claude]

# Via CLI
oracle investigate "Epstein files" --model claude
```

### Continuing an Investigation

```bash
# Via Hermes
User: "Continue the Epstein investigation"
Hermes: [looks up investigation_id from memory, calls oracle resume <id>]

# Via CLI
oracle resume <investigation_id>
```

### Adding Corpus

```bash
# Via Hermes
User: "Add the epstein files to ORACLE"
Hermes: [calls oracle ingest /path/to/epstein_files]

# Via CLI
oracle ingest /path/to/epstein_files
```

### Checking Status

```bash
# Via Hermes
User: "What's the status of the investigation?"
Hermes: [calls oracle status <investigation_id> --summary]

# Via CLI
oracle status <investigation_id> --summary
```

### Visualizing Graph

```bash
# Via Hermes
User: "Show me the graph"
Hermes: [calls oracle visualize <investigation_id>]

# Via CLI
oracle visualize <investigation_id>
```

### Generating Report

```bash
# Via Hermes
User: "Generate the report"
Hermes: [calls oracle report <investigation_id> --output ~/reports/epstein.md]

# Via CLI
oracle report <investigation_id> --output ~/reports/epstein.md
```

## Troubleshooting

### Issue: ACP connection fails

**Solution:** Check that Hermes is running and ACP is enabled

### Issue: Memory not persisting

**Solution:** Check that memory client is configured correctly

### Issue: CLI not found

**Solution:** Check that ORACLE is installed in PATH

### Issue: Visualization not opening

**Solution:** Check that visualization server is running on port 8765
```

---

## Conclusion

This document provides a comprehensive technical breakdown of the ORACLE Hermes integration. Each component is analyzed in detail, including:

- **Purpose and functionality**
- **Implementation details**
- **Configuration options**
- **Performance characteristics**
- **Edge cases and troubleshooting**
- **Integration points**

**Key Findings:**

1. **ACP Communication:** Bidirectional communication via ACP
2. **CLI Interface:** Command-line interface for Hermes
3. **Memory Integration:** Store investigation IDs in Hermes memory
4. **Skill Integration:** ORACLE skill for Hermes
5. **Configuration Management:** Manage configuration via YAML
6. **Error Handling:** Graceful error handling and recovery

**Next Steps:**

1. Review this technical breakdown
2. Approve for implementation
3. Begin Phase 0: Infrastructure Setup
4. Follow implementation roadmap

---

**Document Version:** 1.0  
**Last Updated:** 2025-05-02  
**Status:** COMPREHENSIVE TECHNICAL SPECIFICATION ✅
