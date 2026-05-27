import type { Health } from '../../types/system';

interface SystemPulseProps {
  health: Health;
  label?: string;
  timestamp?: string;
}

export function SystemPulse({ health, label = 'System Health', timestamp }: SystemPulseProps) {
  const cls = health === 'critical' ? 'critical' : health === 'warning' ? 'warning' : 'healthy';

  return (
    <div className="system-pulse-container">
      <div className={`system-pulse-orb system-pulse-orb--${cls}`}>
        <div className={`system-pulse-core system-pulse-core--${cls}`} />
      </div>
      <div className="system-pulse-label">{label}</div>
      <div className="system-pulse-status">
        {health.toUpperCase()}{timestamp ? ` | ${new Date(timestamp).toLocaleTimeString()}` : ''}
      </div>
    </div>
  );
}
