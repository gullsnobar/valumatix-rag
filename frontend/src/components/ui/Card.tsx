import type { HTMLAttributes } from 'react'

export function Card({ as: Tag = 'div', padded = false, className, ...props }: HTMLAttributes<HTMLElement> & {
  as?: 'div' | 'section' | 'article' | 'figure'
  padded?: boolean
}) {
  const classes = ['card', padded && 'card-padded', className].filter(Boolean).join(' ')
  return <Tag className={classes} {...props} />
}
