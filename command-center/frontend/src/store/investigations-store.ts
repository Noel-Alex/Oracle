import { create } from 'zustand';
import type {
  Investigation,
  InvestigationDetailPayload,
  Checkpoint,
  ReplayState,
  AgentEvent,
} from '../types/investigations';

export type SortColumn =
  | 'name' | 'status' | 'completion_pct' | 'created_at' | 'updated_at' | 'duration_seconds' | 'agent_count';
export type SortDirection = 'asc' | 'desc';

interface InvestigationState {
  // List data
  investigations: Investigation[];
  isLoadingList: boolean;
  listError: string | null;

  // Detail data
  selectedInvestigation: InvestigationDetailPayload | null;
  isLoadingDetail: boolean;
  detailError: string | null;

  // Sorting/filtering
  sortColumn: SortColumn;
  sortDirection: SortDirection;
  statusFilter: string | null;  // null = all

  // Replay
  replayState: ReplayState | null;
  checkpoints: Checkpoint[];

  // Agent activity
  recentEvents: AgentEvent[];

  // Actions
  setInvestigations: (investigations: Investigation[]) => void;
  setListLoading: (v: boolean) => void;
  setListError: (e: string | null) => void;
  setSelectedInvestigation: (detail: InvestigationDetailPayload | null) => void;
  setDetailLoading: (v: boolean) => void;
  setDetailError: (e: string | null) => void;
  setSortColumn: (col: SortColumn) => void;
  toggleSortDirection: () => void;
  setStatusFilter: (f: string | null) => void;
  setReplayState: (r: ReplayState | null) => void;
  setCheckpoints: (c: Checkpoint[]) => void;
  addEvents: (events: AgentEvent[]) => void;
  clearSelection: () => void;
}

export const useInvestigationStore = create<InvestigationState>((set, get) => ({
  // List
  investigations: [],
  isLoadingList: false,
  listError: null,

  // Detail
  selectedInvestigation: null,
  isLoadingDetail: false,
  detailError: null,

  // Sort/filter
  sortColumn: 'created_at',
  sortDirection: 'desc',
  statusFilter: null,

  // Replay
  replayState: null,
  checkpoints: [],

  // Agent feed
  recentEvents: [],

  // Setters
  setInvestigations: (investigations) => set({ investigations }),
  setListLoading: (isLoadingList) => set({ isLoadingList }),
  setListError: (listError) => set({ listError }),
  setSelectedInvestigation: (selectedInvestigation) => set({ selectedInvestigation }),
  setDetailLoading: (isLoadingDetail) => set({ isLoadingDetail }),
  setDetailError: (detailError) => set({ detailError }),
  setSortColumn: (sortColumn) => set({ sortColumn }),
  toggleSortDirection: () =>
    set((s) => ({ sortDirection: s.sortDirection === 'asc' ? 'desc' : 'asc' })),
  setStatusFilter: (statusFilter) => set({ statusFilter }),
  setReplayState: (replayState) => set({ replayState }),
  setCheckpoints: (checkpoints) => set({ checkpoints }),
  addEvents: (events) =>
    set((s) => ({
      recentEvents: [...events, ...s.recentEvents]
        .sort((a, b) => b.timestamp.localeCompare(a.timestamp))
        .slice(0, 100),
    })),
  clearSelection: () =>
    set({
      selectedInvestigation: null,
      replayState: null,
      checkpoints: [],
      recentEvents: [],
    }),

  // Sorted + filtered list
  get filteredList(): Investigation[] {
    const { investigations, sortColumn, sortDirection, statusFilter } = get();
    let filtered = statusFilter
      ? investigations.filter((i) => i.status === statusFilter)
      : investigations;

    filtered.sort((a, b) => {
      const aVal = a[sortColumn];
      const bVal = b[sortColumn];
      const modifier = sortDirection === 'asc' ? 1 : -1;

      if (aVal == null && bVal == null) return 0;
      if (aVal == null) return 1 * modifier;
      if (bVal == null) return -1 * modifier;

      if (typeof aVal === 'number' && typeof bVal === 'number') {
        return (aVal - bVal) * modifier;
      }
      if (typeof aVal === 'string' && typeof bVal === 'string') {
        return aVal.localeCompare(bVal) * modifier;
      }
      return String(aVal).localeCompare(String(bVal)) * modifier;
    });

    return filtered;
  },
}));

// Helper to get sorted+filtered list (since Zustand doesn't auto-compute getters)
export function getFilteredList(): Investigation[] {
  const state = useInvestigationStore.getState();
  let { investigations, sortColumn, sortDirection, statusFilter } = state;
  let filtered = statusFilter
    ? investigations.filter((i) => i.status === statusFilter)
    : investigations;

  filtered.sort((a, b) => {
    const aVal = a[sortColumn];
    const bVal = b[sortColumn];
    const modifier = sortDirection === 'asc' ? 1 : -1;

    if (aVal == null && bVal == null) return 0;
    if (aVal == null) return 1 * modifier;
    if (bVal == null) return -1 * modifier;

    if (typeof aVal === 'number' && typeof bVal === 'number') {
      return (aVal - bVal) * modifier;
    }
    if (typeof aVal === 'string' && typeof bVal === 'string') {
      return aVal.localeCompare(bVal) * modifier;
    }
    return String(aVal).localeCompare(String(bVal)) * modifier;
  });

  return filtered;
}
