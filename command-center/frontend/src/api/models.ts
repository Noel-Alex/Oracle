import type { ModelInfo, AnalyticsSummary } from '../types/models';

let lastModels: ModelInfo[] | null = null;
let lastAnalytics: AnalyticsSummary | null = null;

export async function fetchModels(): Promise<ModelInfo[]> {
  try {
    const res = await fetch('/api/models');
    if (!res.ok) return lastModels || [];
    const data = await res.json() as ModelInfo[];
    lastModels = data;
    return data;
  } catch {
    return lastModels || [];
  }
}

export async function fetchAnalytics(): Promise<AnalyticsSummary | null> {
  try {
    const res = await fetch('/api/analytics/');
    if (!res.ok) return lastAnalytics;
    const data = await res.json() as AnalyticsSummary;
    lastAnalytics = data;
    return data;
  } catch {
    return lastAnalytics || null;
  }
}

export async function loadModel(name: string): Promise<{ success: boolean; message: string }> {
  try {
    const res = await fetch(`/api/models/${name}/load`, { method: 'POST' });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.json();
  } catch (e) {
    return { success: false, message: `Failed to load model: ${e instanceof Error ? e.message : 'unknown error'}` };
  }
}

export async function unloadModel(name: string): Promise<{ success: boolean; message: string }> {
  try {
    const res = await fetch(`/api/models/${name}/unload`, { method: 'POST' });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.json();
  } catch (e) {
    return { success: false, message: `Failed to unload model: ${e instanceof Error ? e.message : 'unknown error'}` };
  }
}
