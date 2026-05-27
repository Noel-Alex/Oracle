import { Card } from '../../components/layout/Card';
import { AlertTicker } from '../../components/data-display/AlertTicker';
import { useSystemStore } from '../../store/system-store';

export function AlertTickerPanel() {
  const { alerts, metrics } = useSystemStore();
  return (
    <Card title="Alert Feed" className="col-span-full">
      {alerts.length > 0
        ? <AlertTicker alerts={alerts.slice(0, 20)} />
        : <p style={{color:'var(--text-muted)',fontSize:'0.75rem'}}>No alerts {metrics ? '' : '(waiting for connection...)'}</p>
      }
    </Card>
  );
}
