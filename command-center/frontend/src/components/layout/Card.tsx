import type { ReactNode } from 'react';

type CardVariant = 'default' | 'glass' | 'flat';

interface CardProps {
  title?: string;
  action?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  className?: string;
  variant?: CardVariant;
  accentBar?: boolean;
  accentColor?: string;
}

const variantClass: Record<CardVariant, string> = {
  default: '',
  glass: 'card-glass',
  flat: 'card-flat',
};

export function Card({
  title,
  action,
  children,
  footer,
  className = '',
  variant = 'default',
  accentBar = false,
  accentColor,
}: CardProps) {
  const hasHeader = !!(title || action);
  const classes = [
    'card',
    variantClass[variant],
    accentBar ? 'card-accent-bar' : '',
    className,
  ]
    .filter(Boolean)
    .join(' ');

  const style = accentBar && accentColor
    ? { '--accent-bar-color': accentColor } as React.CSSProperties
    : undefined;

  return (
    <div className={classes} style={style}>
      {hasHeader && (
        <div className="card-header">
          {title && <span className="card-title">{title}</span>}
          {action && <div className="card-actions">{action}</div>}
        </div>
      )}
      <div className="card-body">{children}</div>
      {footer && <div className="card-footer">{footer}</div>}
    </div>
  );
}
