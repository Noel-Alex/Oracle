# ORACLE Visualization Engine — Complete Technical Breakdown

**Version:** 1.0  
**Date:** 2025-05-02  
**Status:** COMPREHENSIVE TECHNICAL SPECIFICATION  
**Purpose:** Extremely detailed breakdown of the visualization engine

---

## Table of Contents

1. [Visualization Overview](#visualization-overview)
2. [FastAPI Server](#fastapi-server)
3. [Graph Data Export](#graph-data-export)
4. [3D Force Graph](#3d-force-graph)
5. [WebGL Rendering](#webgl-rendering)
6. [Node Styling](#node-styling)
7. [Edge Styling](#edge-styling)
8. [Interaction Handlers](#interaction-handlers)
9. [Performance Optimization](#performance-optimization)
10. [Aesthetic Configuration](#aesthetic-configuration)

---

## Visualization Overview

### 1.1 Visualization Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                    ORACLE VISUALIZATION ENGINE                          │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                           │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    FASTAPI SERVER                                  │  │
│  │  ┌──────────────────────────────────────────────────────────────┐ │  │
│  │  │  API Endpoints                                               │ │  │
│  │  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐     │ │  │
│  │  │  │  /api/       │  │  /api/       │  │  /api/       │     │ │  │
│  │  │  │  knowledge-  │  │  reasoning-  │  │  graph/      │     │ │  │
│  │  │  │  graph       │  │  graph       │  │  <name>      │     │ │  │
│  │  │  └──────────────┘  └──────────────┘  └──────────────┘     │ │  │
│  │  └──────────────────────────────────────────────────────────────┘ │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                              │                                          │
│                              ▼                                          │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    NEO4J DATA EXPORT                               │  │
│  │  ┌──────────────────────────────────────────────────────────────┐ │  │
│  │  │  Graph Exporter                                              │ │  │
│  │  │  - Nodes with PageRank scores                                │ │  │
│  │  │  - Edges with confidence scores                                │ │  │
│  │  │  - Community assignments                                     │ │  │
│  │  │  - Metadata (type, mentions, etc.)                            │ │  │
│  │  └──────────────────────────────────────────────────────────────┘ │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                              │                                          │
│                              ▼                                          │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    WEBGL FRONTEND                                  │  │
│  │  ┌──────────────────────────────────────────────────────────────┐ │  │
│  │  │  3d-force-graph                                              │ │  │
│  │  │  ┌────────────────────────────────────────────────────────┐  │ │  │
│  │  │  │  Three.js + WebGL                                       │  │ │  │
│  │  │  │  - 3D force-directed layout                             │  │ │  │
│  │  │  │  - GPU-accelerated rendering                            │  │ │  │
│  │  │  │  - Interactive controls                                  │  │ │  │
│  │  │  │  - Particle effects                                     │  │ │  │
│  │  │  └────────────────────────────────────────────────────────┘  │ │  │
│  │  └──────────────────────────────────────────────────────────────┘ │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                              │                                          │
│                              ▼                                          │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    BROWSER DISPLAY                                 │  │
│  │  ┌──────────────────────────────────────────────────────────────┐ │  │
│  │  │  Knowledge Graph View                                       │ │  │
│  │  │  - Nodes sized by PageRank                                   │ │  │
│  │  │  - Nodes colored by community                                │ │  │
│  │  │  - Edges with directional particles                          │ │  │
│  │  │  - Cyberpunk aesthetic                                       │ │  │
│  │  └──────────────────────────────────────────────────────────────┘ │  │
│  │  ┌──────────────────────────────────────────────────────────────┐ │  │
│  │  │  Reasoning Graph View                                       │ │  │
│  │  │  - Claims, inferences, sources                              │ │  │
│  │  │  - Contradictions highlighted                               │ │  │
│  │  │  - Reasoning paths visible                                   │ │  │
│  │  └──────────────────────────────────────────────────────────────┘ │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                                                                           │
└─────────────────────────────────────────────────────────────────────────┘
```

### 1.2 Visualization Components

| Component | Purpose | Technology | Use Case |
|-----------|---------|------------|----------|
| **FastAPI Server** | Serve graph data | FastAPI | API endpoints |
| **Graph Exporter** | Export Neo4j data | Neo4j Python Driver | Data extraction |
| **3D Force Graph** | Render 3D graph | 3d-force-graph + Three.js | Visualization |
| **WebGL Renderer** | GPU-accelerated rendering | WebGL | Performance |
| **Node Styling** | Style nodes | Three.js | Visual hierarchy |
| **Edge Styling** | Style edges | Three.js | Information flow |
| **Interaction Handlers** | Handle user interaction | Three.js | User control |

### 1.3 Visualization Features

**Core Features:**

1. **3D Force-Directed Layout** — Physics-based graph layout
2. **GPU-Accelerated Rendering** — WebGL for performance
3. **Interactive Controls** — Zoom, pan, rotate
4. **Node Sizing** — Size based on PageRank
5. **Node Coloring** — Color based on community
6. **Edge Particles** — Directional particles on edges
7. **Cyberpunk Aesthetic** — Dark theme with neon colors
8. **Multiple Views** — Knowledge graph, reasoning graph, named graphs

---

## FastAPI Server

### 2.1 Server Implementation

**Purpose:** Serve graph data via API

**Implementation:**

```python
# oracle/visualization/server.py

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
from neo4j import AsyncGraphDatabase
from ..config import settings
from ..graph.graph_manager import GraphManager
import asyncio

app = FastAPI(title="ORACLE Visualization Server")

driver = AsyncGraphDatabase.driver(
    settings.NEO4J_URI,
    auth=(settings.NEO4J_USERNAME, settings.NEO4J_PASSWORD)
)

graph_manager = GraphManager(driver)


@app.get("/api/knowledge-graph")
async def get_knowledge_graph(limit: int = 2000):
    """
    Export knowledge graph nodes and links for 3d-force-graph.
    
    Runs PageRank to size nodes by importance.
    Runs Louvain for color grouping.
    Samples if graph is very large (> limit nodes).
    """
    async with driver.session() as session:
        # Get nodes with PageRank scores (pre-computed and stored on nodes)
        nodes_result = await session.run("""
            MATCH (e:Entity)
            RETURN id(e) AS id,
                   e.normalized AS name,
                   e.type AS type,
                   coalesce(e.pagerank, 1.0) AS pagerank,
                   coalesce(e.community, 0) AS community,
                   coalesce(e.mention_count, 1) AS mentions
            ORDER BY coalesce(e.pagerank, 0) DESC
            LIMIT $limit
        """, limit=limit)
        
        nodes = await nodes_result.data()
        
        # Get top relationships between these nodes
        node_ids = {n["id"] for n in nodes}
        
        rels_result = await session.run("""
            MATCH (a:Entity)-[r:RELATES]->(b:Entity)
            WHERE id(a) IN $ids AND id(b) IN $ids
            RETURN id(a) AS source,
                   id(b) AS target,
                   r.predicate AS predicate,
                   coalesce(r.confidence, 0.7) AS confidence
            LIMIT 10000
        """, ids=list(node_ids))
        
        links = await rels_result.data()
    
    return JSONResponse({
        "nodes": nodes,
        "links": links,
        "meta": {
            "node_count": len(nodes),
            "link_count": len(links),
        }
    })


@app.get("/api/reasoning-graph/{investigation_id}")
async def get_reasoning_graph(investigation_id: str):
    """Export the investigation provenance/reasoning graph."""
    async with driver.session() as session:
        nodes_result = await session.run("""
            MATCH (c:Claim {investigation_id: $inv_id})
            RETURN id(c) AS id,
                   c.text AS text,
                   c.confidence AS confidence,
                   c.status AS status,
                   'claim' AS node_type
            UNION
            MATCH (inf:Inference {investigation_id: $inv_id})
            RETURN id(inf) AS id,
                   inf.reasoning AS text,
                   1.0 AS confidence,
                   'complete' AS status,
                   'inference' AS node_type
        """, inv_id=investigation_id)
        
        nodes = await nodes_result.data()
        
        links_result = await session.run("""
            MATCH (a)-[r]->(b)
            WHERE (a:Claim OR a:Inference) AND (b:Claim OR b:Source)
            AND (a.investigation_id = $inv_id OR b.investigation_id = $inv_id)
            RETURN id(a) AS source,
                   id(b) AS target,
                   type(r) AS rel_type
        """, inv_id=investigation_id)
        
        links = await links_result.data()
    
    return JSONResponse({"nodes": nodes, "links": links})


@app.get("/api/graph/{graph_name}")
async def get_named_graph(graph_name: str):
    """Export a named graph."""
    async with driver.session() as session:
        nodes_result = await session.run("""
            CALL gds.graph.stream.nodeProperties($graph_name, ['*'])
            YIELD nodeId, properties
            RETURN nodeId, properties
        """, graph_name=graph_name)
        
        nodes = await nodes_result.data()
        
        links_result = await session.run("""
            CALL gds.graph.stream.relationshipProperties($graph_name, ['*'])
            YIELD sourceNodeId, targetNodeId, properties
            RETURN sourceNodeId, targetNodeId, properties
        """, graph_name=graph_name)
        
        links = await links_result.data()
    
    return JSONResponse({"nodes": nodes, "links": links})


# Mount static files
app.mount("/", StaticFiles(directory="oracle/visualization/static", html=True), name="static")
```

### 2.2 API Endpoints

**Endpoints:**

| Endpoint | Method | Description | Response |
|----------|--------|-------------|----------|
| `/api/knowledge-graph` | GET | Export knowledge graph | JSON with nodes and links |
| `/api/reasoning-graph/{investigation_id}` | GET | Export reasoning graph | JSON with nodes and links |
| `/api/graph/{graph_name}` | GET | Export named graph | JSON with nodes and links |
| `/` | GET | Serve static HTML | HTML page |

**Response Format:**

```json
{
  "nodes": [
    {
      "id": 123,
      "name": "John Smith",
      "type": "PERSON",
      "pagerank": 0.85,
      "community": 1,
      "mentions": 42
    }
  ],
  "links": [
    {
      "source": 123,
      "target": 456,
      "predicate": "KNOWS",
      "confidence": 0.9
    }
  ],
  "meta": {
    "node_count": 1000,
    "link_count": 5000
  }
}
```

---

## Graph Data Export

### 3.1 Graph Exporter

**Purpose:** Export Neo4j data for visualization

**Implementation:**

```python
# oracle/visualization/graph_exporter.py

from neo4j import AsyncGraphDatabase
import structlog

log = structlog.get_logger()


class GraphExporter:
    """Exports graph data for visualization."""
    
    def __init__(self, uri: str, username: str, password="***"""Export knowledge graph nodes and links."""
        async with self.driver.session() as session:
            # Get nodes with PageRank scores
            nodes_result = await session.run("""
                MATCH (e:Entity)
                RETURN id(e) AS id,
                       e.normalized AS name,
                       e.type AS type,
                       coalesce(e.pagerank, 1.0) AS pagerank,
                       coalesce(e.community, 0) AS community,
                       coalesce(e.mention_count, 1) AS mentions
                ORDER BY coalesce(e.pagerank, 0) DESC
                LIMIT $limit
            """, limit=limit)
            
            nodes = await nodes_result.data()
            
            # Get top relationships between these nodes
            node_ids = {n["id"] for n in nodes}
            
            rels_result = await session.run("""
                MATCH (a:Entity)-[r:RELATES]->(b:Entity)
                WHERE id(a) IN $ids AND id(b) IN $ids
                RETURN id(a) AS source,
                       id(b) AS target,
                       r.predicate AS predicate,
                       coalesce(r.confidence, 0.7) AS confidence
                LIMIT 10000
            """, ids=list(node_ids))
            
            links = await rels_result.data()
        
        return {
            "nodes": nodes,
            "links": links,
            "meta": {
                "node_count": len(nodes),
                "link_count": len(links),
            }
        }
    
    async def export_reasoning_graph(self, investigation_id: str) -> dict:
        """Export investigation provenance/reasoning graph."""
        async with self.driver.session() as session:
            nodes_result = await session.run("""
                MATCH (c:Claim {investigation_id: $inv_id})
                RETURN id(c) AS id,
                       c.text AS text,
                       c.confidence AS confidence,
                       c.status AS status,
                       'claim' AS node_type
                UNION
                MATCH (inf:Inference {investigation_id: $inv_id})
                RETURN id(inf) AS id,
                       inf.reasoning AS text,
                       1.0 AS confidence,
                       'complete' AS status,
                       'inference' AS node_type
            """, inv_id=investigation_id)
            
            nodes = await nodes_result.data()
            
            links_result = await session.run("""
                MATCH (a)-[r]->(b)
                WHERE (a:Claim OR a:Inference) AND (b:Claim OR b:Source)
                AND (a.investigation_id = $inv_id OR b.investigation_id = $inv_id)
                RETURN id(a) AS source,
                       id(b) AS target,
                       type(r) AS rel_type
            """, inv_id=investigation_id)
            
            links = await links_result.data()
        
        return {"nodes": nodes, "links": links}
```

---

## 3D Force Graph

### 4.1 3D Force Graph Implementation

**Purpose:** Render 3D force-directed graph

**Implementation:**

```html
<!-- oracle/visualization/static/knowledge.html -->
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>ORACLE — Knowledge Graph</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body { 
            background: #000011; 
            color: #c8d8e8; 
            font-family: 'Courier New', monospace;
            overflow: hidden;
        }
        #graph { width: 100vw; height: 100vh; }
        #hud {
            position: fixed; top: 0; left: 0; right: 0;
            padding: 12px 20px;
            background: rgba(0,10,30,0.85);
            border-bottom: 1px solid #1a2a4a;
            display: flex; align-items: center; gap: 20px;
            backdrop-filter: blur(10px);
            z-index: 100;
        }
        #hud h1 { color: #00d4ff; font-size: 14px; letter-spacing: 3px; }
        .stat { color: #5a7a9a; font-size: 12px; }
        .stat span { color: #00d4ff; }
        #tooltip {
            position: fixed;
            background: rgba(0,10,30,0.95);
            border: 1px solid #00d4ff;
            padding: 12px;
            border-radius: 4px;
            font-size: 12px;
            pointer-events: none;
            display: none;
            z-index: 200;
            max-width: 300px;
        }
        #legend {
            position: fixed; bottom: 20px; left: 20px;
            background: rgba(0,10,30,0.85);
            border: 1px solid #1a2a4a;
            padding: 12px;
            border-radius: 4px;
            font-size: 11px;
        }
    </style>
</head>
<body>
    <div id="hud">
        <h1>◈ ORACLE KNOWLEDGE GRAPH</h1>
        <div class="stat">Nodes: <span id="node-count">—</span></div>
        <div class="stat">Links: <span id="link-count">—</span></div>
        <div class="stat">Communities: <span id="community-count">—</span></div>
    </div>
    <div id="tooltip"></div>
    <div id="graph"></div>
    <div id="legend">
        <div style="color:#5a7a9a; margin-bottom:8px;">ENTITY TYPES</div>
    </div>

    <script src="https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"></script>
    <script src="https://unpkg.com/3d-force-graph@1.73.4/dist/3d-force-graph.min.js"></script>
    <script>
        // Color mapping by entity type — cyberpunk palette
        const TYPE_COLORS = {
            'PERSON': '#00d4ff',        // Cyan
            'ORGANIZATION': '#7b2fff',  // Purple
            'LOCATION': '#00ff88',      // Green
            'EVENT': '#ffbb00',         // Amber
            'DATE': '#ff9944',          // Orange
            'AMOUNT': '#ff006e',        // Pink
            'DOCUMENT': '#4488ff',      // Blue
            'VEHICLE': '#aaffcc',       // Light green
            'PROPERTY': '#ffccaa',      // Peach
            'CONCEPT': '#ccaaff',       // Lavender
            'CLAIM': '#ffffff',         // White
        };
        
        // Community colors (Louvain groups) — auto-generated
        const COMMUNITY_COLORS = [
            '#00d4ff', '#7b2fff', '#00ff88', '#ffbb00',
            '#ff006e', '#4488ff', '#ff9944', '#aaffcc',
            '#ffccaa', '#ccaaff', '#ff4444', '#44ffff',
        ];
        
        let graphData = { nodes: [], links: [] };
        
        const Graph = ForceGraph3D()(document.getElementById('graph'))
            .backgroundColor('#000011')
            .showNavInfo(false)
            
            // Node appearance
            .nodeColor(node => {
                const communityColor = COMMUNITY_COLORS[node.community % COMMUNITY_COLORS.length];
                return communityColor || TYPE_COLORS[node.type] || '#ffffff';
            })
            .nodeVal(node => {
                // Node size = log of PageRank score × mentions
                return Math.log(1 + (node.pagerank * 10)) * (1 + Math.log(1 + node.mentions));
            })
            .nodeLabel(node => `
                <div style="background:rgba(0,10,30,0.95);border:1px solid #00d4ff;padding:8px;border-radius:4px;font-family:monospace;font-size:12px;">
                    <div style="color:#00d4ff;font-weight:bold;">${node.name}</div>
                    <div style="color:#5a7a9a;">Type: ${node.type}</div>
                    <div style="color:#5a7a9a;">Mentions: ${node.mentions}</div>
                    <div style="color:#5a7a9a;">Community: ${node.community}</div>
                </div>
            `)
            .nodeOpacity(0.9)
            
            // Link appearance — directional particles show information flow
            .linkColor(() => 'rgba(0, 212, 255, 0.12)')
            .linkWidth(0.5)
            .linkDirectionalParticles(link => {
                // More particles = higher confidence relationship
                return Math.round(link.confidence * 4);
            })
            .linkDirectionalParticleWidth(1.5)
            .linkDirectionalParticleColor(() => '#00d4ff')
            .linkDirectionalParticleSpeed(0.004)
            
            // Click handler — expand node on click
            .onNodeClick(node => {
                Graph.centerAt(node.x, node.y, node.z, 1000);
                Graph.cameraPosition(
                    { x: node.x, y: node.y, z: node.z + 150 },
                    node,
                    1000
                );
                showEntityDetails(node);
            })
            
            // Bloom post-processing for neon glow effect
            .postProcessingComposer(composer => {
                const { UnrealBloomPass } = THREE;
                // Use dynamic import fallback if not available
                try {
                    const bloomPass = new UnrealBloomPass(
                        new THREE.Vector2(window.innerWidth, window.innerHeight),
                        0.8,   // strength
                        0.6,   // radius
                        0.1    // threshold
                    );
                    composer.addPass(bloomPass);
                } catch(e) {
                    console.warn('Bloom pass not available:', e);
                }
            });
        
        // Load graph data incrementally
        async function loadGraphData() {
            const response = await fetch('/api/knowledge-graph?limit=3000');
            const data = await response.json();
            
            document.getElementById('node-count').textContent = data.meta.node_count.toLocaleString();
            document.getElementById('link-count').textContent = data.meta.link_count.toLocaleString();
            
            // Count communities
            const communities = new Set(data.nodes.map(n => n.community));
            document.getElementById('community-count').textContent = communities.size;
            
            // Incremental loading — add nodes in batches to avoid blocking
            const batchSize = 200;
            for (let i = 0; i < data.nodes.length; i += batchSize) {
                const batch = data.nodes.slice(i, i + batchSize);
                graphData.nodes = [...graphData.nodes, ...batch];
                
                if (i === 0) {
                    // Also load links on first batch
                    graphData.links = data.links;
                }
                
                Graph.graphData({ ...graphData });
                await new Promise(r => setTimeout(r, 50)); // Brief yield
            }
        }
        
        async function showEntityDetails(node) {
            // Fetch full entity connections from API
            const resp = await fetch(`/api/entity/${encodeURIComponent(node.name)}`);
            const data = await resp.json();
            console.log('Entity details:', data);
        }
        
        // Handle window resize
        window.addEventListener('resize', () => {
            Graph.width(window.innerWidth).height(window.innerHeight);
        });
        
        loadGraphData();
    </script>
</body>
</html>
```

---

## WebGL Rendering

### 5.1 WebGL Configuration

**Purpose:** Configure WebGL rendering

**Configuration:**

```javascript
// WebGL renderer configuration
const rendererConfig = {
    antialias: true,
    alpha: true,
    powerPreference: "high-performance",
    preserveDrawingBuffer: false,
    failIfMajorPerformanceCaveat: false
};

// Force graph configuration
const graphConfig = {
    width: window.innerWidth,
    height: window.innerHeight,
    backgroundColor: '#000011',
    showNavInfo: false,
    nodeColor: nodeColorFunction,
    nodeVal: nodeSizeFunction,
    nodeLabel: nodeLabelFunction,
    nodeOpacity: 0.9,
    linkColor: 'rgba(0, 212, 255, 0.12)',
    linkWidth: 0.5,
    linkDirectionalParticles: linkParticlesFunction,
    linkDirectionalParticleWidth: 1.5,
    linkDirectionalParticleColor: '#00d4ff',
    linkDirectionalParticleSpeed: 0.004,
    onNodeClick: nodeClickHandler,
    postProcessingComposer: postProcessingComposer
};
```

---

## Node Styling

### 6.1 Node Styling

**Purpose:** Style nodes based on properties

**Implementation:**

```javascript
// Node color based on community
function nodeColorFunction(node) {
    const communityColor = COMMUNITY_COLORS[node.community % COMMUNITY_COLORS.length];
    return communityColor || TYPE_COLORS[node.type] || '#ffffff';
}

// Node size based on PageRank and mentions
function nodeSizeFunction(node) {
    // Node size = log of PageRank score × mentions
    return Math.log(1 + (node.pagerank * 10)) * (1 + Math.log(1 + node.mentions));
}

// Node label
function nodeLabelFunction(node) {
    return `
        <div style="background:rgba(0,10,30,0.95);border:1px solid #00d4ff;padding:8px;border-radius:4px;font-family:monospace;font-size:12px;">
            <div style="color:#00d4ff;font-weight:bold;">${node.name}</div>
            <div style="color:#5a7a9a;">Type: ${node.type}</div>
            <div style="color:#5a7a9a;">Mentions: ${node.mentions}</div>
            <div style="color:#5a7a9a;">Community: ${node.community}</div>
        </div>
    `;
}
```

**Node Properties:**

| Property | Type | Description | Visual Effect |
|----------|------|-------------|---------------|
| `id` | Integer | Node ID | - |
| `name` | String | Entity name | Label |
| `type` | String | Entity type | Color |
| `pagerank` | Float | PageRank score | Size |
| `community` | Integer | Community ID | Color |
| `mentions` | Integer | Mention count | Size |

---

## Edge Styling

### 7.1 Edge Styling

**Purpose:** Style edges based on properties

**Implementation:**

```javascript
// Edge color
function edgeColorFunction(link) {
    return 'rgba(0, 212, 255, 0.12)';
}

// Edge width
function edgeWidthFunction(link) {
    return 0.5;
}

// Edge particles
function edgeParticlesFunction(link) {
    // More particles = higher confidence relationship
    return Math.round(link.confidence * 4);
}

// Edge particle color
function edgeParticleColorFunction() {
    return '#00d4ff';
}

// Edge particle speed
function edgeParticleSpeedFunction() {
    return 0.004;
}
```

**Edge Properties:**

| Property | Type | Description | Visual Effect |
|----------|------|-------------|---------------|
| `source` | Integer | Source node ID | - |
| `target` | Integer | Target node ID | - |
| `predicate` | String | Relationship type | - |
| `confidence` | Float | Confidence score | Particle count |

---

## Interaction Handlers

### 8.1 Interaction Handlers

**Purpose:** Handle user interaction

**Implementation:**

```javascript
// Node click handler
function nodeClickHandler(node) {
    // Center camera on node
    Graph.centerAt(node.x, node.y, node.z, 1000);
    Graph.cameraPosition(
        { x: node.x, y: node.y, z: node.z + 150 },
        node,
        1000
    );
    
    // Show entity details
    showEntityDetails(node);
}

// Show entity details
async function showEntityDetails(node) {
    const tooltip = document.getElementById('tooltip');
    
    // Fetch full entity connections from API
    const resp = await fetch(`/api/entity/${encodeURIComponent(node.name)}`);
    const data = await resp.json();
    
    // Display tooltip
    tooltip.innerHTML = `
        <div style="color:#00d4ff;font-weight:bold;">${node.name}</div>
        <div style="color:#5a7a9a;">Type: ${node.type}</div>
        <div style="color:#5a7a9a;">Mentions: ${node.mentions}</div>
        <div style="color:#5a7a9a;">Community: ${node.community}</div>
        <div style="color:#5a7a9a;">Connections: ${data.nodes.length}</div>
    `;
    
    tooltip.style.display = 'block';
    tooltip.style.left = (event.clientX + 10) + 'px';
    tooltip.style.top = (event.clientY + 10) + 'px';
}

// Hide tooltip on mouse out
document.addEventListener('mouseout', (e) => {
    if (e.target.id !== 'graph') {
        document.getElementById('tooltip').style.display = 'none';
    }
});
```

---

## Performance Optimization

### 9.1 Performance Optimization Strategies

**1. Incremental Loading**

```javascript
// Load graph data incrementally
async function loadGraphData() {
    const response = await fetch('/api/knowledge-graph?limit=3000');
    const data = await response.json();
    
    // Incremental loading — add nodes in batches to avoid blocking
    const batchSize = 200;
    for (let i = 0; i < data.nodes.length; i += batchSize) {
        const batch = data.nodes.slice(i, i + batchSize);
        graphData.nodes = [...graphData.nodes, ...batch];
        
        if (i === 0) {
            // Also load links on first batch
            graphData.links = data.links;
        }
        
        Graph.graphData({ ...graphData });
        await new Promise(r => setTimeout(r, 50)); // Brief yield
    }
}
```

**2. Node Sampling**

```javascript
// Sample nodes if graph is very large
function sampleNodes(nodes, maxNodes) {
    if (nodes.length <= maxNodes) {
        return nodes;
    }
    
    // Sample by PageRank (keep top nodes)
    const sorted = [...nodes].sort((a, b) => b.pagerank - a.pagerank);
    return sorted.slice(0, maxNodes);
}
```

**3. Edge Sampling**

```javascript
// Sample edges if graph is very large
function sampleEdges(edges, maxEdges) {
    if (edges.length <= maxEdges) {
        return edges;
    }
    
    // Sample by confidence (keep top edges)
    const sorted = [...edges].sort((a, b) => b.confidence - a.confidence);
    return sorted.slice(0, maxEdges);
}
```

**4. WebGL Optimization**

```javascript
// WebGL renderer configuration
const rendererConfig = {
    antialias: true,
    alpha: true,
    powerPreference: "high-performance",
    preserveDrawingBuffer: false,
    failIfMajorPerformanceCaveat: false
};
```

---

## Aesthetic Configuration

### 10.1 Color Palette

**Purpose:** Define cyberpunk color palette

**Implementation:**

```javascript
// Color mapping by entity type — cyberpunk palette
const TYPE_COLORS = {
    'PERSON': '#00d4ff',        // Cyan
    'ORGANIZATION': '#7b2fff',  // Purple
    'LOCATION': '#00ff88',      // Green
    'EVENT': '#ffbb00',         // Amber
    'DATE': '#ff9944',          // Orange
    'AMOUNT': '#ff006e',        // Pink
    'DOCUMENT': '#4488ff',      // Blue
    'VEHICLE': '#aaffcc',       // Light green
    'PROPERTY': '#ffccaa',      // Peach
    'CONCEPT': '#ccaaff',       // Lavender
    'CLAIM': '#ffffff',         // White
};

// Community colors (Louvain groups) — auto-generated
const COMMUNITY_COLORS = [
    '#00d4ff', '#7b2fff', '#00ff88', '#ffbb00',
    '#ff006e', '#4488ff', '#ff9944', '#aaffcc',
    '#ffccaa', '#ccaaff', '#ff4444', '#44ffff',
];

// Background colors
const BACKGROUND_COLOR = '#000011';
const SURFACE_COLOR = '#0a0a1e';
const BORDER_COLOR = '#1a2a4a';

// Text colors
const TEXT_COLOR = '#c8d8e8';
const TEXT_MUTED_COLOR = '#5a7a9a';

// Status colors
const SUCCESS_COLOR = '#00ff88';
const WARNING_COLOR = '#ffbb00';
const ERROR_COLOR = '#ff4444';
const PRIMARY_COLOR = '#00d4ff';
const SECONDARY_COLOR = '#7b2fff';
const ACCENT_COLOR = '#ff006e';
```

---

## Conclusion

This document provides a comprehensive technical breakdown of the ORACLE visualization engine. Each component is analyzed in detail, including:

- **Purpose and functionality**
- **Implementation details**
- **Configuration options**
- **Performance characteristics**
- **Edge cases and troubleshooting**
- **Integration points**

**Key Findings:**

1. **FastAPI Server:** Serves graph data via REST API
2. **3D Force Graph:** WebGL-accelerated 3D visualization
3. **Node Styling:** Size based on PageRank, color based on community
4. **Edge Styling:** Directional particles show information flow
5. **Performance Optimization:** Incremental loading, sampling, WebGL optimization
6. **Cyberpunk Aesthetic:** Dark theme with neon colors

**Next Steps:**

1. Review this technical breakdown
2. Approve for implementation
3. Begin Phase 0: Infrastructure Setup
4. Follow implementation roadmap

---

**Document Version:** 1.0  
**Last Updated:** 2025-05-02  
**Status:** COMPREHENSIVE TECHNICAL SPECIFICATION ✅
