import type { ReactNode } from 'react';

interface GridSectionProps {
  title: string;
  children: ReactNode;
  className?: string;
}

export function GridSection({ title, children, className }: GridSectionProps) {
  return (
    <section className={`grid-section ${className || ''}`}>
      <h3 className="section-header">{title}</h3>
      <div className="dashboard-grid">{children}</div>
    </section>
  );
}

export function GridLayout({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={`dashboard-grid ${className || ''}`}>{children}</div>;
}
