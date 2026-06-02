import { useEffect } from 'react';
import type { LedgerEntry } from '../../types/ingestion';
import {
  X, Download, FileText, GitBranch,
  Clock, HardDrive, Activity, ExternalLink,
  CheckCircle, AlertTriangle, Loader2, Circle,
} from 'lucide-react';

interface DocumentDetailModalProps {
  entry: LedgerEntry;
  onClose: () => void;
}

const STAGE_ORDER = ['parse', 'chunk', 'embed', 'extract', 'relex', 'graph', 'qdrant'] as const;

const STAGE_LABELS: Record<string, string> = {
  parse: 'Parse',
  chunk: 'Chunk',
  embed: 'Embed',
  extract: 'Entities',
  relex: 'Relations',
  graph: 'Graph Write',
  qdrant: 'Vector Store',
};

const STAGE_COLORS: Record<string, string> = {
  parse: '#8b5cf6',
  chunk: '#a78bfa',
  embed: '#10b981',
  extract: '#06b6d4',
  relex: '#ec4899',
  graph: '#f59e0b',
  qdrant: '#3b82f6',
};

function StatusIcon({ status }: { status: string }) {
  switch (status) {
    case 'completed': case 'complete': case 'done':
      return <CheckCircle size={14} style={{ color: 'var(--success)' }} />;
    case 'running': case 'processing':
      return <Loader2 size={14} className="spinning" style={{ color: 'var(--accent)' }} />;
    case 'error': case 'failed':
      return <AlertTriangle size={14} style={{ color: 'var(--danger)' }} />;
    default:
      return <Circle size={14} style={{ color: 'var(--text-muted)' }} />;
  }
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function DocumentDetailModal({ entry, onClose }: DocumentDetailModalProps) {
  // Close on Escape
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [onClose]);

  const filename = entry.file_path.split('/').pop() || entry.file_path;
  const isProcessing = Object.values(entry.stages || {}).some(
    s => s.status === 'pending' || s.status === 'running'
  );
  const isFailed = Object.values(entry.stages || {}).some(
    s => s.status === 'error' || s.status === 'failed'
  );
  const statusLabel = isFailed ? 'failed' : isProcessing ? 'processing' : 'complete';

  // Counters from stage metadata if available
  const stageCounts: Record<string, number> = {};
  for (const [name, s] of Object.entries(entry.stages || {})) {
    const meta = (s as any).metadata || {};
    if (meta.chunks_created) stageCounts['chunks'] = meta.chunks_created;
    if (meta.entities_extracted) stageCounts['entities'] = meta.entities_extracted;
    if (meta.relations_scored) stageCounts['relations'] = meta.relations_scored;
  }

  const handleDownload = async () => {
    try {
      const hash = entry.file_hash;
      const r = await fetch(`/api/v1/ingestion/document/${hash}/download`);
      if (!r.ok) throw new Error(`${r.status}`);
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch {
      // Silent fail — document may not be downloadable
    }
  };

  return (
    <div className="modal-overlay" onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal-container" style={{ maxWidth: '620px' }}>
        {/* Header */}
        <header className="modal-header">
          <div className="modal-header-left">
            <span style={{ fontSize: '0.65rem', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.08em', color: STAGE_COLORS[Object.keys(entry.stages || {})[0]] || 'var(--text-muted)' }}>
              {entry.file_type}
            </span>
            <div className="modal-title-row">
              <FileText size={18} style={{ color: 'var(--accent)', flexShrink: 0 }} />
              <h3 className="modal-title">{filename}</h3>
            </div>
            <span className="modal-subtitle">
              {formatBytes(entry.file_size)} &middot; {new Date(entry.created_at).toLocaleString()}
            </span>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <span className={`doc-status doc-status--${statusLabel}`} style={{ fontSize: '0.75rem' }}>
              {statusLabel}
            </span>
            <button className="modal-close-btn" onClick={onClose} title="Close">
              <X size={16} />
            </button>
          </div>
        </header>

        {/* Body */}
        <div className="modal-body">
          {/* Metadata grid */}
          <div className="modal-section">
            <div className="modal-section-title">Document Info</div>
            <div className="modal-grid-3">
              <div className="modal-field">
                <span className="modal-field-label">File Size</span>
                <span className="modal-field-value">{formatBytes(entry.file_size)}</span>
              </div>
              <div className="modal-field">
                <span className="modal-field-label">Type</span>
                <span className="modal-field-value">{entry.file_type.toUpperCase()}</span>
              </div>
              <div className="modal-field">
                <span className="modal-field-label">Hash</span>
                <span className="modal-field-value modal-field-value--normal" style={{ fontFamily: 'var(--mono)' }}>
                  {entry.file_hash.slice(0, 16)}…
                </span>
              </div>
            </div>
          </div>

          {/* Pipeline stages */}
          <div className="modal-section">
            <div className="modal-section-title">Pipeline Stages</div>
            <div className="doc-stages-grid">
              {STAGE_ORDER.map(name => {
                const stage = (entry.stages || {})[name];
                const status = stage?.status || 'pending';
                return (
                  <div
                    key={name}
                    className={`doc-stage-item doc-stage-item--${status}`}
                  >
                    <div className="doc-stage-indicator">
                      <StatusIcon status={status} />
                    </div>
                    <div className="doc-stage-info">
                      <span className="doc-stage-name">{STAGE_LABELS[name] || name}</span>
                      <span className="doc-stage-status">{status}</span>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Extraction summary if counts present */}
          {(stageCounts['chunks'] || stageCounts['entities'] || stageCounts['relations']) && (
            <div className="modal-section">
              <div className="modal-section-title">Extraction Summary</div>
              <div className="modal-grid-3" style={{ marginTop: '0.5rem' }}>
                {stageCounts['chunks'] ? (
                  <div className="modal-field">
                    <span className="modal-field-value" style={{ fontSize: '1.5rem', fontWeight: 700 }}>{stageCounts['chunks'].toLocaleString()}</span>
                    <span className="modal-field-label">Chunks</span>
                  </div>
                ) : null}
                {stageCounts['entities'] ? (
                  <div className="modal-field">
                    <span className="modal-field-value" style={{ fontSize: '1.5rem', fontWeight: 700 }}>{stageCounts['entities'].toLocaleString()}</span>
                    <span className="modal-field-label">Entities</span>
                  </div>
                ) : null}
                {stageCounts['relations'] ? (
                  <div className="modal-field">
                    <span className="modal-field-value" style={{ fontSize: '1.5rem', fontWeight: 700 }}>{stageCounts['relations'].toLocaleString()}</span>
                    <span className="modal-field-label">Relations</span>
                  </div>
                ) : null}
              </div>
            </div>
          )}

          {/* Full path */}
          <div className="modal-section">
            <div className="modal-section-title">File Path</div>
            <code style={{
              display: 'block', marginTop: '0.5rem', padding: '0.5rem 0.75rem',
              background: 'var(--bg-raised)', borderRadius: 'var(--radius-sm)',
              fontSize: '0.75rem', fontFamily: 'var(--mono)', color: 'var(--text-secondary)',
              wordBreak: 'break-all',
            }}>
              {entry.file_path}
            </code>
          </div>
        </div>

        {/* Footer */}
        <div style={{
          padding: 'var(--space-4) var(--space-6)', borderTop: '1px solid var(--border-subtle)',
          display: 'flex', justifyContent: 'flex-end', gap: '0.5rem',
        }}>
          <button
            className="btn btn--secondary"
            onClick={() => {
              window.open(`/graph?filter=${encodeURIComponent(filename)}`, '_blank');
            }}
          >
            <ExternalLink size={14} />
            View in Graph
          </button>
          <button className="btn btn--primary" onClick={handleDownload}>
            <Download size={14} />
            Download
          </button>
        </div>
      </div>
    </div>
  );
}
