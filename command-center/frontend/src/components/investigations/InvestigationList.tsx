/**
 * Sortable investigation list table per the product spec.
 */
import { useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { useSystemStore, getFilteredList, type InvSortCol, type SortDir } from '../../store/system-store';
import { fetchInvestigations } from '../../api/investigations';
import { StatusBadge } from '../../components/data-display/StatusBadge';

type ColKey = InvSortCol;

const COLUMNS: { key: ColKey; label: string; width?: string }[] = [
  { key: 'name', label: 'Name' },
  { key: 'status', label: 'Status', width: '90px' },
  { key: 'completion_pct', label: 'Progress', width: '100px' },
  { key: 'created_at', label: 'Created', width: '100px' },
  { key: 'duration_seconds', label: 'Duration', width: '80px' },
  { key: 'agent_count', label: 'Agents', width: '60px' },
];

function Th({ col, sortCol, sortDir, onSort }: {
  col: typeof COLUMNS[number];
  sortCol: ColKey;
  sortDir: SortDir;
  onSort: (key: ColKey) => void;
}) {
  const isSorted = col.key === sortCol;
  const arrow = isSorted ? (sortDir === 'asc' ? ' ↑' : ' ↓') : '';
  return (
    <th
      className="inv-th"
      style={{ width: col.width, cursor: 'pointer' }}
      onClick={() => onSort(col.key)}
    >
      {col.label}{arrow}
    </th>
  );
}

function ProgressRing({ pct }: { pct: number }) {
  const r = 14;
  const c = 2 * Math.PI * r;
  const offset = c - (c * Math.min(pct, 100)) / 100;
  return (
    <svg width="36" height="36" viewBox="0 0 36 36">
      <circle cx="18" cy="18" r={r} fill="none" stroke="var(--bg-elevated)" strokeWidth="3" />
      <circle
        cx="18" cy="18" r={r} fill="none"
        stroke={pct >= 100 ? 'var(--success)' : 'var(--accent)'}
        strokeWidth="3"
        strokeDasharray={c}
        strokeDashoffset={offset}
        strokeLinecap="round"
        transform="rotate(-90 18 18)"
      />
      <text x="18" y="21" textAnchor="middle" fontSize="8" fill="var(--text-primary)" fontFamily="var(--mono)">
        {Math.round(pct)}
      </text>
    </svg>
  );
}

function DurationSecs({ secs }: { secs: number | null }) {
  if (secs == null) return <span className="text-muted">—</span>;
  const h = Math.floor(secs / 3600);
  const m = Math.floor((secs % 3600) / 60);
  return <span>{h > 0 ? `${h}h ` : ''}{m}m</span>;
}

export function InvestigationList() {
  const navigate = useNavigate();
  const { investigations, invListLoading, sortCol, sortDir, setSortCol, setSortDir, setInvestigations, setInvListLoading } = useSystemStore();

  const load = useCallback(async () => {
    setInvListLoading(true);
    try {
      const data = await fetchInvestigations();
      setInvestigations(data);
    } catch {
      // handled by error state in detail; list stays empty
    } finally {
      setInvListLoading(false);
    }
  }, [setInvListLoading, setInvestigations]);

  useEffect(() => { load(); }, [load]);

  const filtered = getFilteredList(investigations, sortCol, sortDir, null);

  const statusBadge = (s: string) => {
    const map: Record<string, 'healthy' | 'warning' | 'error' | 'info' | 'ok'> = {
      researching: 'info', synthesizing: 'warning',
      complete: 'ok', failed: 'error',
      cancelled: 'error', initializing: 'info',
    };
    return <StatusBadge text={s} variant={map[s] || 'info'} />;
  };

  if (invListLoading && filtered.length === 0) {
    return <div className="page-loading">Loading investigations…</div>;
  }

  return (
    <div className="inv-list">
      <table className="model-table inv-table">
        <thead>
          <tr>
            {COLUMNS.map(c => (
              <Th key={c.key} col={c} sortCol={sortCol} sortDir={sortDir} onSort={(k) => {
                if (k === sortCol) setSortDir(sortDir === 'asc' ? 'desc' : 'asc');
                else { setSortCol(k); setSortDir('desc'); }
              }} />
            ))}
          </tr>
        </thead>
        <tbody>
          {filtered.map(inv => (
            <tr key={inv.id} className="inv-row" onClick={() => navigate(`/investigations/${inv.id}`)}>
              <td className="inv-name">
                <div className="inv-name-text">{inv.name}</div>
                <div className="inv-question">{inv.question.slice(0, 80)}{inv.question.length > 80 ? '…' : ''}</div>
              </td>
              <td>{statusBadge(inv.status)}</td>
              <td><ProgressRing pct={inv.completion_pct ?? 0} /></td>
              <td className="mono-sm">{inv.created_at ? new Date(inv.created_at).toLocaleDateString() : '—'}</td>
              <td className="mono-sm"><DurationSecs secs={inv.duration_seconds} /></td>
              <td className="mono-sm">{inv.agent_count ?? '—'}</td>
            </tr>
          ))}
          {filtered.length === 0 && (
            <tr><td colSpan={6} className="inv-empty">No investigations yet</td></tr>
          )}
        </tbody>
      </table>
    </div>
  );
}
