import { create } from 'zustand';
import type { SystemMetrics, Health, Alert } from '../types/system';
import type { Investigation, InvestigationDetail, Hypothesis, Checkpoint, AgentEvent, ReplayState } from '../types/investigations';

export type SortDir = 'asc' | 'desc';
export type InvSortCol = 'name' | 'status' | 'completion_pct' | 'created_at' | 'duration_seconds' | 'agent_count';

function calcHealth(m: SystemMetrics): Health {
  if (m.cpu.percent > 95) return 'critical';
  if (m.memory.percent > 95) return 'critical';
  if (m.gpus.some(g => g.temperature_c > 85)) return 'critical';
  if (m.cpu.percent > 80 || m.memory.percent > 90 || m.gpus.some(g => g.temperature_c > 70)) return 'warning';
  return 'healthy';
}

interface AppState {
  // ---- System (existing) ----
  metrics: SystemMetrics | null;
  health: Health;
  isLoading: boolean;
  error: string | null;
  alerts: Alert[];
  setMetrics: (m: SystemMetrics) => void;
  setLoading: (v: boolean) => void;
  setError: (e: string | null) => void;
  calculateHealth: () => void;
  addAlert: (message: string, level: Alert['level']) => void;

  // ---- Investigations ----
  investigations: Investigation[];
  invListLoading: boolean;
  invListError: string | null;

  selected: InvestigationDetail | null;
  invDetailLoading: boolean;
  invDetailError: string | null;

  hypotheses: Hypothesis[];
  checkpoints: Checkpoint[];
  agentEvents: AgentEvent[];

  sortCol: InvSortCol;
  sortDir: SortDir;

  replay: ReplayState | null;

  setInvestigations: (list: Investigation[]) => void;
  setInvListLoading: (v: boolean) => void;
  setInvListError: (e: string | null) => void;
  setSelected: (d: InvestigationDetail | null) => void;
  setInvDetailLoading: (v: boolean) => void;
  setInvDetailError: (e: string | null) => void;
  setHypotheses: (h: Hypothesis[]) => void;
  setCheckpoints: (c: Checkpoint[]) => void;
  setAgentEvents: (e: AgentEvent[]) => void;
  setSortCol: (c: InvSortCol) => void;
  setSortDir: (d: SortDir) => void;
  setReplay: (r: ReplayState | null) => void;
}

export const useSystemStore = create<AppState>((set, get) => ({
  // System
  metrics: null,
  health: 'healthy',
  isLoading: false,
  error: null,
  alerts: [],
  setMetrics: (m) => {
    set({ metrics: m });
    const h = calcHealth(m);
    const prevHealth = get().health;
    set({ health: h });
    // Only fire alerts on health TRANSITIONS, not every poll/WS push
    if (h !== prevHealth || h !== 'healthy') {
      if (m.cpu.percent > 90) get().addAlert(`CPU at ${m.cpu.percent.toFixed(0)}%`, m.cpu.percent > 95 ? 'error' : 'warning');
      if (m.memory.percent > 90) get().addAlert(`RAM at ${m.memory.percent.toFixed(0)}%`, 'warning');
      m.gpus.forEach(g => {
        if (g.temperature_c > 80) get().addAlert(`${g.name} temp: ${g.temperature_c}C`, g.temperature_c > 85 ? 'error' : 'warning');
      });
    }
    // "All systems nominal" only when transitioning INTO healthy
    if (h === 'healthy' && prevHealth !== 'healthy' && m.gpu_available) {
      get().addAlert('All systems nominal', 'info');
    }
  },
  setLoading: (v) => set({ isLoading: v }),
  setError: (e) => set({ error: e }),
  calculateHealth: () => {
    const m = get().metrics;
    if (m) set({ health: calcHealth(m) });
  },
  addAlert: (message, level) => {
    set(s => ({
      alerts: [{ message, level, timestamp: new Date().toISOString() }, ...s.alerts].slice(0, 50),
    }));
  },

  // Investigations
  investigations: [],
  invListLoading: false,
  invListError: null,
  selected: null,
  invDetailLoading: false,
  invDetailError: null,
  hypotheses: [],
  checkpoints: [],
  agentEvents: [],
  sortCol: 'created_at',
  sortDir: 'desc',
  replay: null,

  setInvestigations: (list) => set({ investigations: list }),
  setInvListLoading: (invListLoading) => set({ invListLoading }),
  setInvListError: (invListError) => set({ invListError }),
  setSelected: (selected) => set({ selected }),
  setInvDetailLoading: (invDetailLoading) => set({ invDetailLoading }),
  setInvDetailError: (invDetailError) => set({ invDetailError }),
  setHypotheses: (hypotheses) => set({ hypotheses }),
  setCheckpoints: (checkpoints) => set({ checkpoints }),
  setAgentEvents: (agentEvents) => set({ agentEvents }),
  setSortCol: (sortCol) => set({ sortCol }),
  setSortDir: (sortDir) => set({ sortDir }),
  setReplay: (replay) => set({ replay }),
}));

/** Sorted + filtered list derived from store */
export function getFilteredList(
  investigations: Investigation[],
  sortCol: InvSortCol,
  sortDir: SortDir,
  statusFilter: string | null,
): Investigation[] {
  const filtered = statusFilter
    ? investigations.filter((i) => i.status === statusFilter)
    : [...investigations];

  filtered.sort((a, b) => {
    const aVal = a[sortCol];
    const bVal = b[sortCol];
    const m = sortDir === 'asc' ? 1 : -1;
    if (aVal == null && bVal == null) return 0;
    if (aVal == null) return 1 * m;
    if (bVal == null) return -1 * m;
    if (typeof aVal === 'number' && typeof bVal === 'number') return (aVal - bVal) * m;
    return String(aVal).localeCompare(String(bVal)) * m;
  });
  return filtered;
}
