import { useState, useEffect } from 'react';
import type { IngestionSnapshot, PipelineStage } from '../../types/ingestion';
import { fetchIngestionOverview, getIngestionWsUrl } from '../../api/ingestion';
import { useWebSocket } from '../../hooks/useWebSocket';
import { LoadingSkeleton } from '../../components/empty-states/LoadingSkeleton';
import './styles.css';

/* ── Helpers ─────────────────────────────────────────────────── */

function statusColor(status: string): string {
  switch (status) {
    case 'running': return 'var(--accent)';
    case 'idle': case 'standby': return 'var(--text-muted)';
    case 'degraded': return 'var(--warning)';
    case 'error': return 'var(--error)';
    default: return 'var(--text-muted)';
  }
}

function statusDotClass(status: string): string {
  return `ingest-status-dot ingest-status-dot--${status}`;
}

function formatUptime(sec: number): string {
  if (sec < 60) return `${Math.round(sec)}s`;
  if (sec < 3600) return `${Math.floor(sec / 60)}m ${Math.round(sec % 60)}s`;
  return `${Math.floor(sec / 3600)}h ${Math.floor((sec % 3600) / 60)}m`;
}

/* ── Decorative Sparkline SVG ────────────────────────────────── */

function MiniSparkline({ color }: { color: string }) {
  // Generates a static decorative sparkline path
  const points = [4, 8, 6, 12, 9, 14, 10, 16, 12, 11, 15, 13, 18, 14, 12];
  const w = 100;
  const h = 24;
  const step = w / (points.length - 1);
  const maxVal = Math.max(...points);

  const linePath = points
    .map((v, i) => `${i === 0 ? 'M' : 'L'} ${i * step} ${h - (v / maxVal) * (h - 2)}`)
    .join(' ');

  const areaPath = `${linePath} L ${(points.length - 1) * step} ${h} L 0 ${h} Z`;

  return (
    <svg className="ingest-stat-spark" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none">
      <path className="spark-area" d={areaPath} fill={color} />
      <path d={linePath} stroke={color} />
    </svg>
  );
}

/* ── Pipeline DAG (Horizontal with Particle Connectors) ──────── */

function DagConnector() {
  return (
    <svg className="dag-connector" viewBox="0 0 60 24" fill="none">
      <line className="dag-connector-line" x1="0" y1="12" x2="60" y2="12" />
      <circle className="dag-connector-particle dag-particle" cx="0" cy="12" r="2.5" />
      <circle className="dag-connector-particle dag-particle" cx="0" cy="12" r="2.5" />
      <circle className="dag-connector-particle dag-particle" cx="0" cy="12" r="2.5" />
    </svg>
  );
}

function PipelineDAG({ stages }: { stages: PipelineStage[] }) {
  if (!stages.length) return null;

  return (
    <div className="pipeline-dag-h">
      {stages.map((stage, i) => (
        <div key={stage.name} style={{ display: 'contents' }}>
          <div className={`dag-node ${stage.status === 'running' ? 'dag-node--running' : ''} ${stage.status === 'error' ? 'dag-node--error' : ''} ${stage.status === 'degraded' ? 'dag-node--degraded' : ''}`}>
            <span className="dag-node-name">{stage.name}</span>
            <span className="dag-node-status" style={{ color: statusColor(stage.status) }}>
              {stage.status}
            </span>
            {stage.throughput_per_min > 0 && (
              <span className="dag-node-throughput">{stage.throughput_per_min}/min</span>
            )}
          </div>
          {i < stages.length - 1 && <DagConnector />}
        </div>
      ))}
    </div>
  );
}

/* ── Stats Row Icons (inline SVG) ────────────────────────────── */

function IconDocs() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <rect x="2" y="1" width="12" height="14" rx="2" stroke="currentColor" strokeWidth="1.5" />
      <line x1="5" y1="5" x2="11" y2="5" stroke="currentColor" strokeWidth="1" />
      <line x1="5" y1="8" x2="11" y2="8" stroke="currentColor" strokeWidth="1" />
      <line x1="5" y1="11" x2="9" y2="11" stroke="currentColor" strokeWidth="1" />
    </svg>
  );
}

function IconCheck() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <circle cx="8" cy="8" r="6" stroke="currentColor" strokeWidth="1.5" />
      <polyline points="5.5,8 7.5,10 10.5,6" stroke="currentColor" strokeWidth="1.5" fill="none" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function IconProcess() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <circle cx="8" cy="8" r="6" stroke="currentColor" strokeWidth="1.5" strokeDasharray="3 2" />
      <circle cx="8" cy="8" r="2" fill="currentColor" />
    </svg>
  );
}

function IconError() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <polygon points="8,2 14,13 2,13" stroke="currentColor" strokeWidth="1.5" fill="none" strokeLinejoin="round" />
      <line x1="8" y1="6" x2="8" y2="9" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
      <circle cx="8" cy="11" r="0.8" fill="currentColor" />
    </svg>
  );
}

function IconSpeed() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
      <path d="M2 12 Q4 4 8 8 Q12 12 14 4" stroke="currentColor" strokeWidth="1.5" fill="none" strokeLinecap="round" />
    </svg>
  );
}

/* ── Main Page ───────────────────────────────────────────────── */

export function IngestionPage() {
  const [data, setData] = useState<IngestionSnapshot | null>(null);
  const [loading, setLoading] = useState(true);

  // REST fetch for initial data
  useEffect(() => {
    fetchIngestionOverview()
      .then(d => { setData(d); setLoading(false); })
      .catch(() => setLoading(false));
  }, []);

  // WebSocket for real-time updates
  const wsUrl = getIngestionWsUrl();
  useWebSocket({
    url: wsUrl,
    onMessage: (msg) => {
      if (msg && typeof msg === 'object') {
        setData(msg as IngestionSnapshot);
        setLoading(false);
      }
    },
  });

  const isEmpty = !data || (!data.stages?.length && !data.total_docs);

  if (loading) return <LoadingSkeleton />;

  const pipelineStatus = data?.pipeline_status || 'idle';
  const throughputTotal = data?.stages?.reduce((acc, s) => acc + s.throughput_per_min, 0) ?? 0;

  return (
    <div className="page-content stagger-children">
      {/* ── Header ──────────────────────────────────────────── */}
      <div className="ingest-header animate-in">
        <div className="ingest-header-left">
          <h2 className="ingest-header-title">
            <span className={statusDotClass(pipelineStatus)} />
            Ingestion Pipeline
          </h2>
          <span className="ingest-header-subtitle">
            {pipelineStatus.toUpperCase()}
            {data?.uptime_seconds !== undefined && ` · Up ${formatUptime(data.uptime_seconds)}`}
          </span>
        </div>

        <div className="ingest-header-counters">
          <div className="ingest-counter">
            <span className="ingest-counter-value">{data?.total_docs ?? 0}</span>
            <span className="ingest-counter-label">Total Docs</span>
          </div>
          <div className="ingest-counter">
            <span className="ingest-counter-value" style={{ color: 'var(--success)' }}>
              {data?.docs_complete ?? 0}
            </span>
            <span className="ingest-counter-label">Complete</span>
          </div>
          <div className="ingest-counter">
            <span className="ingest-counter-value" style={{ color: 'var(--accent)' }}>
              {data?.docs_processing ?? 0}
            </span>
            <span className="ingest-counter-label">In Flight</span>
          </div>
          <div className="ingest-counter">
            <span className="ingest-counter-value" style={{ color: data?.docs_failed ? 'var(--error)' : 'var(--text-muted)' }}>
              {data?.docs_failed ?? 0}
            </span>
            <span className="ingest-counter-label">Failed</span>
          </div>
        </div>
      </div>

      {/* ── Pipeline DAG ────────────────────────────────────── */}
      <div className="pipeline-section animate-in">
        <div className="pipeline-section-title">Pipeline Flow</div>
        {isEmpty ? (
          <div className="pipeline-dag-h">
            <div className="ingest-empty">
              No ingestion jobs configured. When the pipeline connects, stages appear here with live throughput.
            </div>
          </div>
        ) : (
          <PipelineDAG stages={data?.stages ?? []} />
        )}
      </div>

      {/* ── Stats Row ───────────────────────────────────────── */}
      <div className="ingest-stats-row animate-in">
        <div className="ingest-stat-card hover-lift">
          <div className="ingest-stat-icon" style={{ color: 'var(--accent-blue)' }}><IconDocs /></div>
          <span className="ingest-stat-number">{data?.total_docs ?? 0}</span>
          <span className="ingest-stat-label">Docs Total</span>
          <MiniSparkline color="var(--accent-blue)" />
        </div>
        <div className="ingest-stat-card hover-lift">
          <div className="ingest-stat-icon" style={{ color: 'var(--success)' }}><IconCheck /></div>
          <span className="ingest-stat-number" style={{ color: 'var(--success)' }}>{data?.docs_complete ?? 0}</span>
          <span className="ingest-stat-label">Complete</span>
          <MiniSparkline color="var(--success)" />
        </div>
        <div className="ingest-stat-card hover-lift">
          <div className="ingest-stat-icon" style={{ color: 'var(--accent)' }}><IconProcess /></div>
          <span className="ingest-stat-number" style={{ color: 'var(--accent)' }}>{data?.docs_processing ?? 0}</span>
          <span className="ingest-stat-label">Processing</span>
          <MiniSparkline color="var(--accent)" />
        </div>
        <div className="ingest-stat-card hover-lift">
          <div className="ingest-stat-icon" style={{ color: 'var(--error)' }}><IconError /></div>
          <span className="ingest-stat-number" style={{ color: data?.docs_failed ? 'var(--error)' : 'var(--text-muted)' }}>
            {data?.docs_failed ?? 0}
          </span>
          <span className="ingest-stat-label">Failed</span>
          <MiniSparkline color="var(--error)" />
        </div>
        <div className="ingest-stat-card hover-lift">
          <div className="ingest-stat-icon" style={{ color: 'var(--accent-cyan)' }}><IconSpeed /></div>
          <span className="ingest-stat-number" style={{ color: 'var(--accent-cyan)' }}>{throughputTotal}</span>
          <span className="ingest-stat-label">docs/min</span>
          <MiniSparkline color="var(--accent-cyan)" />
        </div>
      </div>

      {/* ── Document Ledger + Error Log ─────────────────────── */}
      <div className="ingest-grid animate-in">
        {/* Document Ledger */}
        <div className="ingest-card hover-glow">
          <div className="ingest-card-header">
            <span className="ingest-card-title">Document Ledger</span>
          </div>
          <div className="ingest-card-body">
            {!data?.ledger_entries?.length ? (
              <div className="ingest-empty">No documents processed yet.</div>
            ) : (
              <table className="ledger-table">
                <thead>
                  <tr>
                    <th>File</th>
                    <th>Size</th>
                    <th>Type</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {data.ledger_entries.slice(0, 20).map(entry => {
                    const isProcessing = Object.values(entry.stages).some(s => s.status === 'pending');
                    const isFailed = Object.values(entry.stages).some(s => s.status === 'error' || s.status === 'failed');
                    const statusLabel = isFailed ? 'failed' : isProcessing ? 'processing' : 'done';
                    return (
                      <tr key={entry.id}>
                        <td>
                          <span className="ledger-filename" title={entry.file_path}>
                            {entry.file_path.split('/').pop()}
                          </span>
                        </td>
                        <td>{(entry.file_size / 1024).toFixed(1)} KB</td>
                        <td>{entry.file_type}</td>
                        <td>
                          <span className={`doc-status doc-status--${statusLabel}`}>
                            {statusLabel}
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        </div>

        {/* Error Log */}
        <div className="ingest-card hover-glow">
          <div className="ingest-card-header">
            <span className="ingest-card-title">Error Log</span>
          </div>
          <div className="ingest-card-body">
            {!data?.errors?.length ? (
              <div className="error-clean">
                <span className="error-clean-dot" />
                No errors — pipeline is clean.
              </div>
            ) : (
              data.errors.slice(0, 15).map((err, i) => (
                <div className="error-entry" key={i}>
                  <div className="error-severity-bar" />
                  <div className="error-content">
                    <div className="error-header-line">
                      <span className="error-stage">[{err.stage}]</span>
                      <span className="error-file">{err.file_path.split('/').pop()}</span>
                      {err.timestamp && (
                        <span className="error-timestamp">
                          {new Date(err.timestamp).toLocaleTimeString()}
                        </span>
                      )}
                    </div>
                    <div className="error-message">{err.error}</div>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {/* ── Bottleneck Analysis ─────────────────────────────── */}
      {data?.bottlenecks && data.bottlenecks.length > 0 && (
        <div className="bottleneck-section animate-in">
          <div className="bottleneck-card">
            <div className="ingest-card-header">
              <span className="ingest-card-title">Bottleneck Analysis</span>
            </div>
            <div className="bottleneck-list">
              {data.bottlenecks.map((bn, i) => (
                <div className="bottleneck-item hover-lift" key={i}>
                  <div className={`bottleneck-severity-bar bottleneck-severity-bar--${bn.severity}`} />
                  <div className="bottleneck-content">
                    <div className="bottleneck-stage">{bn.stage}</div>
                    <div className="bottleneck-desc">{bn.description}</div>
                    {bn.impact_estimate && (
                      <div className="bottleneck-impact">
                        <span className="bottleneck-impact-icon">⚡</span>
                        Impact: {bn.impact_estimate}
                      </div>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
