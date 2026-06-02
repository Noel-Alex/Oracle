import { useState, useEffect } from 'react';
import { Scissors, Search, Dna } from 'lucide-react';
import type { WorkerSnapshot, WorkerInfo, RoleSummary, TopologyLink } from '../../types/workers';
import { fetchWorkersOverview, getWorkersWsUrl } from '../../api/workers';
import { useWebSocket } from '../../hooks/useWebSocket';
import { LoadingSkeleton } from '../../components/empty-states/LoadingSkeleton';
import { DisconnectedBanner } from '../../components/empty-states/DisconnectedBanner';
import { WorkerDetailModal } from '../../components/data-display/WorkerDetailModal';
import './styles.css';

const ROLE_COLORS: Record<string, string> = {
  parser: '#8b5cf6',
  extractor: '#06b6d4',
  embedder: '#10b981',
  'graph-writer': '#f59e0b',
  'reasoning-worker': '#ef4444',
};

function StatusColor(status: string): string {
  switch (status) {
    case 'running': case 'idle': return 'var(--success)';
    case 'busy': return 'var(--accent)';
    case 'starting': return 'var(--warning)';
    case 'dead': case 'stopped': return 'var(--danger)';
    case 'draining': return 'var(--text-muted)';
    default: return 'var(--text-muted)';
  }
}

function formatUptime(sec: number): string {
  if (sec < 60) return `${Math.round(sec)}s`;
  if (sec < 3600) return `${Math.floor(sec / 60)}m ${Math.round(sec % 60)}s`;
  return `${Math.floor(sec / 3600)}h ${Math.floor((sec % 3600) / 60)}m`;
}

/* ---- Topology SVG ---- */

function SwarmTopology({ links }: { links: TopologyLink[] }) {
  if (!links.length) {
    return (
      <div className="workers-empty-text">
        Topology will appear when workers connect to NATS.
      </div>
    );
  }

  const nodePositions: Record<string, { x: number; y: number }> = {
    hive_mind: { x: 40, y: 120 },
    nats_jetstream: { x: 220, y: 120 },
    workers: { x: 400, y: 120 },
    postgresql_ledger: { x: 580, y: 40 },
    qdrant: { x: 580, y: 140 },
    neo4j: { x: 580, y: 240 },
  };

  // Soft light colors for the DAG lines
  const typeColors: Record<string, string> = {
    control: '#a78bfa',           // soft light purple
    task_distribution: '#67e8f9', // soft light cyan
    status_updates: '#6ee7b7',     // soft light emerald
    vector_writes: '#fcd34d',      // soft light amber
    graph_writes: '#fca5a5',       // soft light rose
  };

  const seen = new Set<string>();
  const nodes = Object.entries(nodePositions)
    .filter(([k]) => {
      if (seen.has(k)) return false;
      for (const l of links) {
        if (l.source === k || l.target === k) {
          seen.add(k);
          return true;
        }
      }
      return false;
    })
    .map(([label, pos]) => ({ label, ...pos }));

  return (
    <svg className="topology-svg" viewBox="0 0 640 280">
      {links.map((link, i) => {
        const src = nodePositions[link.source];
        const tgt = nodePositions[link.target];
        if (!src || !tgt) return null;

        const pathD = `M ${src.x + 40} ${src.y} L ${tgt.x - 40} ${tgt.y}`;
        const color = typeColors[link.type] || 'var(--border)';

        return (
          <g key={i}>
            {/* Background path connection line */}
            <path
              d={pathD}
              className={`topology-link ${link.type === 'control' ? '' : 'topology-link--dashed'}`}
              stroke={color}
              fill="none"
              strokeWidth={1.5}
              opacity={0.4}
            />
            {/* Flows of light particles along links - strictly hot pink */}
            {link.type !== 'control' && (
              <>
                <circle
                  className="topo-particle"
                  r={2.5}
                  style={{
                    offsetPath: `path('${pathD}')`,
                    color: '#e6007e',
                  } as React.CSSProperties}
                />
                <circle
                  className="topo-particle"
                  r={2.5}
                  style={{
                    offsetPath: `path('${pathD}')`,
                    color: '#e6007e',
                    animationDelay: '0.8s',
                  } as React.CSSProperties}
                />
                <circle
                  className="topo-particle"
                  r={2.5}
                  style={{
                    offsetPath: `path('${pathD}')`,
                    color: '#e6007e',
                    animationDelay: '1.6s',
                  } as React.CSSProperties}
                />
              </>
            )}
          </g>
        );
      })}
      {nodes.map((n) => (
        <g key={n.label}>
          {/* Hover glow outline behind node */}
          <rect
            x={n.x - 44}
            y={n.y - 22}
            width={88}
            height={44}
            className="topo-node-glow"
          />
          {/* Main node box container */}
          <rect
            x={n.x - 40}
            y={n.y - 18}
            width={80}
            height={36}
            className="topo-node-rect"
          />
          <text x={n.x} y={n.y} className="topo-node-text">
            {n.label.replace(/_/g, ' ')}
          </text>
        </g>
      ))}
    </svg>
  );
}

/* ---- Role Summary Bar ---- */

function RoleSummaryBars({ roles }: { roles: RoleSummary[] }) {
  if (!roles.length || roles.every(r => r.total_count === 0)) {
    return (
      <div className="workers-empty-text">
        No workers registered yet.
      </div>
    );
  }

  return (
    <div className="role-summary-list stagger-children">
      {roles.map((r, idx) => (
        <div key={r.role} className="role-row animate-in" style={{ '--stagger': idx } as React.CSSProperties}>
          <span className="role-label" style={{ color: ROLE_COLORS[r.role] || 'var(--text-primary)' }}>
            <span className="role-dot" style={{ background: ROLE_COLORS[r.role] || 'var(--accent)' }} />
            {r.role}
          </span>
          <div className="role-bar-track">
            {r.running > 0 && (
              <div
                className="role-bar-segment role-bar-segment--running"
                style={{ width: `${(r.running / Math.max(r.total_count, 1)) * 100}%` }}
                title={`${r.running} running`}
              />
            )}
            {r.busy > 0 && (
              <div
                className="role-bar-segment role-bar-segment--busy"
                style={{ width: `${(r.busy / Math.max(r.total_count, 1)) * 100}%` }}
                title={`${r.busy} busy`}
              />
            )}
            {r.dead > 0 && (
              <div
                className="role-bar-segment role-bar-segment--dead"
                style={{ width: `${(r.dead / Math.max(r.total_count, 1)) * 100}%` }}
                title={`${r.dead} dead`}
              />
            )}
            {r.draining > 0 && (
              <div
                className="role-bar-segment role-bar-segment--draining"
                style={{ width: `${(r.draining / Math.max(r.total_count, 1)) * 100}%` }}
                title={`${r.draining} draining`}
              />
            )}
          </div>
          <span className="role-total">
            {r.total_count} total
          </span>
        </div>
      ))}
    </div>
  );
}

/* ---- Worker Card ---- */

function WorkerCard({ worker }: { worker: WorkerInfo }) {
  const status = worker.status.charAt(0).toUpperCase() + worker.status.slice(1);
  const memPct = Math.min((worker.memory_mb / (worker.ram_total_mb || 16384)) * 100, 100);

  return (
    <div className="worker-card-v2" style={{
      borderColor: `${StatusColor(worker.status)}30`,
    }}>
      <div className="worker-card-top-strip" style={{ background: ROLE_COLORS[worker.role] || 'var(--accent)' }} />
      <div className="worker-card-inner">
        <div className="worker-card-head">
          <div>
            <div className="worker-card-id">{worker.worker_id}</div>
            <div className="worker-card-role" style={{ color: ROLE_COLORS[worker.role] || 'var(--text-muted)' }}>
              {worker.role}
            </div>
          </div>
          <span className="worker-status-badge" style={{
            background: `${StatusColor(worker.status)}15`,
            color: StatusColor(worker.status),
          }}>
            <span className="worker-status-pulse" />
            {status}
          </span>
        </div>

        {/* Resource mini bars */}
        <div className="worker-resources">
          <div className="worker-resource">
            <div className="worker-resource-label">CPU</div>
            <div className="worker-resource-bar">
              <div
                className="worker-resource-fill worker-resource-fill--cpu"
                style={{ width: `${Math.min(worker.cpu_percent, 100)}%` }}
              />
            </div>
          </div>
          {worker.gpus && worker.gpus.length > 0 && (
            <div className="worker-resource">
              <div className="worker-resource-label">GPU</div>
              <div className="worker-resource-bar">
                <div
                  className="worker-resource-fill worker-resource-fill--gpu"
                  style={{ width: `${Math.min(worker.gpu_percent, 100)}%` }}
                />
              </div>
            </div>
          )}
          <div className="worker-resource">
            <div className="worker-resource-label">Mem</div>
            <div className="worker-resource-bar">
              <div
                className="worker-resource-fill worker-resource-fill--mem"
                style={{ width: `${memPct}%` }}
              />
            </div>
          </div>
        </div>

        {/* Per-worker throughput */}
        {worker.throughput && (worker.throughput.chunks_per_sec > 0 || worker.throughput.entities_per_sec > 0 || worker.throughput.embeddings_per_sec > 0 || worker.throughput.parsing_per_sec > 0) && (
          <div className="worker-throughput">
            {worker.throughput.chunks_per_sec > 0 && (
              <div className="worker-throughput-item" style={{ color: '#06b6d4' }}>
                <Scissors size={10} />
                <span className="worker-throughput-val">{worker.throughput.chunks_per_sec.toFixed(1)}</span>
                <span className="worker-throughput-unit">ch/s</span>
              </div>
            )}
            {worker.throughput.entities_per_sec > 0 && (
              <div className="worker-throughput-item" style={{ color: '#f59e0b' }}>
                <Search size={10} />
                <span className="worker-throughput-val">{worker.throughput.entities_per_sec.toFixed(1)}</span>
                <span className="worker-throughput-unit">ent/s</span>
              </div>
            )}
            {worker.throughput.embeddings_per_sec > 0 && (
              <div className="worker-throughput-item" style={{ color: '#10b981' }}>
                <Dna size={10} />
                <span className="worker-throughput-val">{worker.throughput.embeddings_per_sec.toFixed(1)}</span>
                <span className="worker-throughput-unit">emb/s</span>
              </div>
            )}
            {worker.throughput.parsing_per_sec > 0 && (
              <div className="worker-throughput-item" style={{ color: '#8b5cf6' }}>
                <span className="worker-throughput-val">{worker.throughput.parsing_per_sec.toFixed(1)}</span>
                <span className="worker-throughput-unit">doc/s</span>
              </div>
            )}
          </div>
        )}

        <div className="worker-card-footer">
          <span>Up {formatUptime(worker.uptime_seconds)}</span>
          <span>{worker.tasks_completed} done / {worker.tasks_failed} err</span>
        </div>
      </div>
    </div>
  );
}

/* ---- Page ---- */

export function WorkersPage() {
  const [data, setData] = useState<WorkerSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [selectedWorker, setSelectedWorker] = useState<WorkerInfo | null>(null);

  useEffect(() => {
    fetchWorkersOverview()
      .then(d => { setData(d); setLoading(false); })
      .catch(() => setLoading(false));
  }, []);

  const wsUrl = getWorkersWsUrl();
  const { status } = useWebSocket({
    url: wsUrl,
    onMessage: (msg) => {
      if (msg && typeof msg === 'object') {
        setData(msg as WorkerSnapshot);
        setLoading(false);
      }
    },
  });

  // HTTP polling fallback when WS disconnected
  useEffect(() => {
    if (status === 'connected') return;
    const iv = setInterval(() => {
      fetchWorkersOverview().then(d => { if (d) setData(d); });
    }, 10000);
    return () => clearInterval(iv);
  }, [status]);

  const isEmpty = !data || (data.total_workers === 0 && !data.role_summary?.some(r => r.total_count > 0));

  if (loading) return <LoadingSkeleton />;

  return (
    <div className="page-content">
      {/* Header */}
      <header className="page-header">
        <div className="page-header-left">
          <h1 className="page-hero-title">Worker Pool</h1>
          <p className="page-hero-subtitle">Swarm-first distributed processing swarm</p>
        </div>
        <div className="workers-header-counters">
          <div className="workers-counter">
            <span className="workers-counter-label">Pool</span>
            <span style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-2)' }}>
              <span className={`workers-status-dot workers-status-dot--${data?.pool_status || 'idle'}`} />
              <span className="workers-counter-value" style={{ color: StatusColor(data?.pool_status || 'idle') }}>
                {data?.pool_status.toUpperCase() || 'OFFLINE'}
              </span>
            </span>
          </div>
          <div className="workers-counter">
            <span className="workers-counter-label">Total</span>
            <span className="workers-counter-value">{data?.total_workers ?? 0}</span>
          </div>
          <div className="workers-counter">
            <span className="workers-counter-label">Active</span>
            <span className="workers-counter-value" style={{ color: 'var(--success)' }}>
              {data?.running_workers ?? 0}
            </span>
          </div>
          <div className="workers-counter">
            <span className="workers-counter-label">Dead</span>
            <span className="workers-counter-value" style={{ color: data?.dead_workers ? 'var(--danger)' : 'var(--text-muted)' }}>
              {data?.dead_workers ?? 0}
            </span>
          </div>
          {data?.uptime_seconds !== undefined && (
            <div className="workers-counter">
              <span className="workers-counter-label">Uptime</span>
              <span className="workers-counter-value">{formatUptime(data.uptime_seconds)}</span>
            </div>
          )}
        </div>
      </header>

      {/* Disconnected Banner */}
      {status === 'disconnected' && (
        <DisconnectedBanner msg="WebSocket disconnected" reason="Reconnecting — polling HTTP fallback..." />
      )}

      {isEmpty ? (
        <div className="workers-empty animate-in">
          <svg className="workers-empty-icon" width="48" height="48" viewBox="0 0 48 48" fill="none">
            <rect x="4" y="4" width="40" height="40" rx="8" stroke="currentColor" strokeWidth="2" />
            <circle cx="16" cy="20" r="3" fill="currentColor" />
            <circle cx="32" cy="20" r="3" fill="currentColor" />
            <rect x="20" y="28" width="8" height="2" rx="1" fill="currentColor" />
          </svg>
          <div className="workers-empty-title">No Workers Connected</div>
          <div className="workers-empty-desc">
            Workers join the pool when they connect to NATS JetStream and register their capabilities.
            Start a worker with:
            <br />
            <span className="workers-empty-code">
              python -m oracle.worker --capabilities parsing,extraction,embedding
            </span>
          </div>
        </div>
      ) : (
        <div className="stagger-children">
          {/* Swarm Topology + Role Summary */}
          <div className="workers-grid-top">
            <div className="workers-card animate-in" style={{ '--stagger': 1 } as React.CSSProperties}>
              <div className="workers-card-header">
                <h3 className="workers-card-title">Swarm Topology</h3>
              </div>
              <div className="workers-card-body">
                <SwarmTopology links={data?.topology_links ?? []} />
              </div>
            </div>

            <div className="workers-card animate-in" style={{ '--stagger': 2 } as React.CSSProperties}>
              <div className="workers-card-header">
                <h3 className="workers-card-title">Role Summary</h3>
              </div>
              <div className="workers-card-body">
                <RoleSummaryBars roles={data?.role_summary ?? []} />
              </div>
            </div>
          </div>

          {/* Worker Cards Grid */}
          {data?.workers?.length > 0 && (
            <div className="workers-card workers-section animate-in" style={{ '--stagger': 3 } as React.CSSProperties}>
              <div className="workers-section-header">
                <h3 className="workers-section-title">Workers ({data.workers.length})</h3>
              </div>
              <div className="worker-cards-grid stagger-children">
                {data.workers.map((w, idx) => (
                  <div
                    key={w.worker_id}
                    className="animate-in"
                    style={{ '--stagger': idx, cursor: 'pointer' } as React.CSSProperties}
                    onClick={() => setSelectedWorker(w)}
                  >
                    <WorkerCard worker={w} />
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Abandoned Tasks */}
          {data?.abandoned_tasks?.length > 0 && (
            <div className="abandoned-card abandoned-section animate-in" style={{ '--stagger': 4 } as React.CSSProperties}>
              <div className="abandoned-header">
                <h3 className="abandoned-title">Abandoned Tasks</h3>
                <span className="abandoned-count">{data.abandoned_tasks.length} found</span>
              </div>
              <div style={{ overflowX: 'auto' }}>
                <table className="abandoned-table">
                  <thead>
                    <tr>
                      <th>Worker</th>
                      <th>Task ID</th>
                      <th>Capability</th>
                      <th>Died At</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.abandoned_tasks.map((t, i) => (
                      <tr key={i}>
                        <td className="abandoned-worker-id">{t.worker_id}</td>
                        <td className="abandoned-task-id">{t.task_id}</td>
                        <td style={{ color: ROLE_COLORS[t.capability] || 'var(--text-secondary)' }}>
                          {t.capability}
                        </td>
                        <td className="abandoned-time">
                          {new Date(t.died_at * 1000).toLocaleTimeString()}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {selectedWorker && (
        <WorkerDetailModal
          worker={data?.workers?.find(w => w.worker_id === selectedWorker.worker_id) || selectedWorker}
          onClose={() => setSelectedWorker(null)}
        />
      )}
    </div>
  );
}
