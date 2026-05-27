export interface SystemMetrics {
  timestamp: string;
  cpu: {
    percent: number;
    per_cpu: number[];
    cpu_count: number;
    cpu_freq_current: number | null;
    cpu_freq_max: number | null;
    load_avg_1: number | null;
    load_avg_5: number | null;
    load_avg_15: number | null;
  };
  memory: {
    total: number;
    used: number;
    available: number;
    percent: number;
    swap_total: number;
    swap_used: number;
    swap_free: number;
    swap_percent: number;
  };
  disks: Array<{
    mountpoint: string;
    device: string;
    fstype: string;
    total: number;
    used: number;
    free: number;
    percent: number;
  }>;
  network: {
    total_bytes_sent: number;
    total_bytes_recv: number;
    total_packets_sent: number;
    total_packets_recv: number;
    per_interface: Array<{ interface: string; bytes_sent: number; bytes_recv: number; packets_sent: number; packets_recv: number }>;
    send_rate_bytes_per_sec: number;
    recv_rate_bytes_per_sec: number;
  };
  gpus: Array<{
    index: number;
    name: string;
    memory_total: number;
    memory_used: number;
    memory_free: number;
    memory_percent: number;
    temperature_c: number;
    utilization_gpu: number;
    utilization_memory: number;
    power_watts: number | null;
    power_limit_watts: number | null;
    fan_speed_percent: number;
  }>;
  gpu_available: boolean;
}

export type Health = 'healthy' | 'warning' | 'critical';

export interface InvestigationJob {
  id: string;
  title: string;
  type: string;
  priority: 'high' | 'medium' | 'low';
  status: string;
  created_at: string;
  agent_name: string;
}

export interface WorkerStatus {
  id: string;
  name: string;
  status: 'healthy' | 'busy' | 'error' | 'idle';
}

export interface ModelInfo {
  name: string;
  version: string;
  status: 'ready' | 'loading' | 'error';
  memory_mb: number;
  requests_handled: number;
  avg_latency_ms: number;
}

export interface Alert {
  message: string;
  level: 'info' | 'warning' | 'error';
  timestamp: string;
}
