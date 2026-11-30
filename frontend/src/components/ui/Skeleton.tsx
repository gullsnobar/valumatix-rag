const widths = ['100%', '82%', '64%', '90%']

export function SkeletonLine({ width = '100%' }: { width?: string }) {
  return <span className="skeleton-line" style={{ width }} aria-hidden="true" />
}

/** Placeholder lines for content that is loading. */
export function Skeleton({ lines = 3, label = 'Loading' }: { lines?: number; label?: string }) {
  return (
    <div className="skeleton-stack" role="status" aria-label={label}>
      {Array.from({ length: lines }, (_, index) => <SkeletonLine key={index} width={widths[index % widths.length]} />)}
    </div>
  )
}
