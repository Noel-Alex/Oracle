import { Clock, FileText } from 'lucide-react';
import './DocumentProgressBar.css';

interface DocProgressBarProps {
  totalDocs: number;
  stageDocCounts: Record<string, number>;
  avgDocTimeMs: number | null;
  estimatedTimeRemainingMs: number | null;
  compact?: boolean;
}

interface StageConfig {
  key: string;
  label: string;
  color: string;
  glowColor: string;
}

const STAGES: StageConfig[] = [
  { key: 'parse',    label: 'Parsed',     color: '#8b5cf6', glowColor: 'rgba(139, 92, 246, 0.4)' },
  { key: 'chunk',    label: 'Chunked',     color: '#06b6d4', glowColor: 'rgba(6, 182, 212, 0.4)' },
  { key: 'extract',  label: 'Entities',    color: '#f59e0b', glowColor: 'rgba(245, 158, 11, 0.4)' },
  { key: 'embed',    label: 'Embedded',    color: '#10b981', glowColor: 'rgba(16, 185, 129, 0.4)' },
  { key: 'graph',    label: 'DB Upserted', color: '#ec4899', glowColor: 'rgba(236, 72, 153, 0.4)' },
];

function formatTime(ms: number): string {
  if (ms < 1000) return `${Math.round(ms)}ms`;
  const sec = ms / 1000;
  if (sec < 60) return `${sec.toFixed(1)}s`;
  const min = sec / 60;
  if (min < 60) return `${Math.floor(min)}m ${Math.round(sec % 60)}s`;
  const hr = min / 60;
  return `${Math.floor(hr)}h ${Math.round(min % 60)}m`;
}

function formatAvgTime(ms: number | null): string {
  if (ms === null || ms <= 0) return '--';
  if (ms < 1000) return `${Math.round(ms)}ms/doc`;
  const sec = ms / 1000;
  if (sec < 60) return `${sec.toFixed(1)}s/doc`;
  return `${(sec / 60).toFixed(1)}m/doc`;
}

export function DocumentProgressBar({
  totalDocs,
  stageDocCounts,
  avgDocTimeMs,
  estimatedTimeRemainingMs,
  compact = false,
}: DocProgressBarProps) {
  if (totalDocs === 0) {
    return (
      <div className="doc-progress doc-progress--empty">
        <div className="doc-progress-empty-bar" />
        <div className="doc-progress-empty-label">
          <FileText size={12} />
          <span>No documents ingested yet</span>
        </div>
      </div>
    );
  }

  // Compute exclusive stage counts for non-overlapping stacked bar segments.
  // Each segment shows docs that completed this stage but not the next one yet.
  const stageCounts = STAGES.map(s => stageDocCounts?.[s.key] ?? 0);
  const exclusiveSegments = STAGES.map((s, i) => {
    const count = stageCounts[i];
    const nextCount = i < STAGES.length - 1 ? stageCounts[i + 1] : 0;
    const exclusiveCount = Math.max(0, count - nextCount);
    const pct = totalDocs > 0 ? (exclusiveCount / totalDocs) * 100 : 0;
    return { ...s, count: exclusiveCount, pct };
  });

  const visibleSegments = exclusiveSegments.filter(s => s.pct > 0);
  const lastStageWithProgress = [...STAGES].reverse().find(s => (stageDocCounts?.[s.key] ?? 0) > 0);
  const docsDone = lastStageWithProgress ? (stageDocCounts?.[lastStageWithProgress.key] ?? 0) : 0;

  return (
    <div className={`doc-progress ${compact ? 'doc-progress--compact' : ''}`}>
      {/* Bar */}
      <div className="doc-progress-bar-track">
        {visibleSegments.map((seg, i) => (
          <div
            key={seg.key}
            className="doc-progress-segment"
            style={{
              width: `${seg.pct}%`,
              background: seg.color,
              boxShadow: `0 0 12px ${seg.glowColor}, inset 0 1px 0 rgba(255,255,255,0.12)`,
              zIndex: STAGES.length - i,
              transition: 'width 0.6s cubic-bezier(0.4, 0, 0.2, 1)',
            }}
            title={`${seg.label}: ${seg.count} of ${totalDocs} documents`}
          >
            {/* Shimmer overlay */}
            <div className="doc-progress-shimmer" />

            {/* Label inside segment if wide enough */}
            {seg.pct > 14 && !compact && (
              <span className="doc-progress-segment-label">
                {seg.label}
              </span>
            )}
            {seg.pct > 8 && !compact && (
              <span className="doc-progress-segment-pct">
                {Math.round(seg.pct)}%
              </span>
            )}
          </div>
        ))}

        {/* Incomplete portion */}
        {docsDone < totalDocs && (
          <div
            className="doc-progress-remaining"
            style={{
              width: `${Math.max(0, ((totalDocs - docsDone) / totalDocs) * 100)}%`,
            }}
          />
        )}
      </div>

      {/* Info row */}
      <div className="doc-progress-info">
        <div className="doc-progress-counts">
          <span className="doc-progress-count-value">
            {docsDone}
          </span>
          <span className="doc-progress-count-sep">/</span>
          <span className="doc-progress-count-total">{totalDocs}</span>
          <span className="doc-progress-count-label">documents processed</span>
        </div>

        <div className="doc-progress-meta">
          {/* Stage legend */}
          {!compact && (
            <div className="doc-progress-legend">
              {STAGES.map(s => {
                const count = stageDocCounts?.[s.key] ?? 0;
                if (count === 0) return null;
                return (
                  <div key={s.key} className="doc-progress-legend-item">
                    <span className="doc-progress-legend-dot" style={{ background: s.color }} />
                    <span>{s.label}</span>
                    <span className="doc-progress-legend-count">{count}</span>
                  </div>
                );
              })}
            </div>
          )}

          {/* Timing */}
          <div className="doc-progress-timing">
            <span className="doc-progress-timing-label">Avg:</span>
            <span className="doc-progress-timing-value">{formatAvgTime(avgDocTimeMs)}</span>
            {estimatedTimeRemainingMs !== null && estimatedTimeRemainingMs > 0 && (
              <>
                <Clock size={11} className="doc-progress-clock" />
                <span className="doc-progress-timing-label">ETA:</span>
                <span className="doc-progress-timing-value doc-progress-eta">
                  {formatTime(estimatedTimeRemainingMs)}
                </span>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
