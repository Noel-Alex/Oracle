export function LoadingSkeleton({ lines = 3 }: { lines?: number }) {
  return (
    <div className="loading-skeleton">
      <div className="skeleton-line skeleton-line--sm" />
      {Array.from({ length: lines }, (_, i) => (
        <div key={i} className={`skeleton-line ${i === lines - 1 ? 'skeleton-line--md' : 'skeleton-line--full'}`} />
      ))}
    </div>
  );
}
