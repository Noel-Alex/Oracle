import { useEffect } from 'react';
import { useSystemStore } from '../../store/system-store';
import { fetchSystemMetrics, getWsUrl } from '../../api/system';
import { useWebSocket } from '../../hooks/useWebSocket';
import { DisconnectedBanner } from '../../components/empty-states/DisconnectedBanner';
import { LoadingSkeleton } from '../../components/empty-states/LoadingSkeleton';
import type { SystemMetrics } from '../../types/system';
import { SystemPulsePanel } from './SystemPulsePanel';
import { ResourceGauges } from './ResourceGauges';
import { GPUCards } from './GPUCards';
import { SystemIngestionPanel } from './SystemIngestionPanel';
import { InvestigationStack } from './InvestigationStack';
import { WorkerGrid } from './WorkerGrid';
import { ModelStatusTable } from './ModelStatusTable';
import { AlertTickerPanel } from './AlertTickerPanel';
import './styles.css';

export function SystemPage() {
  const { setLoading, setMetrics, setError, metrics } = useSystemStore();

  // WebSocket
  const { status } = useWebSocket({
    url: getWsUrl(),
    reconnectInterval: 1000,
    maxReconnectDelay: 30000,
    onMessage: (data) => {
      if (data && typeof data === 'object') setMetrics(data as SystemMetrics);
    },
  });

  // HTTP polling — ONLY when WebSocket is disconnected (fallback)
  useEffect(() => {
    if (status === 'connected') return;
    let cancelled = false;
    const poll = async () => {
      setLoading(true);
      try {
        const data = await fetchSystemMetrics();
        if (!cancelled && data) { setMetrics(data); setError(null); }
      } catch (e: unknown) {
        if (!cancelled) setError(e instanceof Error ? e.message : 'Failed');
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    poll();
    const iv = setInterval(poll, 5000);
    return () => { cancelled = true; clearInterval(iv); };
  }, [status, setLoading, setMetrics, setError]);

  const isLoading = !metrics;

  const wsLabel =
    status === 'connected' ? 'WS Connected' :
    status === 'connecting' ? 'WS Connecting…' :
    'WS Disconnected';

  return (
    <div className="page-content system-page">

      {/* ── Page Header ── */}
      <header className="page-header">
        <div className="page-header-left">
          <h1 className="page-hero-title">System Overview</h1>
          <p className="page-hero-subtitle">
            <span className={`system-ws-dot system-ws-dot--${status}`} />
            {wsLabel}
          </p>
        </div>
      </header>

      {/* ── Disconnected Banner ── */}
      {status === 'disconnected' && (
        <DisconnectedBanner msg="WebSocket disconnected" reason="Reconnecting..." />
      )}

      {/* ── Loading State ── */}
      {isLoading && <LoadingSkeleton lines={4} />}

      {/* ── Dashboard Grid ── */}
      <div className="system-dashboard stagger-children">

        {/* System Pulse — with energy rings */}
        <div className="system-panel system-pulse-wrapper animate-in hover-lift">
          <div className="system-pulse-energy-ring" />
          <div className="system-pulse-energy-ring" />
          <div className="system-pulse-energy-ring" />
          <SystemPulsePanel />
        </div>

        {/* Resource Gauges */}
        <div className="system-panel animate-in hover-lift">
          <ResourceGauges />
        </div>

        {/* GPU Cards */}
        <div className="system-panel animate-in hover-lift">
          <GPUCards />
        </div>

        {/* Ingestion Pipeline */}
        <div className="system-panel animate-in hover-lift">
          <SystemIngestionPanel />
        </div>

        {/* Investigation Stack */}
        <div className="system-panel animate-in hover-lift">
          <InvestigationStack />
        </div>

        {/* Worker Grid */}
        <div className="system-panel animate-in hover-lift">
          <WorkerGrid />
        </div>

        {/* Model Status Table */}
        <div className="system-panel animate-in hover-lift">
          <ModelStatusTable />
        </div>

        {/* Alert Ticker */}
        <div className="system-panel animate-in hover-lift">
          <AlertTickerPanel />
        </div>
      </div>
    </div>
  );
}
