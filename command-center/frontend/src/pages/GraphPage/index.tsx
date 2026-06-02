import { useState, useMemo, useCallback } from 'react';
import useSWR from 'swr';
import { Card } from '../../components/layout/Card';
import { api } from '../../api/client';
import type { GraphData, GraphSummary, GraphNode } from '../../types/graph';
import {
  Search, RefreshCw, GitBranch, Layers,
  TrendingUp, Download, Loader2, X,
  Activity, Eye, Info, Maximize2,
} from 'lucide-react';
import { GraphCanvasWebGL } from './GraphCanvasWebGL';
import './styles.css';

// ── Type-based colour palette ─────────────────────────────────────────────
const TYPE_COLORS: Record<string, string> = {
  Document:      '#d4a853',
  Entity:        '#54d0e0',
  Chunk:         '#9888d0',
  Source:        '#5cdb7c',
  Claim:         '#e87db5',
  Investigation: '#ff6b6b',
  Inference:     '#f0a060',
};
const DEFAULT_COLOR = '#8899bb';

function getNodeColor(node: GraphNode): string {
  return TYPE_COLORS[node.labels[0]] ?? DEFAULT_COLOR;
}

function getDisplayName(node: GraphNode): string {
  return (node.properties?.['name'] as string) ?? (node.properties?.['title'] as string) ?? node.labels?.[0] ?? 'unnamed';
}

const fetcher = (path: string): Promise<unknown> => api.get(path);

export function GraphPage() {
  const [selectedNode, setSelectedNode] = useState<GraphNode | null>(null);
  const [hoveredNode, setHoveredNode] = useState<GraphNode | null>(null);
  const [filterType, setFilterType] = useState('all');
  const [searchTerm, setSearchTerm] = useState('');
  const [downloading, setDownloading] = useState(false);
  const [showFilters, setShowFilters] = useState(false);

  const graphReq = useSWR('/api/graph/export?limit=20000', fetcher, { refreshInterval: 30000 });
  const summaryReq = useSWR('/api/graph/summary', fetcher);
  const graphData = graphReq.data as GraphData | undefined;
  const summary = summaryReq.data as GraphSummary | undefined;
  const loading = graphReq.isLoading;
  const error = graphReq.error;

  const filtered = useMemo(() => {
    if (!graphData?.nodes) return { nodes: [], edges: [] };
    const ids = new Set<string>();
    const fn: GraphNode[] = [];
    for (const n of graphData.nodes) {
      if (filterType !== 'all' && !n.labels?.includes(filterType)) continue;
      if (searchTerm) {
        const name = getDisplayName(n).toLowerCase();
        if (!name.includes(searchTerm.toLowerCase()) && !n.id.toLowerCase().includes(searchTerm.toLowerCase())) continue;
      }
      ids.add(n.id);
      fn.push(n);
    }
    const fe = (graphData.edges || []).filter(e => ids.has(e.source) && ids.has(e.target));
    return { nodes: fn, edges: fe };
  }, [graphData, filterType, searchTerm]);

  const handleDownload = useCallback(async () => {
    setDownloading(true);
    try {
      const r = await fetch('/api/graph/render?width=3840&height=2160');
      if (!r.ok) throw new Error(`${r.status}`);
      const b = await r.blob();
      const u = URL.createObjectURL(b);
      const a = document.createElement('a');
      a.href = u; a.download = 'oracle-knowledge-graph.png';
      document.body.appendChild(a); a.click(); document.body.removeChild(a);
      URL.revokeObjectURL(u);
    } catch { /* ignore */ }
    finally { setDownloading(false); }
  }, []);

  const allLabels = Array.from(new Set(graphData?.nodes?.flatMap(n => n.labels || []) || [])).sort();
  const totalNodes = summary?.total_nodes ?? graphData?.total_nodes ?? 0;
  const totalEdges = summary?.total_edges ?? graphData?.total_edges ?? 0;
  const vNodes = filtered.nodes.length;
  const vEdges = filtered.edges.length;

  return (
    <div className="graph-page">
      {/* ═══ Hero: graph fills viewport ═══ */}
      <section className="graph-hero">
        {/* Header bar */}
        <div className="graph-hero-bar">
          <div className="graph-hero-left">
            <h1 className="graph-hero-title">Knowledge Graph</h1>
            <span className="graph-hero-meta">
              {totalNodes.toLocaleString()} nodes &middot; {totalEdges.toLocaleString()} edges
              {(vNodes !== totalNodes || vEdges !== totalEdges) && ` · showing ${vNodes.toLocaleString()}`}
            </span>
          </div>
          <div className="graph-hero-right">
            <button className="graph-icon-btn" onClick={() => graphReq.mutate()} title="Refresh"><RefreshCw size={15} /></button>
            <button
              className="graph-icon-btn graph-icon-btn--accent"
              onClick={() => setShowFilters(!showFilters)}
              title="Filter"
            ><Search size={15} /></button>
            <button className="graph-icon-btn graph-icon-btn--primary" onClick={handleDownload} disabled={downloading} title="Download PNG">
              {downloading ? <Loader2 size={15} className="spinning" /> : <Download size={15} />}
            </button>
          </div>
        </div>

        {/* Expandable filter bar */}
        {showFilters && (
          <div className="graph-filter-strip">
            <div className="graph-search-box">
              <Search size={13} />
              <input
                type="text" placeholder="Search nodes…"
                value={searchTerm} onChange={e => setSearchTerm(e.target.value)}
                className="graph-search-input"
              />
              {searchTerm && <button className="graph-search-clear" onClick={() => setSearchTerm('')}><X size={12} /></button>}
            </div>
            <div className="graph-filter-chips">
              <button className={`graph-filter-chip ${filterType === 'all' ? 'active' : ''}`} onClick={() => setFilterType('all')}>All</button>
              {allLabels.map(label => {
                const c = graphData?.nodes?.filter(n => n.labels?.includes(label)).length ?? 0;
                if (!c) return null;
                return (
                  <button
                    key={label}
                    className={`graph-filter-chip ${filterType === label ? 'active' : ''}`}
                    onClick={() => setFilterType(filterType === label ? 'all' : label)}
                  >
                    <span className="graph-filter-dot" style={{ background: TYPE_COLORS[label] || '#888' }} />
                    {label} <span className="graph-filter-n">{c}</span>
                  </button>
                );
              })}
            </div>
          </div>
        )}

        {/* Canvas */}
        <div className="graph-canvas">
          {loading && (
            <div className="graph-state">
              <div className="graph-loader">
                <div className="loader-ring" /><div className="loader-ring ring2" /><div className="loader-ring ring3" />
              </div>
              <span className="graph-state-text">Loading knowledge graph…</span>
            </div>
          )}
          {error && !loading && (
            <div className="graph-state">
              <GitBranch size={48} className="graph-state-icon graph-state-icon--error" />
              <p className="graph-state-title">Graph Offline</p>
              <p className="graph-state-sub">API unreachable — check <code>/api/graph/export</code></p>
              <button className="graph-retry-btn" onClick={() => graphReq.mutate()}><RefreshCw size={13} /> Retry</button>
            </div>
          )}
          {totalNodes === 0 && !loading && !error && (
            <div className="graph-state">
              <GitBranch size={48} className="graph-state-icon" />
              <p className="graph-state-title">Knowledge Graph Empty</p>
              <p className="graph-state-sub">Run a document ingestion to populate the graph.</p>
            </div>
          )}
          {!error && filtered.nodes.length > 0 && (
            <GraphCanvasWebGL
              nodes={filtered.nodes}
              edges={filtered.edges}
              onNodeClick={setSelectedNode}
              onNodeHover={setHoveredNode}
            />
          )}
        </div>
      </section>

      {/* ═══ Scrollable content below ═══ */}
      <div className="graph-content">
        {/* Legend */}
        <div className="graph-legend-strip">
          <span className="graph-legend-label">Node Types</span>
          {allLabels.filter(l => graphData?.nodes?.some(n => n.labels?.includes(l))).map(label => (
            <div key={label} className="graph-legend-item">
              <span className="graph-legend-dot" style={{ background: TYPE_COLORS[label] || '#888' }} />
              {label}
            </div>
          ))}
          {hoveredNode && (
            <div className="graph-legend-item graph-legend-hover">
              <span className="graph-legend-dot" style={{ background: getNodeColor(hoveredNode) }} />
              hover: {getDisplayName(hoveredNode)}
            </div>
          )}
        </div>

        {/* Grid of info cards */}
        <div className="graph-cards-grid">
          {/* Stats */}
          <Card title="Graph Statistics" className="card-span-2">
            <div className="graph-stats-row">
              <div className="graph-stat-box">
                <Layers size={16} style={{ color: 'var(--accent)' }} />
                <span className="graph-stat-val">{vNodes.toLocaleString()}</span>
                <span className="graph-stat-lbl">Visible</span>
              </div>
              <div className="graph-stat-box">
                <GitBranch size={16} style={{ color: 'var(--info)' }} />
                <span className="graph-stat-val">{vEdges.toLocaleString()}</span>
                <span className="graph-stat-lbl">Edges</span>
              </div>
              <div className="graph-stat-box">
                <TrendingUp size={16} style={{ color: 'var(--success)' }} />
                <span className="graph-stat-val">{totalNodes.toLocaleString()}</span>
                <span className="graph-stat-lbl">Total</span>
              </div>
              <div className="graph-stat-box">
                <Activity size={16} style={{ color: 'var(--warning)' }} />
                <span className="graph-stat-val">{summary?.node_types ? Object.keys(summary.node_types).length : '—'}</span>
                <span className="graph-stat-lbl">Types</span>
              </div>
            </div>
          </Card>

          {/* Top Entities */}
          <Card title="Top Entities" className="card-span-2">
            {summaryReq.isLoading ? (
              <div className="graph-card-loading">Loading…</div>
            ) : summary?.top_entities?.length ? (
              <div className="top-entities-list">
                {(summary.top_entities as Array<Record<string, unknown>>).map((e, i) => (
                  <div key={i} className="top-entity-row">
                    <span className="top-entity-rank">{i + 1}</span>
                    <div className="top-entity-info">
                      <span className="top-entity-name">{e.name as string}</span>
                      <span className="top-entity-type">{e.type as string} &middot; {String(e.degree)} connections</span>
                    </div>
                  </div>
                ))}
              </div>
            ) : <div className="graph-card-empty">No entities yet</div>}
          </Card>

          {/* Node Types */}
          <Card title="Node Types">
            {summaryReq.isLoading ? (
              <div className="graph-card-loading">Loading…</div>
            ) : summary?.node_types && Object.keys(summary.node_types).length ? (
              <div className="type-bars">
                {Object.entries(summary.node_types).map(([type, count]) => {
                  const max = Math.max(...(Object.values(summary.node_types) as number[]));
                  const pct = Math.round(((count as number) / max) * 100);
                  return (
                    <div key={type} className="type-bar-row">
                      <span className="type-bar-label">{type}</span>
                      <div className="type-bar-track"><div className="type-bar-fill" style={{ width: pct + '%', background: TYPE_COLORS[type] || 'var(--accent)' }} /></div>
                      <span className="type-bar-count">{String(count)}</span>
                    </div>
                  );
                })}
              </div>
            ) : <div className="graph-card-empty">No types yet</div>}
          </Card>

          {/* Node Detail */}
          {selectedNode && (
            <Card
              title="Node Details"
              action={<button className="graph-card-close" onClick={() => setSelectedNode(null)}><X size={14} /></button>}
            >
              <div className="node-detail-head">
                <span className="node-detail-dot" style={{ background: getNodeColor(selectedNode) }} />
                <div>
                  <div className="node-detail-name">{getDisplayName(selectedNode)}</div>
                  <div className="node-detail-tags">
                    {selectedNode.labels?.map(l => <span key={l} className="node-detail-tag">{l}</span>)}
                  </div>
                </div>
              </div>
              {selectedNode.community != null && (
                <div className="node-detail-admin">
                  <span>Community <strong style={{ color: getNodeColor(selectedNode) }}>{selectedNode.community}</strong></span>
                  <span>PageRank <strong className="mono">{selectedNode.pagerank?.toExponential(2) ?? '—'}</strong></span>
                </div>
              )}
              {Object.keys(selectedNode.properties || {}).length > 0 && (
                <div className="node-detail-props">
                  {Object.entries(selectedNode.properties || {})
                    .filter(([, v]) => v != null && String(v).length > 0)
                    .slice(0, 14)
                    .map(([k, v]) => (
                      <div key={k} className="node-property">
                        <span className="prop-key">{k}</span>
                        <span className="prop-val">{String(v).slice(0, 180)}</span>
                      </div>
                    ))}
                </div>
              )}
              {(!selectedNode.properties || Object.keys(selectedNode.properties).length === 0) && (
                <div className="graph-card-empty">No properties</div>
              )}
            </Card>
          )}

          {/* Help */}
          <Card title="Navigation">
            <div className="graph-help">
              <span><Eye size={13} /> Click nodes to inspect</span>
              <span><Search size={13} /> Scroll to zoom</span>
              <span><Info size={13} /> Drag background to pan</span>
              <span><Maximize2 size={13} /> Drag nodes to rearrange</span>
              <span><Download size={13} /> Download PNG ↑</span>
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}
