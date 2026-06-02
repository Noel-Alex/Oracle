/**
 * Live metrics API client.
 *
 * Endpoints pull from WorkerCollector which aggregates PUSH heartbeats
 * from all active workers. No Prometheus querying — workers push, API aggregates.
 */
import { api } from './client';

export interface LiveThroughput {
  parsing_per_sec: number;
  chunking_per_sec: number;
  embedding_per_sec: number;
  extraction_per_sec: number;
  active_workers: number;
}

export interface LiveProgress {
  pipeline_status: 'running' | 'idle';
  active_workers: number;
  active_tasks: number;
  stages: Record<string, { rate_per_sec: number; queue_depth: number; workers: number }>;
}

export interface LiveWorker {
  worker_id: string;
  capabilities: string[];
  current_task: string | null;
  pid: number | null;
  uptime_seconds: number;
  cpu_percent: number;
  ram_used: number;
  ram_total: number;
  disk_used: number;
  disk_total: number;
  gpus: Array<{
    name: string;
    utilization: number;
    vram_used: number;
    vram_total: number;
    temperature: number;
  }>;
  throughput: {
    parsing_per_sec: number;
    chunking_per_sec: number;
    embedding_per_sec: number;
    extraction_per_sec: number;
  };
  stage_progress: Record<string, { rate_per_sec: number; queue_depth: number }>;
  tasks_succeeded: number;
  tasks_failed: number;
}

export interface LiveWorkersResponse {
  workers: LiveWorker[];
  active_count: number;
  aggregate_throughput: {
    parsing_per_sec: number;
    chunking_per_sec: number;
    embedding_per_sec: number;
    extraction_per_sec: number;
  };
  aggregate_cpu_ram: {
    worker_count: number;
    avg_cpu_percent: number;
    total_ram_used: number;
    total_ram_total: number;
    ram_used_pct: number;
  };
}

export interface LiveGPUResponse {
  gpus: Array<{
    worker_id: string;
    name: string;
    utilization: number;
    vram_used: number;
    vram_total: number;
    temperature: number;
  }>;
  total_vram_used: number;
  total_vram_total: number;
  avg_utilization_pct: number;
}

export interface LiveChunkStats {
  total_chunks: number;
  aggregate_chunks_per_sec: number;
}

export async function fetchLiveIngestionThroughput(): Promise<LiveThroughput | null> {
  try {
    return await api.get<LiveThroughput>('/api/v1/live/ingestion/throughput');
  } catch {
    return null;
  }
}

export async function fetchLiveIngestionProgress(): Promise<LiveProgress | null> {
  try {
    return await api.get<LiveProgress>('/api/v1/live/ingestion/progress');
  } catch {
    return null;
  }
}

export async function fetchLiveWorkers(): Promise<LiveWorkersResponse | null> {
  try {
    return await api.get<LiveWorkersResponse>('/api/v1/live/workers');
  } catch {
    return null;
  }
}

export async function fetchLiveSystemGPU(): Promise<LiveGPUResponse | null> {
  try {
    return await api.get<LiveGPUResponse>('/api/v1/live/system/gpu');
  } catch {
    return null;
  }
}

export async function fetchLiveChunkStats(): Promise<LiveChunkStats | null> {
  try {
    return await api.get<LiveChunkStats>('/api/v1/live/ingestion/chunk-stats');
  } catch {
    return null;
  }
}

export function getLiveIngestionWsUrl(): string {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const host = window.location.hostname;
  const port = window.location.port || '8010';
  return `${proto}//${host}:${port}/ws/live/ingestion`;
}
