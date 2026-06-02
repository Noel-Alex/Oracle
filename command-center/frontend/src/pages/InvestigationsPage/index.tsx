import { useEffect, useState, useRef, useCallback } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { fetchInvestigationDetail, postControlAction } from '../../api/investigations';
import { getWsUrl } from '../../api/investigations';
import { investigationStore } from '../../store/investigation-store';
import type { Investigation, ReplayState } from '../../types/investigations';

export function InvestigationsPage() {
  const invId = useParams<{ id: string }>().id;
  return (
    <div className="page-content page-investigations">
      <div className="inv-page-header">
        <h1>Investigations</h1>
        {invId && <InvestigationDetail id={invId} />}
        {!invId && <InvestigationsListView />}
      </div>
    </div>
  );
}

/* ─── Investigations List View ─── */
function InvestigationsListView() {
  const { investigations, selectedInvestigation, fetchList } = investigationStore();
  const navigate = useNavigate();

  useEffect(() => { fetchList(); }, [fetchList]);

  // WebSocket for live updates
  useEffect(() => {
    let ws: WebSocket | null = null;
    try {
      ws = new WebSocket(getWsUrl());
      ws.onmessage = async (ev) => {
        try {
          const d = JSON.parse(ev.data);
          if (d.type === 'investigations_update') {
            investigationStore.setState({ investigations: d.investigations as Investigation[] });
          }
        } catch (error) {
          console.warn('Invalid investigation websocket message:', error);
        }
      };
    } catch (error) {
      console.warn('Failed to open investigation websocket:', error);
    }
    return () => ws?.close();
  }, []);

  return (
    <div className="inv-split">
      <div className="inv-sidebar">
        <h2 className="inv-sidebar-title">All Investigations</h2>
        {investigations.length === 0 && (
          <div className="empty-state">
            <div className="empty-state-title">No investigations yet</div>
            <div className="empty-state-desc">Start an investigation from the orchestrator to see it listed here.</div>
          </div>
        )}
        <div className="stagger-children">
        {investigations.map((inv) => (
          <div
            key={inv.id}
            className={`inv-card animate-in hover-lift ${selectedInvestigation?.investigation.id === inv.id ? 'inv-card--selected' : ''}`}
            onClick={() => {
              navigate(`/investigations/${inv.id}`);
              fetchDetail(inv.id);
            }}
          >
            <span className={`inv-card-status inv-card-status--${inv.status.toLowerCase()}`}>{inv.status}</span>
            <div className="inv-card-title">{inv.name}</div>
            <div className="inv-card-question">{inv.question.slice(0, 80)}{inv.question.length > 80 ? '...' : ''}</div>
            <ProgressBar value={inv.completion_pct ?? 0} />
          </div>
        ))}
        </div>
      </div>
      <div className="inv-main">
        {selectedInvestigation ? (
          <InvestigationDetail id={selectedInvestigation.investigation.id} />
        ) : (
          <div className="inv-empty-main">
            Select an investigation to view details
          </div>
        )}
      </div>
    </div>
  );
}

async function fetchDetail(invId: string) {
  try {
    const detail = await fetchInvestigationDetail(invId);
    investigationStore.setState({ selectedInvestigation: detail });
  } catch (e) {
    investigationStore.setState({ invDetailError: (e as Error).message });
  }
}

/* ─── Investigation Detail ─── */
function InvestigationDetail({ id }: { id: string }) {
  const { selectedInvestigation, isLoadingDetail, invDetailError, fetchDetail, clearSelection } = investigationStore();
  const [activeTab, setActiveTab] = useState<'hypotheses' | 'timeline' | 'evidence' | 'contradictions' | 'activity'>('hypotheses');
  const navigate = useNavigate();

  useEffect(() => { fetchDetail(id); }, [id, fetchDetail]);
  if (isLoadingDetail) return <div className="inv-detail-loading">Loading detail…</div>;
  if (invDetailError) return <div className="inv-detail-error">{invDetailError}</div>;
  if (!selectedInvestigation) return <div className="inv-detail-empty">Select an investigation</div>;

  const inv = selectedInvestigation.investigation;

  return (
    <>
      <div className="inv-detail-header">
        <button className="inv-back-btn" onClick={() => { clearSelection(); navigate("/investigations"); }}>← Back</button>
        <h2>{inv.name}</h2>
        <p className="inv-question">{inv.question}</p>
        <div className="inv-meta-row">
          <span>Status: <strong>{inv.status}</strong></span>
          <span>Completion: <strong>{inv.completion_pct?.toFixed(1)}%</strong></span>
          <span>Agents: <strong>{inv.agent_count}</strong></span>
          <span>Duration: <strong>{inv.duration_seconds ? `${(inv.duration_seconds / 3600).toFixed(1)}h` : 'N/A'}</strong></span>
        </div>
        <InvestigationControls id={inv.id} status={inv.status} />
      </div>

      <div className="inv-tabs">
        {(['hypotheses', 'timeline', 'evidence', 'contradictions', 'activity'] as const).map((tab) => (
          <button key={tab} className={`inv-tab ${activeTab === tab ? 'inv-tab--active' : ''}`}
                  onClick={() => setActiveTab(tab)}>
            {tab.charAt(0).toUpperCase() + tab.slice(1)}
          </button>
        ))}
      </div>

      <div className="inv-tab-content">
        {activeTab === 'hypotheses' && <KanbanHypotheses hypotheses={selectedInvestigation.hypotheses} />}
        {activeTab === 'timeline' && <Timeline checkpoints={selectedInvestigation.checkpoints ?? []} />}
        {activeTab === 'evidence' && <EvidenceViewer evidence={selectedInvestigation.evidence ?? []} />}
        {activeTab === 'contradictions' && <ContradictionTracker contradictions={selectedInvestigation.contradictions ?? []} />}
        {activeTab === 'activity' && <AgentActivityFeed events={selectedInvestigation.recent_events ?? []} />}
      </div>
    </>
  );
}

/* ─── Progress Bar ─── */
function ProgressBar({ value }: { value: number }) {
  const color = value >= 100 ? 'var(--success)' : value > 0 ? 'var(--accent)' : 'var(--text-muted)';
  return (
    <div className="inv-progress-bar-bg">
      <div className="inv-progress-bar-fill" style={{ width: `${value}%`, background: color }} />
    </div>
  );
}

/* ─── Kanban Board (Hypotheses) ─── */
function KanbanHypotheses({ hypotheses }: { hypotheses: Array<{ text: string; confidence: number; status: string }> }) {
  const columns = [
    { key: 'proposed', label: 'Proposed' },
    { key: 'testing', label: 'Testing' },
    { key: 'supported', label: 'Supported' },
    { key: 'refuted', label: 'Refuted' },
  ];

  return (
    <div className="inv-kanban stagger-children">
      {columns.map((col, colIdx) => {
        const items = hypotheses.filter((h) => h.status.toLowerCase() === col.key);
        return (
          <div key={col.key} className="inv-kanban-column animate-in" style={{ '--stagger': colIdx } as React.CSSProperties}>
            <div className="inv-kanban-header">{col.label} ({items.length})</div>
            {items.map((h) => (
              <div key={h.text.slice(0, 20)} className="inv-kanban-card hover-lift">
                <p>{h.text}</p>
                <div className="inv-kanban-card-footer">
                  <span>Confidence: {(h.confidence * 100).toFixed(0)}%</span>
                  <div className="inv-kanban-card-confidence-bar">
                    <div className="fill" style={{ width: `${h.confidence * 100}%` }} />
                  </div>
                </div>
              </div>
            ))}
            {items.length === 0 && <div className="inv-kanban-empty">—</div>}
          </div>
        );
      })}
    </div>
  );
}

/* ─── Timeline with Replay Controls ─── */
function Timeline({ checkpoints }: { checkpoints: Array<{ step_number: number; node_name: string; timestamp: string | null; summary: string }> }) {
  const [replayState, setReplayState] = useState<ReplayState>({ active: false, currentCheckpointIndex: 0, speed: 1, playing: false });
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const speedRef = useRef(1);
  speedRef.current = replayState.speed;

  const clearTimer = useCallback(() => {
    if (intervalRef.current) {
      clearInterval(intervalRef.current);
      intervalRef.current = null;
    }
  }, []);

  const play = useCallback(() => {
    if (checkpoints.length === 0) return;
    clearTimer();
    setReplayState((prev) => ({ ...prev, active: true, playing: true }));
    const id = setInterval(() => {
      setReplayState((prev) => {
        if (prev.currentCheckpointIndex < checkpoints.length - 1) {
          return { ...prev, currentCheckpointIndex: prev.currentCheckpointIndex + 1 };
        } else {
          clearInterval(id);
          intervalRef.current = null;
          return { ...prev, playing: false };
        }
      });
    }, 2000 / (speedRef.current || 1));
    intervalRef.current = id;
  }, [checkpoints.length, clearTimer]);

  const pause = useCallback(() => {
    clearTimer();
    setReplayState((prev) => ({ ...prev, playing: false }));
  }, [clearTimer]);

  const stepForward = useCallback(() => {
    setReplayState((prev) => ({
      ...prev,
      currentCheckpointIndex: Math.min(prev.currentCheckpointIndex + 1, checkpoints.length - 1),
    }));
  }, [checkpoints.length]);

  const stepBackward = useCallback(() => {
    setReplayState((prev) => ({
      ...prev,
      currentCheckpointIndex: Math.max(prev.currentCheckpointIndex - 1, 0),
    }));
  }, []);

  const setSpeed = useCallback((speed: number) => {
    setReplayState((prev) => {
      const wasPlaying = prev.playing;
      if (wasPlaying && speed !== prev.speed) {
        // Restart interval with new speed
        clearTimer();
        const id = setInterval(() => {
          setReplayState((p) => {
            if (p.currentCheckpointIndex < checkpoints.length - 1) {
              return { ...p, currentCheckpointIndex: p.currentCheckpointIndex + 1 };
            } else {
              clearInterval(id);
              intervalRef.current = null;
              return { ...p, playing: false };
            }
          });
        }, 2000 / (speed || 1));
        intervalRef.current = id;
      }
      return { ...prev, speed };
    });
  }, [checkpoints.length, clearTimer]);

  const setIndex = (index: number) => {
    setReplayState((prev) => ({ ...prev, currentCheckpointIndex: index }));
  };

  // Clear interval on unmount
  useEffect(() => () => clearTimer(), [clearTimer]);

  return (
    <div className="inv-timeline">
      <ReplayControls
        replayState={replayState}
        totalCheckpoints={checkpoints.length}
        play={play}
        pause={pause}
        stepForward={stepForward}
        stepBackward={stepBackward}
        setSpeed={setSpeed}
        setIndex={setIndex}
      />
      <div className="inv-timeline-list stagger-children">
        {checkpoints.map((cp, i) => (
          <div key={i} className={`inv-timeline-item animate-in ${i === replayState.currentCheckpointIndex ? 'inv-timeline-item--active' : ''}`} style={{ '--stagger': i } as React.CSSProperties}>
            <div className={`inv-timeline-item-dot ${i === replayState.currentCheckpointIndex ? 'pulse-accent' : ''}`} />
            <div className="inv-timeline-item-content">
              <h4>{cp.node_name} — Step {cp.step_number}</h4>
              <p>{cp.summary}</p>
              {cp.timestamp && <span className="inv-timeline-item-time">{new Date(cp.timestamp).toLocaleString()}</span>}
            </div>
          </div>
        ))}
        {checkpoints.length === 0 && <div className="inv-empty">No checkpoints recorded yet.</div>}
      </div>
    </div>
  );
}

/* ─── Replay Controls ─── */
function ReplayControls({
  replayState,
  totalCheckpoints,
  play,
  pause,
  stepForward,
  stepBackward,
  setSpeed,
  setIndex,
}: {
  replayState: ReplayState;
  totalCheckpoints: number;
  play: () => void;
  pause: () => void;
  stepForward: () => void;
  stepBackward: () => void;
  setSpeed: (speed: number) => void;
  setIndex: (index: number) => void;
}) {
  return (
    <div className="inv-replay-controls">
      <button onClick={stepBackward} disabled={replayState.currentCheckpointIndex <= 0}>⏮</button>
      <button onClick={stepForward} disabled={replayState.currentCheckpointIndex >= totalCheckpoints - 1}>⏭</button>
      {replayState.playing ? (
        <button onClick={pause}>⏸</button>
      ) : (
        <button onClick={play}>▶</button>
      )}
      <div className="inv-replay-speeds">
        {[1, 2, 5, 10].map((speed) => (
          <button
            key={speed}
            className={replayState.speed === speed ? 'inv-replay-speed--active' : ''}
            onClick={() => setSpeed(speed)}
          >
            {speed}x
          </button>
        ))}
      </div>
      {totalCheckpoints > 0 && (
        <input
          type="range"
          min={0}
          max={totalCheckpoints - 1}
          value={replayState.currentCheckpointIndex}
          onChange={(e) => setIndex(parseInt(e.target.value))}
        />
      )}
      <span className="inv-replay-position">
        {replayState.currentCheckpointIndex + 1} / {totalCheckpoints}
      </span>
    </div>
  );
}

/* ─── Evidence Viewer ─── */
function EvidenceViewer({ evidence }: { evidence: Array<{ source: string; content_snippet: string; type: string }> }) {
  if (!evidence.length) return <div className="inv-empty">No evidence collected yet.</div>;
  return (
    <div className="inv-evidence-list stagger-children">
      {evidence.map((ev, i) => (
        <div key={i} className="inv-evidence-item animate-in hover-glow" style={{ '--stagger': i } as React.CSSProperties}>
          <strong>{ev.source}</strong>
          <span className="inv-evidence-type">{ev.type}</span>
          <p>{ev.content_snippet}</p>
        </div>
      ))}
    </div>
  );
}

/* ─── Contradiction Tracker ─── */
function ContradictionTracker({ contradictions }: { contradictions: Array<{ claim_a: string; claim_b: string; resolution_status: string; resolution_note: string | null }> }) {
  if (!contradictions.length) return <div className="inv-empty">No contradictions detected.</div>;
  return (
    <div className="inv-contradictions">
      {contradictions.map((c, i) => (
        <div key={i} className="inv-contradiction">
          <div className="inv-contradiction-claims">
            <div className="inv-contradiction-claim claim-a">{c.claim_a}</div>
            <div className="inv-contradiction-vs">vs</div>
            <div className="inv-contradiction-claim claim-b">{c.claim_b}</div>
          </div>
          <div className="inv-contradiction-status">
            Status: <strong>{c.resolution_status}</strong>
            {c.resolution_note && <span className="inv-contradiction-note">{c.resolution_note}</span>}
          </div>
        </div>
      ))}
    </div>
  );
}

/* ─── Agent Activity Feed ─── */
function AgentActivityFeed({ events }: { events: Array<{ agent_name: string; action: string; timestamp: string | null; detail: string | null }> }) {
  if (!events.length) return <div className="inv-empty">No agent activity yet.</div>;
  return (
    <div className="inv-activity-feed">
      {events
        .sort((a, b) => (b.timestamp ?? '').localeCompare(a.timestamp ?? ''))
        .map((ev, i) => (
          <div key={i} className="inv-activity-item">
            <span className="inv-activity-agent">{ev.agent_name}</span>
            <span className="inv-activity-action">{ev.action}</span>
            {ev.detail && <span className="inv-activity-detail">{ev.detail}</span>}
            {ev.timestamp && <span className="inv-activity-time">{new Date(ev.timestamp).toLocaleString()}</span>}
          </div>
        ))}
    </div>
  );
}

/* ─── Investigation Controls (Pause/Resume/Cancel) ─── */
function InvestigationControls({ id, status }: { id: string; status: string }) {
  const isResearching = status === 'researching';
  const [controlError, setControlError] = useState<string | null>(null);
  const [acting, setActing] = useState(false);

  const handleControl = async (action: 'pause' | 'resume' | 'cancel') => {
    if (action === 'cancel') {
      const confirmed = confirm("Are you sure you want to cancel this investigation? This cannot be undone.");
      if (!confirmed) return;
    }
    setControlError(null);
    setActing(true);
    try {
      await postControlAction(id, action);
    } catch (e) {
      const msg = (e as Error).message || String(e);
      setControlError(`Failed to ${action}: ${msg}`);
    } finally {
      setActing(false);
    }
  };

  return (
    <div className="inv-controls">
      {controlError && (
        <div className="inv-control-error">
          <span>{controlError}</span>
          <button className="inv-control-error-dismiss" onClick={() => setControlError(null)}>×</button>
        </div>
      )}
      {isResearching && (
        <button className="inv-control-btn inv-control-btn--pause" onClick={() => handleControl('pause')} disabled={acting}>Pause</button>
      )}
      {(status === 'initializing' || status === 'paused') && (
        <button className="inv-control-btn inv-control-btn--resume" onClick={() => handleControl('resume')} disabled={acting}>Resume</button>
      )}
      {status !== 'complete' && status !== 'failed' && (
        <button className="inv-control-btn inv-control-btn--cancel" onClick={() => handleControl('cancel')} disabled={acting}>Cancel</button>
      )}
    </div>
  );
}
