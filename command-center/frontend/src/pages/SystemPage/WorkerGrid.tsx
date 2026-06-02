import { Card } from '../../components/layout/Card';
import { useNavigate } from 'react-router-dom';
import { useState, useEffect } from 'react';
import { fetchWorkersOverview, getWorkersWsUrl } from '../../api/workers';
import { useWebSocket } from '../../hooks/useWebSocket';
import { WorkerDetailModal } from '../../components/data-display/WorkerDetailModal';
import type { WorkerSnapshot, WorkerInfo } from '../../types/workers';

export function WorkerGrid() {
  const navigate = useNavigate();
  const [data, setData] = useState<WorkerSnapshot | null>(null);
  const [selectedWorker, setSelectedWorker] = useState<WorkerInfo | null>(null);

  useEffect(() => {
    fetchWorkersOverview().then(d => {
      if (d) setData(d);
    });
  }, []);

  const wsUrl = getWorkersWsUrl();
  useWebSocket({
    url: wsUrl,
    onMessage: (msg) => {
      if (msg && typeof msg === 'object') {
        setData(msg as WorkerSnapshot);
      }
    },
  });

  const workers = data?.workers || [];

  function getStatusClass(status: string): string {
    switch (status) {
      case 'busy': return 'busy';
      case 'dead': case 'stopped': return 'error';
      case 'idle': case 'running': return 'healthy';
      default: return 'idle';
    }
  }

  return (
    <Card
      title="Workers"
      action={
        <button className="card-action" onClick={() => navigate('/workers')}>
          {workers.length}
        </button>
      }
    >
      {workers.length === 0 ? (
        <div style={{ color: 'var(--text-muted)', fontSize: '0.8125rem', padding: 'var(--space-2)' }}>
          No active workers connected
        </div>
      ) : (
        <div className="worker-grid">
          {workers.map((w) => (
            <div
              key={w.worker_id}
              className={`worker-dot worker-dot--${getStatusClass(w.status)}`}
              data-name={`${w.worker_id} (${w.role})`}
              style={{ cursor: 'pointer' }}
              onClick={() => setSelectedWorker(w)}
            />
          ))}
        </div>
      )}

      {selectedWorker && (
        <WorkerDetailModal
          worker={workers.find(w => w.worker_id === selectedWorker.worker_id) || selectedWorker}
          onClose={() => setSelectedWorker(null)}
        />
      )}
    </Card>
  );
}
