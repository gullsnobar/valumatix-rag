import type { Ref, TextareaHTMLAttributes } from 'react'

export function Textarea({ invalid = false, className, ref, ...props }: TextareaHTMLAttributes<HTMLTextAreaElement> & {
  invalid?: boolean
  ref?: Ref<HTMLTextAreaElement>
}) {
  return <textarea ref={ref} className={className ? 'textarea ' + className : 'textarea'}
    aria-invalid={invalid || undefined} {...props} />
}
