import { useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { Card } from '../../components/layout/Card';
import { StatusBadge } from '../../components/data-display/StatusBadge';
import { investigationStore } from '../../store/investigation-store';

function sv(s: string): 'info' | 'ok' | 'healthy' | 'error' {
  if (s === 'running' || s === 'researching' || s === 'synthesizing') return 'info';
  if (s === 'completed') return 'healthy';
  if (s === 'failed' || s === 'cancelled') return 'error';
  return 'ok';
}

export function InvestigationStack() {
  const navigate = useNavigate();
  const { investigations, invListLoading, fetchList } = investigationStore();

  useEffect(() => {
    fetchList();
  }, [fetchList]);

  const top = investigations.slice(0, 5);

  return (
    <Card
      title="Investigations"
      action={
        <button className="card-action" onClick={() => navigate('/investigations')}>
          View All
        </button>
      }
    >
      {invListLoading && investigations.length === 0 ? (
        <p style={{ color: 'var(--text-muted)', fontSize: '0.8125rem', padding: 'var(--space-2)' }}>
          Loading investigations...
        </p>
      ) : top.length === 0 ? (
        <p style={{ color: 'var(--text-muted)', fontSize: '0.8125rem', padding: 'var(--space-2)' }}>
          No investigations yet
        </p>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          {top.map(j => (
            <div key={j.id} className="investigation-card">
              <span className="inv-priority inv-priority--low" />
              <div className="inv-info">
                <div className="inv-title">{j.name}</div>
                <div className="inv-subtitle">{j.agent_count ?? 0} agents</div>
              </div>
              <StatusBadge text={j.status} variant={sv(j.status)} />
              <StatusBadge text="Info" variant="info" />
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}
