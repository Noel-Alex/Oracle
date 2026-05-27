interface StatusBadgeProps {
  text: string;
  variant: 'healthy' | 'warning' | 'error' | 'info' | 'ok';
  dot?: boolean;
}

export function StatusBadge({ text, variant, dot = true }: StatusBadgeProps) {
  return (
    <span className={`status-badge status-badge--${variant}`}>
      {dot && <span className="status-dot" />}{text}
    </span>
  );
}
