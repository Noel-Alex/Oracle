import { useRef, useEffect, useState, useCallback } from 'react';
import ForceGraph2D from 'force-graph';
import useSWR from 'swr';
import { Card } from '../../components/layout/Card';
import { api } from '../../api/client';
import type { GraphData, GraphSummary, GraphNode } from '../../types/graph';
import {
  Search, RefreshCw, Activity, GitBranch, Layers,
  TrendingUp, Info, Eye
} from 'lucide-react';
import './styles.css';

const COLORS: Record<string, string> = {
  Entity: '#7c6aef',
  Source: '#34d399',
  Chunk: '#22d3ee',
  Concept: '#fbbf24',
  Document: '#fb7185',
  Corpus: '#a78bfa',
  Person: '#f472b6',
  Organization: '#f59e0b',
  Technology: '#06b6d4',
  Technique: '#f97316',
  Model: '#8b5cf6',
  Infrastructure: '#ec4899',
  AI: '#6366f1',
  ML: '#10b981',
  NLP: '#f43f5e',
  LLM: '#8b5cf6',
  RAG: '#06b6d4',
};

function getNodeColor(node: GraphNode): string {
  for (const label of node.labels) {
    if (COLORS[label]) return COLORS[label];
  }
  const hash = (node.labels[0] || 'unknown').split('').reduce((a, c) => a + c.charCodeAt(0), 0);
  return `hsl(${hash % 12 * 30}, 60%, 55%)`;
}

function getDisplayName(node: GraphNode): string {
  return (node.properties?.['name'] as string) ?? (node.properties?.['id'] as string) ?? node.labels?.[0] ?? 'unnamed';
}

const fetcher = (path: string): Promise<unknown> => {
  return api.get(path);
};

export function GraphPage() {
  const containerRef = useRef<HTMLDivElement>(null);
  const graphRef = useRef<any>(null);
  const [selectedNode, setSelectedNode] = useState<GraphNode | null>(null);
  const [filterType, setFilterType] = useState('all');
  const [searchTerm, setSearchTerm] = useState('');
  const [viewMode, setViewMode] = useState<'falkor' | 'force'>('falkor');

  const graphData: GraphData | undefined = useSWR('/api/graph/export?limit=500', fetcher).data as GraphData | undefined;
  const summary: GraphSummary | undefined = useSWR('/api/graph/summary', fetcher).data as GraphSummary | undefined;
  const loadingGraph = useSWR('/api/graph/export?limit=500', fetcher).isLoading;
  const loadingSummary = useSWR('/api/graph/summary', fetcher).isLoading;
  const refetchGraph = useSWR('/api/graph/export?limit=500', fetcher).mutate;

  const buildGraph = useCallback(() => {
    if (!graphData?.nodes) return { nodes: [], links: [] };

    const nodeMap = new Map();
    graphData.nodes.forEach((node: GraphNode) => {
      if (filterType !== 'all' && !node.labels?.includes(filterType)) return;
      if (searchTerm) {
        const name = getDisplayName(node).toLowerCase();
        if (!name.includes(searchTerm.toLowerCase())) return;
      }
      nodeMap.set(node.id, {
        id: node.id,
        name: getDisplayName(node),
        labels: node.labels || [],
        properties: node.properties || {},
        color: getNodeColor(node),
        val: 6 + (node.labels?.length || 1) * 2,
      });
    });

    const links = (graphData.edges || [])
      .filter((e: { source: string; target: string }) => nodeMap.has(e.source) && nodeMap.has(e.target))
      .map((e: { source: string; target: string; type: string; properties: Record<string, unknown> }) => ({
        source: e.source,
        target: e.target,
        type: e.type,
        properties: e.properties || {},
        value: 1,
      }));

    return { nodes: Array.from(nodeMap.values()), links };
  }, [graphData, filterType, searchTerm]);

  // Initialize ForceGraph
  useEffect(() => {
    if (!containerRef.current || !graphData || viewMode !== 'force') {
      if (graphRef.current) {
        graphRef.current._destructor?.();
        graphRef.current = null;
      }
      return;
    }
    if (graphRef.current) return; // already initialized

    // Clear any existing DOM contents to prevent multiple canvases
    containerRef.current.innerHTML = '';

    const Graph = (ForceGraph2D as any)();
    Graph(containerRef.current)
      .nodeId('id')
      .nodeLabel((n: { name: string; labels: string[] }) => `${n.name} [${n.labels.join(', ')}]`)
      .nodeColor((n: { id: string; color: string }) => n.color)
      .nodeRelSize(1)
      .nodeVal('val')
      .nodeCanvasObject((node: { x: number; y: number; name: string; color: string; val: number; id: string }, ctx: CanvasRenderingContext2D, globalScale: number) => {
        const label = node.name;
        const fontSize = Math.max(10, 14 / globalScale);
        ctx.font = `${fontSize}px sans-serif`;
        const labelWidth = ctx.measureText(label).width;
        const r = node.val || 6;

        ctx.beginPath();
        ctx.arc(node.x, node.y, r, 0, 2 * Math.PI);
        ctx.fillStyle = node.color;
        ctx.fill();

        const labelY = node.y + r + fontSize;
        ctx.fillStyle = '#9494a8';
        ctx.fillText(label, node.x - labelWidth / 2, labelY);
      })
      .linkColor(() => 'rgba(124, 106, 239, 0.35)')
      .linkWidth(1)
      .linkDirectionalParticles(1)
      .linkDirectionalParticleWidth(1.5)
      .linkDirectionalParticleColor(() => 'rgba(124, 106, 239, 0.6)')
      .linkDirectionalParticleSpeed(0.002)
      .onNodeHover((node: { id: string } | null) => {
        if (containerRef.current) {
          containerRef.current.style.cursor = node ? 'pointer' : 'default';
        }
      })
      .onNodeClick((node: { id: string } | null) => {
        if (!node) return;
        const found = graphData?.nodes.find((n: GraphNode) => n.id === node.id);
        if (found) setSelectedNode(found);
      })
      .backgroundColor('transparent')
      .cooldownTime(3000)
      .d3AlphaDecay(0.02)
      .d3VelocityDecay(0.4);

    graphRef.current = Graph;

    // Immediately load the initial data
    const { nodes, links } = buildGraph();
    Graph.graphData({ nodes, links });

    return () => {
      Graph._destructor?.();
      graphRef.current = null;
      if (containerRef.current) {
        containerRef.current.innerHTML = '';
      }
    };
  }, [graphData, viewMode]);

  // Re-filter graph when filter changes
  useEffect(() => {
    if (!graphRef.current || !graphData) return;
    const { nodes, links } = buildGraph();
    graphRef.current.graphData({ nodes, links });
  }, [graphData, buildGraph]);

  const allLabels = Array.from(
    new Set(graphData?.nodes?.flatMap((n: GraphNode) => n.labels || []) || [])
  ).sort();

  const totalNodes = graphData?.total_nodes ?? 0;
  const totalEdges = graphData?.total_edges ?? 0;
  const visibleNodes = buildGraph().nodes.length;
  const visibleEdges = buildGraph().links.length;

  return (
    <div className="page-content graph-page">
      <div className="graph-header">
        <div className="graph-header-left">
          <h1 className="graph-title">Knowledge Graph</h1>
          <span className="graph-subtitle">{totalNodes} nodes &middot; {totalEdges} edges</span>
        </div>
        <div className="graph-header-right" style={{ display: 'flex', gap: 'var(--space-2)', alignItems: 'center' }}>
          <div className="view-mode-tabs" style={{ display: 'flex', background: 'var(--bg-tertiary)', padding: '2px', borderRadius: 'var(--radius-md)', border: '1px solid var(--border)' }}>
            <button
              className={`graph-btn ${viewMode === 'falkor' ? 'active-filter' : ''}`}
              onClick={() => setViewMode('falkor')}
              style={{ fontSize: '0.75rem', padding: '4px 8px', height: '28px', border: 'none', background: viewMode === 'falkor' ? 'var(--accent)' : 'transparent', color: viewMode === 'falkor' ? '#fff' : 'var(--text-secondary)', cursor: 'pointer', borderRadius: 'var(--radius-sm)' }}
            >
              FalkorDB Browser
            </button>
            <button
              className={`graph-btn ${viewMode === 'force' ? 'active-filter' : ''}`}
              onClick={() => setViewMode('force')}
              style={{ fontSize: '0.75rem', padding: '4px 8px', height: '28px', border: 'none', background: viewMode === 'force' ? 'var(--accent)' : 'transparent', color: viewMode === 'force' ? '#fff' : 'var(--text-secondary)', cursor: 'pointer', borderRadius: 'var(--radius-sm)' }}
            >
              Force Graph
            </button>
          </div>
          <button className="graph-btn" onClick={() => refetchGraph()} title="Refresh">
            <RefreshCw size={16} />
          </button>
        </div>
      </div>

      <div className="graph-layout">
        <div className="graph-canvas-wrapper">
          <div className="graph-filter-bar">
            <div className="search-box">
              <Search size={14} />
              <input
                type="text"
                placeholder="Search nodes..."
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                className="graph-search-input"
              />
              {searchTerm && (
                <button className="search-clear" onClick={() => setSearchTerm('')}>&times;</button>
              )}
            </div>
            <div className="filter-chips">
              <button
                className={'filter-chip' + (filterType === 'all' ? ' active' : '')}
                onClick={() => setFilterType('all')}
              >
                All ({visibleNodes})
              </button>
              {allLabels.map((label: string) => {
                const count = graphData?.nodes?.filter(
                  (n: GraphNode) => n.labels?.includes(label)
                ).length ?? 0;
                if (count === 0) return null;
                return (
                  <button
                    key={label}
                    className={'filter-chip' + (filterType === label ? ' active' : '')}
                    onClick={() => setFilterType(filterType === label ? 'all' : label)}
                    style={{ '--chip-color': COLORS[label] } as React.CSSProperties}
                  >
                    <span className="filter-dot" style={{ background: COLORS[label] }} />
                    {label} ({count})
                  </button>
                );
              })}
            </div>
          </div>

          <div className="graph-canvas" style={{ position: 'relative', height: '550px' }}>
            {viewMode === 'falkor' ? (
              <iframe
                src={`http://${window.location.hostname}:13500/`}
                style={{ width: '100%', height: '100%', border: 'none', borderRadius: '8px', background: 'var(--bg-secondary)' }}
                title="FalkorDB Browser"
              />
            ) : (
              <>
                {loadingGraph && (
                  <div className="graph-loading">
                    <Activity size={24} />
                    <span>Loading graph...</span>
                  </div>
                )}
                {totalNodes === 0 && !loadingGraph ? (
                  <div className="graph-empty">
                    <GitBranch size={48} style={{ marginBottom: 'var(--space-4)', opacity: 0.3 }} />
                    <p>No data in the knowledge graph yet.</p>
                    <p className="graph-empty-sub">Connect FalkorDB and run ingestion to populate the graph.</p>
                  </div>
                ) : (
                  <div ref={containerRef} className="graph-force-graph" style={{ height: '100%' }} />
                )}
              </>
            )}
          </div>

          <div className="graph-legend">
            <div className="graph-legend-title">Node Types</div>
            {allLabels.filter((l: string) => {
              const count = graphData?.nodes?.filter(
                (n: GraphNode) => n.labels?.includes(l)
              ).length ?? 0;
              return count > 0;
            }).map((label: string) => (
              <div key={label} className="graph-legend-item">
                <span className="graph-legend-dot" style={{ background: COLORS[label] || '#888' }} />
                <span>{label}</span>
              </div>
            ))}
          </div>
        </div>

        <div className="graph-sidebar">
          <Card title="Graph Statistics" className="graph-stats-card">
            <div className="graph-stats-grid">
              <div className="stat-box">
                <Layers size={16} className="stat-icon" style={{ color: 'var(--accent)' }} />
                <div className="stat-value">{visibleNodes}</div>
                <div className="stat-label">Visible Nodes</div>
              </div>
              <div className="stat-box">
                <GitBranch size={16} className="stat-icon" style={{ color: 'var(--info)' }} />
                <div className="stat-value">{visibleEdges}</div>
                <div className="stat-label">Visible Edges</div>
              </div>
              <div className="stat-box">
                <TrendingUp size={16} className="stat-icon" style={{ color: 'var(--success)' }} />
                <div className="stat-value">{totalNodes}</div>
                <div className="stat-label">Total Nodes</div>
              </div>
              <div className="stat-box">
                <Activity size={16} className="stat-icon" style={{ color: 'var(--warning)' }} />
                <div className="stat-value">{totalEdges}</div>
                <div className="stat-label">Total Edges</div>
              </div>
            </div>
          </Card>

          <Card title="Top Entities" className="graph-top-entities">
            {loadingSummary ? (
              <div className="graph-loading-small">Loading...</div>
            ) : summary?.top_entities?.length ? (
              <div className="top-entities-list">
                {summary.top_entities.map((entity: Record<string, unknown>, i: number) => (
                  <div key={i} className="top-entity-row">
                    <span className="top-entity-rank">{i + 1}</span>
                    <div className="top-entity-info">
                      <div className="top-entity-name">{entity.name as string}</div>
                      <div className="top-entity-type">{entity.type as string} &middot; {String(entity.degree)} connections</div>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="graph-empty-small">No entities yet</div>
            )}
          </Card>

          <Card title="Node Types" className="graph-type-dist">
            {loadingSummary ? (
              <div className="graph-loading-small">Loading...</div>
            ) : summary?.node_types && Object.keys(summary.node_types).length ? (
              <div className="type-bars">
                {Object.entries(summary.node_types).map(([type, count]: [string, unknown]) => {
                  const maxCount = Math.max(...(Object.values(summary.node_types) as number[]));
                  const pct = Math.round(((count as number) / maxCount) * 100);
                  return (
                    <div key={type} className="type-bar-row">
                      <span className="type-bar-label">{type}</span>
                      <div className="type-bar-track">
                        <div
                          className="type-bar-fill"
                          style={{ width: pct + '%', background: COLORS[type] || 'var(--accent)' }}
                        />
                      </div>
                      <span className="type-bar-count">{String(count)}</span>
                    </div>
                  );
                })}
              </div>
            ) : (
              <div className="graph-empty-small">No types yet</div>
            )}
          </Card>

          {selectedNode && (
            <Card
              title="Node Details"
              className="graph-node-detail"
              action={
                <button className="card-action" onClick={() => setSelectedNode(null)}>&times;</button>
              }
            >
              <div className="node-detail-name">
                <span className="node-detail-dot" style={{ background: getNodeColor(selectedNode) }} />
                {getDisplayName(selectedNode)}
              </div>
              <div className="node-detail-labels">
                {selectedNode.labels?.map((label: string) => (
                  <span key={label} className="node-detail-label">{label}</span>
                ))}
              </div>
              {Object.keys(selectedNode.properties || {}).length > 0 && (
                <div className="node-detail-props">
                  {Object.entries(selectedNode.properties || {}).map(([key, val]) => (
                    <div key={key} className="node-detail-prop">
                      <span className="node-detail-prop-key">{key}</span>
                      <span className="node-detail-prop-val">{String(val)}</span>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          )}

          <Card title="Navigation" className="graph-help">
            <div className="help-items">
              <div className="help-item"><Eye size={14} /> <span>Click nodes to inspect</span></div>
              <div className="help-item"><Search size={14} /> <span>Scroll to zoom</span></div>
              <div className="help-item"><Info size={14} /> <span>Drag to pan</span></div>
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}
