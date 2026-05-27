# ORACLE Command Center — UI Implementation Plan

> **Version:** 1.0  
> **Date:** 2026-05-14  
> **Status:** Spec — ready for implementation  

---

## 1. Technology Stack

### 1.1 Backend (Command Center API)

| Component | Technology | Rationale |
|---|---|---|
| API framework | FastAPI (Python) | Async, auto-generates OpenAPI spec, native WebSocket support, already in project Python ecosystem |
| WebSocket | websockets library (via FastAPI) | Native FastAPI WebSocket, reliable, well-tested |
| PostgreSQL access | asyncpg | Async PostgreSQL driver, supports connection pooling |
| NATS access | nats-py | Official Python NATS client, supports JetStream subscriptions |
| Neo4j access | neo4j driver (official Python) | Bolt protocol, async support |
| System monitoring | psutil + pynvml | Standard Python libraries for system/GPU metrics |
| Time series storage | PostgreSQL partitioned table | No separate TSDB needed; simple and sufficient for 90-day retention |

### 1.2 Frontend (SPA)

| Component | Technology | Rationale |
|---|---|---|
| Framework | React + Vite | Mature ecosystem, excellent chart/graph library support, fast dev server |
| Routing | React Router | Standard, stable |
| State management | Zustand | Lightweight, simpler than Redux, sufficient for this scope |
| Data fetching | SWR | Built-in caching, stale-while-revalidate, deduplication |
| WebSocket | Native WebSocket + Zustand store | Simple push-to-store integration |
| Charts | Apache ECharts | Handles time-series, box plots, sankey diagrams, heatmaps — all we need in one library |
| Graph rendering | ForceGraph 2D/3D (D3 force layout + canvas) | Handles 10k+ nodes, WebGL option for larger |
| Tables | @tanstack/react-table (headless) + custom rendering | Virtualised, sortable, flexible |
| Design system | Custom CSS + CSS variables | Full control over the visual identity. No Tailwind — we want a bespoke look, not generic utility classes |
| Icons | Lucide React | Consistent, professional, well-maintained |

**Why this stack over alternatives:**
- Could use Vue/Svelte instead of React — functionally equivalent for this use case. React was chosen for the chart/table ecosystem maturity.
- Could use Tailwind instead of custom CSS — but we want a polished, unique look that doesn't look like every other startup dashboard.
- Apache ECharts over Chart.js/recharts — ECharts supports Sankey, heatmap, and box plot natively in one package.

---

## 2. Project Structure

```
oracle/command-center/
├── api/                          # Backend API server
│   ├── main.py                   # FastAPI app, routing, WebSocket setup
│   ├── config.py                 # API configuration (ports, service URLs)
│   ├── models/                   # Pydantic response models
│   │   ├── system.py
│   │   ├── ingestion.py
│   │   ├── investigations.py
│   │   ├── workers.py
│   │   ├── models.py
│   │   ├── analytics.py
│   │   └── alerts.py
│   ├── routers/                  # FastAPI route handlers
│   │   ├── system.py
│   │   ├── ingestion.py
│   │   ├── investigations.py
│   │   ├── graph.py
│   │   ├── workers.py
│   │   ├── models.py
│   │   ├── analytics.py
│   │   └── alerts.py
│   ├── websocket/                # WebSocket handlers
│   │   ├── system.py             # /ws/system
│   │   ├── ingestion.py          # /ws/ingestion
│   │   ├── investigations.py     # /ws/investigations/:id
│   │   ├── workers.py            # /ws/workers
│   │   ├── models.py             # /ws/models
│   │   ├── alerts.py             # /ws/alerts
│   │   └── nats.py               # /ws/nats
│   ├── collectors/               # Data collectors/pollers
│   │   ├── system_collector.py   # CPU, memory, disk, network, GPU
│   │   ├── nats_collector.py     # NATS JetStream metrics
│   │   ├── litellm_collector.py  # LiteLLM health, cost, routing
│   │   ├── neo4j_collector.py    # Neo4j statistics
│   │   └── metrics_collector.py  # Aggregates all metrics, pushes to WebSocket
│   └── services/                 # Service layer
│       ├── investigation_service.py
│       ├── graph_service.py
│       └── ledger_service.py
│
├── frontend/                     # Frontend SPA
│   ├── public/
│   │   └── favicon.svg
│   ├── src/
│   │   ├── main.tsx              # App entry point
│   │   ├── App.tsx               # Root component with routing
│   │   ├── routes.tsx            # Route definitions
│   │   ├── components/           # Shared UI components
│   │   │   ├── layout/
│   │   │   │   ├── SideNav.tsx
│   │   │   │   ├── TopBar.tsx
│   │   │   │   ├── GridLayout.tsx
│   │   │   │   ├── Card.tsx
│   │   │   │   └── SplitPane.tsx
│   │   │   ├── data-display/
│   │   │   │   ├── SystemPulse.tsx
│   │   │   │   ├── MiniGauge.tsx
│   │   │   │   ├── Sparkline.tsx
│   │   │   │   ├── StatusBadge.tsx
│   │   │   │   ├── ProgressRing.tsx
│   │   │   │   ├── DataTable.tsx
│   │   │   │   ├── Timeline.tsx
│   │   │   │   ├── KanbanBoard.tsx
│   │   │   │   ├── SankeyDiagram.tsx
│   │   │   │   ├── ForceGraph.tsx
│   │   │   │   ├── Heatmap.tsx
│   │   │   │   ├── BoxPlot.tsx
│   │   │   │   ├── MetricCard.tsx
│   │   │   │   ├── AlertTicker.tsx
│   │   │   │   ├── LogViewer.tsx
│   │   │   │   └── JSONViewer.tsx
│   │   │   ├── interaction/
│   │   │   │   ├── GlobalSearch.tsx
│   │   │   │   ├── DateRangePicker.tsx
│   │   │   │   ├── ConfirmationModal.tsx
│   │   │   │   ├── Toast.tsx
│   │   │   │   ├── Tooltip.tsx
│   │   │   │   └── WebSocketIndicator.tsx
│   │   │   └── empty-states/
│   │   │       ├── EmptyState.tsx
│   │   │       ├── LoadingSkeleton.tsx
│   │   │       ├── ErrorBanner.tsx
│   │   │       └── DisconnectedBanner.tsx
│   │   ├── pages/                # Page components
│   │   │   ├── SystemPage/
│   │   │   │   ├── index.tsx
│   │   │   │   ├── SystemPulsePanel.tsx
│   │   │   │   ├── ResourceGauges.tsx
│   │   │   │   ├── InvestigationStack.tsx
│   │   │   │   ├── WorkerGrid.tsx
│   │   │   │   ├── MessageBusSankey.tsx
│   │   │   │   ├── ModelStatusTable.tsx
│   │   │   │   └── AlertTickerPanel.tsx
│   │   │   ├── IngestionPage/
│   │   │   │   ├── index.tsx
│   │   │   │   ├── PipelineDAG.tsx
│   │   │   │   ├── DocumentLedger.tsx
│   │   │   │   ├── ParserStatus.tsx
│   │   │   │   ├── ThroughputChart.tsx
│   │   │   │   ├── QueueStatus.tsx
│   │   │   │   ├── ErrorLog.tsx
│   │   │   │   └── BottleneckAnalysis.tsx
│   │   │   ├── InvestigationsPage/
│   │   │   │   ├── index.tsx
│   │   │   │   ├── InvestigationList.tsx
│   │   │   │   ├── InvestigationDetail.tsx
│   │   │   │   ├── HypothesisBoard.tsx
│   │   │   │   ├── InvestigationTimeline.tsx
│   │   │   │   ├── ReplayControls.tsx
│   │   │   │   ├── EvidenceViewer.tsx
│   │   │   │   ├── ContradictionTracker.tsx
│   │   │   │   └── AgentActivityFeed.tsx
│   │   │   ├── GraphPage/
│   │   │   │   ├── index.tsx
│   │   │   │   ├── GraphView.tsx
│   │   │   │   ├── NamedGraphsList.tsx
│   │   │   │   ├── EntityInspector.tsx
│   │   │   │   ├── GDSControls.tsx
│   │   │   │   ├── QueryPanel.tsx
│   │   │   │   └── GraphStatistics.tsx
│   │   │   ├── WorkersPage/
│   │   │   │   ├── index.tsx
│   │   │   │   ├── SwarmTopology.tsx
│   │   │   │   ├── WorkerCardGrid.tsx
│   │   │   │   ├── TaskDistributionChart.tsx
│   │   │   │   ├── ResourceHeatmap.tsx
│   │   │   │   ├── WorkerLogs.tsx
│   │   │   │   └── RegistrationTimeline.tsx
│   │   │   ├── ModelsPage/
│   │   │   │   ├── index.tsx
│   │   │   │   ├── ProviderHealthCards.tsx
│   │   │   │   ├── ModelTable.tsx
│   │   │   │   ├── CostChart.tsx
│   │   │   │   ├── RoutingDecisionsFeed.tsx
│   │   │   │   ├── LatencyComparison.tsx
│   │   │   │   ├── FallbackTimeline.tsx
│   │   │   │   └── ThroughputByModelChart.tsx
│   │   │   └── AnalyticsPage/
│   │   │       ├── index.tsx
│   │   │       ├── RunComparison.tsx
│   │   │       ├── ThroughputTrends.tsx
│   │   │       ├── LatencyPercentiles.tsx
│   │   │       ├── ErrorBudget.tsx
│   │   │       ├── BottleneckGantt.tsx
│   │   │       ├── CorpusGrowth.tsx
│   │   │       └── CostTrends.tsx
│   │   ├── store/                # Zustand stores
│   │   │   ├── index.ts          # Root store
│   │   │   ├── system-store.ts
│   │   │   ├── ingestion-store.ts
│   │   │   ├── investigations-store.ts
│   │   │   ├── graph-store.ts
│   │   │   ├── workers-store.ts
│   │   │   ├── models-store.ts
│   │   │   ├── analytics-store.ts
│   │   │   └── ui-store.ts
│   │   ├── hooks/                # Custom hooks
│   │   │   ├── useWebSocket.ts   # WebSocket connection management
│   │   │   ├── useMetrics.ts     # Time series data fetching with SWR
│   │   │   └── useDebounce.ts    # Debounce utility
│   │   ├── api/                  # API client
│   │   │   ├── client.ts         # Base HTTP client (fetch wrapper)
│   │   │   ├── system.ts
│   │   │   ├── ingestion.ts
│   │   │   ├── investigations.ts
│   │   │   ├── graph.ts
│   │   │   ├── workers.ts
│   │   │   ├── models.ts
│   │   │   ├── analytics.ts
│   │   │   └── alerts.ts
│   │   ├── styles/               # CSS
│   │   │   ├── tokens.css        # CSS custom properties (design tokens)
│   │   │   ├── base.css          # Reset, typography, base styles
│   │   │   ├── components.css    # Component-level styles
│   │   │   ├── pages.css         # Page-specific layout styles
│   │   │   └── animations.css    # Keyframes and transitions
│   │   └── types/                # TypeScript types
│   │       ├── system.ts
│   │       ├── ingestion.ts
│   │       ├── investigations.ts
│   │       ├── graph.ts
│   │       ├── workers.ts
│   │       ├── models.ts
│   │       ├── analytics.ts
│   │       └── alerts.ts
│   ├── package.json
│   ├── tsconfig.json
│   ├── vite.config.ts
│   └── index.html
│
└── README.md
```

---

## 3. Implementation Phases (Detailed)

### Phase 1: Foundation (Backend + Shell + SYSTEM Page)

**Estimated effort:** 3-4 days

**Deliverable:** Working SPA with live system health display

**Tasks:**

#### 1a. Project Setup (0.5 days)
```bash
# Backend
cd oracle/command-center/api
uv init  # or pip install -r requirements.txt
# Dependencies: fastapi, uvicorn, websockets, asyncpg, nats-py, neo4j, psutil, pynvml, pydantic

# Frontend
cd oracle/command-center/frontend
npm create vite@latest . -- --template react-ts
npm install react-router-dom zustand swr echarts-for-react force-graph @tanstack/react-table lucide-react
```

#### 1b. FastAPI Skeleton (0.5 days)
- Create `main.py` with CORS setup, health endpoint, and WebSocket router
- Create route stubs for all REST endpoints (returning dummy data)
- Add CORS middleware for localhost:5173 (Vite dev server)

#### 1c. State Management + Store Setup (0.5 days)
- Create Zustand store structure per the data model in COMMAND_CENTER_INFORMATION_ARCHITECTURE.md
- Set up SWR configuration with fetcher wrapper
- Create WebSocket hook with auto-reconnect, event routing to stores

#### 1d. Shell Layout (0.5 days)
- SideNav with page icons and labels
- TopBar with page title, mode toggle, global search trigger, WebSocket indicator, notification bell
- Page router wiring

#### 1e. System Collector (0.5 days)
- Implement `system_collector.py`: CPU, memory, disk, network via psutil
- Implement GPU metrics via pynvml (with graceful fallback if no GPU)
- Poll loop with configurable intervals

#### 1f. SYSTEM Page (1 day)
- GridLayout component (responsive 4/3/2/1 columns)
- SystemPulse component (animated orb using CSS)
- MiniGauge component (circular gauges with SVG)
- Sparkline component (inline mini charts)
- GPU status cards
- Investigation progress stack (static data first, then live feed)
- Worker grid (static data first)
- Model status table (static data first)
- Alert ticker (scrolling marquee with static alerts)

**Acceptance criteria for Phase 1:**
- [ ] Navigate to `/system` and see a working dashboard
- [ ] Resource gauges update every 5 seconds via WebSocket push
- [ ] WebSocket reconnects automatically when API server restarts
- [ ] Page is responsive at 1920px, 1440px, 768px, and 480px
- [ ] Empty state visible when API server is not running

---

### Phase 2: Ingestion + Workers Pages

**Estimated effort:** 4-5 days

**Deliverable:** Full visibility into document pipeline and worker pool

**Tasks:**

#### 2a. NATS Collector (0.5 days)
- Implement `nats_collector.py`: subscribe to NATS streams, aggregate metrics
- Queue depth per subject
- Worker heartbeats
- Task assignment/completion rates
- Push aggregated data to WebSocket

#### 2b. INGESTION Page (2.5 days)
- PipelineDAG component: Directed acyclic graph showing pipeline stages with live metrics
  - Each node: throughput badge, queue depth badge, status indicator
  - Arrows between nodes show data flow direction
- DocumentLedger component: DataTable with pagination and filtering
  - Columns: file_path, status badge, file_size, chunks, entities, vectors, parse_time
  - Filter by status, date range
  - Search by file path
- ParserStatus component: Per-parser health and throughput
- ThroughputChart component: ECharts multi-line time series
- QueueStatus component: NATS subject queue depths with consumer lag
- ErrorLog component: LogViewer with level filter, trace_id filter, stacktrace expand
- BottleneckAnalysis component: Auto-detected slowest stage with impact estimate

#### 2c. WORKERS Page (1.5 days)
- WorkerCardGrid component: Grid of worker cards
  - Each card: hostname badge, status dot, active tasks count, GPU bar, CPU bar, last heartbeat age
  - Color-coded: green (healthy, heartbeat < 10s), amber (stale, 10-30s), red (dead, > 30s)
- SwarmTopology component: Diagram (D3 or SVG) showing Hive Mind → NATS → Workers
- TaskDistributionChart component: Bar/area chart of per-worker task history
- ResourceHeatmap component: X = workers, Y = resources, color = utilisation
- WorkerLogs component: Per-worker log stream with level filter
- RegistrationTimeline component: Timeline of join/leave events

**Acceptance criteria for Phase 2:**
- [ ] Pipeline DAG shows real stage statuses with throughput metrics
- [ ] Document ledger shows processed documents with correct statuses
- [ ] Worker cards update in real-time when heartbeats arrive
- [ ] Worker turns amber at 10s stale, red at 30s stale
- [ ] Error log streams new errors in real-time
- [ ] Resource heatmap shows per-worker GPU/CPU utilisation

---

### Phase 3: Investigations Page

**Estimated effort:** 4-5 days

**Deliverable:** Full investigation tracking with replay capability

**Tasks:**

#### 3a. Investigation Service (0.5 days)
- Implement `investigation_service.py`: queries PostgreSQL for investigation state
- Map LangGraph checkpoints to UI-friendly timeline events
- Compute completion percentage from hypotheses status distribution

#### 3b. INVESTIGATIONS Page (3 days)
- InvestigationList component: Sortable DataTable
  - Columns: name, question (truncated), status, progress ring, completion%, agents, duration, created
  - Click row → navigate to `/investigations/:id`
- InvestigationDetail component:
  - StatusHeader with large status badge and progress ring
  - Quick stats: hypotheses, evidence, contradictions, agents, duration
- HypothesisBoard component: KanbanBoard with 4 columns
  - Each hypothesis card: text (truncated), confidence bar, evidence count
  - Cards show supporting (green) and attacking (red) evidence counts
- InvestigationTimeline component:
  - Vertical timeline of checkpoint events
  - Each event: timestamp, step number, summary
  - Click event → show checkpoint state delta
- ReplayControls component:
  - Play/pause button, step forward, step backward
  - Speed selector (1x, 2x, 5x, 10x)
  - Horizontal scrubber
  - Spacebar toggle for play/pause
- EvidenceViewer component: Paginated list with source links
- ContradictionTracker component: Paired view with resolution status
- AgentActivityFeed component: Real-time feed of agent events

#### 3c. Investigation Controls (1 day)
- Pause/resume/cancel buttons with confirmation modal
- Modal requires typing action name for destructive actions
- POST control actions API integration
- Real-time status update after control action

**Acceptance criteria for Phase 3:**
- [ ] Investigation list loads and shows correct statuses
- [ ] Clicking investigation opens detail view
- [ ] Hypothesis board shows correct Kanban layout
- [ ] Timeline shows checkpoints in order
- [ ] Replay controls step through checkpoints sequentially
- [ ] Pause/resume/cancel buttons work with confirmation
- [ ] Agent activity feed shows real-time events

---

### Phase 4: Knowledge Graph Page

**Estimated effort:** 5-6 days

**Deliverable:** Interactive Neo4j graph explorer

**Tasks:**

#### 4a. Graph Service (1 day)
- Implement `graph_service.py`: Neo4j queries from DATA_REQUIREMENTS.md
- Entity search with pagination
- Entity relationships query
- Named graph listing
- GDS algorithm execution

#### 4b. GraphView Component (2 days)
- Force-directed graph rendering (ForceGraph library)
- Node rendering: color by type, size by degree, label visibility by zoom
- Edge rendering: color by relationship type, thickness by weight
- Interactions: pan, zoom, select, multi-select
- Clustering: enclosing boundaries for named graphs
- Progressive loading: render nodes as they arrive
- Filter controls: entity type, named graph, relationship type, date range

#### 4c. Entity Inspector (1 day)
- Detail panel on node click
- Properties table
- Relationships list (inbound + outbound, paginated)
- Source documents list
- Link related documents by semantic similarity (Qdrant)

#### 4d. Named Graphs List (0.5 days)
- Sidebar with filter controls
- Select graph → highlight nodes in graph view

#### 4e. Query Panel (1 day)
- Cypher input with basic autocomplete (entity types, relationship types)
- Results as table or highlighted sub-graph
- Query history in expandable panel

#### 4f. GDS Controls + Graph Statistics (0.5 days)
- Algorithm selector dropdown (PageRank, Louvain, Betweenness)
- Results overlay on graph (color nodes by score/community)
- Statistics panel: total nodes, edges, types, ingestion rate

**Acceptance criteria for Phase 4:**
- [ ] Graph loads and renders 1000+ nodes at 30fps
- [ ] Node colors match entity types
- [ ] Pan/zoom/select work correctly
- [ ] Entity inspector shows relationships and source documents
- [ ] Named graph filter highlights correct nodes
- [ ] Cypher query executes and shows results
- [ ] GDS algorithm runs and overlays results on graph

---

### Phase 5: Models + Analytics Pages

**Estimated effort:** 5-6 days

**Deliverable:** Provider health monitoring and analytics dashboard

**Tasks:**

#### 5a. LiteLLM Collector (0.5 days)
- Implement `litellm_collector.py`: poll LiteLLM Gateway APIs
- Provider health checks
- Per-model request counts and latency
- Cost data parsing
- Fallback event tracking

#### 5b. MODELS Page (2.5 days)
- ProviderHealthCards component: Status cards per provider
- ModelTable component: Sortable table with model metrics
- CostChart component: Daily spend chart with breakdown by model
- RoutingDecisionsFeed component: Stream of routing decisions
- LatencyComparison component: Box plot of latency per model
- FallbackTimeline component: Timeline of fallback events
- ThroughputByModelChart component: Tokens/second per model

#### 5c. Analytics Page (2 days)
- DateRangePicker component: Presets + custom range
- RunComparison component: Side-by-side comparison
  - Metric bars with delta highlighting
  - Overlaid time-series
  - Radar chart for multi-metric comparison
- ThroughputTrends component: Multi-line time series
- LatencyPercentiles component: p50/p95/p99 chart
- ErrorBudget component: Stacked area chart
- BottleneckGantt component: Gantt-style bottleneck view
- CorpusGrowth component: Cumulative growth charts
- CostTrends component: Cost over time

#### 5d. Global Command Palette (1 day)
- Cmd+K trigger to open modal
- Fuzzy search across:
  - Investigations (by name, question)
  - Entities (by name, type)
  - Workers (by hostname)
  - Logs (by message text)
  - Pages (by name)
- Quick actions: pause, resume, restart (with confirmation)
- Keyboard navigation (up/down arrows)
- Results grouped by category

**Acceptance criteria for Phase 5:**
- [ ] MODELS page shows provider health and model metrics
- [ ] Cost tracker shows daily and cumulative spending
- [ ] ANALYTICS page loads metrics for selected date range
- [ ] Run comparison shows 2+ investigations side by side
- [ ] Global search opens with Cmd+K
- [ ] Search returns relevant results across investigations, entities, workers

---

### Phase 6: Polish

**Estimated effort:** 3-4 days

**Deliverable:** Production-ready visual quality and performance

**Tasks:**

#### 6a. Visual Refinement (1 day)
- Fine-tune spacing, typography, and colour balance
- Ensure all panels have consistent header styling
- Add hover/focus states to all interactive elements
- Refine empty states with helpful copy

#### 6b. Animations and Transitions (0.5 days)
- Page transition animations (fade + slide)
- Panel loading animations
- Number counter animations for metric changes
- Status dot pulse animations
- Respect `prefers-reduced-motion`

#### 6c. Error State Coverage (0.5 days)
- Every panel has ErrorBanner for API failures
- Every panel has LoadingSkeleton for initial load
- Global WebSocket disconnect banner
- Per-service down indicators

#### 6d. Accessibility (0.5 days)
- Keyboard navigation: all interactive elements reachable via Tab
- ARIA labels on all panels and charts
- Live regions for real-time metric updates
- Colour contrast meets WCAG AA (4.5:1)
- Focus visible outlines on all elements

#### 6e. Performance Optimisation (0.5 days)
- Virtualise all tables and lists above 100 items
- Debounce WebSocket updates to 500ms
- Implement SWR stale-while-revalidate caching
- Canvas rendering for graph (not DOM nodes above 1000)
- Profile page load times, target < 2s interactive

#### 6f. Mobile Responsive (0.5 days)
- SideNav collapses to icon-only at < 768px
- GridLayout adapts: 2 columns at 768px, 1 at 480px
- Operator controls hidden on small screens (read-only mode)
- Touch-friendly hit targets (44px minimum)

**Acceptance criteria for Phase 6:**
- [ ] All pages render without visual inconsistencies
- [ ] Empty/ loading /error states present on every panel
- [ ] Lighthouse accessibility score > 90
- [ ] System page first paint < 500ms
- [ ] Page interactive < 2s
- [ ] No jank during WebSocket updates
- [ ] Mobile layout functional at 768px

---

## 4. API Integration Testing Strategy

Each API endpoint is tested in isolation before connecting the frontend:

```python
# Test system collector
python -c "from api.collectors.system_collector import SystemCollector; print(SystemCollector().get_resources())"

# Test NATS collector
python -c "from api.collectors.nats_collector import NATSCollector; print(NATSCollector().get_queue_depths())"

# Test API endpoints with curl
curl http://localhost:8000/api/v1/system/health
curl http://localhost:8000/api/v1/investigations
curl http://localhost:8000/api/v1/workers
```

---

## 5. Development Workflow

1. Backend dev server: `uvicorn api.main:app --reload --port 8000`
2. Frontend dev server: `npm run dev` (Vite on port 5173)
3. Hot reload on both sides
4. API docs available at `http://localhost:8000/docs` (Swagger UI)
5. No TypeScript compile step in production — Vite handles it

---

## 6. Key Implementation Decisions Rationale

| Decision | Choice | Why |
|---|---|---|
| State management | Zustand over Redux/Jotai | Simpler mental model, less boilerplate, sufficient perf |
| Chart library | ECharts over Chart.js/recharts | Native Sankey, heatmap, box plot—other libs need plugins |
| Graph rendering | ForceGraph (canvas/D3) over SVG | 10k+ nodes performance; SVG chokes above ~2k |
| CSS approach | Custom CSS variables over Tailwind | We want a unique look, not a utility-derivative |
| WebSocket over SSE | Bidirectional capability needed | SSE is one-way push; WebSocket lets us send control actions through same channel |
| PostgreSQL for time series | Partitioned table over InfluxDB | Already have PostgreSQL; 90-day retention is manageable with partitioning |
| No auth for v1 | Localhost-only assumption | Phase 1-5 run on localhost. Auth is Phase 6+ consideration |

---

**Document Author:** ORACLE Command Center Design Agent  
**Review Cycle:** At each phase milestone  
**Next Review:** Phase 1 implementation begins
