import type { ReactNode } from 'react';

interface CardProps {
  title?: string;
  action?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  className?: string;
}

export function Card({ title, action, children, footer, className = '' }: CardProps) {
  const hasHeader = !!(title || action);
  return (
    <div className={`card ${className}`}>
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
