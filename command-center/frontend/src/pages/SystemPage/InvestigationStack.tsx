import { Card } from '../../components/layout/Card';
import { StatusBadge } from '../../components/data-display/StatusBadge';

const JOBS = [
  { id:'INV-001', title:'Memory spike analysis on node-07', priority:'high' as const, status:'running', agent:'debugger-v2', time:'03:45' },
  { id:'INV-002', title:'GPU temperature correlation', priority:'medium' as const, status:'pending', agent:'monitor-v1', time:'03:30' },
  { id:'INV-003', title:'Disk I/O anomaly', priority:'low' as const, status:'complete', agent:'debugger-v2', time:'02:15' },
];

function pri(p: string): string { return p==='high'?'Error':p==='medium'?'Warning':'Info'; }
function pv(p: string): 'error'|'warning'|'info' { return p==='high'?'error':p==='medium'?'warning':'info'; }
function sv(s: string): 'info'|'ok' { return s==='running'?'info':'ok'; }

export function InvestigationStack() {
  return (
    <Card title="Investigations" action={<button className="card-action">View All</button>}>
      <div style={{display:'flex',flexDirection:'column',gap:'8px'}}>
        {JOBS.map(j => (
          <div key={j.id} className="investigation-card">
            <span className={`inv-priority inv-priority--${j.priority}`} />
            <div className="inv-info">
              <div className="inv-title">{j.title}</div>
              <div className="inv-subtitle">{j.agent} | {j.time}</div>
            </div>
            <StatusBadge text={j.status} variant={sv(j.status)} />
            <StatusBadge text={pri(j.priority)} variant={pv(j.priority)} />
          </div>
        ))}
      </div>
    </Card>
  );
}
