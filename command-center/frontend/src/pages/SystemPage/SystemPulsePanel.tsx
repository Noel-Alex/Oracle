import { Card } from '../../components/layout/Card';
import { SystemPulse } from '../../components/data-display/SystemPulse';
import { useSystemStore } from '../../store/system-store';

export function SystemPulsePanel() {
  const { health, metrics } = useSystemStore();
  const ts = metrics?.timestamp;
  return (
    <Card title="System Pulse" className="col-span-2">
      <SystemPulse health={health} timestamp={ts} />
    </Card>
  );
}
