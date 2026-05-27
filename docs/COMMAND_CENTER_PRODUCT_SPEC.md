# ORACLE Command Center — Product Specification

> **Version:** 1.0  
> **Date:** 2026-05-14  
> **Status:** Spec — awaiting implementation  
> **Audience:** Implementing agents, human reviewers  

---

## 1. Product Vision

The ORACLE Command Center is the single visual and control surface for the entire ORACLE distributed intelligence system. It is not a generic admin dashboard — it is a purpose-built command interface for operating, debugging, analysing, and enjoying a long-running multi-agent swarm.

The system being observed is complex: investigation graphs, NATS message streams, heterogeneous LLM routing, distributed worker pools, vector stores, knowledge graphs, ingestion pipelines, and telemetry spanning multiple hosts. The Command Center must make this complexity **understandable at a glance** and **inspectable at depth**.

---

## 2. Core Principles

| Principle | What it means |
|-----------|---------------|
| **Observability-first** | Every subsystem must emit live data the UI can render. If it cannot be measured, it cannot be shown. |
| **Progressive disclosure** | Start with a system-level overview. Click into any element to reveal deeper detail. Three levels: Overview → Detail → Raw. |
| **Trace everything to its source** | Every data point on the UI links back to the originating component, log line, checkpoint, or message. No orphan numbers. |
| **Real-time by default** | All panels update live via WebSocket. The default refresh interval is 1 second for heartbeat data, 5 seconds for throughput, 30 seconds for cumulative stats. |
| **Operator AND analyst modes** | Operator mode prioritises current state, alerts, and controls. Analyst mode prioritises historical trends, comparisons, and deep inspection. |
| **Zero empty-state despair** | Every screen has a meaningful empty state that explains what data will appear and how to trigger it. |
| **Performance is a feature** | The Command Center itself must never lag. Heavy data is paginated, virtualised, and cached. The UI stays at 60 fps. |
| **Beautiful, not bland** | This is a system people will leave open on a second monitor for hours. It must be visually rewarding to watch. |

---

## 3. Visual Design Direction

### 3.1 Design Inspiration

The Command Center draws from three design systems, transformed into an original composition:

| Influence | What we take | What we change |
|-----------|-------------|----------------|
| **Linear** | Ultra-clean dark surfaces, precise typography, purple accent | Softer surfaces — less sterile, more warmth |
| **ElevenLabs** | Subtle gradients, audio-waveform kinetic elements, cinematic depth | Replace audio motif with data-flow motif |
| **Supabase** | Developer-first dashboard density, emerald-green accent, code-friendly | Our accent is a different identity (teal-violet) |

### 3.2 Color System

```
:root {
  --bg-primary:    #0a0a0f;     /* Near-black, slight blue shift */
  --bg-secondary:  #12121a;     /* Card surfaces */
  --bg-tertiary:   #1a1a26;     /* Hover / active surfaces */
  --bg-elevated:   #222233;     /* Modals, dropdowns */

  --text-primary:  #e8e8f0;     /* Main text */
  --text-secondary:#9494a8;     /* Descriptions, labels */
  --text-muted:    #5a5a72;     /* De-emphasised values */

  --accent:        #7c6aef;     /* Primary accent — violet */
  --accent-glow:   rgba(124, 106, 239, 0.15);

  --success:       #34d399;     /* Emerald */
  --warning:       #fbbf24;     /* Amber */
  --error:         #fb7185;     /* Rose */
  --info:          #22d3ee;     /* Cyan */

  --border:        #2a2a3d;
  --border-hover:  #3e3e55;

  --mono:          'JetBrains Mono', 'Fira Code', monospace;
  --sans:          'Inter', system-ui, -apple-system, sans-serif;
}
```

### 3.3 Component Treatment

- **Cards:** Flat surfaces with subtle top-border accent. No shadows except on modals.
- **Sparklines:** Inline mini-charts for trend context (8 values, 48×16px).
- **Status dots:** Pulsing glow on active items. Static for stable.
- **Tables:** Compact, monospaced values, zebra rows only at 20+ rows. Hover highlights full row.
- **Badges:** Pill-shaped, semantic colors. Max three per row before overflow menu.
- **Graphs:** Force-directed for knowledge graph. Sankey for message flow. Area/line for time series.

---

## 4. Main Pages

The Command Center has **7 primary pages**, accessed via a left sidebar navigation.

### 4.1 Page: SYSTEM (Home)

**Purpose:** At-a-glance system health. The page you leave open on your second monitor.

**Layout:** Full-screen grid, 4-column at desktop, 2-column at tablet.

**Panels:**

| Panel | Data Source | Update | Visual |
|-------|-------------|--------|--------|
| System pulse | Custom API | 1s | Central glowing orb (healthy = slow violet pulse, degraded = amber strobe, critical = red pulse) |
| CPU / Memory / Disk / Network | Custom API (Node Exporter) | 5s | Four mini-gauges with sparkline history |
| GPU status | Custom API (nvidia-smi) | 5s | Per-GPU VRAM bar + temperature badge |
| Active investigations | LangGraph + PostgreSQL | 5s | Stack of investigation cards with progress bar and status badge |
| Worker pool status | NATS + worker registry | 5s | Grid of worker dots (green/yellow/red) with hostname labels |
| Message bus throughput | NATS JetStream metrics | 5s | Sankey diagram: Tasks → Workers → Results with flow velocity |
| Model router health | LiteLLM Gateway API | 10s | Table of models with latency, RPM used, error rate |
| Recent alerts | Alert API | Event-driven | Scrolling ticker (last 10 alerts, newest first) |

### 4.2 Page: INGESTION

**Purpose:** Monitor the full document ingestion pipeline end-to-end.

**Layout:** Left-to-right pipeline diagram + detail panels below.

**Panels:**

| Panel | Data Source | Visual |
|-------|-------------|--------|
| Pipeline flow diagram | IngestionCoordinator | Directed acyclic graph: Discovery → Parse → Chunk → Embed → Extract → Vector Write → Graph Write. Each node shows current throughput, queue depth, and error rate. |
| Document ledger | PostgreSQL ledger table | Paginated table: file_path, status, chunks, entities, vectors, written_at. Filterable and searchable. |
| Parser status | IngestionCoordinator | Per-parser-instance health, documents parsed/hour, error breakdown by file type |
| Throughput timeline | Metrics API | Multi-line chart: parsing rate, chunking rate, embedding rate, extraction rate over time |
| Queue status | NATS JetStream | Pending messages per subject, oldest pending age, consumer lag |
| Error log | Structured JSON logs | Filterable error stream with stacktraces clickable to raw log |
| Bottleneck analysis | Performance profiler | Auto-detected bottlenecks ranked by impact, with suggested fixes |

### 4.3 Page: INVESTIGATIONS

**Purpose:** Track and control all active and past LangGraph investigations.

**Layout:** Sidebar investigation list + main detail panel.

**Panels:**

| Panel | Data Source | Visual |
|-------|-------------|--------|
| Investigation list | PostgreSQL investigations table | Sortable table: name, question, status, completion%, created, agents, duration. Click to select. |
| Investigation detail | LangGraph state | Status header, progress ring, hypothesis count, findings count, evidence count, contradiction count |
| Hypothesis board | InvestigationState | Kanban: Proposed → Testing → Supported → Refuted. Each hypothesis is a card with confidence bar and supporting/attacking evidence links |
| Timeline | LangGraph checkpoints | Vertical timeline of checkpoint events. Click any checkpoint to see full state at that point. Supports "replay" — step through checkpoints sequentially |
| Evidence viewer | InvestigationState | Paginated list of evidence items with source, type, and linked claims |
| Contradiction tracker | InvestigationState | Paired view: Claim A vs Claim B, with evidence for each and current resolution status |
| Agent activity | NATS agent messages | Activity feed: which agents are working on what, heartbeats, findings submitted |
| Controls | API commands | Pause, resume, cancel buttons. Danger confirmation modal for destructive actions |

### 4.4 Page: KNOWLEDGE GRAPH

**Purpose:** Visualise and query the Neo4j knowledge graph built from corpus ingestion.

**Layout:** Full-screen graph viewer with sidebar controls.

**Panels:**

| Panel | Data Source | Visual |
|-------|-------------|--------|
| Graph view | Neo4j API | Force-directed 3D graph. Nodes are entities (colored by type). Edges are relationships. Zoom, pan, click to inspect. Node clusters auto-group by named graph |
| Named graphs | PostgreSQL named_graphs table | Sidebar list of named graphs with node/edge counts and descriptions. Select to filter graph view |
| Entity inspector | Neo4j API | Detail panel on node click: all properties, relationships (inbound + outbound), linked documents |
| GDS algorithms | KnowledgeGraph GDS module | Run Community Detection, PageRank, Centrality on selected subgraph. Results overlay on graph |
| Query panel | Neo4j browser-style | Cypher input with autocomplete. Results as table or sub-graph. Query history |
| Statistics | Neo4j API | Total nodes, edges, types, oldest/newest entity, ingestion rate into graph |

### 4.5 Page: WORKERS

**Purpose:** Monitor and manage the distributed worker pool.

**Layout:** Grid of worker cards + aggregate charts.

**Panels:**

| Panel | Data Source | Visual |
|-------|-------------|--------|
| Worker cards | Worker registry + NATS heartbeats | Grid. Each card: hostname, status (idle/busy/error), active tasks, GPU VRAM, CPU%, last heartbeat age |
| Swarm topology | NATS + worker registry | Network diagram showing Hive Mind → NATS → Workers with connection status lines |
| Task distribution | NATS task stream | Chart: tasks assigned vs completed vs failed per worker over time |
| Resource heatmap | Worker metrics | 2D heatmap: workers (x-axis) vs resources (y-axis). Color intensity = utilisation |
| Worker logs | Structured logs | Per-worker log stream with level filtering |
| Registration timeline | Worker registry | Timeline showing when workers joined/left the swarm |

### 4.6 Page: MODELS

**Purpose:** Monitor LLM routing, provider health, costs, and performance.

**Layout:** Provider overview + per-model drill-down.

**Panels:**

| Panel | Data Source | Visual |
|-------|-------------|--------|
| Provider health | LiteLLM Gateway health API | Status cards per provider (OpenAI, Anthropic, Google, local). Green/yellow/red with latency and last-success timestamp |
| Model table | LiteLLM config + metrics | Sortable table: model name, provider, RPM limit, RPM used, avg latency, error rate, fallback chain |
| Cost tracker | LiteLLM cost tracking | Daily spend chart, per-model spend, running total, budget vs actual |
| Routing decisions | LiteLLM logs | Stream: task_type → selected_model → latency → result. Filterable by task type, model, time |
| Latency comparison | Metrics API | Box plot of latency distributions across models |
| Fallback events | LiteLLM fallback events | Timeline of fallback activations: primary model failed → fallback succeeded/failed |
| Throughput by model | Metrics API | Bar chart: tokens/second per model over last 24h |

### 4.7 Page: ANALYTICS

**Purpose:** Compare experiment runs, study performance trends, and analyse system behaviour over time.

**Layout:** Dashboard with configurable date range and comparison mode.

**Panels:**

| Panel | Data Source | Visual |
|-------|-------------|--------|
| Run comparison | Experiment registry | Side-by-side comparison of 2-4 runs. Metrics overlaid, deltas highlighted |
| Throughput trends | Metrics time series | Multi-line chart: all throughput metrics over selected date range |
| Latency percentiles | Metrics API | p50/p95/p99 latency over time for each subsystem (NATS, Qdrant, Neo4j, LangGraph) |
| Error budget | Metrics API | Stacked area chart: error rate by component. Threshold line at alert level |
| Bottleneck timeline | Performance profiler | Gantt-style view of identified bottlenecks across time |
| Corpus growth | Ledger table | Charts: total documents, total chunks, total entities, total vectors over time |
| Cost trends | LiteLLM + experiment data | Daily cost per experiment, cumulative cost, cost-per-investigation |

---

## 5. User Flows

### 5.1 Operator Mode (Default)

The operator is running the system and needs to know: **is everything working right now?**

1. Open Command Center → land on SYSTEM page
2. Glance at system pulse (one number: overall health)
3. Check alerts ticker — anything requiring attention?
4. If a worker is red, click it → navigate to WORKERS page with that worker pre-selected
5. View worker logs, see error, decide: restart or investigate further
6. If restarting, use control button → confirmation → system page updates in real time

### 5.2 Analyst Mode

The analyst is studying investigation results and system performance over time.

1. Toggle to Analyst Mode (top-right toggle)
2. Navigate to ANALYTICS page
3. Select date range (last 7 days, last 30 days, custom)
4. Select runs to compare (checkboxes from investigation list)
5. View overlaid metrics: throughput, latency, error rate
6. Click a bottleneck event on the timeline → drill into the checkpoint log for that moment
7. Export comparison data as CSV/JSON

### 5.3 Deep Inspection Flow

The investigator needs to trace the full lifecycle of a specific entity.

1. Navigate to KNOWLEDGE GRAPH page
2. Use search to find entity by name or type
3. Click the entity node → Entity Inspector opens
4. Inspector shows: properties, relationships, first/last seen, source documents
5. Click relationship → navigate to connected entity with edge label highlighted
6. Click source document link → navigate to INGESTION page, document ledger row highlighted
7. Document row shows: parse time, chunk count, embedding count, extraction results
8. Click trace_id → open log viewer filtered to that trace

### 5.4 Investigation Replay Flow

The researcher wants to review how an investigation evolved.

1. Navigate to INVESTIGATIONS page
2. Select investigation from list
3. Scroll to Timeline panel
4. Click "Replay" button
5. System steps through checkpoints one per second
6. At each step: hypothesis board updates, evidence list grows, agent activity feed scrolls
7. Pause at any point with spacebar
8. Inspect full state at paused checkpoint (JSON viewer)

---

## 6. Component Inventory

### 6.1 Layout Components

| Component | Description |
|-----------|-------------|
| SideNav | Left sidebar navigation with page icons and labels. Collapsible to icon-only. Shows alert count badge. |
| TopBar | Page title, mode toggle (Operator/Analyst), global search, notification bell, dark mode indicator (always dark). |
| GridLayout | Responsive CSS grid container. 4 columns at 1920px+, 3 at 1440px, 2 at 768px, 1 at mobile. |
| Card | Base container for panels. Header with title + action button, body, optional footer with metadata. |
| SplitPane | Two-panel horizontal or vertical split with draggable divider. |
| TabBar | Inline tabs for switching between sub-views within a page. |

### 6.2 Data Display Components

| Component | Description |
|-----------|-------------|
| SystemPulse | Central animated orb representing overall system health. Pulse speed and colour encode health. |
| MiniGauge | Circular gauge (60px) showing single metric value with target zone and sparkline ring. |
| Sparkline | Inline 8-point line chart (48×16px) showing recent trend on single metric. |
| StatusBadge | Coloured pill: running/idle/error/degraded with optional tooltip. |
| ProgressRing | Circular progress indicator for investigation completion. |
| DataTable | Virtualised table with sortable columns, column resize, row hover highlight, pagination. Supports 10k+ rows. |
| Timeline | Vertical timeline with timestamped events. Expandable detail on click. |
| KanbanBoard | 4-column board for hypothesis states. Draggable cards (future phase). |
| SankeyDiagram | Flow diagram showing message throughput between NATS subjects. |
| ForceGraph | Interactive force-directed graph for Neo4j visualisation. WebGL rendered. |
| Heatmap | 2D colour grid for resource utilisation across workers. |
| BoxPlot | Statistical distribution display for latency comparison. |
| MetricCard | Single metric value with label, unit, change indicator (% vs previous period). |
| AlertTicker | Horizontally scrolling bar of recent alerts. Pauses on hover. |
| LogViewer | Streaming log output with level-based colouring, filter by level/component/trace_id, follow mode, copy line. |
| JSONViewer | Collapsible JSON tree viewer for raw state inspection. Syntax highlighted. |

### 6.3 Interaction Components

| Component | Description |
|-----------|-------------|
| GlobalSearch | Command palette (Cmd+K). Search across investigations, entities, workers, logs, metrics. Fuzzy matching. |
| DateRangePicker | Start/end date selector with presets (24h, 7d, 30d, custom). |
| ConfirmationModal | Dialog for destructive actions (pause/resume/cancel). Requires typing action name for confirmation. |
| Tooltip | Contextual tooltip on hover. Rich tooltips can show mini charts or status tables. |
| Toast | Temporary notification for actions completed or errors. |
| WebSocketIndicator | Small dot in TopBar showing WebSocket connection status. Amber when reconnecting. |

---

## 7. Data Sources

| Data Source | Protocol | Data Provided | Consumed By |
|-------------|----------|---------------|-------------|
| LiteLLM Gateway API | HTTP/REST | Model list, health, costs, routing decisions | Models page |
| NATS JetStream | NATS subscription + REST snapshot | Task queue depth, worker heartbeats, agent messages | System, Workers, Ingestion pages |
| PostgreSQL (investigations) | HTTP/REST (via Command Center API) | Investigation list, hypotheses, results, checkpoints | Investigations page |
| LangGraph state | HTTP/REST (via Command Center API) | Current investigation state, checkpoint history | Investigations page |
| Neo4j API | Neo4j HTTP API + Bolt | Graph data, entity queries, GDS results | Knowledge Graph page |
| Qdrant API | Qdrant REST API | Vector collection stats, search results | Ingestion page (secondary) |
| Structured JSON logs | File tailing or Loki API | Application logs | All pages (log panels) |
| Prometheus metrics | Prometheus HTTP API | Time series for all metrics | Analytics page |
| nvidia-smi | Shell or NVML wrapper | GPU VRAM, temperature, utilisation | System, Workers pages |
| Custom API (System metrics) | HTTP/REST | CPU, memory, disk, network | System page |
| IngestionCoordinator | HTTP/REST + WebSocket | Pipeline stage status, throughput, errors | Ingestion page |

---

## 8. API Requirements

The Command Center needs a backend API layer (separate from existing services) that aggregates data from all sources and pushes live updates via WebSocket.

### 8.1 REST Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/v1/system/health` | Aggregated system health score + component statuses |
| GET | `/api/v1/system/resources` | CPU/memory/disk/network/GPU current values |
| GET | `/api/v1/investigations` | List all investigations with filters |
| GET | `/api/v1/investigations/:id` | Full investigation state |
| GET | `/api/v1/investigations/:id/checkpoints` | Checkpoint timeline for replay |
| GET | `/api/v1/investigations/:id/hypotheses` | Hypotheses with status and confidence |
| GET | `/api/v1/workers` | List all workers with current status |
| GET | `/api/v1/workers/:id` | Single worker detail + recent logs |
| POST | `/api/v1/workers/:id/:action` | Control: pause, resume, restart |
| GET | `/api/v1/models` | Model list with health and metrics |
| GET | `/api/v1/models/costs` | Cost summary by day/model/provider |
| GET | `/api/v1/ingestion/pipeline` | Current pipeline stage statuses |
| GET | `/api/v1/ingestion/ledger` | Document ledger with pagination/filters |
| GET | `/api/v1/graph/entities` | Entity search and listing |
| GET | `/api/v1/graph/:entityId` | Single entity with relationships |
| GET | `/api/v1/graph/named-graphs` | List of named graphs |
| GET | `/api/v1/graph/gds/:algorithm` | Run GDS algorithm on subgraph |
| GET | `/api/v1/analytics/metrics` | Time series metrics for date range |
| GET | `/api/v1/analytics/compare` | Compare 2+ investigation runs |
| GET | `/api/v1/alerts` | Recent alerts with filters |
| POST | `/api/v1/investigations/:id/:action` | Control: pause, resume, cancel |

### 8.2 WebSocket Channels

| Channel | Event Types | Frequency |
|---------|-------------|-----------|
| `/ws/system` | `health_update`, `resource_update` | 1-second |
| `/ws/ingestion` | `stage_update`, `throughput_update`, `error` | 2-second |
| `/ws/investigations/:id` | `state_update`, `hypothesis_change`, `evidence_added`, `checkpoint` | 1-second |
| `/ws/workers` | `worker_register`, `worker_deregister`, `heartbeat`, `task_start`, `task_complete` | Event-driven (heartbeats every 5s) |
| `/ws/models` | `provider_status_change`, `routing_decision`, `cost_update` | Event-driven |
| `/ws/alerts` | `alert` | Event-driven |
| `/ws/nats` | `queue_depth_change`, `consumer_lag_update` | 5-second |

---

## 9. Live Update Strategy

| Layer | Mechanism | Fall-back |
|-------|-----------|-----------|
| WebSocket | Primary push channel for all real-time data | Periodic HTTP polling (10s interval) |
| Reconnection | Exponential backoff: 1s → 2s → 4s → 8s → 30s max | Persistent amber indicator, data shows "last updated X ago" |
| State reconciliation | On reconnect, fetch full state snapshot, then resume delta stream | Compare server-side version vector with client-side |
| Debouncing | UI debounces rapid updates to same metric at 500ms | Last value wins, intermediate values skipped |
| Virtualisation | Tables and lists use windowed rendering (show only visible rows) | Disabled below 100 rows |
| Caching | SWR strategy: show stale data immediately, revalidate in background | Cache with 30s TTL, stale-while-revalidate |

---

## 10. Knowledge Graph Visualisation Requirements

- **Rendering:** WebGL via Three.js or D3-force with canvas. Must handle 10k+ nodes at 30fps.
- **Layout:** Force-directed with gravity, collision detection, and link distance optimisation.
- **Interactions:** Pan (drag), zoom (scroll), select (click), multi-select (shift+click), lasso select (drag with modifier).
- **Node encoding:** Color = entity type. Size = centrality or connection count. Label = always visible at close zoom, hidden at far zoom.
- **Edge encoding:** Color = relationship type. Thickness = relationship weight or count. Dashed = inferred/unconfirmed. Solid = extracted directly.
- **Clustering:** Auto-cluster nodes into named graphs with enclosing boundary. Collapse/expand clusters.
- **Filtering:** Filter by entity type, named graph, relationship type, date range, confidence threshold.
- **Export:** Export current view as SVG or PNG. Export subgraph data as JSON.

---

## 11. Investigation Timeline / Replay Requirements

- **Data source:** LangGraph PostgreSQL checkpoints
- **Granularity:** One event per checkpoint (super-step boundary)
- **Controls:** Play/pause, step forward, step backward, speed (1x, 2x, 5x, 10x), scrubber
- **State sync:** At each replay point, update all panels (hypothesis board, evidence list, agent feed) to show state at that checkpoint
- **Comparison mode:** Overlay two replay timelines to compare investigation approaches
- **Snapshot:** At any point during replay, save current state snapshot for reference
- **Export:** Export replay as JSON sequence for offline analysis

---

## 12. Experiment / Benchmark Comparison Requirements

- **Selection:** Choose 2-4 investigation runs from a list
- **Metrics shown:** Duration, documents processed, hypotheses generated, supported/refuted ratio, cost, tokens consumed, accuracy score (if available)
- **Visualisation:** Side-by-side metric bars with deltas highlighted. Overlaid time-series for throughput and latency. Radar chart for multi-metric comparison.
- **Statistical summary:** Mean, median, variance for numeric metrics across runs
- **Export:** CSV, JSON, or shareable URL with comparison encoded in query params

---

## 13. Accessibility and Performance Constraints

| Constraint | Target |
|------------|--------|
| First paint | < 500ms |
| Interactive | < 2s |
| WebSocket reconnect | < 3s |
| Graph render (10k nodes) | < 3s initial, 30fps after |
| Table virtualisation | 10k+ rows without scroll lag |
| Color contrast | WCAG AA (4.5:1 for text) |
| Reduced motion | Respects `prefers-reduced-motion` — disable all animations |
| Keyboard navigation | All interactive elements reachable via Tab, Enter, Escape |
| Screen reader | ARIA labels on all data panels, live regions for real-time updates |
| Mobile | Read-only mode at 768px+. Operator controls hidden on small screens. |

---

## 14. Empty States, Loading States, Error States

### 14.1 Empty States

Every page and panel must have a designed empty state:

| Page | Empty State Message |
|------|--------------------|
| SYSTEM | "ORACLE is booting. System monitors will appear here once all services connect." |
| INGESTION | "No documents in the corpus yet. Point the pipeline at a directory to begin ingestion." |
| INVESTIGATIONS | "No investigations started. Submit a question to begin research." |
| KNOWLEDGE GRAPH | "No entities extracted yet. The graph will populate as ingestion processes documents." |
| WORKERS | "No workers connected. Start a worker with `orchestrate worker start` to join the swarm." |
| MODELS | "No model providers configured. Set up LiteLLM Gateway to model routing here." |
| ANALYTICS | "No completed runs to compare. Analytics will appear after investigations finish." |

### 14.2 Loading States

- **Initial page load:** Skeleton screens matching the target layout shape.
- **Data refresh:** Inline spinner only in the affected panel. No full-page spinner.
- **Graph loading:** Progressive render — show nodes as they load, edges when available, labels last.
- **Table loading:** Show row skeletons matching column count.

### 14.3 Error States

- **API failure:** Red banner at top of panel with error message, retry button, and timestamp.
- **WebSocket disconnect:** Amber indicator in TopBar. Panels show "reconnecting..." banner.
- **Service down:** Card-level "X is unreachable — last known state shown" with "check health" button.
- **Query timeout:** "This query timed out. Try narrowing the date range or simplifying filters."

---

## 15. Phased Implementation Plan

### Phase 1: Foundation (Backend + Shell)
- Command Center API server (FastAPI)
- WebSocket connection layer
- Basic shell layout: SideNav, TopBar, page routing
- SYSTEM page (health + resource gauges)
- WebSocket health polling

### Phase 2: Ingestion + Workers
- INGESTION page with pipeline diagram and ledger
- WORKERS page with worker cards and topology diagram
- Real-time WebSocket feeds for ingestion and worker data
- Error log streaming

### Phase 3: Investigations
- INVESTIGATIONS page with investigation list and detail
- Hypothesis board
- Timeline with replay controls
- Agent activity feed
- Investigation controls (pause/resume/cancel)

### Phase 4: Knowledge Graph
- KNOWLEDGE GRAPH page with WebGL force-directed graph
- Entity inspector
- Named graph filters
- Cypher query panel
- GDS algorithm interface

### Phase 5: Models + Analytics
- MODELS page with provider health and cost tracking
- ANALYTICS page with run comparison and trend charts
- Global search (Cmd+K command palette)
- Date range picker with comparison mode

### Phase 6: Polish
- Fine-tuned visual design system
- Animations and transitions
- Empty/loading/error states
- Keyboard navigation and accessibility
- Mobile responsive layout
- Performance optimisation (virtualisation, caching)

---

## 16. Follow-up Kanban Tasks to Create

| # | Title | Assignee | Priority | Depends On |
|---|-------|----------|----------|------------|
| 1 | Build Command Center API server (FastAPI + WebSocket) | `backend-dev` | P0 | — |
| 2 | Implement SYSTEM page with health dashboard | `frontend-dev` | P0 | Task 1 |
| 3 | Implement INGESTION page layout + pipeline diagram | `frontend-dev` | P1 | Task 1 |
| 4 | Implement WORKERS page with topology diagram | `frontend-dev` | P1 | Task 1 |
| 5 | Implement INVESTIGATIONS page with hypothesis board + replay | `frontend-dev` | P1 | Task 1 |
| 6 | Implement KNOWLEDGE GRAPH page with WebGL renderer | `frontend-dev` | P2 | Task 1 |
| 7 | Implement MODELS page with cost tracking | `frontend-dev` | P2 | Task 1 |
| 8 | Implement ANALYTICS page with run comparison | `frontend-dev` | P2 | Tasks 1-7 |
| 9 | Build global command palette (Cmd+K) | `frontend-dev` | P2 | Task 1 |
| 10 | Accessibility audit and mobile responsive pass | `frontend-dev` | P3 | Tasks 2-8 |

---

## 17. Residual Risks

| Risk | Impact | Mitigation |
|------|--------|------------|
| Neo4j graph rendering at scale (>50k nodes) | High | Implement server-side clustering and viewport-limited rendering. Client never receives the full graph. |
| WebSocket connection overload (many concurrent tabs) | Medium | Server-side rate limiting, connection pooling, shared state between tabs via BroadcastChannel API. |
| Real-time data volume overwhelming browser | Medium | Debounce updates, virtualise lists, use canvas for graphs, batch WebSocket messages. |
| LiteLLM Gateway health endpoint not existing yet | Medium | Command Center API polls LiteLLM proxy directly via HTTP. Can start with basic health checks and enhance later. |
| LangGraph checkpoint replay performance | Low to Medium | Checkpoints are already persisted to PostgreSQL. Query with efficient indexing. Replay is sequential read. |
| Design complexity exceeding implementation budget | Medium | Phase the implementation strictly. Phase 1 (SYSTEM page + API) must ship before adding visual complexity. |

---

**Document Author:** ORACLE Command Center Design Agent  
**Review Cycle:** At each implementation phase milestone  
**Next Review:** When Phase 1 implementation begins
