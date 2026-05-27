import type { Investigation, InvestigationDetail } from '../types/investigations';

export async function fetchInvestigations(): Promise<Investigation[]> {
  try {
    const res = await fetch('/api/investigations');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.json();
  } catch {
    return [];
  }
}

export async function fetchInvestigationDetail(id: string): Promise<InvestigationDetail | null> {
  try {
    const res = await fetch(`/api/investigations/${id}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.json();
  } catch {
    return null;
  }
}

export async function postControlAction(
  invId: string,
  action: 'pause' | 'resume' | 'cancel',
): Promise<{ action: string; detail?: string }> {
  try {
    const res = await fetch(`/api/investigations/${invId}/control`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.json();
  } catch (e) {
    return { action, detail: e instanceof Error ? e.message : 'Unknown error' };
  }
}

export function getWsUrl(): string {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const host = window.location.hostname;
  const port = window.location.port || '8010';
  return `${proto}//${host}:${port}/ws/investigations`;
}
