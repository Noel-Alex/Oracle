import { Card } from '../../components/layout/Card';
import { StatusBadge } from '../../components/data-display/StatusBadge';

const MODELS = [
  { name:'llama-3.1-8b', ver:'v2.1', st:'ready' as const, mem:16384, req:42350, lat:45 },
  { name:'llama-3.1-70b', ver:'v1.0', st:'ready' as const, mem:49152, req:18920, lat:120 },
  { name:'mistral-7b', ver:'v0.3', st:'loading' as const, mem:0, req:0, lat:0 },
  { name:'embedding-v3', ver:'v1.2', st:'ready' as const, mem:4096, req:158900, lat:12 },
];

function sv(s: string): 'healthy'|'info' { return s==='ready'?'healthy':'info'; }

export function ModelStatusTable() {
  return (
    <Card title="Model Status">
      <table className="model-table">
        <thead><tr><th>Model</th><th>Status</th><th>Memory</th><th>Requests</th><th>Latency</th></tr></thead>
        <tbody>
          {MODELS.map(m => (
            <tr key={m.name}>
              <td className="model-name">{m.name}</td>
              <td><StatusBadge text={m.st} variant={sv(m.st)} /></td>
              <td>{m.mem > 0 ? `${(m.mem/1024).toFixed(1)}GB` : 'Loading...'}</td>
              <td>{m.req.toLocaleString()}</td>
              <td>{m.lat > 0 ? `${m.lat}ms` : '--'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}
