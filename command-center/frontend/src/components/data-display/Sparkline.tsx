interface SparklineProps {
  data: number[];
  color?: 'accent' | 'success' | 'warning' | 'error';
  width?: number;
  height?: number;
}

export function Sparkline({ data, color = 'accent', width = 48, height = 16 }: SparklineProps) {
  if (data.length < 2) return null;

  const min = Math.min(...data);
  const max = Math.max(...data);
  const range = max - min || 1;
  const points = data.map((v, i) => {
    const x = (i / (data.length - 1)) * width;
    const y = height - ((v - min) / range) * (height - 2) - 1;
    return `${x},${y}`;
  });

  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} className={`sparkline sparkline--${color}`}>
      <path d={`M ${points.join(' L ')}`} />
    </svg>
  );
}
