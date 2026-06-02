import { useRef } from 'react';
import { Card } from '../../components/layout/Card';
import { MiniGauge } from '../../components/data-display/MiniGauge';
import { Sparkline } from '../../components/data-display/Sparkline';
import { useSystemStore } from '../../store/system-store';

const HIST_LEN = 12;

function fmtB(b: number): string {
  if (b >= 1e12) return `${(b / 1e12).toFixed(1)}TB`;
  if (b >= 1e9) return `${(b / 1e9).toFixed(1)}GB`;
  if (b >= 1e6) return `${(b / 1e6).toFixed(1)}MB`;
  return `${b}B`;
}

function fmtSpeed(bps: number): string {
  if (bps >= 1e6) return `${(bps / 1e6).toFixed(1)}MB/s`;
  if (bps >= 1e3) return `${(bps / 1e3).toFixed(1)}KB/s`;
  return `${bps.toFixed(0)}B/s`;
}

/** Push a value onto a capped history buffer. Returns new array. */
function pushHist(hist: number[], val: number): number[] {
  const next = [...hist, val];
  return next.length > HIST_LEN ? next.slice(next.length - HIST_LEN) : next;
}

export function ResourceGauges() {
  const { metrics } = useSystemStore();
  const netInHist = useRef<number[]>([]);
  const netOutHist = useRef<number[]>([]);

  if (!metrics) {
    return (
      <Card title="Resources" className="col-span-full">
        <p style={{ color: 'var(--text-muted)', fontSize: '0.8125rem' }}>Waiting for metrics...</p>
      </Card>
    );
  }

  const { cpu, memory, network } = metrics;
  const disk = metrics.disks[0];

  // Track real history — push current value, keep last HIST_LEN points
  netInHist.current = pushHist(netInHist.current, network.recv_rate_bytes_per_sec);
  netOutHist.current = pushHist(netOutHist.current, network.send_rate_bytes_per_sec);

  // Only render sparkline when we have history
  const showNetInSpark = netInHist.current.length >= 2;
  const showNetOutSpark = netOutHist.current.length >= 2;

  return (
    <Card title="Resources" className="col-span-full">
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '24px', alignItems: 'center', justifyContent: 'center' }}>
        <MiniGauge value={cpu.percent} label={`CPU ${cpu.cpu_count}c`} />
        <MiniGauge value={memory.percent} label="RAM" />
        <MiniGauge value={memory.swap_percent} label="Swap" color="#22d3ee" />
        {disk && <MiniGauge value={disk.percent} label={`Disk ${disk.mountpoint}`} />}

        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '4px' }}>
          {showNetInSpark ? (
            <Sparkline data={netInHist.current} color="accent" width={48} height={16} />
          ) : (
            <div style={{ width: 48, height: 16 }} />
          )}
          <span style={{ fontSize: '0.625rem', color: 'var(--text-muted)', fontFamily: 'var(--mono)' }}>NET IN</span>
          <span style={{ fontSize: '0.6875rem', color: 'var(--text-primary)', fontFamily: 'var(--mono)' }}>
            {fmtSpeed(network.recv_rate_bytes_per_sec)}
          </span>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '4px' }}>
          {showNetOutSpark ? (
            <Sparkline data={netOutHist.current} color="success" width={48} height={16} />
          ) : (
            <div style={{ width: 48, height: 16 }} />
          )}
          <span style={{ fontSize: '0.625rem', color: 'var(--text-muted)', fontFamily: 'var(--mono)' }}>NET OUT</span>
          <span style={{ fontSize: '0.6875rem', color: 'var(--text-primary)', fontFamily: 'var(--mono)' }}>
            {fmtSpeed(network.send_rate_bytes_per_sec)}
          </span>
        </div>
      </div>

      <div style={{ marginTop: '16px', display: 'flex', gap: '12px', justifyContent: 'center', flexWrap: 'wrap', fontSize: '0.6875rem', fontFamily: 'var(--mono)', color: 'var(--text-muted)' }}>
        <span>Load: {cpu.load_avg_1} {cpu.load_avg_5} {cpu.load_avg_15}</span>
        <span>RAM: {fmtB(memory.available)} free</span>
        {disk && <span>DISK: {fmtB(disk.free)} free</span>}
      </div>
    </Card>
  );
}
