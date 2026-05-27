import type { WorkerSnapshot } from '../types/workers';

let lastSnapshot: WorkerSnapshot | null = null;

export async function fetchWorkersOverview(): Promise<WorkerSnapshot | null> {
  try {
    const res = await fetch('/api/v1/workers');
    if (!res.ok) return lastSnapshot;
    const data = await res.json() as WorkerSnapshot;
    lastSnapshot = data;
    return data;
  } catch {
    return lastSnapshot;
  }
}

export async function fetchWorkersTopology() {
  try {
    const res = await fetch('/api/v1/workers/topology');
    if (!res.ok) return { links: [] };
    return await res.json();
  } catch {
    return { links: [] };
  }
}

export async function fetchWorkersRoleSummary() {
  try {
    const res = await fetch('/api/v1/workers/role-summary');
    if (!res.ok) return { roles: [] };
    return await res.json();
  } catch {
    return { roles: [] };
  }
}

export function getWorkersWsUrl(): string {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const host = window.location.hostname;
  const port = window.location.port || '8010';
  return `${proto}//${host}:${port}/ws/workers`;
}
