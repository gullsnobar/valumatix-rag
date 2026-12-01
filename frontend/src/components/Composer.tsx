import { useLayoutEffect, useRef } from 'react'
import type { FormEvent, KeyboardEvent } from 'react'
import { Paperclip, Send } from 'lucide-react'
import { QUESTION_LIMIT } from '../hooks/useConversation.ts'
import { Button } from './ui/Button.tsx'
import { Textarea } from './ui/Textarea.tsx'

export function Composer({ value, change, onSend, onStop, onAttach, busy }: {
  value: string
  change: (value: string) => void
  onSend: () => void
  onStop: () => void
  onAttach: () => void
  busy: boolean
}) {
  const box = useRef<HTMLTextAreaElement>(null)
  // The counter only appears once it matters, near the limit.
  const nearLimit = value.length >= QUESTION_LIMIT * 0.8
  useLayoutEffect(() => {
    const element = box.current
    if (!element) return
    element.style.height = 'auto'
    element.style.height = Math.min(element.scrollHeight, 160) + 'px'
  }, [value])

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!busy && value.trim()) onSend()
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      if (!busy && value.trim()) onSend()
    }
  }

  return (
    <form className="composer" onSubmit={submit}>
      <label className="sr-only" htmlFor="policy-question">Question</label>
      <Textarea id="policy-question" ref={box} rows={1} dir="auto" maxLength={QUESTION_LIMIT} value={value}
        onChange={(event) => change(event.currentTarget.value)} onKeyDown={onKeyDown}
        placeholder="Ask anything about your policies…" aria-describedby={nearLimit ? 'question-length' : undefined} />
      <div className="composer-controls">
        <Button variant="ghost" icon={Paperclip} aria-label="Upload a document" title="Upload a document" onClick={onAttach} />
        {nearLimit && <span className="composer-count tabular" id="question-length">{value.length} / {QUESTION_LIMIT}</span>}
        {busy
          ? <Button onClick={onStop}>Stop</Button>
          : <Button type="submit" variant="primary" icon={Send} disabled={!value.trim()}>Send</Button>}
      </div>
    </form>
  )
}
