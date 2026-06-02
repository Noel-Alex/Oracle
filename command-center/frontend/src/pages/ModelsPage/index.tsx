import { useState, useEffect } from 'react';
import { Search, X, Power, Loader2, Zap } from 'lucide-react';
import { Card } from '../../components/layout/Card';
import { StatusBadge } from '../../components/data-display/StatusBadge';
import { fetchModels, loadModel, unloadModel } from '../../api/models';
import type { ModelInfo, ModelFilter } from '../../types/models';

function statusToHealth(s: ModelInfo['status']): 'healthy' | 'warning' | 'error' {
  if (s === 'ready') return 'healthy';
  if (s === 'sleeping' || s === 'loading' || s === 'unloading') return 'warning';
  return 'error';
}

function formatUptime(iso?: string): string {
  if (!iso) return 'never';
  const diff = Date.now() - new Date(iso).getTime();
  const hours = Math.floor(diff / 3600000);
  const mins = Math.floor((diff % 3600000) / 60000);
  if (hours === 0) return `${mins}m ago`;
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

function ModelRow({ model, onToggle }: { model: ModelInfo; onToggle: (m: ModelInfo) => Promise<void> }) {
  const memPercent = model.max_memory_mb > 0 ? (model.memory_mb / model.max_memory_mb) * 100 : 0;
  const isActive = model.status === 'ready';
  const canToggle = model.status !== 'loading' && model.status !== 'unloading';

  return (
    <tr>
      <td>
        <div>
          <span className="model-name">{model.name}</span>
          <div style={{ fontSize: '0.6875rem', color: 'var(--text-muted)' }}>
            {model.quantization || 'FP16'} · {model.device.toUpperCase()}
            {model.gpu_index != null ? `:GPU${model.gpu_index}` : ''}
          </div>
        </div>
      </td>
      <td><StatusBadge text={model.status} variant={statusToHealth(model.status)} /></td>
      <td>
        <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
          <div style={{ fontSize: '0.6875rem', color: 'var(--text-muted)' }}>
            {model.memory_mb > 0 ? `${(model.memory_mb / 1024).toFixed(1)} / ${(model.max_memory_mb / 1024).toFixed(0)} GB` : '—'}
          </div>
          {model.max_memory_mb > 0 && (
            <div style={{ width: '100%', height: '4px', background: 'var(--bg-elevated)', borderRadius: '2px', overflow: 'hidden' }}>
              <div style={{ width: `${memPercent}%`, height: '100%', borderRadius: '2px', background: isActive ? 'var(--accent)' : 'var(--text-muted)', transition: 'width var(--transition-normal)' }} />
            </div>
          )}
        </div>
      </td>
      <td style={{ textAlign: 'right', fontFamily: 'var(--mono)', fontSize: '0.8125rem' }}>
        {model.avg_latency_ms > 0 ? `${model.avg_latency_ms}ms` : '—'}
      </td>
      <td style={{ textAlign: 'right', fontFamily: 'var(--mono)', fontSize: '0.8125rem' }}>
        {model.throughput_rps > 0 ? `${model.throughput_rps.toFixed(1)}` : '—'}
      </td>
      <td style={{ fontFamily: 'var(--mono)', fontSize: '0.75rem', color: 'var(--text-muted)', textAlign: 'center' }}>
        {formatUptime(model.last_used)}
      </td>
      <td style={{ textAlign: 'center' }}>
        {canToggle && (
          <button
            className="card-action"
            onClick={() => onToggle(model)}
            title={isActive ? 'Unload model' : 'Load model'}
          >
            {isActive ? <Power size={14} /> : <Zap size={14} />}
          </button>
        )}
      </td>
    </tr>
  );
}

export function ModelsPage() {
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<ModelFilter>({ search: '', status: null, device: null });
  const [actionInProgress, setActionInProgress] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const load = () => {
      fetchModels()
        .then(m => { if (!cancelled) { setModels(m); setLoading(false); setError(null); } })
        .catch(() => { if (!cancelled) { setLoading(false); setError('Failed to fetch models. Retrying...'); } });
    };
    load();
    const iv = setInterval(load, 5000);
    return () => { cancelled = true; clearInterval(iv); };
  }, []);

  async function handleToggle(model: ModelInfo) {
    if (actionInProgress) return;
    setActionInProgress(model.name);
    setActionError(null);
    try {
      if (model.status === 'ready') {
        await unloadModel(model.name);
        setModels(prev => prev.map(m => m.name === model.name ? { ...m, status: 'unloading' as const } : m));
      } else {
        await loadModel(model.name);
        setModels(prev => prev.map(m => m.name === model.name ? { ...m, status: 'loading' as const } : m));
      }
    } catch (e) {
      setActionError(`Failed to ${model.status === 'ready' ? 'unload' : 'load'} ${model.name}: ${(e as Error).message || String(e)}`);
    } finally {
      setActionInProgress(null);
      fetchModels().then(m => setModels(m));
    }
  }

  const filtered = models.filter(m => {
    if (filter.search && !m.name.toLowerCase().includes(filter.search.toLowerCase())) return false;
    if (filter.status && m.status !== filter.status) return false;
    if (filter.device && m.device !== filter.device) return false;
    return true;
  });

  const totalLoaded = models.filter(m => m.status === 'ready').length;
  const totalMemoryMB = models.filter(m => m.status === 'ready').reduce((s, m) => s + m.memory_mb, 0);

  if (loading && !models.length) return (
    <div className="page-content" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', height: '50vh' }}>
      <Loader2 className="animate-spin" size={32} style={{ color: 'var(--accent)' }} />
    </div>
  );

  if (error && !models.length) return (
    <div className="page-content" style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', height: '50vh', gap: 'var(--space-4)' }}>
      <Zap size={32} style={{ color: 'var(--error)' }} />
      <p style={{ color: 'var(--error)', fontSize: '0.875rem' }}>{error}</p>
    </div>
  );

  return (
    <div className="page-content">
      {actionError && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)', padding: 'var(--space-3) var(--space-4)', background: 'rgba(248,113,113,0.1)', border: '1px solid rgba(248,113,113,0.25)', borderRadius: 'var(--radius-md)', color: '#f87171', fontSize: '0.8125rem', marginBottom: 'var(--space-4)' }}>
          <span style={{ flex: 1 }}>{actionError}</span>
          <button onClick={() => setActionError(null)} style={{ background: 'none', border: 'none', color: '#f87171', cursor: 'pointer', fontSize: '1rem', padding: 0 }}>×</button>
        </div>
      )}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 'var(--space-4)', marginBottom: 'var(--space-6)' }}>
        <div>
          <h1 style={{ fontSize: '1.25rem', fontWeight: 700, color: 'var(--text-primary)' }}>Models</h1>
          <p style={{ fontSize: '0.8125rem', color: 'var(--text-muted)', marginTop: 'var(--space-1)' }}>
            {totalLoaded} loaded · {(totalMemoryMB / 1024).toFixed(1)} GB VRAM across {models.length} models
          </p>
        </div>
        <div style={{ display: 'flex', gap: 'var(--space-2)', alignItems: 'center' }}>
          <div style={{ position: 'relative' }}>
            <Search size={16} style={{ position: 'absolute', left: 'var(--space-3)', top: '50%', transform: 'translateY(-50%)', color: 'var(--text-muted)' }} />
            <input
              type="text"
              placeholder="Search models..."
              value={filter.search}
              onChange={e => setFilter(f => ({ ...f, search: e.target.value }))}
              style={{ paddingLeft: '2.25rem', paddingRight: filter.search ? '2.25rem' : '0.75rem', height: '36px', background: 'var(--bg-tertiary)', border: '1px solid var(--border)', borderRadius: 'var(--radius-md)', color: 'var(--text-primary)', fontSize: '0.8125rem', outline: 'none', fontFamily: 'var(--mono)', width: '220px' }}
            />
            {filter.search && (
              <button
                onClick={() => setFilter(f => ({ ...f, search: '' }))}
                style={{ position: 'absolute', right: 'var(--space-2)', top: '50%', transform: 'translateY(-50%)', background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-muted)', padding: 0 }}
              >
                <X size={14} />
              </button>
            )}
          </div>
          <button
            className={`card-action${filter.status ? ' active-filter' : ''}`}
            onClick={() => setFilter(f => ({ ...f, status: f.status ? null : 'ready' }))}
            style={filter.status ? { borderColor: 'var(--success)', color: 'var(--success)' } : {}}
          >
            Active only
          </button>
          <button
            className={`card-action${filter.device ? ' active-filter' : ''}`}
            onClick={() => setFilter(f => ({ ...f, device: f.device ? null : 'gpu' }))}
            style={filter.device ? { borderColor: 'var(--accent)', color: 'var(--accent)' } : {}}
          >
            GPU only
          </button>
        </div>
      </div>

      <Card>
        <table className="model-table">
          <thead>
            <tr>
              <th>Model</th>
              <th>Status</th>
              <th style={{ width: '140px' }}>Memory</th>
              <th style={{ width: '80px', textAlign: 'right' }}>Avg Latency</th>
              <th style={{ width: '80px', textAlign: 'right' }}>RPS</th>
              <th style={{ width: '80px', textAlign: 'center' }}>Last Used</th>
              <th style={{ width: '50px' }}></th>
            </tr>
          </thead>
          <tbody>
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={7} style={{ textAlign: 'center', padding: 'var(--space-8)', color: 'var(--text-muted)' }}>
                  No models match your filters
                </td>
              </tr>
            ) : (
              filtered.map(m => (
                <ModelRow key={m.name} model={m} onToggle={handleToggle} />
              ))
            )}
          </tbody>
        </table>
      </Card>

      {/* Quick stats */}
      <div className="dashboard-grid" style={{ marginTop: 'var(--space-5)' }}>
        <Card title="Model Stats">
          <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-3)' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.8125rem' }}>
              <span style={{ color: 'var(--text-muted)' }}>Loaded</span>
              <span style={{ fontFamily: 'var(--mono)', color: 'var(--text-primary)' }}>{totalLoaded}/{models.length}</span>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.8125rem' }}>
              <span style={{ color: 'var(--text-muted)' }}>Errors</span>
              <span style={{ fontFamily: 'var(--mono)', color: 'var(--error)' }}>{models.filter(m => m.status === 'error').length}</span>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.8125rem' }}>
              <span style={{ color: 'var(--text-muted)' }}>Total Requests</span>
              <span style={{ fontFamily: 'var(--mono)', color: 'var(--text-primary)' }}>{models.reduce((s, m) => s + m.requests_handled, 0).toLocaleString()}</span>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.8125rem' }}>
              <span style={{ color: 'var(--text-muted)' }}>Avg Error Rate</span>
              <span style={{ fontFamily: 'var(--mono)', color: 'var(--text-primary)' }}>{(models.reduce((s, m) => s + m.error_rate, 0) / Math.max(models.length, 1) * 100).toFixed(3)}%</span>
            </div>
          </div>
        </Card>

        <Card title="GPU Memory Allocation">
          <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-3)' }}>
            {models.filter(m => m.status === 'ready' && m.device === 'gpu').map(m => (
              <div key={m.name}>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.75rem', marginBottom: '4px' }}>
                  <span style={{ color: 'var(--text-primary)', fontWeight: 500, maxWidth: '150px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{m.name}</span>
                  <span style={{ fontFamily: 'var(--mono)', color: 'var(--text-muted)' }}>{(m.memory_mb / 1024).toFixed(1)} GB</span>
                </div>
                <div style={{ width: '100%', height: '6px', background: 'var(--bg-elevated)', borderRadius: '3px', overflow: 'hidden' }}>
                  <div style={{ width: `${m.max_memory_mb > 0 ? (m.memory_mb / m.max_memory_mb) * 100 : 0}%`, height: '100%', borderRadius: '3px', background: 'var(--accent)' }} />
                </div>
              </div>
            ))}
            {models.filter(m => m.status === 'ready' && m.device === 'gpu').length === 0 && (
              <div style={{ color: 'var(--text-muted)', fontSize: '0.8125rem', textAlign: 'center', padding: 'var(--space-4)' }}>No GPU models loaded</div>
            )}
          </div>
        </Card>
      </div>
    </div>
  );
}
