import { useEffect, useRef, useCallback, useState } from 'react';
import Sigma from 'sigma';
import DirectedGraph from 'graphology';
import FA2Layout from 'graphology-layout-forceatlas2/worker';
import circular from 'graphology-layout/circular';
import type { GraphNode, GraphEdge as GraphEdgeType } from '../../types/graph';

// ── Obsidian-inspired colour palette (muted, elegant) ──────────────────────
const TYPE_COLORS: Record<string, string> = {
  Document:      '#c4956a',
  Entity:        '#5eb8c4',
  Chunk:         '#7a6eaa',
  Source:        '#6db58a',
  Claim:         '#d4879a',
  Investigation: '#e06c6c',
  Inference:     '#d4955a',
};
const DEFAULT_NODE_COLOR = '#6a8aaa';

// Community palette — 12 distinct muted hues
const COMMUNITY_COLORS = [
  '#5eb8c4', '#c4956a', '#b09cdd', '#6db58a',
  '#d4879a', '#7a9ec4', '#d4955a', '#8abb8a',
  '#c47a9a', '#6a9ec4', '#b8957a', '#9ab0d4',
];

// Edge colours — structural edges barely visible, typed edges subtle
const EDGE_COLORS: Record<string, string> = {
  CONTAINS:      'rgba(120,115,160,0.06)',
  MENTIONED_IN:  'rgba(100,130,170,0.07)',
  RELATES_TO:    'rgba(140,155,180,0.04)',
  KNOWS:         'rgba(94,184,196,0.12)',
  WORKS_FOR:     'rgba(196,149,106,0.12)',
  ATTENDED:      'rgba(180,156,221,0.12)',
  VISITED:       'rgba(109,181,138,0.12)',
  LOCATED_IN:    'rgba(122,158,196,0.12)',
  SUPPORTS:      'rgba(52,211,153,0.05)',
  REFUTES:       'rgba(251,113,133,0.05)',
  PART_OF:       'rgba(167,139,250,0.05)',
  DERIVED_FROM:  'rgba(245,158,11,0.05)',
  LINKED_TO:     'rgba(148,163,184,0.03)',
  CITED_BY:      'rgba(56,189,248,0.05)',
};
const DEFAULT_EDGE_COLOR = 'rgba(100,115,140,0.025)';

// ── Helpers ────────────────────────────────────────────────────────────────

function getNodeColor(node: GraphNode): string {
  if (node.community != null) {
    return COMMUNITY_COLORS[node.community % COMMUNITY_COLORS.length];
  }
  return TYPE_COLORS[node.labels[0]] ?? DEFAULT_NODE_COLOR;
}

function computeDegreeMap(edges: GraphEdgeType[]): Map<string, number> {
  const m = new Map<string, number>();
  for (const e of edges) {
    m.set(e.source, (m.get(e.source) ?? 0) + 1);
    m.set(e.target, (m.get(e.target) ?? 0) + 1);
  }
  return m;
}

function getNodeSize(node: GraphNode, deg: number): number {
  // Chunk nodes: barely visible dots
  if (node.labels.includes('Chunk')) return 0.6;
  // Document and Investigation: medium-small
  if (node.labels.includes('Document') || node.labels.includes('Investigation')) return 2.0;
  // Entity nodes scale with degree (log-based, natural)
  return 1.8 + Math.log(deg + 1) * 2.2;
}

function getNodeLabel(node: GraphNode): string {
  // Only show labels for Entity nodes (not chunks/docs/sources)
  if (node.labels.includes('Chunk')) return '';
  if (node.labels.includes('Document')) return '';
  if (node.labels.includes('Investigation')) return '';
  const name =
    (node.properties?.['name'] as string) ??
    (node.properties?.['title'] as string) ??
    '';
  if (!name) return '';
  return name.length > 28 ? name.slice(0, 26) + '…' : name;
}

function getEdgeColor(edge: GraphEdgeType): string {
  // Typed edges (from pattern/Relex) get slightly more visible colors
  const type = edge.type || '';
  if (EDGE_COLORS[type]) return EDGE_COLORS[type];
  // If it's an uppercase type (custom type from inference), use a subtle highlight
  if (type === type.toUpperCase() && type.length > 0) {
    return 'rgba(160,170,200,0.09)';
  }
  return DEFAULT_EDGE_COLOR;
}

// ── Props ──────────────────────────────────────────────────────────────────

interface Props {
  nodes: GraphNode[];
  edges: GraphEdgeType[];
  onNodeClick: (node: GraphNode | null) => void;
  onNodeHover: (node: GraphNode | null) => void;
}

export function GraphCanvasWebGL({ nodes, edges, onNodeClick, onNodeHover }: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const sigmaRef = useRef<Sigma | null>(null);
  const graphRef = useRef<DirectedGraph | null>(null);
  const nodeMapRef = useRef<Map<string, GraphNode>>(new Map());
  const clickRef = useRef(onNodeClick);
  const hoverRef = useRef(onNodeHover);
  const layoutRef = useRef<FA2Layout | null>(null);
  const settleRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const degreeMapRef = useRef<Map<string, number>>(new Map());
  const [, setHovered] = useState<string | null>(null);
  const hoveredRef = useRef<string | null>(null);

  clickRef.current = onNodeClick;
  hoverRef.current = onNodeHover;

  // ── Build graph ───────────────────────────────────────────────────────────
  const build = useCallback(() => {
    const container = containerRef.current;
    if (!container) return;
    if (sigmaRef.current) { sigmaRef.current.kill(); sigmaRef.current = null; }
    if (layoutRef.current) { layoutRef.current.kill(); layoutRef.current = null; }
    if (settleRef.current) { clearTimeout(settleRef.current); settleRef.current = null; }
    container.innerHTML = '';

    const degreeMap = computeDegreeMap(edges);
    degreeMapRef.current = degreeMap;

    // Sigma container
    const sd = document.createElement('div');
    sd.style.cssText = 'position:absolute;inset:0;z-index:1;';
    container.appendChild(sd);

    const nodeMap = new Map<string, GraphNode>();
    for (const n of nodes) nodeMap.set(n.id, n);
    nodeMapRef.current = nodeMap;

    // ── Build graphology graph ──────────────────────────────────────────────
    const graph = new DirectedGraph();
    graphRef.current = graph;

    for (const node of nodes) {
      const deg = degreeMap.get(node.id) ?? 0;
      graph.addNode(node.id, {
        x: node.x ?? 0,
        y: node.y ?? 0,
        size: getNodeSize(node, deg),
        color: getNodeColor(node),
        label: getNodeLabel(node),
        fixed: false,
        hidden: false,
        forceLabel: false,
        zIndex: node.labels.includes('Chunk') ? 0 : node.labels.includes('Entity') ? 2 : 1,
        nodeType: node.labels[0] || 'unknown',
      });
    }

    const added = new Set<string>();
    for (const e of edges) {
      if (!graph.hasNode(e.source) || !graph.hasNode(e.target)) continue;
      const k = `${e.source}::${e.target}::${e.type}`;
      if (added.has(k)) continue;
      added.add(k);
      try {
        graph.addEdgeWithKey(k, e.source, e.target, {
          size: 0.15,
          color: getEdgeColor(e),
          type: 'line',
          hidden: false,
          forceLabel: false,
          label: null,
          zIndex: -1,
        });
      } catch { /* dup */ }
    }

    // ── Sigma renderer ──────────────────────────────────────────────────────
    const sigma = new Sigma(graph, sd, {
      renderLabels: true,
      renderEdgeLabels: false,
      labelRenderedSizeThreshold: 10,
      labelDensity: 0.06,
      labelGridCellSize: 100,
      labelFont: 'Outfit, system-ui, sans-serif',
      labelSize: 10,
      labelWeight: '500',
      labelColor: { color: 'rgba(225,225,240,0.82)' },
      defaultNodeColor: DEFAULT_NODE_COLOR,
      defaultEdgeColor: DEFAULT_EDGE_COLOR,
      defaultNodeType: 'circle',
      defaultEdgeType: 'line',
      minEdgeThickness: 0.1,
      stagePadding: 48,
      autoRescale: true,
      autoCenter: true,
      minCameraRatio: 0.004,
      maxCameraRatio: 25,
      enableCameraZooming: true,
      enableCameraPanning: true,
      enableCameraRotation: false,
      hideEdgesOnMove: false,
      hideLabelsOnMove: false,
      itemSizesReference: 'screen' as const,
      zoomToSizeRatioFunction: (r: number) => Math.max(0.06, Math.min(2.8, r * 0.28)),

      // ── Node reducer: zoom-based detail + hover highlight ─────────────
      nodeReducer: (_k, data) => {
        const n = nodeMap.get(_k as string);
        if (!n) return data;
        const camera = sigma.getCamera();
        const ratio = camera.getState().ratio;
        const h = hoveredRef.current;
        const isChunk = n.labels?.includes('Chunk');

        // Zoom-based culling
        if (ratio > 6) {
          // Very zoomed out: only show high-degree entities
          const deg = degreeMap.get(_k as string) ?? 0;
          if (deg < 5 && !isChunk) return { ...data, hidden: true };
          if (isChunk) return { ...data, hidden: true };
          return { ...data, label: '', size: (data.size as number) * 0.5 };
        }
        if (ratio > 2) {
          // Mid-zoom: show entities, hide chunk labels
          if (isChunk) return { ...data, size: 0.4 };
          return { ...data, label: '', size: (data.size as number) * 0.7 };
        }

        // Hover highlighting
        if (h) {
          const g = graphRef.current!;
          const isHov = _k === h;
          const isNei = !isHov && (g.hasEdge(h, _k as string) || g.hasEdge(_k as string, h));
          if (!isHov && !isNei) {
            // Unrelated: fade to background
            return {
              ...data,
              color: isChunk ? 'rgba(122,110,170,0.08)' : 'rgba(40,45,60,0.5)',
              label: '',
              size: (data.size as number) * 0.35,
              forceLabel: false,
              zIndex: -1,
            };
          }
          if (isHov) {
            // Highlighted: bright ring, forced label
            return {
              ...data,
              size: (data.size as number) * 1.5,
              forceLabel: true,
              zIndex: 10,
            };
          }
          // Neighbor: slightly dimmed
          return {
            ...data,
            color: data.color,
            forceLabel: false,
            zIndex: 3,
            size: (data.size as number) * 0.85,
          };
        }
        return data;
      },

      // ── Edge reducer: zoom-aware + hover connect ──────────────────────
      edgeReducer: (_k, data) => {
        const camera = sigma.getCamera();
        const ratio = camera.getState().ratio;
        const h = hoveredRef.current;

        // Zoom-based: faint when zoomed out
        if (ratio > 4) {
          return { ...data, hidden: true };
        }
        if (ratio > 1.5) {
          return { ...data, size: 0.06 };
        }

        if (h) {
          const [s, t] = (_k as string).split('::');
          const isConn = s === h || t === h;
          if (isConn) {
            return { ...data, hidden: false, size: 0.45, color: 'rgba(200,200,240,0.25)' };
          }
          return { ...data, hidden: true };
        }

        // Zoomed in: show edges with varying visibility
        return {
          ...data,
          size: ratio < 0.4 ? 0.2 : 0.08,
        };
      },
    });
    sigmaRef.current = sigma;

    // ── ForceAtlas2 layout ──────────────────────────────────────────────────
    const hasPositions = nodes.some(n => (n.x ?? 0) !== 0 || (n.y ?? 0) !== 0);
    if (!hasPositions) {
      circular.assign(graph, { scale: graph.order > 5000 ? 800 : graph.order > 1000 ? 400 : 150 });
    }

    const layout = new FA2Layout(graph, {
      settings: {
        gravity: 0.3,
        scalingRatio: 6,
        barnesHutOptimize: true,
        barnesHutTheta: 0.7,
        slowDown: 2,
        linLogMode: true,
        outboundAttractionDistribution: true,
        adjustSizes: true,
        edgeWeightInfluence: 0.4,
        strongGravityMode: false,
      },
    });
    layoutRef.current = layout;
    layout.start();

    // Stop FA2 after settling
    settleRef.current = setTimeout(() => {
      if (layoutRef.current === layout && layout.isRunning()) {
        layout.stop();
      }
    }, 4000);

    // ── Node dragging ──────────────────────────────────────────────────────
    let dragging: string | null = null;
    let dragMoved = false;

    sigma.on('downNode', ({ node }) => {
      if (layoutRef.current && layoutRef.current.isRunning()) {
        layoutRef.current.stop();
      }
      if (settleRef.current) { clearTimeout(settleRef.current); settleRef.current = null; }
      dragging = node;
      dragMoved = false;
      container.style.cursor = 'grabbing';
    });

    const handleMouseMove = (e: MouseEvent) => {
      if (!dragging || !sigmaRef.current) return;
      dragMoved = true;
      const rect = container.getBoundingClientRect();
      const sx = e.clientX - rect.left;
      const sy = e.clientY - rect.top;
      const { x, y } = sigmaRef.current.viewportToGraph({ x: sx, y: sy });
      graph.setNodeAttribute(dragging, 'x', x);
      graph.setNodeAttribute(dragging, 'y', y);
      sigmaRef.current.refresh();
    };

    const handleMouseUp = () => {
      if (!dragging) return;
      dragging = null;
      container.style.cursor = 'grab';
      // Brief FA2 settle after drop
      if (layoutRef.current && !layoutRef.current.isRunning()) {
        layoutRef.current.start();
        settleRef.current = setTimeout(() => {
          if (layoutRef.current && layoutRef.current.isRunning()) {
            layoutRef.current.stop();
          }
        }, 1500);
      }
    };

    container.addEventListener('mousemove', handleMouseMove);
    window.addEventListener('mouseup', handleMouseUp);

    // ── Sigma events ──────────────────────────────────────────────────────
    sigma.on('clickNode', ({ node }) => {
      if (dragMoved) return;
      const fx = graph.getNodeAttribute(node, 'x') as number;
      const fy = graph.getNodeAttribute(node, 'y') as number;
      sigmaRef.current?.getCamera().animate(
        { x: fx, y: fy, ratio: 0.4 },
        { duration: 400 },
      );
      clickRef.current(nodeMap.get(node) ?? null);
    });

    sigma.on('clickStage', () => clickRef.current(null));

    sigma.on('enterNode', ({ node }) => {
      if (dragging) return;
      hoverRef.current(nodeMap.get(node) ?? null);
      setHovered(node);
      hoveredRef.current = node;
      sigma.refresh();
      container.style.cursor = 'pointer';
    });

    sigma.on('leaveNode', () => {
      if (dragging) return;
      hoverRef.current(null);
      setHovered(null);
      hoveredRef.current = null;
      sigma.refresh();
      container.style.cursor = 'grab';
    });

    // ── Resize ─────────────────────────────────────────────────────────────
    const resize = () => {
      sigma.refresh();
    };
    const ro = new ResizeObserver(() => resize());
    ro.observe(container);

    return () => {
      if (settleRef.current) clearTimeout(settleRef.current);
      layout.kill();
      layoutRef.current = null;
      ro.disconnect();
      sigma.kill();
      sigmaRef.current = null;
      graphRef.current = null;
      container.removeEventListener('mousemove', handleMouseMove);
      window.removeEventListener('mouseup', handleMouseUp);
    };
  }, [nodes, edges]);

  useEffect(() => { const c = build(); return () => c?.(); }, [build]);

  return (
    <div
      ref={containerRef}
      className="graph-canvas-container"
      style={{ width: '100%', height: '100%', position: 'absolute', inset: 0, cursor: 'grab' }}
    />
  );
}
