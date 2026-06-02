/**
 * Types for ingestion pipeline data.
 */

export interface PipelineStage {
  name: string;
  status: 'idle' | 'running' | 'degraded' | 'error' | 'standby';
  throughput_per_min: number;
  processed_count: number;
  error_count: number;
  avg_latency_ms: number | null;
  queue_depth: number;
}

export interface LedgerEntry {
  id: string;
  file_path: string;
  file_hash: string;
  file_size: number;
  file_type: string;
  stages: Record<string, { status: string; worker_id?: string }>;
  created_at: string;
  updated_at: string;
}

export interface ErrorEntry {
  stage: string;
  file_path: string;
  error: string;
  timestamp: string;
  correlation_id: string;
}

export interface ThroughputPoint {
  timestamp: string;
  stage: string;
  rate_per_min: number;
}

export interface Bottleneck {
  stage: string;
  severity: 'low' | 'medium' | 'high' | 'critical';
  description: string;
  impact_estimate: string;
}

export interface IngestionSnapshot {
  timestamp: string;
  pipeline_status: 'standby' | 'idle' | 'running' | 'degraded' | 'error';
  uptime_seconds: number;
  stages: PipelineStage[];
  total_docs: number;
  docs_complete: number;
  docs_processing: number;
  docs_failed: number;
  throughput: ThroughputPoint[];
  ledger_entries: LedgerEntry[];
  errors: ErrorEntry[];
  bottlenecks: Bottleneck[];
  stage_doc_counts: Record<string, number>;
  avg_doc_time_ms: number | null;
  estimated_time_remaining_ms: number | null;
}
