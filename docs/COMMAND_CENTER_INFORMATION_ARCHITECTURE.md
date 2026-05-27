# ORACLE Command Center — Information Architecture

> **Version:** 1.0  
> **Date:** 2026-05-14  
> **Status:** Spec  

---

## 1. Navigation Hierarchy

```
ORACLE Command Center
├── /system (System Dashboard)          ← Default landing page
│   ├── System Health Overview
│   ├── Resource Gauges
│   ├── Worker Pool Grid
│   ├── Message Bus Flow
│   ├── Model Router Status
│   └── Alert Ticker
│
├── /ingestion (Ingestion Pipeline)
│   ├── Pipeline Flow Diagram
│   ├── Document Ledger
│   ├── Parser Status
│   ├── Throughput Timeline
│   ├── Queue Status
│   ├── Error Log
│   └── Bottleneck Analysis
│
├── /investigations (Research Investigations)
│   ├── Investigation List
│   ├── Investigation Detail
│   │   ├── Hypothesis Board
│   │   ├── Timeline / Replay
│   │   ├── Evidence Viewer
│   │   ├── Contradiction Tracker
│   │   └── Agent Activity Feed
│   └── Investigation Controls
│
├── /graph (Knowledge Graph)
│   ├── Graph View (Force-Directed)
│   ├── Named Graphs List (Filter)
│   ├── Entity Inspector
│   ├── GDS Algorithms
│   ├── Query Panel (Cypher)
│   └── Graph Statistics
│
├── /workers (Worker Pool)
│   ├── Worker Card Grid
│   ├── Swarm Topology
│   ├── Task Distribution
│   ├── Resource Heatmap
│   ├── Worker Logs
│   └── Registration Timeline
│
├── /models (LLM Routing)
│   ├── Provider Health
│   ├── Model Status Table
│   ├── Cost Tracker
│   ├── Routing Decisions
│   ├── Latency Comparison
│   ├── Fallback Timeline
│   └── Throughput by Model
│
├── /analytics (Analysis & Comparison)
│   ├── Run Comparison
│   ├── Throughput Trends
│   ├── Latency Percentiles
│   ├── Error Budget
│   ├── Bottleneck Gantt
│   ├── Corpus Growth
│   └── Cost Trends
│
└── /command (Global Command Palette)   ← Cmd+K overlay, not a page
    ├── Search investigations
    ├── Search entities
    ├── Search workers
    ├── Search logs
    ├── Quick actions (pause, resume, restart)
    └── Navigate to pages
```

---

## 2. Page Responsibilities

### /system

**Primary purpose:** Instant situational awareness.

| Responsibility | Detail |
|---|---|
| Aggregate health | Compute a single health score from all subsystem statuses |
| Surface critical information | Show anything broken, degraded, or about to expire |
| Show progress | Active investigations at a glance with completion % |
| Show worker availability | Grid of connected/idle/busy/error workers |
| Show message flow | Sankey of NATS task distribution |
| Show model health | Quick status of LiteLLM providers |
| Communicate alerts | Scrolling ticker of recent alerts, colour-coded by severity |

**Key decisions on this page:** None directly. Actions on this page navigate to the relevant sub-page for intervention.

### /ingestion

**Primary purpose:** Monitor and troubleshoot end-to-end document processing.

| Responsibility | Detail |
|---|---|
| Visualise pipeline stages | Left-to-right DAG showing each stage with live metrics |
| Track document lifecycle | Table of all processed documents with per-file status |
| Monitor throughput | Time-series of parsing, chunking, embedding, extraction rates |
| Surface errors | Filterable error log with stacktraces and trace IDs |
| Identify bottlenecks | Auto-analysis of slowest pipeline stage with impact estimate |
| Monitor queue depth | NATS subject queue sizes and consumer lag |

**Key decisions:** Pause/resume ingestion steps. Force-retry failed documents.

### /investigations

**Primary purpose:** Track research progress and control long-running investigations.

| Responsibility | Detail |
|---|---|
| List all investigations | Sortable table with status, progress, duration, agent count |
| Show investigation state | Full LangGraph state: hypotheses, findings, contradictions |
| Visualise hypothesis lifecycle | Kanban board tracking hypothesis evolution |
| Enable investigation replay | Step through LangGraph checkpoints sequentially |
| Link evidence to claims | Show how each piece of evidence supports or refutes each hypothesis |
| Show agent activity | Live feed of specialist agent work on this investigation |

**Key decisions:** Pause a stalled investigation. Cancel an unpromising one. Review completed results.

### /graph

**Primary purpose:** Explore and query the knowledge graph built from corpus ingestion.

| Responsibility | Detail |
|---|---|
| Visualise entity relationships | Force-directed graph of Neo4j entities and edges |
| Filter by named graph | Sidebar of investigation-scoped sub-graphs |
| Inspect individual entities | Show all properties, relationships, source documents |
| Run graph algorithms | PageRank, Community Detection, Centrality from Neo4j GDS |
| Execute Cypher queries | Interactive query panel with autocomplete |
| Track graph growth | Statistics on node/edge counts over time |

**Key decisions:** None operational. Exploration and analysis tool.

### /workers

**Primary purpose:** Manage the distributed worker pool.

| Responsibility | Detail |
|---|---|
| Show each worker's status | Card grid with health, utilisation, GPU, CPU, heartbeat age |
| Visualise swarm topology | Diagram of Hive Mind → NATS → Workers connections |
| Track task distribution | Per-worker task assignment, completion, failure history |
| Show resource utilisation | Heatmap of GPU/CPU/memory across workers |
| Stream worker logs | Filterable per-worker log output |
| Track membership changes | Timeline of worker join/leave events |

**Key decisions:** Restart a failed worker. Investigate resource hotspots.

### /models

**Primary purpose:** Monitor LLM provider health and model performance.

| Responsibility | Detail |
|---|---|
| Show provider health | Status per provider with latency and last-success timestamp |
| Track model performance | Latency, throughput, error rate per model |
| Monitor costs | Daily spend, per-model spend, budget tracking |
| Log routing decisions | Which tasks went to which models and why |
| Track fallback events | When primary models failed and fallbacks activated |
| Compare model performance | Box plots of latency distribution |

**Key decisions:** Adjust LiteLLM routing config. Enable/disable fallbacks.

### /analytics

**Primary purpose:** Compare runs, study trends, and analyse system behaviour.

| Responsibility | Detail |
|---|---|
| Compare investigation runs | Side-by-side metrics with deltas |
| Show throughput trends | Time-series of all ingestion and processing rates |
| Track latency percentiles | p50/p95/p99 for each subsystem over time |
| Monitor error budget | Error rate by component with alert threshold |
| Visualise bottlenecks | Gantt view of identified bottlenecks |
| Track corpus growth | Cumulative documents, chunks, entities, vectors |
| Track costs over time | Daily and cumulative cost per experiment |

**Key decisions:** Identify optimisation targets. Compare investigation approaches. Report on research outcomes.

---

## 3. Component Hierarchy

```
CommandCenter
├── SideNav
│   ├── NavItem (/system)
│   ├── NavItem (/ingestion)
│   ├── NavItem (/investigations)
│   ├── NavItem (/graph)
│   ├── NavItem (/workers)
│   ├── NavItem (/models)
│   └── NavItem (/analytics)
│
├── TopBar
│   ├── PageTitle
│   ├── ModeToggle (Operator / Analyst)
│   ├── GlobalSearchTrigger
│   ├── WebSocketIndicator
│   └── NotificationBell
│
├── PageRouter
│   │
│   ├── SystemPage
│   │   ├── GridLayout
│   │   │   ├── SystemPulse
│   │   │   ├── MiniGauge (x4: CPU/Mem/Disk/Network)
│   │   │   ├── GPUCards
│   │   │   ├── InvestigationProgressStack
│   │   │   ├── WorkerGrid
│   │   │   ├── SankeyDiagram
│   │   │   ├── ModelStatusTable
│   │   │   └── AlertTicker
│   │   └── ──
│   │
│   ├── IngestionPage
│   │   ├── SplitPane
│   │   │   ├── PipelineDAG
│   │   │   └── DocumentLedger (DataTable)
│   │   └── GridLayout
│   │       ├── ParserStatus
│   │       ├── ThroughputChart
│   │       ├── QueueStatus
│   │       ├── ErrorLog (LogViewer)
│   │       └── BottleneckAnalysis
│   │
│   ├── InvestigationsPage
│   │   ├── SplitPane
│   │   │   ├── InvestigationList (DataTable)
│   │   │   └── InvestigationDetail
│   │   │       ├── StatusHeader
│   │   │       ├── ProgressRing
│   │   │       ├── HypothesisBoard (KanbanBoard)
│   │   │       ├── Timeline
│   │   │       ├── EvidenceViewer
│   │   │       ├── ContradictionTracker
│   │   │       ├── AgentActivityFeed
│   │   │       └── Controls
│   │   └── ──
│   │
│   ├── GraphPage
│   │   ├── ForceGraph
│   │   ├── SplitPane
│   │   │   ├── NamedGraphsList
│   │   │   ├── EntityInspector
│   │   │   ├── GDSControls
│   │   │   └── QueryPanel
│   │   └── GraphStatistics
│   │
│   ├── WorkersPage
│   │   ├── SplitPane
│   │   │   ├── SwarmTopology
│   │   │   └── WorkerCardGrid
│   │   └── GridLayout
│   │       ├── TaskDistributionChart
│   │       ├── ResourceHeatmap
│   │       ├── WorkerLogs (LogViewer)
│   │       └── RegistrationTimeline
│   │
│   ├── ModelsPage
│   │   ├── GridLayout
│   │   │   ├── ProviderHealthCards
│   │   │   ├── ModelTable (DataTable)
│   │   │   ├── CostChart
│   │   │   ├── RoutingDecisionsFeed
│   │   │   ├── LatencyComparison (BoxPlot)
│   │   │   ├── FallbackTimeline (Timeline)
│   │   │   └── ThroughputChart
│   │   └── ──
│   │
│   └── AnalyticsPage
│       ├── DateRangePicker
│       └── GridLayout
│           ├── RunComparison
│           ├── ThroughputTrends
│           ├── LatencyPercentiles
│           ├── ErrorBudget
│           ├── BottleneckGantt
│           ├── CorpusGrowth
│           └── CostTrends
│
└── Overlays
    ├── GlobalSearch (Command Palette)
    ├── ConfirmationModal
    ├── Toast
    └── Tooltip
```

---

## 4. URL Routing Table

| URL | Page | Notes |
|-----|------|-------|
| `/system` | system | Default landing. |
| `/ingestion` | ingestion | Pipeline overview. |
| `/ingestion/ledger` | ingestion | Ledger tab active. |
| `/ingestion/errors` | ingestion | Errors tab active. |
| `/investigations` | investigations | List view. |
| `/investigations/:id` | investigations | Detail view for investigation. |
| `/investigations/:id/timeline` | investigations | Timeline tab. |
| `/investigations/:id/replay` | investigations | Replay mode with params `?from=checkpoint_id` |
| `/graph` | graph | Full graph view with optional filter `?named_graph=...` |
| `/graph/entity/:id` | graph | Entity detail with highlight. |
| `/workers` | workers | Worker overview. |
| `/workers/:id` | workers | Single worker detail. |
| `/models` | models | Model overview. |
| `/analytics` | analytics | Analytics with optional `?from=&to=` and `?compare=id1,id2` |

---

## 5. Data Flow Architecture

```
┌──────────────────────────────────────────────────────────┐
│                    Existing ORACLE Services              │
│  LiteLLM │ NATS JetStream │ PostgreSQL │ Neo4j │ Qdrant  │
└────────────┬────────────────────┬─────────────────────────┘
             │                    │
             ▼                    ▼
┌──────────────────────────────────────────────────────────┐
│              Command Center API Server                   │
│  FastAPI + WebSocket                                     │
│                                                          │
│  /api/v1/*          ───  REST aggregators              │
│  /ws/*             ───  WebSocket push publishers       │
│  /ws/system         ───  Health/resource polling loop    │
│  /ws/ingestion      ───  NATS + coordinator snapshot     │
│  /ws/investigations ───  PostgreSQL checkpoint polling   │
│  /ws/workers        ───  NATS subscription               │
│  /ws/models         ───  LiteLLM health polling          │
│  /ws/alerts         ───  Alert source subscription       │
│  /ws/nats           ───  NATS JetStream metrics          │
└──────────────────────┬───────────────────────────────────┘
                       │
                       │ WebSocket + REST
                       ▼
┌──────────────────────────────────────────────────────────┐
│                    Browser (SPA)                         │
│  React/Vue/Svelte — single page application              │
│  ├── SWR data fetching with stale-while-revalidate       │
│  ├── WebSocket client with auto-reconnect                │
│  ├── State management (centralised store)                │
│  ├── Chart rendering (Recharts / Apache ECharts)         │
│  └── Graph rendering (Three.js / D3-force)               │
└──────────────────────────────────────────────────────────┘
```

---

## 6. State Management Model

The SPA maintains a centralised store with the following structure:

```
State {
  system: {
    health: HealthScore          // aggregated 0-100
    resources: Resources         // cpu, mem, disk, net, gpu
    lastUpdate: ISO timestamp
  }
  ingestion: {
    pipelineStages: StageStatus[]  // per-stage: throughput, error, queue
    ledger: Paginated<Document>
    throughput: TimeSeries[]
    errors: LogEntry[]
    bottlenecks: Bottleneck[]
  }
  investigations: {
    list: InvestigationSummary[]
    selected: InvestigationDetail | null
    checkpoints: Checkpoint[]     // for replay
    replayState: ReplayState | null
  }
  graph: {
    nodes: EntityNode[]          // loaded subset, viewport-limited
    edges: RelationshipEdge[]
    selectedNode: EntityNode | null
    selectedGraph: NamedGraph | null
    filters: GraphFilters
    gdsResults: GDSResult | null
  }
  workers: {
    registry: WorkerInfo[]       // all registered workers
    topology: Link[]            // connection graph
    taskHistory: TaskRecord[]   // recent task assignments
    logs: StreamedLog[]         // per-worker stream
  }
  models: {
    providers: ProviderStatus[]  // per-provider health
    models: ModelStatus[]       // per-model metrics
    costs: DailyCost[]          // daily spending
    routingDecisions: RouteEvent[]
    fallbackEvents: FallbackEvent[]
  }
  analytics: {
    dateRange: DateRange
    comparisonRunIds: string[]  // ids being compared
    metrics: TimeSeries[]       // loaded time series
    runComparison: RunComparison | null
  }
  alerts: {
    recent: Alert[]
    unreadCount: number
  }
  ui: {
    currentPath: string         // current URL
    mode: 'operator' | 'analyst'
    sideNavCollapsed: boolean
    globalSearchOpen: boolean
    activeToasts: Toast[]
    wsStatus: 'connected' | 'reconnecting' | 'disconnected'
  }
}
```

---

**Document Author:** ORACLE Command Center Design Agent  
**Review Cycle:** During Phase 1 implementation
