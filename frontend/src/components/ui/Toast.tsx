import { useEffect } from 'react'
import type { Notice } from '../../hooks/notices.ts'
import { Button } from './Button.tsx'

export function Toast({ notice, dismiss }: { notice: Notice; dismiss: () => void }) {
  useEffect(() => {
    if (!notice.durationMs) return
    const deadline = window.setTimeout(dismiss, notice.durationMs)
    return () => window.clearTimeout(deadline)
  }, [dismiss, notice])

  return (
    <div className={'toast toast-' + notice.kind} role={notice.kind === 'error' ? 'alert' : 'status'}>
      <div>
        <p>{notice.message}</p>
        {notice.requestId && <p className="muted text-xs">Request <code>{notice.requestId}</code></p>}
      </div>
      <div className="toast-actions">
        {notice.retry && <Button size="sm" onClick={() => {
          dismiss()
          notice.retry?.()
        }}>Retry</Button>}
        <Button variant="ghost" size="sm" onClick={dismiss}>Dismiss</Button>
      </div>
    </div>
  )
}
