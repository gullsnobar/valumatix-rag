import type { InputHTMLAttributes, ReactNode, Ref } from 'react'

export function Input({ invalid = false, className, ref, ...props }: InputHTMLAttributes<HTMLInputElement> & {
  invalid?: boolean
  ref?: Ref<HTMLInputElement>
}) {
  return <input ref={ref} className={className ? 'input ' + className : 'input'}
    aria-invalid={invalid || undefined} {...props} />
}

/** Label a control and show its hint and error. The error id is `${id}-error`. */
export function Field({ id, label, error, children, hint }: {
  id: string
  label: ReactNode
  error?: string
  children: ReactNode
  hint?: ReactNode
}) {
  return (
    <div className="field">
      <label className="field-label" htmlFor={id}>{label}</label>
      {children}
      {hint}
      {error && <p className="field-error" id={id + '-error'}>{error}</p>}
    </div>
  )
}
