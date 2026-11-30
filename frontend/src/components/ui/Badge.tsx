import type { HTMLAttributes } from 'react'

export function Badge({ tone = 'neutral', className, ...props }: HTMLAttributes<HTMLSpanElement> & {
  tone?: 'neutral' | 'success' | 'warning' | 'danger'
}) {
  const classes = ['badge', tone !== 'neutral' && 'badge-' + tone, className].filter(Boolean).join(' ')
  return <span className={classes} {...props} />
}
