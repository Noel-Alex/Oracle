import { useMemo } from 'react';

interface Alert {
  message: string;
  level: 'info' | 'warning' | 'error';
  timestamp: string;
}

interface ATProps {
  alerts: Alert[];
}

export function AlertTicker({ alerts }: ATProps) {
  const display = useMemo(() => {
    if (alerts.length === 0) return [];
    const icon = (l: string) => l === 'error' ? 'X' : l === 'warning' ? '!' : 'i';
    return [...alerts, ...alerts].map((a, i) => ({ ...a, icon: icon(a.level), key: `${a.timestamp}-${i}` }));
  }, [alerts]);

  if (alerts.length === 0) return null;

  return (
    <div className="alert-ticker">
      <div className="alert-ticker-track">
        {display.map(a => (
          <span key={a.key} className={`alert-ticker-item alert--${a.level}`}>
            {a.icon} {a.message}
          </span>
        ))}
      </div>
    </div>
  );
}
