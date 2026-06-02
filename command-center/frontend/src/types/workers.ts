/**
 * Types for worker pool data.
 */

export type WorkerRole = 'parser' | 'extractor' | 'embedder' | 'graph-writer' | 'reasoning-worker';
export type WorkerStatus = 'starting' | 'running' | 'idle' | 'busy' | 'dead' | 'stopped' | 'draining';

export interface WorkerThroughput {
  chunks_per_sec: number;
  entities_per_sec: number;
  embeddings_per_sec: number;
  parsing_per_sec: number;
  relations_per_sec: number;
  graph_writes_per_sec: number;
  qdrant_writes_per_sec: number;
}

export interface WorkerInfo {
  worker_id: string;
  name?: string;
  role: WorkerRole;
  status: WorkerStatus;
  capabilities: string[];
  pid: number | null;
  uptime_seconds: number;
  last_heartbeat: number;
  heartbeat_age_sec: number;
  health_port: number;
  current_task: string | null;
  cpu_percent: number;
  memory_mb: number;
  ram_total_mb?: number;
  disk_used_gb?: number;
  disk_total_gb?: number;
  gpu_percent: number;
  gpus?: Array<{
    name: string;
    utilization: number;
    vram_used: number;
    vram_total: number;
    temperature: number;
  }>;
  ip?: string;
  tasks_completed: number;
  tasks_failed: number;
  throughput?: WorkerThroughput;
}

export interface RoleSummary {
  role: WorkerRole;
  total_count: number;
  running: number;
  idle: number;
  busy: number;
  dead: number;
  draining: number;
}

export interface TopologyLink {
  source: string;
  target: string;
  type: 'control' | 'task_distribution' | 'status_updates' | 'vector_writes' | 'graph_writes';
}

export interface RegistrationEvent {
  worker_id: string;
  role: WorkerRole;
  event: 'joined' | 'left' | 'died';
  timestamp: string;
}

export interface HeatmapCell {
  worker_id: string;
  role: WorkerRole;
  cpu_percent: number;
  memory_mb: number;
  memory_percent: number;
  gpu_percent: number;
}

export interface AbandonedTask {
  worker_id: string;
  task_id: string;
  capability: string;
  died_at: number;
}

export interface WorkerSnapshot {
  timestamp: string;
  pool_status: 'standby' | 'idle' | 'running' | 'degraded' | 'error';
  uptime_seconds: number;
  total_workers: number;
  running_workers: number;
  dead_workers: number;
  role_summary: RoleSummary[];
  workers: WorkerInfo[];
  topology_links: TopologyLink[];
  registration_events: RegistrationEvent[];
  resource_heatmap: HeatmapCell[];
  abandoned_tasks: AbandonedTask[];
  aggregate_throughput: WorkerThroughput;
}
