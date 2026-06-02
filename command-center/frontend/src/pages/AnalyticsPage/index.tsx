import { useEffect, useState, useMemo } from 'react';
import { LineChart, Server, Zap, BarChart3, AlertCircle, ArrowUpRight, ArrowDownRight } from 'lucide-react';
import { Card } from '../../components/layout/Card';
import { fetchAnalytics } from '../../api/models';
import type { AnalyticsSummary, AnalyticsTimeSeriesPoint } from '../../types/models';
import './styles.css';

/* ---- mini SVG area chart ---- */
interface AreaChartProps {
  data: AnalyticsTimeSeriesPoint[];
  width?: number;
  height?: number;
  color?: string;
  label: string;
  valueSuffix?: string;
  format?: (v: number) => string;
}

function AreaChart({ data, width = 280, height = 60, color = 'var(--accent)', label, valueSuffix = '', format }: AreaChartProps) {
  if (!data.length) return null;
  const values = data.map(d => d.value);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = max - min || 1;
  const stepX = width / (data.length - 1 || 1);

  const points = values.map((v, i) => `${i * stepX},${height - ((v - min) / range) * (height - 8) - 4}`).join(' ');
  const areaPath = `0,${height} ${points} ${width},${height}`;
  const gradientId = `area-${label.replace(/[^a-zA-Z]/g, '')}`;

  const current = values[values.length - 1];
  const avg = values.reduce((a, b) => a + b, 0) / values.length;
  const pctChange = avg > 0 ? ((current - avg) / avg) * 100 : 0;

  const fmt = format ?? ((v: number) => v.toFixed(1));

  return (
    <div className="areachart-wrapper">
      <div className="areachart-header">
        <span className="areachart-label">{label}</span>
        <span className="areachart-value">
          {fmt(current)}{valueSuffix}
          <span className="areachart-pct" style={{ color: pctChange >= 0 ? 'var(--success)' : 'var(--error)' }}>
            {pctChange >= 0 ? <ArrowUpRight size={10} style={{ display: 'inline', verticalAlign: 'middle' }} /> : <ArrowDownRight size={10} style={{ display: 'inline', verticalAlign: 'middle' }} />}
            {Math.abs(pctChange).toFixed(1)}%
          </span>
        </span>
      </div>
      <svg className="areachart-svg" viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none">
        <defs>
          <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={color} stopOpacity="0.3" />
            <stop offset="100%" stopColor={color} stopOpacity="0" />
          </linearGradient>
        </defs>
        <polygon points={areaPath} fill={`url(#${gradientId})`} />
        <polyline points={points} fill="none" stroke={color} strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
      </svg>
    </div>
  );
}

/* ---- large multi-metric chart ---- */
interface MultiLineChartProps {
  series: Array<{ data: AnalyticsTimeSeriesPoint[]; color: string; label: string }>;
  width?: number;
  height?: number;
  title: string;
}

function MultiLineChart({ series, width = 600, height = 200, title }: MultiLineChartProps) {
  const padding = { top: 24, right: 8, bottom: 8, left: 8 };
  const innerW = width - padding.left - padding.right;
  const innerH = height - padding.top - padding.bottom;

  type Pt = { x: number; y: number; v: number };
  const allValues = series.flatMap(s => s.data.map(d => d.value));
  const min = Math.min(...allValues);
  const max = Math.max(...allValues);
  const range = max - min || 1;
  const maxPoints = series[0]?.data.length ?? 0;
  const stepX = innerW / (maxPoints - 1 || 1);

  const toPath = (pts: Pt[]) => pts.length === 0 ? '' : pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');
  const toArea = (pts: Pt[]) => {
    if (pts.length === 0) return '';
    return `M${pts[0].x.toFixed(1)},${innerH} ${pts.map(p => `L${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ')} L${pts[pts.length - 1].x.toFixed(1)},${innerH}Z`;
  };

  const lines = series.map(s => {
    const pts: Pt[] = s.data.map((d, i) => ({
      x: padding.left + i * stepX,
      y: padding.top + innerH - ((d.value - min) / range) * innerH,
      v: d.value,
    }));
    return { ...s, pts, path: toPath(pts), area: toArea(pts) };
  });

  return (
    <Card title={title}>
      <svg className="multichart-svg" viewBox={`0 0 ${width} ${height}`}>
        <defs>
          {lines.map((l, i) => (
            <linearGradient key={i} id={`multi-area-${i}`} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={l.color} stopOpacity="0.15" />
              <stop offset="100%" stopColor={l.color} stopOpacity="0" />
            </linearGradient>
          ))}
        </defs>
        {lines.map((l, i) => (
          <g key={i}>
            <path d={l.area} fill={`url(#multi-area-${i})`} />
            <path d={l.path} fill="none" stroke={l.color} strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
          </g>
        ))}
      </svg>
      <div className="multichart-legend">
        {lines.map((l, i) => (
          <div key={i} className="multichart-legend-item">
            <div className="multichart-legend-line" style={{ background: l.color }} />
            {l.label}
          </div>
        ))}
      </div>
    </Card>
  );
}

export function AnalyticsPage() {
  const [data, setData] = useState<AnalyticsSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [timeWindow, setTimeWindow] = useState<'1h' | '6h' | '24h'>('6h');

  useEffect(() => {
    let cancelled = false;
    const load = () => {
      fetchAnalytics()
        .then(d => { if (!cancelled) { setData(d); setLoading(false); setError(null); } })
        .catch(() => { if (!cancelled) { setLoading(false); setError('Failed to fetch analytics. Retrying...'); } });
    };
    load();
    const iv = setInterval(load, 5000);
    return () => { cancelled = true; clearInterval(iv); };
  }, []);

  const windowed = useMemo(() => {
    if (!data) return null;
    const now = Date.now();
    const windows: Record<string, number> = { '1h': 3_600_000, '6h': 21_600_000, '24h': 86_400_000 };
    const cutoff = now - (windows[timeWindow] ?? 21_600_000);
    const filter = (arr: AnalyticsTimeSeriesPoint[]) =>
      arr.filter(p => new Date(p.timestamp).getTime() >= cutoff);
    return {
      cpu_usage: filter(data.cpu_usage),
      memory_usage: filter(data.memory_usage),
      gpu_usage: filter(data.gpu_usage),
      network_in: filter(data.network_in),
      network_out: filter(data.network_out),
      gpu_temperature: filter(data.gpu_temperature),
      alerts_count: data.alerts_count,
      uptime_hours: data.uptime_hours,
      peak_cpu: data.peak_cpu,
      peak_memory: data.peak_memory,
      peak_gpu: data.peak_gpu,
      avg_network_in_mbps: data.avg_network_in_mbps,
      avg_network_out_mbps: data.avg_network_out_mbps,
    };
  }, [data, timeWindow]);

  if (loading && !data) return (
    <div className="page-content" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', height: '50vh' }}>
      <BarChart3 size={32} style={{ color: 'var(--text-muted)' }} />
    </div>
  );

  // Error state — API unreachable
  if (error && !data) {
    return (
      <div className="page-content">
        <div className="analytics-header animate-in">
          <div className="analytics-header-left">
            <h1 className="analytics-title">Analytics</h1>
          </div>
        </div>
        <div className="analytics-collecting animate-in">
          <AlertCircle size={40} style={{ color: 'var(--error)' }} />
          <h2 className="analytics-collecting-title">Unable to Load Analytics</h2>
          <p className="analytics-collecting-msg">{error}</p>
        </div>
      </div>
    );
  }

  // Show collecting state when no real data has accumulated yet
  if (data?.collecting) {
    return (
      <div className="page-content">
        <div className="analytics-header animate-in">
          <div className="analytics-header-left">
            <h1 className="analytics-title">Analytics</h1>
          </div>
        </div>
        <div className="analytics-collecting animate-in">
          <div className="analytics-collecting-pulse" />
          <BarChart3 size={40} style={{ color: 'var(--text-muted)', opacity: 0.5 }} />
          <h2 className="analytics-collecting-title">Collecting System Metrics</h2>
          <p className="analytics-collecting-msg">
            {data.message ?? 'Charts will appear as data accumulates. This may take a few minutes.'}
          </p>
          <p className="analytics-collecting-uptime">
            System uptime: {data.uptime_hours?.toFixed(1) ?? '0'}h
          </p>
        </div>
      </div>
    );
  }

  // Edge case: data loaded but no time series arrays (shouldn't happen with valid API)
  if (!windowed || !windowed.cpu_usage.length) {
    return (
      <div className="page-content">
        <div className="analytics-header animate-in">
          <div className="analytics-header-left">
            <h1 className="analytics-title">Analytics</h1>
            <p className="analytics-subtitle">
              Uptime: {data?.uptime_hours?.toFixed(1) ?? '0'}h
            </p>
          </div>
          <div className="analytics-time-tabs">
            {(['1h', '6h', '24h'] as const).map(w => (
              <button
                key={w}
                className={`analytics-tab-btn ${timeWindow === w ? 'active' : ''}`}
                onClick={() => setTimeWindow(w)}
              >
                {w}
              </button>
            ))}
          </div>
        </div>
        <div className="analytics-collecting animate-in">
          <BarChart3 size={40} style={{ color: 'var(--text-muted)', opacity: 0.5 }} />
          <h2 className="analytics-collecting-title">No Data for Selected Window</h2>
          <p className="analytics-collecting-msg">
            No time-series data available for the {timeWindow} window. Try a wider range or wait for metrics to accumulate.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="page-content stagger-children">
      {/* Header */}
      <div className="analytics-header animate-in" style={{ '--stagger': 0 } as React.CSSProperties}>
        <div className="analytics-header-left">
          <h1 className="analytics-title">Analytics</h1>
          <p className="analytics-subtitle">
            Uptime: {windowed.uptime_hours}h · {windowed.alerts_count} alerts in period
          </p>
        </div>
        <div className="analytics-time-tabs">
          {(['1h', '6h', '24h'] as const).map(w => (
            <button
              key={w}
              className={`analytics-tab-btn ${timeWindow === w ? 'active' : ''}`}
              onClick={() => setTimeWindow(w)}
            >
              {w}
            </button>
          ))}
        </div>
      </div>

      {/* Quick stats row - precisely color-mapped as requested */}
      <div className="analytics-kpi-grid stagger-children">
        {[
          { icon: LineChart, label: 'Peak CPU', value: `${windowed.peak_cpu}%`, color: '#3b82f6' },
          { icon: Server, label: 'Peak Memory', value: `${windowed.peak_memory}%`, color: '#10b981' },
          { icon: Zap, label: 'Peak GPU', value: `${windowed.peak_gpu}%`, color: '#8b5cf6' },
          { icon: AlertCircle, label: 'Alerts', value: `${windowed.alerts_count}`, color: '#f59e0b' },
          { icon: ArrowUpRight, label: 'Avg Net In', value: `${windowed.avg_network_in_mbps} Mbps`, color: '#06b6d4' },
          { icon: ArrowDownRight, label: 'Avg Net Out', value: `${windowed.avg_network_out_mbps} Mbps`, color: '#f43f5e' },
        ].map(({ icon: Icon, label, value, color }, i) => (
          <div key={label} className="kpi-card animate-in hover-lift hover-crack" style={{ '--stagger': i } as React.CSSProperties}>
            <div className="kpi-content">
              <div className="kpi-icon-wrapper" style={{ background: `${color}15`, color }}>
                <Icon size={18} />
              </div>
              <div className="kpi-info">
                <div className="kpi-label">{label}</div>
                <div className="kpi-value">{value}</div>
              </div>
            </div>
          </div>
        ))}
      </div>

      {/* Area chart row */}
      <div className="chart-grid stagger-children">
        <div className="chart-card-col-2 animate-in" style={{ '--stagger': 2 } as React.CSSProperties}>
          <Card>
            <AreaChart data={windowed.cpu_usage} label="CPU Usage" valueSuffix="%" color="#3b82f6" format={(v) => v.toFixed(0)} width={580} height={60} />
          </Card>
        </div>
        <div className="chart-card-col-2 animate-in" style={{ '--stagger': 3 } as React.CSSProperties}>
          <Card>
            <AreaChart data={windowed.memory_usage} label="Memory Usage" valueSuffix="%" color="#10b981" format={(v) => v.toFixed(0)} width={580} height={60} />
          </Card>
        </div>
      </div>

      {/* GPU + network charts */}
      <div className="chart-grid stagger-children">
        <div className="chart-card-col-1 animate-in" style={{ '--stagger': 4 } as React.CSSProperties}>
          <Card>
            <AreaChart data={windowed.gpu_usage} label="GPU Utilization" valueSuffix="%" color="#8b5cf6" format={(v) => v.toFixed(0)} height={80} />
          </Card>
        </div>
        <div className="chart-card-col-1 animate-in" style={{ '--stagger': 5 } as React.CSSProperties}>
          <Card>
            <AreaChart data={windowed.gpu_temperature} label="GPU Temperature" valueSuffix="°C" color="#f43f5e" format={(v) => v.toFixed(0)} height={80} />
          </Card>
        </div>
        <div className="chart-card-col-1 animate-in" style={{ '--stagger': 6 } as React.CSSProperties}>
          <Card>
            <AreaChart data={windowed.network_in} label="Network In" valueSuffix=" Mbps" color="#06b6d4" height={80} />
          </Card>
        </div>
        <div className="chart-card-col-1 animate-in" style={{ '--stagger': 7 } as React.CSSProperties}>
          <Card>
            <AreaChart data={windowed.network_out} label="Network Out" valueSuffix=" Mbps" color="#06b6d4" height={80} />
          </Card>
        </div>
      </div>

      {/* Combined overlay chart */}
      <div className="animate-in" style={{ '--stagger': 8 } as React.CSSProperties}>
        <MultiLineChart
          title="Resource Utilization Overlay"
          series={[
            { data: windowed.cpu_usage, color: '#3b82f6', label: 'CPU' },
            { data: windowed.memory_usage, color: '#10b981', label: 'Memory' },
            { data: windowed.gpu_usage, color: '#8b5cf6', label: 'GPU' },
          ]}
          width={900}
          height={220}
        />
      </div>
    </div>
  );
}
