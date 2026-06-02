export interface GraphNode {
  id: string;
  labels: string[];
  properties: Record<string, unknown>;
  /** Pre-computed spatial coordinates (0-1 range, set by layout precomputation) */
  x?: number;
  y?: number;
  /** PageRank score for LOD filtering */
  pagerank?: number;
  /** Louvain community ID for coloring */
  community?: number;
}

export interface GraphEdge {
  id: string;
  type: string;
  source: string;
  target: string;
  properties: Record<string, unknown>;
}

export interface GraphData {
  nodes: GraphNode[];
  edges: GraphEdge[];
  total_nodes: number;
  total_edges: number;
}

export interface GraphSummary {
  total_nodes: number;
  total_edges: number;
  node_types: Record<string, number>;
  edge_types: Record<string, number>;
  top_entities: Array<{ name: string; id: string; type: string; degree: number }>;
}

export interface GraphHealthStatus {
  connected: boolean;
  uri: string;
  version: string | null;
  error: string | null;
}
