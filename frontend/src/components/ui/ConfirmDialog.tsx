import { useEffect, useId, useRef } from 'react'
import type { KeyboardEvent, ReactNode } from 'react'
import { Button } from './Button.tsx'

export interface ConfirmDialogProps {
  title: string
  description: ReactNode
  confirmLabel: string
  cancelLabel?: string
  /** While true, both buttons are disabled and Esc does nothing, so the action cannot be cut short. */
  busy?: boolean
  error?: string | null
  onConfirm: () => void
  onClose: () => void
  /** Element that receives focus after closing. Defaults to whatever had focus when it opened. */
  returnFocusTo?: HTMLElement | null
}

const focusable = 'button:not(:disabled), [href], input:not(:disabled), [tabindex]:not([tabindex="-1"])'

/**
 * A modal confirmation for destructive or session-ending actions. It uses the native dialog
 * element, so the backdrop covers the whole viewport and the rest of the page is inert.
 */
export function ConfirmDialog({
  title, description, confirmLabel, cancelLabel = 'Cancel', busy = false, error, onConfirm, onClose, returnFocusTo,
}: ConfirmDialogProps) {
  const titleId = useId()
  const descriptionId = useId()
  const dialog = useRef<HTMLDialogElement>(null)
  const cancel = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    const element = dialog.current
    const previous = returnFocusTo ?? (document.activeElement instanceof HTMLElement ? document.activeElement : null)
    if (element && !element.open) element.showModal()
    cancel.current?.focus()
    return () => {
      element?.close()
      if (previous?.isConnected) previous.focus()
    }
  }, [returnFocusTo])

  function trapFocus(event: KeyboardEvent<HTMLDialogElement>) {
    if (event.key !== 'Tab' || !dialog.current) return
    const items = Array.from(dialog.current.querySelectorAll<HTMLElement>(focusable))
    if (!items.length) return
    const first = items[0]
    const last = items[items.length - 1]
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault()
      last.focus()
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault()
      first.focus()
    }
  }

  return <dialog ref={dialog} className="confirm-dialog" role="alertdialog" aria-modal="true"
    aria-labelledby={titleId} aria-describedby={descriptionId} aria-busy={busy || undefined}
    onKeyDown={trapFocus} onCancel={(event) => {
      // Esc fires "cancel". The dialog closes only through onClose, so React state stays in charge.
      event.preventDefault()
      if (!busy) onClose()
    }}>
    <h2 id={titleId} className="confirm-dialog-title">{title}</h2>
    <p id={descriptionId} className="confirm-dialog-description">{description}</p>
    {error && <p className="field-error" role="alert">{error}</p>}
    <div className="confirm-dialog-actions">
      <Button ref={cancel} variant="secondary" disabled={busy} onClick={onClose}>{cancelLabel}</Button>
      <Button variant="danger" loading={busy} onClick={onConfirm}>{confirmLabel}</Button>
    </div>
  </dialog>
}
