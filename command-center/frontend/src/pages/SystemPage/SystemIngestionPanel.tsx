import useSWR from 'swr';
import { Activity, FileText, Zap, Layers, Cpu, Scissors, Search, Dna } from 'lucide-react';
import { api } from '../../api/client';
import { DocumentProgressBar } from '../../components/data-display/DocumentProgressBar';
import type { IngestionSnapshot } from '../../types/ingestion';
import type { WorkerSnapshot } from '../../types/workers';

function formatUptime(sec: number): string {
  if (sec < 60) return `${Math.round(sec)}s`;
  if (sec < 3600) return `${Math.floor(sec / 60)}m ${Math.round(sec % 60)}s`;
  return `${Math.floor(sec / 3600)}h ${Math.floor((sec % 3600) / 60)}m`;
}

const STAGE_ICONS: Record<string, string> = {
  parse: '📄',
  chunk: '✂️',
  extract: '🔍',
  relex: '🔗',
  embed: '🧬',
  qdrant: '📦',
  graph: '🕸️',
};

export function SystemIngestionPanel() {
  const { data: ingestion } = useSWR<IngestionSnapshot | null>(
    'system:ingestion',
    () => api.get<IngestionSnapshot>('/api/v1/ingestion').catch(() => null),
    { refreshInterval: 5000 },
  );

  const { data: workers } = useSWR<WorkerSnapshot | null>(
    'system:workers-brief',
    () => api.get<WorkerSnapshot>('/api/v1/workers').catch(() => null),
    { refreshInterval: 5000 },
  );

  if (!ingestion) {
    return (
      <div className="system-panel-placeholder">
        <Activity size={16} style={{ opacity: 0.4 }} />
        <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Connecting to ingestion pipeline...</span>
      </div>
    );
  }

  const pipelineStatus = ingestion.pipeline_status || 'idle';
  const statusColor =
    pipelineStatus === 'running' ? 'var(--success)' :
    pipelineStatus === 'error' ? 'var(--danger)' :
    'var(--text-muted)';

  // Worker role counts
  const roleCounts: Record<string, number> = {};
  workers?.role_summary?.forEach(r => { roleCounts[r.role] = r.total_count; });

  // Latest stage throughput
  const activeStages = (ingestion.stages || [])
    .filter(s => s.processed_count > 0 || s.status !== 'idle');

  return (
    <div className="system-ingestion-panel">
      {/* Header */}
      <div className="system-ingestion-header">
        <div className="system-ingestion-status">
          <span className="system-ingestion-dot" style={{ background: statusColor }} />
          <span className="system-ingestion-status-text" style={{ color: statusColor }}>
            {pipelineStatus.toUpperCase()}
          </span>
          {ingestion.uptime_seconds > 0 && (
            <span className="system-ingestion-uptime">
              · Up {formatUptime(ingestion.uptime_seconds)}
            </span>
          )}
        </div>
      </div>

      {/* Progress Bar */}
      <DocumentProgressBar
        totalDocs={ingestion.total_docs ?? 0}
        stageDocCounts={ingestion.stage_doc_counts ?? {}}
        avgDocTimeMs={ingestion.avg_doc_time_ms ?? null}
        estimatedTimeRemainingMs={ingestion.estimated_time_remaining_ms ?? null}
        compact
      />

      {/* Stats Grid */}
      <div className="system-ingestion-stats">
        <div className="system-ingestion-stat">
          <FileText size={13} />
          <span className="system-ingestion-stat-val">{ingestion.total_docs ?? 0}</span>
          <span className="system-ingestion-stat-lbl">Total Docs</span>
        </div>
        <div className="system-ingestion-stat">
          <Zap size={13} />
          <span className="system-ingestion-stat-val" style={{ color: 'var(--success)' }}>
            {ingestion.docs_complete ?? 0}
          </span>
          <span className="system-ingestion-stat-lbl">Complete</span>
        </div>
        <div className="system-ingestion-stat">
          <Activity size={13} />
          <span className="system-ingestion-stat-val" style={{ color: 'var(--accent)' }}>
            {ingestion.docs_processing ?? 0}
          </span>
          <span className="system-ingestion-stat-lbl">In Flight</span>
        </div>
        <div className="system-ingestion-stat">
          <Layers size={13} />
          <span className="system-ingestion-stat-val" style={{ color: ingestion.docs_failed ? 'var(--danger)' : 'var(--text-muted)' }}>
            {ingestion.docs_failed ?? 0}
          </span>
          <span className="system-ingestion-stat-lbl">Failed</span>
        </div>
      </div>

      {/* Net Throughput — aggregated across all workers */}
      {workers?.aggregate_throughput && (workers.aggregate_throughput.chunks_per_sec > 0 || workers.aggregate_throughput.entities_per_sec > 0 || workers.aggregate_throughput.relations_per_sec > 0 || workers.aggregate_throughput.embeddings_per_sec > 0) && (
        <div className="system-ingestion-throughput">
          <div className="system-ingestion-throughput-title">
            <Activity size={12} />
            <span>Net Pipeline Throughput</span>
          </div>
          <div className="system-ingestion-throughput-grid">
            <div className="system-ingestion-throughput-card" style={{ borderLeftColor: '#06b6d4' }}>
              <Scissors size={12} style={{ color: '#06b6d4' }} />
              <span className="system-ingestion-throughput-val">{workers.aggregate_throughput.chunks_per_sec.toFixed(1)}</span>
              <span className="system-ingestion-throughput-lbl">chunks/s</span>
            </div>
            <div className="system-ingestion-throughput-card" style={{ borderLeftColor: '#f59e0b' }}>
              <Search size={12} style={{ color: '#f59e0b' }} />
              <span className="system-ingestion-throughput-val">{workers.aggregate_throughput.entities_per_sec.toFixed(1)}</span>
              <span className="system-ingestion-throughput-lbl">entities/s</span>
            </div>
            <div className="system-ingestion-throughput-card" style={{ borderLeftColor: '#ec4899' }}>
              <Activity size={12} style={{ color: '#ec4899' }} />
              <span className="system-ingestion-throughput-val">{(workers.aggregate_throughput.relations_per_sec ?? 0).toFixed(1)}</span>
              <span className="system-ingestion-throughput-lbl">relations/s</span>
            </div>
            <div className="system-ingestion-throughput-card" style={{ borderLeftColor: '#10b981' }}>
              <Dna size={12} style={{ color: '#10b981' }} />
              <span className="system-ingestion-throughput-val">{workers.aggregate_throughput.embeddings_per_sec.toFixed(1)}</span>
              <span className="system-ingestion-throughput-lbl">embeddings/s</span>
            </div>
          </div>
        </div>
      )}

      {/* Stage Throughput */}
      {activeStages.length > 0 && (
        <div className="system-ingestion-stages">
          {activeStages.slice(0, 6).map(s => (
            <div key={s.name} className="system-ingestion-stage">
              <span className="system-ingestion-stage-icon">{STAGE_ICONS[s.name] ?? '⚙️'}</span>
              <span className="system-ingestion-stage-name">{s.name}</span>
              <span className="system-ingestion-stage-tp">{s.throughput_per_min}/min</span>
            </div>
          ))}
        </div>
      )}

      {/* Worker Roles */}
      {workers && workers.total_workers > 0 && (
        <div className="system-ingestion-workers">
          <div className="system-ingestion-workers-title">
            <Cpu size={11} />
            <span>Worker Pool</span>
            <span className="system-ingestion-workers-total">{workers.total_workers} active</span>
          </div>
          <div className="system-ingestion-worker-roles">
            {['parser', 'extractor', 'embedder', 'graph-writer'].map(role => (
              <span key={role} className="system-ingestion-worker-role">
                <span className="system-ingestion-role-dot" style={{
                  background: (roleCounts[role] ?? 0) > 0 ? 'var(--success)' : 'var(--text-muted)',
                }} />
                {role}
                <span className="system-ingestion-role-count">{roleCounts[role] ?? 0}</span>
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
