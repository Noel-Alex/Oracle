import { useState, useEffect } from 'react';
import { Card } from '../../components/layout/Card';
import { StatusBadge } from '../../components/data-display/StatusBadge';
import { fetchModels } from '../../api/models';
import type { ModelInfo } from '../../types/models';

function sv(s: string): 'healthy' | 'info' | 'error' {
  if (s === 'ready' || s === 'loaded') return 'healthy';
  if (s === 'loading' || s === 'unloading') return 'info';
  return 'error';
}

export function ModelStatusTable() {
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetchModels().then(data => {
      setModels(data);
      setLoading(false);
    }).catch(() => setLoading(false));

    const iv = setInterval(() => {
      fetchModels().then(data => {
        if (data.length > 0) setModels(data);
      });
    }, 10000);
    return () => clearInterval(iv);
  }, []);

  if (loading && models.length === 0) {
    return (
      <Card title="Model Status">
        <p style={{ color: 'var(--text-muted)', fontSize: '0.8125rem' }}>Loading models...</p>
      </Card>
    );
  }

  if (models.length === 0) {
    return (
      <Card title="Model Status">
        <p style={{ color: 'var(--text-muted)', fontSize: '0.8125rem' }}>No models registered</p>
      </Card>
    );
  }

  return (
    <Card title="Model Status">
      <table className="model-table">
        <thead>
          <tr>
            <th>Model</th>
            <th>Status</th>
            <th>Memory</th>
            <th>Requests</th>
            <th>Latency</th>
          </tr>
        </thead>
        <tbody>
          {models.map(m => (
            <tr key={m.name}>
              <td className="model-name">{m.name}</td>
              <td><StatusBadge text={m.status} variant={sv(m.status)} /></td>
              <td>{m.memory_mb > 0 ? `${(m.memory_mb / 1024).toFixed(1)}GB` : m.max_memory_mb ? `${(m.max_memory_mb / 1024).toFixed(1)}GB` : '--'}</td>
              <td>{m.requests_handled?.toLocaleString() ?? '--'}</td>
              <td>{m.avg_latency_ms ? `${m.avg_latency_ms}ms` : '--'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}
