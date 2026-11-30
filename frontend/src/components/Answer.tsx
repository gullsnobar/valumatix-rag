import { memo, useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import type { AskResponse, RetrievedChunkOut } from '../api/types.ts'
import type { Notify } from '../hooks/notices.ts'
import { CitationChip, SourceList } from './Sources.tsx'
import { Button } from './ui/Button.tsx'
import { Card } from './ui/Card.tsx'

type Cite = (chunk: RetrievedChunkOut) => void

const refusalLabels: Record<string, string> = {
  no_documents: 'No documents yet',
  low_relevance: 'Not found in your documents',
  not_in_documents: 'Not found in your documents',
  prompt_injection: 'Request to override instructions',
  output_blocked: 'Answer blocked by a safety check',
  ungrounded: 'No source supports this answer',
  empty_question: 'No question entered',
  question_too_long: 'Question too long',
}

function inline(text: string, chunks: RetrievedChunkOut[], cite?: Cite): ReactNode[] {
  return text.split(/(\*\*[^*\n]+\*\*|\[C\d+\])/g).filter(Boolean).map((part, index) => {
    if (part.startsWith('**') && part.endsWith('**')) {
      return <strong key={index}>{inline(part.slice(2, -2), chunks, cite)}</strong>
    }
    if (/^\[C\d+\]$/.test(part)) {
      const chunk = chunks.find((candidate) => candidate.citation_id === part.slice(1, -1))
      if (chunk) {
        const source = [chunk.filename, chunk.page === null ? chunk.section : 'page ' + chunk.page].filter(Boolean).join(' · ')
        return <CitationChip key={index} number={chunk.citation_id.slice(1)} source={source}
          onSelect={cite && (() => cite(chunk))} />
      }
    }
    return part
  })
}

interface TextBlock { kind: 'paragraph' | 'list'; lines: string[] }

function groupLines(text: string): TextBlock[] {
  const blocks: TextBlock[] = []
  let current: TextBlock | undefined
  for (const line of text.split(/\r?\n/)) {
    if (!line.trim()) {
      current = undefined
      continue
    }
    const bullet = /^\s*[-*]\s+(.+)$/.exec(line)
    const kind = bullet ? 'list' : 'paragraph'
    if (!current || current.kind !== kind) {
      current = { kind, lines: [] }
      blocks.push(current)
    }
    current.lines.push(bullet ? bullet[1] : line)
  }
  return blocks
}

/** Render answer text with bold spans, bullet lists, and citation chips. */
export function AnswerText({ text, chunks = [], cite }: { text: string; chunks?: RetrievedChunkOut[]; cite?: Cite }) {
  return <div className="answer-text" dir="auto">
    {groupLines(text).map((block, index) => block.kind === 'list'
      ? <ul key={index}>{block.lines.map((line, number) => <li key={number}>{inline(line, chunks, cite)}</li>)}</ul>
      : <p key={index}>{inline(block.lines.join('\n'), chunks, cite)}</p>)}
  </div>
}

function prefersReducedMotion(): boolean {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

/** A finished answer. Memoized so streaming a new answer does not re-render earlier ones. */
export const Answer = memo(function Answer({ result, duration, notify, openSource }: {
  result: AskResponse
  duration?: number
  notify: Notify
  openSource: (chunks: RetrievedChunkOut[], chunkId: string) => void
}) {
  const [copyState, setCopyState] = useState<'idle' | 'copying' | 'copied'>('idle')
  const [sourcesOpen, setSourcesOpen] = useState(false)
  const [flash, setFlash] = useState<{ chunkId: string; count: number } | null>(null)
  const rows = useRef(new Map<string, HTMLLIElement>())
  const totalTokens = result.prompt_tokens + result.completion_tokens
  const model = [result.model?.split('/').at(-1), result.provider].filter(Boolean).join(' · ')

  const registerRow = useCallback((chunkId: string, element: HTMLLIElement | null) => {
    if (element) rows.current.set(chunkId, element)
    else rows.current.delete(chunkId)
  }, [])

  useEffect(() => {
    const row = flash && rows.current.get(flash.chunkId)
    if (!row) return
    row.scrollIntoView({ block: 'nearest', behavior: prefersReducedMotion() ? 'auto' : 'smooth' })
    row.classList.remove('source-flash')
    row.getBoundingClientRect() // Restart the animation when the same citation is clicked again.
    row.classList.add('source-flash')
    const done = () => row.classList.remove('source-flash')
    row.addEventListener('animationend', done, { once: true })
    return () => row.removeEventListener('animationend', done)
  }, [flash])

  function cite(chunk: RetrievedChunkOut) {
    setSourcesOpen(true)
    setFlash((current) => ({ chunkId: chunk.chunk_id, count: (current?.count ?? 0) + 1 }))
    openSource(result.chunks, chunk.chunk_id)
  }

  async function copy() {
    setCopyState('copying')
    try {
      await navigator.clipboard.writeText(result.answer)
      setCopyState('copied')
    } catch {
      setCopyState('idle')
      notify({ kind: 'error', message: 'Could not copy to the clipboard.' })
    }
  }

  return (
    <Card as="section" padded className="answer-card" aria-label="Answer">
      {result.refused
        ? <div className="refusal">
          <AnswerText text={result.answer} chunks={result.chunks} cite={cite} />
          {result.refusal_reason && <p className="refusal-reason">
            {refusalLabels[result.refusal_reason] ?? 'Unable to answer'} · <code>{result.refusal_reason}</code>
          </p>}
        </div>
        : <AnswerText text={result.answer} chunks={result.chunks} cite={cite} />}
      <div className="answer-footer">
        <p className="answer-meta tabular">
          {model && <>{model} · </>}
          {duration !== undefined && <>{Math.round(duration).toLocaleString()} ms · </>}
          {totalTokens.toLocaleString()} tokens
        </p>
        <Button variant="ghost" size="sm" loading={copyState === 'copying'} onClick={() => { void copy() }}>
          {copyState === 'copied' ? 'Copied' : 'Copy'}
        </Button>
      </div>
      <SourceList chunks={result.chunks} count={result.retrieved_count} open={sourcesOpen}
        setOpen={setSourcesOpen} registerRow={registerRow} />
    </Card>
  )
})
