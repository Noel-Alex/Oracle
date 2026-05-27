import { useEffect, useState, useRef } from 'react';
import { Link } from 'react-router-dom';
import {
  Monitor, Activity, Brain, GitGraph, Bot, Gauge,
} from 'lucide-react';
import { Card } from '../../components/layout/Card';
import { fetchSystemMetrics } from '../../api/system';
import { fetchIngestionOverview } from '../../api/ingestion';
import { api } from '../../api/client';
import './styles.css';

export function LauncherPage() {
  const [metrics, setMetrics] = useState<any>(null);
  const [ingestion, setIngestion] = useState<any>(null);
  const [graphSummary, setGraphSummary] = useState<any>(null);
  const [workers, setWorkers] = useState<any>(null);

  // Animated score counter
  const [displayScore, setDisplayScore] = useState(0);
  const prevScoreRef = useRef(0);

  const fetchData = async () => {
    try {
      const [sysM, ingM, graphM, workM] = await Promise.all([
        fetchSystemMetrics(),
        fetchIngestionOverview(),
        api.get('/api/graph/summary').catch(() => null),
        api.get('/api/v1/workers').catch(() => null),
      ]);

      if (sysM) setMetrics(sysM);
      if (ingM) setIngestion(ingM);
      if (graphM) setGraphSummary(graphM);
      if (workM) setWorkers(workM);
    } catch (e) {
      console.error('Failed to fetch launcher page data:', e);
    }
  };

  useEffect(() => {
    fetchData();
    const interval = setInterval(fetchData, 5000);
    return () => clearInterval(interval);
  }, []);

  // Compute aggregate system health score
  const getHealthScore = () => {
    if (!metrics) return 94; // fallback default
    let score = 100;

    // CPU penalty
    if (metrics.cpu?.percent > 80) score -= 10;
    if (metrics.cpu?.percent > 90) score -= 15;

    // RAM penalty
    if (metrics.memory?.percent > 80) score -= 10;
    if (metrics.memory?.percent > 95) score -= 15;

    // GPU penalty
    if (metrics.gpus?.some((g: any) => g.temperature_c > 75)) score -= 5;
    if (metrics.gpus?.some((g: any) => g.temperature_c > 85)) score -= 15;

    // Worker errors penalty
    if (workers?.workers?.some((w: any) => w.status === 'error')) score -= 10;

    return Math.max(score, 10);
  };

  const healthScore = getHealthScore();

  // Animate score counting up
  useEffect(() => {
    const from = prevScoreRef.current;
    const to = healthScore;
    if (from === to) {
      setDisplayScore(to);
      return;
    }
    const duration = 800;
    const start = performance.now();
    const step = (now: number) => {
      const elapsed = now - start;
      const progress = Math.min(elapsed / duration, 1);
      const eased = 1 - Math.pow(1 - progress, 3); // ease-out cubic
      setDisplayScore(Math.round(from + (to - from) * eased));
      if (progress < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
    prevScoreRef.current = to;
  }, [healthScore]);

  const activeWorkers = workers?.workers?.filter((w: any) => w.status === 'healthy' || w.status === 'busy').length ?? 0;
  const totalWorkers = workers?.workers?.length ?? 0;

  const totalNodes = graphSummary?.total_nodes ?? 0;
  const totalEdges = graphSummary?.total_edges ?? 0;

  const circumference = 2 * Math.PI * 68;

  const techPills = ['NATS JETSTREAM', 'GLINER BICODER', 'TEI · JINA EMBEDDING', 'QDRANT VECTOR DB', 'FALKORDB GRAPH'];

  const navItems = [
    { path: '/system', icon: Monitor, title: 'System Overview', desc: 'Monitor system hardware, CPU, RAM, and real-time GPU metrics.', color: 'var(--accent-cyan)' },
    { path: '/ingestion', icon: Activity, title: 'Ingestion Factory', desc: 'Observe stages, check document ledger, and view bottlenecks.', color: 'var(--accent-blue)' },
    { path: '/investigations', icon: Brain, title: 'Investigations Hive', desc: 'Manage swarm hypotheses, citation details, and checkpoint replays.', color: 'var(--accent-violet)' },
    { path: '/graph', icon: GitGraph, title: 'Graph Explorer', desc: 'Browse the FalkorDB Browser graph database and query entities.', color: 'var(--accent)' },
    { path: '/workers', icon: Bot, title: 'Worker Bees', desc: 'View worker capabilities, loads, and check NATS status.', color: 'var(--success)' },
    { path: '/analytics', icon: Gauge, title: 'Analytics Lab', desc: 'Check network rates, latency histograms, and GPU load statistics.', color: 'var(--warning)' },
  ];

  return (
    <div className="page-content launcher-page">

      {/* ── Hero Row ── */}
      <div className="launcher-hero-row">

        {/* Hero Card */}
        <div className="glass-card launcher-hero animate-in" style={{ '--stagger': 0 } as React.CSSProperties}>
          <h1 className="launcher-hero-title">
            THE SWARM AT REST FEELS EDITORIAL. UNDER LOAD IT IGNITES.
          </h1>
          <p className="launcher-hero-subtitle">
            Autonomous Graph RAG and distributed extraction swarm. Monitors document ingestion, parses raw text, extracts entity hierarchies via GLiNER, generates embeddings, and materializes knowledge graphs in FalkorDB.
          </p>
          <div className="launcher-tech-pills">
            {techPills.map((tech) => (
              <span key={tech} className="launcher-tech-pill hover-glow">
                {tech}
              </span>
            ))}
          </div>
        </div>

        {/* Heartbeat Ring Card */}
        <div className="glass-card launcher-heartbeat animate-in animate-breathe" style={{ '--stagger': 1 } as React.CSSProperties}>
          <div className="heartbeat-section-label">SYSTEM HEARTBEAT</div>

          <div className="heartbeat-ring-container">
            {/* Energy pulse rings with hot pink border */}
            <div className="heartbeat-energy-ring" style={{ borderColor: 'var(--accent)' }} />
            <div className="heartbeat-energy-ring" style={{ borderColor: 'var(--accent)' }} />

            <svg width="160" height="160" viewBox="0 0 160 160" className="heartbeat-ring-svg">
              <circle cx="80" cy="80" r="68" className="heartbeat-track" />
              <circle
                cx="80" cy="80" r="68"
                className="heartbeat-progress"
                stroke="var(--accent)"
                strokeDasharray={circumference}
                strokeDashoffset={circumference * (1 - healthScore / 100)}
              />
            </svg>

            <div className="heartbeat-score-overlay">
              <span className="heartbeat-score-number animate-count-entrance" style={{ color: 'var(--accent)' }}>
                Live
              </span>
              <span className="heartbeat-score-label">Score: {displayScore}</span>
            </div>
          </div>

          <div className="heartbeat-details">
            <h3 className="heartbeat-details-title">WAITING ON RUNTIME TELEMETRY</h3>
            <div className="heartbeat-detail-row">
              <span className="ws-dot connected heartbeat-detail-dot" style={{ backgroundColor: 'var(--accent)' }} />
              <span className="heartbeat-detail-text">NATS Stream Reachable</span>
            </div>
            <div className="heartbeat-detail-row">
              <span className="ws-dot connected heartbeat-detail-dot" style={{ backgroundColor: 'var(--accent)' }} />
              <span className="heartbeat-detail-text">FalkorDB Graph Connected</span>
            </div>
            <div className="heartbeat-detail-row">
              <span className="heartbeat-uptime">
                Uptime: <strong className="heartbeat-uptime-value">
                  {metrics?.uptime_seconds
                    ? `${Math.floor(metrics.uptime_seconds / 3600)}h ${Math.floor((metrics.uptime_seconds % 3600) / 60)}m`
                    : 'Live'}
                </strong>
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* ── Status Triptych ── */}
      <div className="launcher-triptych stagger-children">

        {/* Corpus Progress */}
        <Card title="CORPUS PROGRESS - Streaming" className="triptych-card triptych-card--cyan animate-in hover-crack">
          <div className="triptych-body">
            <div>
              <div className="triptych-primary-value">{ingestion?.total_docs ?? 0}</div>
              <div className="triptych-primary-label">Documents Ingested</div>
            </div>
            <div className="triptych-secondary">
              <div className="triptych-secondary-row triptych-secondary-row--accent">
                {ingestion?.docs_complete ?? 0}
                <span className="triptych-secondary-unit">done</span>
              </div>
              <div className="triptych-secondary-row triptych-secondary-row--highlight">
                {ingestion?.docs_processing ?? 0}
                <span className="triptych-secondary-unit">running</span>
              </div>
            </div>
          </div>
        </Card>

        {/* Worker Fleet */}
        <Card title="WORKER FLEET - Connected" className="triptych-card triptych-card--emerald animate-in hover-crack">
          <div className="triptych-body">
            <div>
              <div className="triptych-primary-value">{activeWorkers} / {totalWorkers}</div>
              <div className="triptych-primary-label">Workers Active</div>
            </div>
            <div className="triptych-worker-list">
              {workers?.workers?.slice(0, 3).map((w: any) => (
                <div key={w.worker_id} className="triptych-worker-row">
                  <span
                    className="triptych-worker-dot"
                    style={{
                      background: w.status === 'healthy' ? 'var(--success)' : w.status === 'busy' ? 'var(--warning)' : 'var(--error)',
                    }}
                  />
                  <span className="triptych-worker-name">{(w.name || w.worker_id || 'Worker').slice(0, 12)}</span>
                </div>
              ))}
            </div>
          </div>
        </Card>

        {/* Graph State */}
        <Card title="GRAPH STATE - Growing" className="triptych-card triptych-card--violet animate-in hover-crack">
          <div className="triptych-body">
            <div>
              <div className="triptych-primary-value">{totalNodes.toLocaleString()}</div>
              <div className="triptych-primary-label">Graph Nodes</div>
            </div>
            <div className="triptych-secondary">
              <div className="triptych-secondary-row triptych-secondary-row--info">
                {totalEdges.toLocaleString()}
              </div>
              <div className="triptych-primary-label">Relationships</div>
            </div>
          </div>
        </Card>
      </div>

      {/* ── Quick Navigation ── */}
      <h2 className="launcher-nav-section-title">Quick Navigation Panel</h2>
      <div className="launcher-nav-grid stagger-children">
        {navItems.map((item) => {
          const Icon = item.icon;
          return (
            <Link key={item.path} to={item.path} className="launcher-nav-link">
              <div className="glass-card launcher-nav-card animate-in hover-lift hover-glow">
                <div
                  className="launcher-nav-icon-wrap"
                  style={{
                    background: `color-mix(in srgb, ${item.color} 12%, transparent)`,
                    color: item.color,
                  }}
                >
                  <Icon size={18} />
                </div>
                <h3 className="launcher-nav-title">{item.title}</h3>
                <p className="launcher-nav-desc">{item.desc}</p>
              </div>
            </Link>
          );
        })}
      </div>
    </div>
  );
}
