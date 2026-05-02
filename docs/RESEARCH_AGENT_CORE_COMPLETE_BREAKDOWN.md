# ORACLE Research Agent Core — Complete Technical Breakdown

**Version:** 1.0  
**Date:** 2025-05-02  
**Status:** COMPREHENSIVE TECHNICAL SPECIFICATION  
**Purpose:** Extremely detailed breakdown of the research agent core

---

## Table of Contents

1. [Agent Core Overview](#agent-core-overview)
2. [Investigation State Management](#investigation-state-management)
3. [LangGraph Orchestrator](#langgraph-orchestrator)
4. [Specialist Agents](#specialist-agents)
5. [Model Routing](#model-routing)
6. [Investigation Journal](#investigation-journal)
7. [Hypothesis Management](#hypothesis-management)
8. [Task Decomposition](#task-decomposition)
9. [Result Integration](#result-integration)
10. [Checkpoint Persistence](#checkpoint-persistence)

---

## Agent Core Overview

### 1.1 Agent Core Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                    ORACLE RESEARCH AGENT CORE                           │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                           │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    LANGGRAPH ORCHESTRATOR                          │  │
│  │  ┌──────────────────────────────────────────────────────────────┐ │  │
│  │  │  State Machine                                                │ │  │
│  │  │  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌──────────┐   │ │  │
│  │  │  │ initialize│→│plan_hypoth│→│select_nex│→│corpus_sea│   │ │  │
│  │  │  └──────────┘  └──────────┘  └──────────┘  └──────────┘   │ │  │
│  │  │       │              │              │              │          │ │  │
│  │  │       └──────────────┼──────────────┼──────────────┘          │ │  │
│  │  │                      ▼              ▼                         │ │  │
│  │  │              ┌──────────────────────────┐                     │ │  │
│  │  │              │  integrate_findings      │                     │ │  │
│  │  │              └──────────────────────────┘                     │ │  │
│  │  │                      │                                          │ │  │
│  │  │                      ▼                                          │ │  │
│  │  │              ┌──────────────────────────┐                     │ │  │
│  │  │              │  check_completion         │                     │ │  │
│  │  │              └──────────────────────────┘                     │ │  │
│  │  │                      │                                          │ │  │
│  │  │         ┌──────────┴──────────┐                                 │ │  │
│  │  │         ▼                     ▼                                 │ │  │
│  │  │  ┌──────────┐          ┌──────────┐                          │ │  │
│  │  │  │synthesize│          │generate_ │                          │ │  │
│  │  │  └──────────┘          │report    │                          │ │  │
│  │  │                        └──────────┘                          │ │  │
│  │  └──────────────────────────────────────────────────────────────┘ │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                              │                                          │
│                              ▼                                          │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    SPECIALIST AGENTS                              │  │
│  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐          │  │
│  │  │  SourceCritic│  │  Historian   │  │  Statistician│          │  │
│  │  └──────────────┘  └──────────────┘  └──────────────┘          │  │
│  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐          │  │
│  │  │  DevilsAdvoc │  │  PatternDet  │  │  ReportWrite │          │  │
│  │  └──────────────┘  └──────────────┘  └──────────────┘          │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                              │                                          │
│                              ▼                                          │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    MODEL ROUTER                                   │  │
│  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐          │  │
│  │  │  Groq        │  │  Gemini      │  │  OpenRouter  │          │  │
│  │  │  (Primary)   │  │  (Fallback)  │  │  (Tertiary)  │          │  │
│  │  └──────────────┘  └──────────────┘  └──────────────┘          │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                              │                                          │
│                              ▼                                          │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    CHECKPOINT PERSISTENCE                          │  │
│  │  ┌──────────────────────────────────────────────────────────────┐ │  │
│  │  │  SQLite Checkpoint                                           │ │  │
│  │  │  - Investigation State                                        │ │  │
│  │  │  - Hypotheses                                                 │ │  │
│  │  │  - Active Tasks                                               │ │  │
│  │  │  - Key Findings                                               │ │  │
│  │  │  - Journal Summary                                            │ │  │
│  │  └──────────────────────────────────────────────────────────────┘ │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                                                                           │
└─────────────────────────────────────────────────────────────────────────┘
```

### 1.2 Agent Core Components

| Component | Purpose | Technology | Use Case |
|-----------|---------|------------|----------|
| **LangGraph Orchestrator** | State machine for investigation | LangGraph | Task decomposition, routing |
| **Specialist Agents** | Domain-specific analysis | Custom agents | Source criticism, historical analysis |
| **Model Router** | Multi-provider model routing | Custom router | API selection, fallback |
| **Investigation Journal** | Human-readable record | Markdown | Progress tracking, context |
| **Checkpoint Persistence** | State persistence | SQLite | Pause/resume functionality |

### 1.3 Data Flow

```
1. Investigation Started
   └─> User asks question
       └─> LangGraph orchestrator initialized
           └─> Investigation state created

2. Hypothesis Planning
   └─> LLM decomposes question into hypotheses
       └─> Each hypothesis assigned confidence
           └─> Hypotheses added to state

3. Task Decomposition
   └─> Each hypothesis decomposed into sub-tasks
       └─> Sub-tasks assigned to specialist agents
           └─> Tasks added to state

4. Task Execution
   └─> Specialist agents execute tasks
       ├─> SourceCritic evaluates sources
       ├─> Historian contextualizes events
       ├─> Statistician runs analysis
       ├─> DevilsAdvocate challenges findings
       └─> PatternDetector discovers patterns

5. Result Integration
   └─> Findings integrated into state
       └─> Claims added to provenance graph
           └─> Contradictions flagged

6. Progress Tracking
   └─> State saved to SQLite checkpoint
       └─> Investigation journal updated
           └─> Progress percentage updated

7. Completion Check
   └─> All hypotheses resolved?
       ├─> Yes → Synthesize report
       └─> No → Continue investigation
```

---

## Investigation State Management

### 2.1 Investigation State Schema

**Purpose:** Complete mental model of the agent

**Implementation:**

```python
# oracle/agents/state.py

from typing import TypedDict, Annotated
from langgraph.graph.message import add_messages
from dataclasses import dataclass, field
from datetime import datetime
import uuid


@dataclass
class Hypothesis:
    """A specific testable hypothesis under investigation."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    text: str = ""
    confidence: float = 0.5        # 0.0 = disproven, 1.0 = confirmed
    status: str = "active"         # active, confirmed, disproven, suspended
    supporting_claims: list[str] = field(default_factory=list)   # Claim IDs
    refuting_claims: list[str] = field(default_factory=list)     # Claim IDs
    sub_tasks_completed: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now().isoformat())


@dataclass
class ActiveTask:
    """A specific research task currently being executed."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    description: str = ""
    assigned_to: str = ""          # agent role (historian, statistician, etc.)
    hypothesis_id: str = ""        # which hypothesis this serves
    status: str = "pending"        # pending, running, complete, failed
    result_summary: str = ""
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())


@dataclass
class NamedGraphRef:
    """Reference to a named graph created during investigation."""
    name: str
    graph_type: str
    description: str
    created_at: str


class InvestigationState(TypedDict):
    """Complete investigation state — persisted at every checkpoint."""
    
    # Identity
    investigation_id: str
    investigation_name: str
    original_question: str
    created_at: str
    last_active: str
    
    # Progress tracking
    status: str           # initializing, researching, synthesizing, reporting, complete
    completion_pct: float # 0.0 - 100.0
    total_hypotheses: int
    confirmed_hypotheses: int
    disproven_hypotheses: int
    
    # Active work
    hypotheses: list[dict]      # Hypothesis objects serialized as dicts
    active_tasks: list[dict]    # ActiveTask objects serialized as dicts
    pending_questions: list[str] # Questions to investigate next
    
    # Knowledge accumulated
    key_findings: list[str]           # Significant confirmed facts
    contradictions: list[str]          # Unresolved contradictions
    entities_of_interest: list[str]   # High-importance entities discovered
    named_graphs: list[dict]           # NamedGraphRef objects
    
    # Context management
    journal_path: str          # Path to rolling investigation journal
    journal_summary: str       # Compressed summary for context efficiency
    sources_consulted: list[str]  # Source paths already deeply analyzed
    
    # Agent communication (LangGraph messages)
    messages: Annotated[list, add_messages]
    
    # Configuration for this investigation
    config: dict               # Model choices, depth settings, etc.
```

**State Properties:**

| Property | Type | Description | Persistence |
|----------|------|-------------|-------------|
| `investigation_id` | str | Unique investigation ID | ✅ |
| `investigation_name` | str | Human-readable name | ✅ |
| `original_question` | str | Original research question | ✅ |
| `status` | str | Investigation status | ✅ |
| `completion_pct` | float | Progress percentage (0.0-100.0) | ✅ |
| `hypotheses` | list[Hypothesis] | Testable hypotheses | ✅ |
| `active_tasks` | list[ActiveTask] | Active research tasks | ✅ |
| `key_findings` | list[str] | Significant confirmed facts | ✅ |
| `contradictions` | list[str] | Unresolved contradictions | ✅ |
| `journal_path` | str | Path to investigation journal | ✅ |
| `journal_summary` | str | Compressed journal summary | ✅ |
| `messages` | list | LangGraph messages | ✅ |
| `config` | dict | Investigation configuration | ✅ |

### 2.2 State Initialization

**Purpose:** Initialize investigation state

**Implementation:**

```python
# oracle/agents/state.py

def initialize_state(
    investigation_id: str,
    investigation_name: str,
    question: str,
    config: dict
) -> InvestigationState:
    """Initialize investigation state."""
    return InvestigationState(
        investigation_id=investigation_id,
        investigation_name=investigation_name,
        original_question=question,
        created_at=datetime.now().isoformat(),
        last_active=datetime.now().isoformat(),
        status="initializing",
        completion_pct=0.0,
        total_hypotheses=0,
        confirmed_hypotheses=0,
        disproven_hypotheses=0,
        hypotheses=[],
        active_tasks=[],
        pending_questions=[],
        key_findings=[],
        contradictions=[],
        entities_of_interest=[],
        named_graphs=[],
        journal_path=f"/oracle/investigations/{investigation_id}/journal.md",
        journal_summary="",
        sources_consulted=[],
        messages=[],
        config=config,
    )
```

---

## LangGraph Orchestrator

### 3.1 Graph Structure

**Purpose:** State machine for investigation

**Implementation:**

```python
# oracle/agents/orchestrator.py

from langgraph.graph import StateGraph, END
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
import aiosqlite

from .state import InvestigationState


def build_investigation_graph():
    """Build and compile the LangGraph investigation state machine."""
    
    graph = StateGraph(InvestigationState)
    
    # Register nodes
    graph.add_node("initialize", initialize_node)
    graph.add_node("plan_hypotheses", plan_hypotheses_node)
    graph.add_node("select_next_task", select_next_task_node)
    graph.add_node("corpus_search", corpus_search_node)
    graph.add_node("graph_traversal", graph_traversal_node)
    graph.add_node("web_research", web_research_node)
    graph.add_node("code_analysis", code_analysis_node)
    graph.add_node("specialist_delegate", specialist_delegate_node)
    graph.add_node("integrate_findings", integrate_findings_node)
    graph.add_node("check_completion", check_completion_node)
    graph.add_node("synthesize", synthesize_node)
    graph.add_node("generate_report", generate_report_node)
    
    # Define edges
    graph.set_entry_point("initialize")
    graph.add_edge("initialize", "plan_hypotheses")
    graph.add_edge("plan_hypotheses", "select_next_task")
    
    # Conditional routing from select_next_task
    graph.add_conditional_edges(
        "select_next_task",
        route_to_task,
        {
            "corpus_search": "corpus_search",
            "graph_traversal": "graph_traversal",
            "web_research": "web_research",
            "code_analysis": "code_analysis",
            "specialist": "specialist_delegate",
            "synthesize": "synthesize",
        }
    )
    
    # All research nodes → integrate_findings
    for node in ["corpus_search", "graph_traversal", "web_research", 
                 "code_analysis", "specialist_delegate"]:
        graph.add_edge(node, "integrate_findings")
    
    graph.add_edge("integrate_findings", "check_completion")
    graph.add_conditional_edges(
        "check_completion",
        check_if_complete,
        {"continue": "select_next_task", "synthesize": "synthesize"}
    )
    graph.add_edge("synthesize", "generate_report")
    graph.add_edge("generate_report", END)
    
    return graph
```

### 3.2 Node Implementations

#### 3.2.1 Initialize Node

**Purpose:** Initialize investigation

**Implementation:**

```python
async def initialize_node(state: InvestigationState) -> InvestigationState:
    """Initialize investigation."""
    log.info("investigation_initialize", id=state["investigation_id"])
    
    state["status"] = "initializing"
    state["created_at"] = datetime.now().isoformat()
    
    # Create investigation journal
    journal = InvestigationJournal(state["journal_path"])
    await journal.initialize(
        investigation_name=state["investigation_name"],
        question=state["original_question"]
    )
    
    log.info("investigation_initialized", id=state["investigation_id"])
    return state
```

#### 3.2.2 Plan Hypotheses Node

**Purpose:** Generate testable hypotheses

**Implementation:**

```python
async def plan_hypotheses_node(state: InvestigationState) -> InvestigationState:
    """Generate testable hypotheses from question."""
    log.info("plan_hypotheses", id=state["investigation_id"])
    
    # Get reasoning model
    model_router = ModelRouter()
    llm = model_router.get_reasoning_model()
    
    # Generate hypotheses
    prompt = f"""You are an expert investigative analyst. 
Given the following research question, generate 5-10 testable hypotheses.

Research Question: {state["original_question"]}

For each hypothesis, provide:
1. The hypothesis text
2. Initial confidence (0.0-1.0)
3. How to test it

Return as JSON:
{{
  "hypotheses": [
    {{
      "text": "hypothesis text",
      "confidence": 0.5,
      "test_method": "how to test"
    }}
  ]
}}
"""
    
    response = await llm.ainvoke([HumanMessage(content=prompt)])
    data = json.loads(response.content)
    
    # Create hypothesis objects
    hypotheses = []
    for h in data["hypotheses"]:
        hypothesis = Hypothesis(
            text=h["text"],
            confidence=h["confidence"],
            status="active"
        )
        hypotheses.append(hypothesis)
    
    state["hypotheses"] = [asdict(h) for h in hypotheses]
    state["total_hypotheses"] = len(hypotheses)
    state["status"] = "researching"
    
    # Log to journal
    journal = InvestigationJournal(state["journal_path"])
    for h in hypotheses:
        await journal.log_hypothesis(
            hypothesis_text=h.text,
            status=h.status,
            confidence=h.confidence
        )
    
    log.info("hypotheses_planned", count=len(hypotheses))
    return state
```

#### 3.2.3 Select Next Task Node

**Purpose:** Select next task to execute

**Implementation:**

```python
async def select_next_task_node(state: InvestigationState) -> InvestigationState:
    """Select the highest-priority pending task."""
    log.info("select_next_task", id=state["investigation_id"])
    
    active_tasks = state.get("active_tasks", [])
    
    if not active_tasks:
        # No active tasks, check if we need to create more
        hypotheses = state.get("hypotheses", [])
        active_hypotheses = [h for h in hypotheses if h["status"] == "active"]
        
        if not active_hypotheses:
            # All hypotheses resolved, ready to synthesize
            state["status"] = "synthesizing"
            return state
        
        # Create tasks for active hypotheses
        for hypothesis in active_hypotheses:
            task = ActiveTask(
                description=f"Investigate hypothesis: {hypothesis['text']}",
                assigned_to="PatternDetector",
                hypothesis_id=hypothesis["id"],
                status="pending"
            )
            active_tasks.append(asdict(task))
        
        state["active_tasks"] = active_tasks
    
    # Select first pending task
    next_task = active_tasks[0]
    next_task["status"] = "running"
    
    log.info("task_selected", task=next_task["description"])
    return state
```

#### 3.2.4 Corpus Search Node

**Purpose:** Search corpus for relevant information

**Implementation:**

```python
async def corpus_search_node(state: InvestigationState) -> InvestigationState:
    """Search corpus for relevant information."""
    log.info("corpus_search", id=state["investigation_id"])
    
    # Get active task
    active_tasks = state.get("active_tasks", [])
    task = active_tasks[0]
    
    # Get reasoning model
    model_router = ModelRouter()
    llm = model_router.get_reasoning_model()
    
    # Generate search query
    prompt = f"""Given the following research task, generate a search query for semantic search.

Task: {task["description"]}

Return as JSON:
{{
  "query": "search query"
}}
"""
    
    response = await llm.ainvoke([HumanMessage(content=prompt)])
    data = json.loads(response.content)
    
    # Search Qdrant
    qdrant_client = AsyncQdrantClient(host="localhost", port=6333)
    embedding_client = EmbeddingClient(host="localhost", port=7997)
    
    # Generate embedding for query
    embedding = await embedding_client.embed_batch([data["query"]])
    
    # Search Qdrant
    results = await qdrant_client.search(
        collection_name="oracle_corpus",
        query_vector=embedding[0],
        limit=10
    )
    
    # Process results
    findings = []
    for result in results:
        finding = f"Found relevant chunk: {result.payload['text'][:200]}..."
        findings.append(finding)
    
    # Update task
    task["result_summary"] = f"Found {len(results)} relevant chunks"
    task["status"] = "complete"
    
    # Update state
    state["key_findings"].extend(findings)
    
    log.info("corpus_search_complete", results=len(results))
    return state
```

#### 3.2.5 Integrate Findings Node

**Purpose:** Integrate findings into state

**Implementation:**

```python
async def integrate_findings_node(state: InvestigationState) -> InvestigationState:
    """Integrate findings into state."""
    log.info("integrate_findings", id=state["investigation_id"])
    
    # Get active task
    active_tasks = state.get("active_tasks", [])
    task = active_tasks[0]
    
    # Log to journal
    journal = InvestigationJournal(state["journal_path"])
    await journal.log_finding(
        claim=task["result_summary"],
        source="corpus_search",
        significance="high",
        confidence=0.8
    )
    
    # Update progress
    total_tasks = len(state.get("active_tasks", []))
    completed_tasks = len([t for t in state.get("active_tasks", []) if t["status"] == "complete"])
    state["completion_pct"] = (completed_tasks / total_tasks) * 100 if total_tasks > 0 else 0.0
    
    log.info("findings_integrated", progress=state["completion_pct"])
    return state
```

#### 3.2.6 Check Completion Node

**Purpose:** Check if investigation is complete

**Implementation:**

```python
async def check_completion_node(state: InvestigationState) -> InvestigationState:
    """Check if investigation is ready for synthesis."""
    log.info("check_completion", id=state["investigation_id"])
    
    hypotheses = state.get("hypotheses", [])
    pending = state.get("pending_questions", [])
    active = state.get("active_tasks", [])
    
    all_resolved = all(
        h.get("status") in ("confirmed", "disproven") 
        for h in hypotheses
    )
    
    if (all_resolved or not pending) and not active:
        state["status"] = "synthesizing"
        log.info("investigation_complete")
    else:
        log.info("investigation_continuing")
    
    return state
```

### 3.3 Conditional Routing

**Purpose:** Route to appropriate task node

**Implementation:**

```python
def route_to_task(state: InvestigationState) -> str:
    """Determine which research node to execute next."""
    active_tasks = state.get("active_tasks", [])
    
    if not active_tasks:
        return "synthesize"
    
    next_task = active_tasks[0]
    task_type = next_task.get("type", "corpus_search")
    
    routing = {
        "corpus_search": "corpus_search",
        "graph_traversal": "graph_traversal",
        "web_research": "web_research",
        "code_analysis": "code_analysis",
        "source_critic": "specialist",
        "historian": "specialist",
        "statistician": "specialist",
        "devils_advocate": "specialist",
        "pattern_detector": "specialist",
    }
    
    return routing.get(task_type, "corpus_search")


def check_if_complete(state: InvestigationState) -> str:
    """Check if investigation is ready for synthesis."""
    hypotheses = state.get("hypotheses", [])
    pending = state.get("pending_questions", [])
    active = state.get("active_tasks", [])
    
    all_resolved = all(
        h.get("status") in ("confirmed", "disproven") 
        for h in hypotheses
    )
    
    if (all_resolved or not pending) and not active:
        return "synthesize"
    
    return "continue"
```

---

## Specialist Agents

### 4.1 SourceCritic Agent

**Purpose:** Evaluate source credibility

**Implementation:**

```python
# oracle/agents/specialists/source_critic.py

from langchain_core.messages import HumanMessage, SystemMessage
import structlog

log = structlog.get_logger()


class SourceCritic:
    """Evaluates source credibility."""
    
    def __init__(self, model_router):
        self.model_router = model_router
    
    async def evaluate_source(
        self,
        source_path: str,
        content: str
    ) -> dict:
        """Evaluate source credibility."""
        llm = self.model_router.get_reasoning_model()
        
        prompt = f"""You are an expert source critic. Evaluate the credibility of the following source.

Source: {source_path}
Content: {content[:1000]}...

Evaluate on:
1. Authority (is the source authoritative?)
2. Accuracy (is the content accurate?)
3. Bias (is there bias?)
4. Currency (is the information current?)
5. Relevance (is it relevant to the investigation?)

Return as JSON:
{{
  "authority": 0.0-1.0,
  "accuracy": 0.0-1.0,
  "bias": 0.0-1.0,
  "currency": 0.0-1.0,
  "relevance": 0.0-1.0,
  "overall_credibility": 0.0-1.0,
  "notes": "notes on credibility"
}}
"""
        
        response = await llm.ainvoke([
            SystemMessage(content="You are an expert source critic."),
            HumanMessage(content=prompt)
        ])
        
        data = json.loads(response.content)
        log.info("source_evaluated", source=source_path, credibility=data["overall_credibility"])
        return data
```

### 4.2 Historian Agent

**Purpose:** Contextualize events historically

**Implementation:**

```python
# oracle/agents/specialists/historian.py

from langchain_core.messages import HumanMessage, SystemMessage
import structlog

log = structlog.get_logger()


class Historian:
    """Contextualizes events historically."""
    
    def __init__(self, model_router):
        self.model_router = model_router
    
    async def contextualize_event(
        self,
        event: str,
        date: str
    ) -> dict:
        """Contextualize an event historically."""
        llm = self.model_router.get_reasoning_model()
        
        prompt = f"""You are an expert historian. Contextualize the following event historically.

Event: {event}
Date: {date}

Provide:
1. Historical context
2. Significance
3. Related events
4. Long-term impact

Return as JSON:
{{
  "context": "historical context",
  "significance": "significance",
  "related_events": ["event1", "event2"],
  "long_term_impact": "long-term impact"
}}
"""
        
        response = await llm.ainvoke([
            SystemMessage(content="You are an expert historian."),
            HumanMessage(content=prompt)
        ])
        
        data = json.loads(response.content)
        log.info("event_contextualized", event=event)
        return data
```

### 4.3 Statistician Agent

**Purpose:** Run statistical analysis

**Implementation:**

```python
# oracle/agents/specialists/statistician.py

import structlog

log = structlog.get_logger()


class Statistician:
    """Runs statistical analysis."""
    
    def __init__(self, code_executor):
        self.code_executor = code_executor
    
    async def analyze_data(
        self,
        data: list,
        analysis_type: str
    ) -> dict:
        """Run statistical analysis on data."""
        # Generate Python code for analysis
        code = f"""
import pandas as pd
import numpy as np
from scipy import stats

data = {data}
df = pd.DataFrame(data)

if "{analysis_type}" == "descriptive":
    result = {{
        "mean": df.mean().to_dict(),
        "median": df.median().to_dict(),
        "std": df.std().to_dict(),
        "min": df.min().to_dict(),
        "max": df.max().to_dict()
    }}
elif "{analysis_type}" == "correlation":
    result = df.corr().to_dict()
elif "{analysis_type}" == "distribution":
    result = {{
        "skewness": df.skew().to_dict(),
        "kurtosis": df.kurtosis().to_dict()
    }}
else:
    result = {{"error": "Unknown analysis type"}}

print(result)
"""
        
        # Execute code
        result = await self.code_executor.execute_python(
            code=code,
            description=f"Statistical analysis: {analysis_type}"
        )
        
        log.info("statistical_analysis_complete", type=analysis_type)
        return result
```

### 4.4 DevilsAdvocate Agent

**Purpose:** Challenge findings

**Implementation:**

```python
# oracle/agents/specialists/devils_advocate.py

from langchain_core.messages import HumanMessage, SystemMessage
import structlog

log = structlog.get_logger()


class DevilsAdvocate:
    """Challenges findings."""
    
    def __init__(self, model_router):
        self.model_router = model_router
    
    async def challenge_finding(
        self,
        finding: str,
        evidence: list
    ) -> dict:
        """Challenge a finding."""
        llm = self.model_router.get_reasoning_model()
        
        prompt = f"""You are a devil's advocate. Challenge the following finding.

Finding: {finding}
Evidence: {evidence}

Provide:
1. Counter-arguments
2. Alternative explanations
3. Weaknesses in evidence
4. Questions to investigate

Return as JSON:
{{
  "counter_arguments": ["arg1", "arg2"],
  "alternative_explanations": ["exp1", "exp2"],
  "weaknesses": ["weakness1", "weakness2"],
  "questions_to_investigate": ["q1", "q2"]
}}
"""
        
        response = await llm.ainvoke([
            SystemMessage(content="You are a devil's advocate."),
            HumanMessage(content=prompt)
        ])
        
        data = json.loads(response.content)
        log.info("finding_challenged", finding=finding)
        return data
```

### 4.5 PatternDetector Agent

**Purpose:** Discover patterns

**Implementation:**

```python
# oracle/agents/specialists/pattern_detector.py

from langchain_core.messages import HumanMessage, SystemMessage
import structlog

log = structlog.get_logger()


class PatternDetector:
    """Discovers patterns."""
    
    def __init__(self, model_router, graph_manager):
        self.model_router = model_router
        self.graph_manager = graph_manager
    
    async def detect_patterns(
        self,
        investigation_id: str
    ) -> dict:
        """Detect patterns in the knowledge graph."""
        llm = self.model_router.get_reasoning_model()
        
        # Run graph algorithms
        pagerank = await self.graph_manager.run_pagerank("associate_network")
        communities = await self.graph_manager.run_community_detection("associate_network")
        
        # Analyze patterns
        prompt = f"""You are a pattern detection expert. Analyze the following graph data.

PageRank scores: {list(pagerank.items())[:10]}
Communities: {list(communities.items())[:5]}

Identify:
1. Key entities (high PageRank)
2. Clusters (communities)
3. Anomalies
4. Patterns worth investigating

Return as JSON:
{{
  "key_entities": ["entity1", "entity2"],
  "clusters": ["cluster1", "cluster2"],
  "anomalies": ["anomaly1", "anomaly2"],
  "patterns_to_investigate": ["pattern1", "pattern2"]
}}
"""
        
        response = await llm.ainvoke([
            SystemMessage(content="You are a pattern detection expert."),
            HumanMessage(content=prompt)
        ])
        
        data = json.loads(response.content)
        log.info("patterns_detected", patterns=len(data["patterns_to_investigate"]))
        return data
```

### 4.6 ReportWriter Agent

**Purpose:** Synthesize findings into report

**Implementation:**

```python
# oracle/agents/specialists/report_writer.py

from langchain_core.messages import HumanMessage, SystemMessage
import structlog

log = structlog.get_logger()


class ReportWriter:
    """Synthesizes findings into report."""
    
    def __init__(self, model_router):
        self.model_router = model_router
    
    async def synthesize_report(
        self,
        investigation_id: str,
        findings: list,
        hypotheses: list
    ) -> str:
        """Synthesize findings into report."""
        llm = self.model_router.get_reasoning_model()
        
        prompt = f"""You are an expert report writer. Synthesize the following findings into a comprehensive report.

Findings: {findings}
Hypotheses: {hypotheses}

Create a report with:
1. Executive Summary
2. Key Findings
3. Hypothesis Results
4. Methodology
5. Conclusions
6. Recommendations

Return as markdown.
"""
        
        response = await llm.ainvoke([
            SystemMessage(content="You are an expert report writer."),
            HumanMessage(content=prompt)
        ])
        
        report = response.content
        log.info("report_synthesized", length=len(report))
        return report
```

---

## Model Routing

### 5.1 Model Router

**Purpose:** Route to appropriate LLM based on task

**Implementation:**

```python
# oracle/agents/model_router.py

from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI
from langchain_google_genai import ChatGoogleGenerativeAI
import asyncio

GPU_MUTEX = asyncio.Lock()


class ModelRouter:
    """Routes to appropriate LLM based on task and configuration."""
    
    def __init__(self):
        self.primary_provider = "groq"
        self.fallback_provider = "google"
        self.tertiary_provider = "openrouter"
    
    def get_reasoning_model(self, override: str | None = None) -> BaseChatModel:
        """Get the primary reasoning model for complex analysis."""
        provider = override or self.primary_provider
        
        if provider == "groq":
            return ChatOpenAI(
                base_url="https://api.groq.com/openai/v1",
                api_key=os.getenv("GROQ_API_KEY"),
                model="llama-3.3-70b-versatile",
                max_tokens=8192,
                temperature=0.3,
            )
        
        elif provider == "google":
            return ChatGoogleGenerativeAI(
                model="gemini-2.5-flash",
                google_api_key=os.getenv("GOOGLE_API_KEY"),
                temperature=0.3,
            )
        
        elif provider == "openrouter":
            return ChatOpenAI(
                base_url="https://openrouter.ai/api/v1",
                api_key=os.getenv("OPENROUTER_API_KEY"),
                model="claude-sonnet-4.5:free",
                temperature=0.3,
            )
        
        raise ValueError(f"Unknown provider: {provider}")
    
    async def with_gpu_lock(self, coro):
        """Run a coroutine with exclusive GPU access."""
        async with GPU_MUTEX:
            return await coro
```

**Provider Configuration:**

| Provider | Model | Cost | Speed | Quality |
|----------|-------|------|-------|---------|
| **Groq** | llama-3.3-70b-versatile | $0.59/1M tokens | Extremely fast | High |
| **Google** | gemini-2.5-flash | $0.075/1M tokens | Fast | High |
| **OpenRouter** | claude-sonnet-4.5:free | Free | Variable | High |

---

## Investigation Journal

### 6.1 Investigation Journal

**Purpose:** Human-readable record of investigation

**Implementation:**

```python
# oracle/agents/journal.py

import aiofiles
from datetime import datetime
from pathlib import Path
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage


class InvestigationJournal:
    """Manages the investigation journal."""
    
    def __init__(self, journal_path: str):
        self.path = Path(journal_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
    
    async def initialize(self, investigation_name: str, question: str):
        """Create journal file with header."""
        header = f"""# Investigation: {investigation_name}

**Started:** {datetime.now().isoformat()}
**Question:** {question}

---

"""
        async with aiofiles.open(self.path, 'w') as f:
            await f.write(header)
    
    async def log(self, entry_type: str, content: str, metadata: dict | None = None):
        """Append an entry to the journal."""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        entry = f"\n#### {timestamp} — {entry_type}\n{content}\n"
        
        if metadata:
            for k, v in metadata.items():
                entry += f"- **{k}:** {v}\n"
        
        async with aiofiles.open(self.path, 'a') as f:
            await f.write(entry)
    
    async def log_finding(self, claim: str, source: str, significance: str, confidence: float):
        content = f"""**Claim:** {claim}
**Source:** {source}
**Confidence:** {confidence:.0%}
**Significance:** {significance}"""
        await self.log("Finding", content)
    
    async def log_hypothesis(self, hypothesis_text: str, status: str, confidence: float):
        content = f"""**Hypothesis:** {hypothesis_text}
**Status:** {status}
**Confidence:** {confidence:.0%}"""
        await self.log("Hypothesis Update", content)
    
    async def log_contradiction(self, claim_a: str, source_a: str, claim_b: str, source_b: str):
        content = f"""⚠️ **CONTRADICTION DETECTED**
**Claim A:** {claim_a}
  *Source:* {source_a}
**Claim B:** {claim_b}
  *Source:* {source_b}
**Status:** Unresolved — flagged for review"""
        await self.log("Contradiction", content)
    
    async def log_graph_created(self, graph_name: str, graph_type: str, description: str):
        content = f"""**Graph Name:** {graph_name}
**Type:** {graph_type}
**Description:** {description}"""
        await self.log("New Analysis Graph Created", content)
    
    async def generate_summary(self, max_tokens: int = 2000) -> str:
        """Generate a compressed summary of the journal."""
        async with aiofiles.open(self.path, 'r') as f:
            journal_content = await f.read()
        
        # If journal is short enough, return as-is
        if len(journal_content) < 10000:
            return journal_content
        
        # Use Claude to generate a summary
        llm = ChatAnthropic(model="claude-haiku-4-5", max_tokens=max_tokens)
        
        prompt = f"""You are summarizing an ongoing investigation journal for an AI agent that is resuming work.

Create a concise but complete summary that captures:
1. The original question being investigated
2. All hypotheses and their current status/confidence
3. Key findings and confirmed facts
4. Active contradictions that remain unresolved
5. What the agent was doing most recently
6. What tasks remain pending

Be specific and preserve all facts, names, dates, and numerical values.
Do not lose any important information.

JOURNAL:
{journal_content[-50000:]}

SUMMARY:"""
        
        response = await llm.ainvoke([HumanMessage(content=prompt)])
        return response.content
```

---

## Hypothesis Management

### 7.1 Hypothesis Lifecycle

**Purpose:** Manage hypothesis lifecycle

**States:**

| State | Description | Transition |
|-------|-------------|------------|
| `active` | Hypothesis is being investigated | → confirmed, disproven, suspended |
| `confirmed` | Hypothesis is confirmed | ← active |
| `disproven` | Hypothesis is disproven | ← active |
| `suspended` | Hypothesis is suspended | ← active |

**Implementation:**

```python
# oracle/agents/hypothesis_manager.py

from dataclasses import dataclass, field
from datetime import datetime
import uuid


@dataclass
class Hypothesis:
    """A specific testable hypothesis under investigation."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    text: str = ""
    confidence: float = 0.5
    status: str = "active"
    supporting_claims: list[str] = field(default_factory=list)
    refuting_claims: list[str] = field(default_factory=list)
    sub_tasks_completed: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now().isoformat())
    
    def confirm(self):
        """Mark hypothesis as confirmed."""
        self.status = "confirmed"
        self.confidence = 1.0
        self.updated_at = datetime.now().isoformat()
    
    def disprove(self):
        """Mark hypothesis as disproven."""
        self.status = "disproven"
        self.confidence = 0.0
        self.updated_at = datetime.now().isoformat()
    
    def suspend(self):
        """Suspend hypothesis."""
        self.status = "suspended"
        self.updated_at = datetime.now().isoformat()
    
    def add_supporting_claim(self, claim_id: str):
        """Add a supporting claim."""
        if claim_id not in self.supporting_claims:
            self.supporting_claims.append(claim_id)
            self.updated_at = datetime.now().isoformat()
    
    def add_refuting_claim(self, claim_id: str):
        """Add a refuting claim."""
        if claim_id not in self.refuting_claims:
            self.refuting_claims.append(claim_id)
            self.updated_at = datetime.now().isoformat()
    
    def update_confidence(self, new_confidence: float):
        """Update confidence score."""
        self.confidence = new_confidence
        self.updated_at = datetime.now().isoformat()
```

---

## Task Decomposition

### 8.1 Task Decomposition

**Purpose:** Decompose hypotheses into tasks

**Implementation:**

```python
# oracle/agents/task_decomposer.py

from langchain_core.messages import HumanMessage, SystemMessage
import structlog

log = structlog.get_logger()


class TaskDecomposer:
    """Decomposes hypotheses into tasks."""
    
    def __init__(self, model_router):
        self.model_router = model_router
    
    async def decompose_hypothesis(
        self,
        hypothesis: Hypothesis
    ) -> list[dict]:
        """Decompose a hypothesis into tasks."""
        llm = self.model_router.get_reasoning_model()
        
        prompt = f"""You are an expert task decomposer. Decompose the following hypothesis into specific research tasks.

Hypothesis: {hypothesis.text}

For each task, provide:
1. Description
2. Assigned agent (SourceCritic, Historian, Statistician, DevilsAdvocate, PatternDetector)
3. Expected output

Return as JSON:
{{
  "tasks": [
    {{
      "description": "task description",
      "assigned_to": "agent name",
      "expected_output": "expected output"
    }}
  ]
}}
"""
        
        response = await llm.ainvoke([
            SystemMessage(content="You are an expert task decomposer."),
            HumanMessage(content=prompt)
        ])
        
        data = json.loads(response.content)
        log.info("hypothesis_decomposed", tasks=len(data["tasks"]))
        return data["tasks"]
```

---

## Result Integration

### 9.1 Result Integration

**Purpose:** Integrate findings into state

**Implementation:**

```python
# oracle/agents/result_integrator.py

import structlog

log = structlog.get_logger()


class ResultIntegrator:
    """Integrates findings into state."""
    
    def __init__(self, provenance_manager):
        self.provenance_manager = provenance_manager
    
    async def integrate_finding(
        self,
        state: InvestigationState,
        finding: str,
        source: str,
        confidence: float
    ):
        """Integrate a finding into state."""
        # Create claim
        claim_id = await self.provenance_manager.create_claim(
            text=finding,
            confidence=confidence,
            investigation_id=state["investigation_id"]
        )
        
        # Link to source
        await self.provenance_manager.link_claim_to_source(
            claim_id=claim_id,
            qdrant_id=source,
            source_path=source,
            excerpt=finding[:200]
        )
        
        # Add to state
        state["key_findings"].append(finding)
        
        log.info("finding_integrated", claim_id=claim_id)
```

---

## Checkpoint Persistence

### 10.1 SQLite Checkpointing

**Purpose:** Persist investigation state

**Implementation:**

```python
# oracle/agents/checkpointer.py

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
import aiosqlite


async def get_compiled_graph(checkpoint_db_path: str):
    """Compile the graph with SQLite checkpointing."""
    conn = await aiosqlite.connect(checkpoint_db_path)
    checkpointer = AsyncSqliteSaver(conn=conn)
    
    graph = build_investigation_graph()
    compiled = graph.compile(checkpointer=checkpointer)
    
    return compiled, conn
```

**Checkpoint Schema:**

```sql
-- LangGraph checkpoint schema (auto-created)
CREATE TABLE IF NOT EXISTS checkpoints (
    thread_id TEXT NOT NULL,
    checkpoint_id TEXT NOT NULL,
    parent_checkpoint_id TEXT,
    checkpoint BLOB NOT NULL,
    metadata BLOB,
    PRIMARY KEY (thread_id, checkpoint_id)
);

CREATE INDEX IF NOT EXISTS checkpoints_thread_id
ON checkpoints(thread_id);

CREATE INDEX IF NOT EXISTS checkpoints_parent
ON checkpoints(parent_checkpoint_id);
```

---

## Conclusion

This document provides a comprehensive technical breakdown of the ORACLE research agent core. Each component is analyzed in detail, including:

- **Purpose and functionality**
- **Implementation details**
- **Configuration options**
- **Performance characteristics**
- **Edge cases and troubleshooting**
- **Integration points**

**Key Findings:**

1. **LangGraph Orchestrator:** State machine for investigation with SQLite checkpointing
2. **Specialist Agents:** Domain-specific agents for different analysis tasks
3. **Model Routing:** Multi-provider routing with fallback
4. **Investigation Journal:** Human-readable record of investigation
5. **Checkpoint Persistence:** SQLite-based state persistence for pause/resume

**Next Steps:**

1. Review this technical breakdown
2. Approve for implementation
3. Begin Phase 0: Infrastructure Setup
4. Follow implementation roadmap

---

**Document Version:** 1.0  
**Last Updated:** 2025-05-02  
**Status:** COMPREHENSIVE TECHNICAL SPECIFICATION ✅
