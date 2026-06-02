import { useState, useEffect, useRef } from 'react';
import type { IngestionSnapshot, PipelineStage, LedgerEntry } from '../../types/ingestion';
import type { WorkerSnapshot, WorkerThroughput } from '../../types/workers';
import { fetchIngestionOverview, getIngestionWsUrl } from '../../api/ingestion';
import { fetchWorkersOverview } from '../../api/workers';
import { fetchLiveIngestionProgress, fetchLiveIngestionThroughput, fetchLiveChunkStats } from '../../api/live';
import type { LiveProgress, LiveThroughput, LiveChunkStats } from '../../api/live';
import { useWebSocket } from '../../hooks/useWebSocket';
import { LoadingSkeleton } from '../../components/empty-states/LoadingSkeleton';
import { DocumentProgressBar } from '../../components/data-display/DocumentProgressBar';
import { DocumentDetailModal } from '../../components/data-display/DocumentDetailModal';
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

function PipelineDAG({ stages, throughput }: { stages: PipelineStage[]; throughput?: WorkerThroughput | null }) {
  if (!stages.length) return null;

  // Map pipeline stages to worker throughput keys
  const rateMap: Record<string, number> = {
    parse: throughput?.parsing_per_sec ?? 0,
    chunk: throughput?.chunks_per_sec ?? 0,
    embed: throughput?.embeddings_per_sec ?? 0,
    extract: throughput?.entities_per_sec ?? 0,
    relex: throughput?.relations_per_sec ?? 0,
    graph: throughput?.graph_writes_per_sec ?? 0,
    qdrant: throughput?.qdrant_writes_per_sec ?? 0,
  };

  return (
    <div className="pipeline-dag-h">
      {stages.map((stage, i) => (
        <div key={stage.name} style={{ display: 'contents' }}>
          <div className={`dag-node ${stage.status === 'running' ? 'dag-node--running' : ''} ${stage.status === 'error' ? 'dag-node--error' : ''} ${stage.status === 'degraded' ? 'dag-node--degraded' : ''}`}>
            <span className="dag-node-name">{stage.name}</span>
            <span className="dag-node-status" style={{ color: statusColor(stage.status) }}>
              {stage.status}
            </span>
            {/* Live worker rate takes priority, fall back to ledger throughput */}
            {(rateMap[stage.name] > 0 || stage.throughput_per_min > 0) && (
              <span className="dag-node-throughput">
                {rateMap[stage.name] > 0
                  ? `${rateMap[stage.name].toFixed(1)}/s`
                  : `${stage.throughput_per_min}/min`}
              </span>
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
  const [error, setError] = useState<string | null>(null);
  const [workerData, setWorkerData] = useState<WorkerSnapshot | null>(null);
  // Live metrics from worker heartbeats (PUSH model, refreshed every 2s)
  const [liveProgress, setLiveProgress] = useState<LiveProgress | null>(null);
  const [liveThroughput, setLiveThroughput] = useState<LiveThroughput | null>(null);
  const [liveChunkStats, setLiveChunkStats] = useState<LiveChunkStats | null>(null);
  const [selectedDoc, setSelectedDoc] = useState<LedgerEntry | null>(null);
  // Sticky last non-zero data — persists when pipeline goes idle
  const lastDataRef = useRef<IngestionSnapshot | null>(null);

  // REST fetch for initial data
  useEffect(() => {
    fetchIngestionOverview()
      .then(d => {
        setData(d);
        if (d && (d.total_docs ?? 0) > 0) lastDataRef.current = d;
        setLoading(false);
      })
      .catch(() => { setLoading(false); setError('Failed to fetch ingestion data. Retrying...'); });
  }, []);

  // Fetch workers for live throughput rates (poll every 5s)
  useEffect(() => {
    fetchWorkersOverview().then(d => { if (d) setWorkerData(d); });
    const interval = setInterval(() => {
      fetchWorkersOverview().then(d => { if (d) setWorkerData(d); });
    }, 5000);
    return () => clearInterval(interval);
  }, []);

  // Poll live metrics from worker heartbeats (2s interval for real-time feel)
  useEffect(() => {
    const pollLive = async () => {
      const [progress, throughput, chunkStats] = await Promise.all([
        fetchLiveIngestionProgress(),
        fetchLiveIngestionThroughput(),
        fetchLiveChunkStats(),
      ]);
      if (progress) setLiveProgress(progress);
      if (throughput) setLiveThroughput(throughput);
      if (chunkStats) setLiveChunkStats(chunkStats);
    };
    pollLive();
    const iv = setInterval(pollLive, 2000);
    return () => clearInterval(iv);
  }, []);

  // WebSocket for real-time updates
  const wsUrl = getIngestionWsUrl();
  useWebSocket({
    url: wsUrl,
    onMessage: (msg) => {
      if (msg && typeof msg === 'object') {
        const snap = msg as IngestionSnapshot;
        setData(snap);
        if ((snap.total_docs ?? 0) > 0) lastDataRef.current = snap;
        setLoading(false);
        setError(null);
      }
    },
  });

  // Use sticky data when idle (keeps last run visible)
  const displayData = (data && (data.total_docs ?? 0) > 0) ? data : (lastDataRef.current ?? data);
  const isEmpty = !displayData || (!displayData.stages?.length && !displayData.total_docs);

  if (loading) return <LoadingSkeleton />;

  if (error && isEmpty) return (
    <div className="page-content" style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', height: '50vh', gap: 'var(--space-4)' }}>
      <IconError />
      <p style={{ color: 'var(--error)', fontSize: '0.875rem' }}>{error}</p>
    </div>
  );

  // Live pipeline status from worker heartbeats takes priority
  const liveStatus = liveProgress?.pipeline_status;
  const dbStatus = data?.pipeline_status || 'idle';
  const pipelineStatus = liveStatus === 'running' ? 'running' : dbStatus;
  const isLiveRunning = liveStatus === 'running';
  const isIdle = pipelineStatus === 'idle' || pipelineStatus === 'standby';

  const workerThroughput = workerData?.aggregate_throughput;
  // Use live heartbeat throughput for rates (more current than DB)
  const liveWorkerCount = liveProgress?.active_workers ?? liveThroughput?.active_workers ?? 0;
  const liveDocsPerMin = liveThroughput?.parsing_per_sec
    ? Math.round(liveThroughput.parsing_per_sec * 60)
    : workerThroughput?.parsing_per_sec
      ? Math.round(workerThroughput.parsing_per_sec * 60)
      : null;
  const throughputTotal = liveDocsPerMin ?? (displayData?.stages?.reduce((acc, s) => acc + s.throughput_per_min, 0) ?? 0);

  return (
    <div className="page-content stagger-children">
      {/* ── Idle Banner ─────────────────────────────────────── */}
      {isIdle && isEmpty && (
        <div className="ingest-idle-banner animate-in">
          <div className="ingest-idle-pulse" />
          <div className="ingest-idle-text">
            <strong>No Active Ingestion</strong>
            <span>Pipeline is idle. Start an ingestion job or run a benchmark to see live data.</span>
          </div>
          {liveWorkerCount > 0 && (
            <div className="ingest-idle-workers">
              {liveWorkerCount} worker{liveWorkerCount !== 1 ? 's' : ''} connected
            </div>
          )}
        </div>
      )}

      {/* ── Header ──────────────────────────────────────────── */}
      <div className="ingest-header animate-in">
        <div className="ingest-header-left">
          <h2 className="ingest-header-title">
            <span className={statusDotClass(pipelineStatus)} />
            Ingestion Pipeline
            {isLiveRunning && <span className="ingest-live-badge">LIVE</span>}
          </h2>
          <span className="ingest-header-subtitle">
            {pipelineStatus.toUpperCase()}
            {liveWorkerCount > 0 && ` · ${liveWorkerCount} worker${liveWorkerCount !== 1 ? 's' : ''}`}
            {displayData?.uptime_seconds !== undefined && ` · Up ${formatUptime(displayData.uptime_seconds)}`}
          </span>
        </div>

        <div className="ingest-header-counters">
          <div className="ingest-counter">
            <span className="ingest-counter-value">{displayData?.total_docs ?? 0}</span>
            <span className="ingest-counter-label">Total Docs</span>
          </div>
          <div className="ingest-counter">
            <span className="ingest-counter-value" style={{ color: 'var(--success)' }}>
              {displayData?.docs_complete ?? 0}
            </span>
            <span className="ingest-counter-label">Complete</span>
          </div>
          <div className="ingest-counter">
            <span className="ingest-counter-value" style={{ color: 'var(--accent)' }}>
              {displayData?.docs_processing ?? 0}
            </span>
            <span className="ingest-counter-label">In Flight</span>
          </div>
          <div className="ingest-counter">
            <span className="ingest-counter-value" style={{ color: displayData?.docs_failed ? 'var(--error)' : 'var(--text-muted)' }}>
              {displayData?.docs_failed ?? 0}
            </span>
            <span className="ingest-counter-label">Failed</span>
          </div>
        </div>
      </div>

      {/* ── Live Chunk Stats (from worker heartbeats) ────────── */}
      {isLiveRunning && (
        <div className="ingest-live-stats animate-in">
          <div className="ingest-live-stat">
            <span className="ingest-live-stat-value">{liveChunkStats?.total_chunks?.toLocaleString() ?? '—'}</span>
            <span className="ingest-live-stat-label">Chunks</span>
          </div>
          <div className="ingest-live-stat">
            <span className="ingest-live-stat-value">{liveChunkStats?.aggregate_chunks_per_sec?.toFixed(1) ?? '0.0'}</span>
            <span className="ingest-live-stat-label">chunks/s</span>
          </div>
          <div className="ingest-live-stat">
            <span className="ingest-live-stat-value">{liveThroughput?.chunking_per_sec?.toFixed(1) ?? '0.0'}</span>
            <span className="ingest-live-stat-label">chunking/s</span>
          </div>
          <div className="ingest-live-stat">
            <span className="ingest-live-stat-value">{liveThroughput?.extraction_per_sec?.toFixed(1) ?? '0.0'}</span>
            <span className="ingest-live-stat-label">entities/s</span>
          </div>
          <div className="ingest-live-stat">
            <span className="ingest-live-stat-value">{liveThroughput?.embedding_per_sec?.toFixed(1) ?? '0.0'}</span>
            <span className="ingest-live-stat-label">embed/s</span>
          </div>
        </div>
      )}

      {/* ── Document Progress ────────────────────────────────── */}
      <div className="pipeline-section animate-in">
        <div className="pipeline-section-title">Document Processing</div>
        <DocumentProgressBar
          totalDocs={displayData?.total_docs ?? 0}
          stageDocCounts={displayData?.stage_doc_counts ?? {}}
          avgDocTimeMs={displayData?.avg_doc_time_ms ?? null}
          estimatedTimeRemainingMs={displayData?.estimated_time_remaining_ms ?? null}
        />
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
          <PipelineDAG stages={displayData?.stages ?? []} throughput={workerThroughput} />
        )}
      </div>

      {/* ── Stats Row ───────────────────────────────────────── */}
      <div className="ingest-stats-row animate-in">
        <div className="ingest-stat-card hover-lift">
          <div className="ingest-stat-icon" style={{ color: 'var(--accent-blue)' }}><IconDocs /></div>
          <span className="ingest-stat-number">{displayData?.total_docs ?? 0}</span>
          <span className="ingest-stat-label">Docs Total</span>
          <MiniSparkline color="var(--accent-blue)" />
        </div>
        <div className="ingest-stat-card hover-lift">
          <div className="ingest-stat-icon" style={{ color: 'var(--success)' }}><IconCheck /></div>
          <span className="ingest-stat-number" style={{ color: 'var(--success)' }}>{displayData?.docs_complete ?? 0}</span>
          <span className="ingest-stat-label">Complete</span>
          <MiniSparkline color="var(--success)" />
        </div>
        <div className="ingest-stat-card hover-lift">
          <div className="ingest-stat-icon" style={{ color: 'var(--accent)' }}><IconProcess /></div>
          <span className="ingest-stat-number" style={{ color: 'var(--accent)' }}>{displayData?.docs_processing ?? 0}</span>
          <span className="ingest-stat-label">Processing</span>
          <MiniSparkline color="var(--accent)" />
        </div>
        <div className="ingest-stat-card hover-lift">
          <div className="ingest-stat-icon" style={{ color: 'var(--error)' }}><IconError /></div>
          <span className="ingest-stat-number" style={{ color: displayData?.docs_failed ? 'var(--error)' : 'var(--text-muted)' }}>
            {displayData?.docs_failed ?? 0}
          </span>
          <span className="ingest-stat-label">Failed</span>
          <MiniSparkline color="var(--error)" />
        </div>
        <div className="ingest-stat-card hover-lift">
          <div className="ingest-stat-icon" style={{ color: 'var(--accent-cyan)' }}><IconSpeed /></div>
          <span className="ingest-stat-number" style={{ color: 'var(--accent-cyan)' }}>{throughputTotal}</span>
          <span className="ingest-stat-label">{liveDocsPerMin != null ? 'docs/min (live)' : 'docs/min'}</span>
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
            {!displayData?.ledger_entries?.length ? (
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
                  {displayData.ledger_entries.slice(0, 20).map(entry => {
                    const isProcessing = Object.values(entry.stages).some(s => s.status === 'pending' || s.status === 'running');
                    const isFailed = Object.values(entry.stages).some(s => s.status === 'error' || s.status === 'failed');
                    const statusLabel = isFailed ? 'failed' : isProcessing ? 'processing' : 'done';
                    return (
                      <tr
                        key={entry.id}
                        className="ledger-row-clickable"
                        onClick={() => setSelectedDoc(entry)}
                      >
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
            {!displayData?.errors?.length ? (
              <div className="error-clean">
                <span className="error-clean-dot" />
                No errors — pipeline is clean.
              </div>
            ) : (
              displayData.errors.slice(0, 15).map((err, i) => (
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
      {displayData?.bottlenecks && displayData.bottlenecks.length > 0 && (
        <div className="bottleneck-section animate-in">
          <div className="bottleneck-card">
            <div className="ingest-card-header">
              <span className="ingest-card-title">Bottleneck Analysis</span>
            </div>
            <div className="bottleneck-list">
              {displayData.bottlenecks.map((bn, i) => (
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

      {/* Document Detail Modal */}
      {selectedDoc && (
        <DocumentDetailModal
          entry={selectedDoc}
          onClose={() => setSelectedDoc(null)}
        />
      )}
    </div>
  );
}
