/**
 * API client methods for ingestion data (live backend).
 */
import type { IngestionSnapshot } from '../types/ingestion';

export async function fetchIngestionOverview(): Promise<IngestionSnapshot | null> {
  try {
    const res = await fetch('/api/v1/ingestion');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.json();
  } catch {
    return null;
  }
}

export async function fetchIngestionStages() {
  try {
    const res = await fetch('/api/v1/ingestion/stages');
    if (!res.ok) return { stages: [] };
    return await res.json();
  } catch {
    return { stages: [] };
  }
}

export async function fetchIngestionLedger(limit = 50, offset = 0) {
  try {
    const res = await fetch(`/api/v1/ingestion/ledger?limit=${limit}&offset=${offset}`);
    if (!res.ok) return { entries: [], total: 0 };
    return await res.json();
  } catch {
    return { entries: [], total: 0 };
  }
}

export async function fetchIngestionErrors(limit = 100) {
  try {
    const res = await fetch(`/api/v1/ingestion/errors?limit=${limit}`);
    if (!res.ok) return { errors: [] };
    return await res.json();
  } catch {
    return { errors: [] };
  }
}

export async function fetchIngestionThroughput() {
  try {
    const res = await fetch('/api/v1/ingestion/throughput');
    if (!res.ok) return { throughput: [] };
    return await res.json();
  } catch {
    return { throughput: [] };
  }
}

export function getIngestionWsUrl(): string {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const host = window.location.hostname;
  const port = window.location.port || '8010';
  return `${proto}//${host}:${port}/ws/ingestion`;
}
