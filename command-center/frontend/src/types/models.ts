export interface ModelInfo {
  name: string;
  version: string;
  status: 'ready' | 'loading' | 'error' | 'sleeping' | 'unloading';
  memory_mb: number;
  max_memory_mb: number;
  requests_handled: number;
  avg_latency_ms: number;
  p99_latency_ms: number;
  device: 'gpu' | 'cpu';
  gpu_index?: number;
  quantization?: string;
  context_length?: number;
  max_context_length?: number;
  loaded_at?: string;
  last_used?: string;
  throughput_rps: number;
  error_rate: number;
}

export interface ModelAction {
  type: 'load' | 'unload' | 'reload';
  model_name: string;
}

export interface ModelFilter {
  search: string;
  status: string | null;
  device: string | null;
}

export interface AnalyticsTimeSeriesPoint {
  timestamp: string;
  value: number;
}

export interface AnalyticsSummary {
  cpu_usage: AnalyticsTimeSeriesPoint[];
  memory_usage: AnalyticsTimeSeriesPoint[];
  gpu_usage: AnalyticsTimeSeriesPoint[];
  network_in: AnalyticsTimeSeriesPoint[];
  network_out: AnalyticsTimeSeriesPoint[];
  gpu_temperature: AnalyticsTimeSeriesPoint[];
  alerts_count: number;
  uptime_hours: number;
  peak_cpu: number;
  peak_memory: number;
  peak_gpu: number;
  avg_network_in_mbps: number;
  avg_network_out_mbps: number;
  collecting?: boolean;
  message?: string;
}

export interface CommandDefinition {
  id: string;
  label: string;
  description?: string;
  icon?: string;
  category: 'navigation' | 'action' | 'system';
  shortcut?: string;
  action: () => void;
}
