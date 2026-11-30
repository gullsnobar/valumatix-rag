import type { ButtonHTMLAttributes, Ref } from 'react'
import { LoaderCircle } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'primary' | 'secondary' | 'ghost' | 'danger'
  size?: 'sm' | 'md'
  /** Lucide icon shown before the label. Without children the button is icon-only and needs aria-label. */
  icon?: LucideIcon
  loading?: boolean
  block?: boolean
  ref?: Ref<HTMLButtonElement>
}

export function Button({
  variant = 'secondary', size = 'md', icon: Icon, loading = false, block = false,
  className, children, disabled, type = 'button', ref, ...props
}: ButtonProps) {
  const iconOnly = Icon !== undefined && (children === undefined || children === null)
  const classes = ['btn', 'btn-' + variant, size === 'sm' && 'btn-sm', iconOnly && 'btn-icon', block && 'btn-block', className]
    .filter(Boolean).join(' ')
  return (
    <button ref={ref} type={type} className={classes} disabled={disabled || loading}
      aria-busy={loading || undefined} {...props}>
      {loading ? <LoaderCircle className="spinner" aria-hidden="true" /> : Icon && <Icon aria-hidden="true" />}
      {children}
    </button>
  )
}
