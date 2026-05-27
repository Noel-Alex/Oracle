import type { SystemMetrics } from '../types/system';

let lastMetrics: SystemMetrics | null = null;

export async function fetchSystemMetrics(): Promise<SystemMetrics | null> {
  try {
    const res = await fetch('/api/system/metrics');
    if (!res.ok) return null;
    const data = await res.json();
    lastMetrics = data;
    return data;
  } catch {
    return lastMetrics;
  }
}

export function getWsUrl(): string {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${proto}//${window.location.host}/ws/system`;
}
