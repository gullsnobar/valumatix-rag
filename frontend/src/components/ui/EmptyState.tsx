import type { ReactNode } from 'react'

/** Explain an empty, failed, or not-yet-started view and offer the next step. */
export function EmptyState({ title, description, actions, tone = 'default', compact = false }: {
  title: string
  description?: ReactNode
  actions?: ReactNode
  tone?: 'default' | 'error'
  compact?: boolean
}) {
  const classes = ['empty-state', tone === 'error' && 'empty-state-error', compact && 'empty-state-compact']
    .filter(Boolean).join(' ')
  return (
    <div className={classes} role={tone === 'error' ? 'alert' : undefined}>
      <p className="empty-state-title">{title}</p>
      {description && <p className="empty-state-description">{description}</p>}
      {actions && <div className="empty-state-actions">{actions}</div>}
    </div>
  )
}
