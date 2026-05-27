import type { ReactNode } from 'react';

interface EP {
  icon?: ReactNode;
  title: string;
  desc: string;
}

export function EmptyState({ title, desc }: EP) {
  return (
    <div className="empty-state">
      <h3 className="empty-state-title">{title}</h3>
      <p className="empty-state-desc">{desc}</p>
    </div>
  );
}
