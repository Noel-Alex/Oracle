import { create } from 'zustand';
import type { Investigation, InvestigationDetail } from '../types/investigations';
import { fetchInvestigations, fetchInvestigationDetail } from '../api/investigations';

interface InvState {
  investigations: Investigation[];
  selectedInvestigation: InvestigationDetail | null;
  invListLoading: boolean;
  isLoadingDetail: boolean;
  invListError: string | null;
  invDetailError: string | null;
  sortColumn: string;
  sortDirection: 'asc' | 'desc';

  fetchList: () => Promise<void>;
  fetchDetail: (invId: string) => Promise<void>;
  clearSelection: () => void;
  setSortColumn: (col: string) => void;
  setSortDirection: (dir: 'asc' | 'desc') => void;
}

export const investigationStore = create<InvState>((set) => ({
  investigations: [],
  selectedInvestigation: null,
  invListLoading: false,
  isLoadingDetail: false,
  invListError: null,
  invDetailError: null,
  sortColumn: 'created_at',
  sortDirection: 'desc',

  fetchList: async () => {
    set({ invListLoading: true, invListError: null });
    try {
      const data = await fetchInvestigations();
      set({ investigations: data });
    } catch (e) {
      set({ invListError: (e as Error).message });
    } finally {
      set({ invListLoading: false });
    }
  },

  fetchDetail: async (invId: string) => {
    set({ isLoadingDetail: true, invDetailError: null });
    try {
      const detail = await fetchInvestigationDetail(invId);
      set({ selectedInvestigation: detail });
    } catch (e) {
      set({ invDetailError: (e as Error).message });
    } finally {
      set({ isLoadingDetail: false });
    }
  },

  clearSelection: () => set({ selectedInvestigation: null }),
  setSortColumn: (sortColumn) => set({ sortColumn }),
  setSortDirection: (sortDirection) => set({ sortDirection }),
}));
