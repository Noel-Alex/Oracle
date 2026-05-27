import { Card } from '../../components/layout/Card';
import { Sparkline } from '../../components/data-display/Sparkline';
import { useSystemStore } from '../../store/system-store';

function tempCls(t: number): string { return t > 80 ? 'gpu-temp-badge--hot' : t > 65 ? 'gpu-temp-badge--warm' : 'gpu-temp-badge--normal'; }

function fmtB(bytes: number): string {
  const mb = bytes / (1024 * 1024);
  if (mb >= 1024) return `${(mb / 1024).toFixed(1)}GB`;
  return `${Math.round(mb)}MB`;
}

export function GPUCards() {
  const { metrics } = useSystemStore();
  if (!metrics || metrics.gpus.length === 0) {
    return (
      <Card title="GPUs" className="col-span-2">
        <p style={{color:'var(--text-muted)',fontSize:'0.8125rem'}}>{metrics ? 'No GPU detected' : 'Waiting for metrics...'}</p>
      </Card>
    );
  }
  return (
    <Card title="GPUs" className="col-span-2">
      <div style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(220px,1fr))',gap:'16px'}}>
        {metrics.gpus.map(gpu => {
          const vp = gpu.memory_percent;
          const vc = 'var(--accent-blue)';
          return (
            <div key={gpu.index} className="gpu-card">
              <div className="gpu-card-header">
                <span className="gpu-card-name">{gpu.name}</span>
                <span className={`gpu-temp-badge ${tempCls(gpu.temperature_c)}`}>{gpu.temperature_c}C</span>
              </div>
              <div style={{display:'flex',alignItems:'center',gap:'12px'}}>
                <div style={{flex:1}}>
                  <div className="gpu-vram-bar"><div className="gpu-vram-fill" style={{width:`${vp}%`,background:vc}} /></div>
                  <div className="gpu-vram-info"><span>VRAM</span><span>{vp.toFixed(0)}%</span></div>
                </div>
                <Sparkline data={Array.from({length:8},() => vp*(0.9+Math.random()*0.2))} color="accent" width={48} height={16} />
              </div>
              <div style={{display:'grid',gridTemplateColumns:'1fr 1fr 1fr',gap:'8px',fontSize:'0.6875rem',fontFamily:'var(--mono)',color:'var(--text-muted)',textAlign:'center'}}>
                <div><div style={{color:'var(--text-secondary)'}}>{gpu.utilization_gpu.toFixed(0)}%</div><div>GPU</div></div>
                <div><div style={{color:'var(--text-secondary)'}}>{gpu.power_watts ? `${gpu.power_watts.toFixed(0)}W` : '--'}</div><div>Power</div></div>
                <div><div style={{color:'var(--text-secondary)'}}>{gpu.fan_speed_percent.toFixed(0)}%</div><div>Fan</div></div>
              </div>
              <div style={{fontSize:'0.625rem',color:'var(--text-muted)',fontFamily:'var(--mono)'}}>
                {fmtB(gpu.memory_used)} / {fmtB(gpu.memory_total)}
              </div>
            </div>
          );
        })}
      </div>
    </Card>
  );
}
