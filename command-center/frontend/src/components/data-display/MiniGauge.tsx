interface MiniGaugeProps {
  value: number;
  label: string;
  max?: number;
  color?: string;
  size?: number;
  strokeWidth?: number;
}

function gaugeColor(value: number, color?: string): string {
  if (color) return color;
  if (value >= 90) return '#fb7185';
  if (value >= 70) return '#fbbf24';
  return '#34d399';
}

export function MiniGauge({ value, label, max = 100, color, size = 60, strokeWidth = 5 }: MiniGaugeProps) {
  const radius = (size - strokeWidth * 2) / 2;
  const circ = 2 * Math.PI * radius;
  const pct = Math.min(value / max, 1);
  const offset = circ * (1 - pct);
  const usedColor = gaugeColor(value, color);

  return (
    <div className="mini-gauge">
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`}>
        <circle cx={size/2} cy={size/2} r={radius} fill="none" stroke="#2a2a3d" strokeWidth={strokeWidth} />
        <circle cx={size/2} cy={size/2} r={radius} fill="none" stroke={usedColor} strokeWidth={strokeWidth}
          strokeDasharray={circ} strokeDashoffset={offset} strokeLinecap="round"
          transform={`rotate(-90 ${size/2} ${size/2})`}
          style={{ transition: 'stroke-dashoffset 0.5s ease' }} />
        <text x={size/2} y={size/2} textAnchor="middle" dominantBaseline="central"
          fill="#e8e8f0" fontSize={size > 50 ? 12 : 10} fontWeight="600" fontFamily="JetBrains Mono, monospace">
          {Math.round(pct * max)}
        </text>
      </svg>
      <span className="mini-gauge-label">{label}</span>
    </div>
  );
}
