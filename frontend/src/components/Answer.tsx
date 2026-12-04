import { memo, useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { FileText, Globe } from 'lucide-react'
import type { AnswerSource, AskResponse, RetrievedChunkOut, WebSourceOut } from '../api/types.ts'
import type { Notify } from '../hooks/notices.ts'
import { CitationChip, SourceList } from './Sources.tsx'
import { Button } from './ui/Button.tsx'
import { Card } from './ui/Card.tsx'

interface Citations {
  chunks: RetrievedChunkOut[]
  web: WebSourceOut[]
  cite?: (chunk: RetrievedChunkOut) => void
  citeWeb?: (source: WebSourceOut) => void
}

const refusalLabels: Record<string, string> = {
  not_found: 'Not found in your documents or on the web',
  prompt_injection: 'Request to override instructions',
  output_blocked: 'Answer blocked by a safety check',
  ungrounded: 'No source supports this answer',
  empty_question: 'No question entered',
  question_too_long: 'Question too long',
}

const sourceLabels: Record<Exclude<AnswerSource, 'none'>, string> = {
  documents: 'From your documents',
  web: 'From the web',
  documents_and_web: 'From your documents and the web',
}

function inline(text: string, citations: Citations): ReactNode[] {
  const { chunks, web, cite, citeWeb } = citations
  return text.split(/(\*\*[^*\n]+\*\*|\[[CW]\d+\])/g).filter(Boolean).map((part, index) => {
    if (part.startsWith('**') && part.endsWith('**')) {
      return <strong key={index}>{inline(part.slice(2, -2), citations)}</strong>
    }
    if (/^\[C\d+\]$/.test(part)) {
      const chunk = chunks.find((candidate) => candidate.citation_id === part.slice(1, -1))
      if (chunk) {
        const source = [chunk.filename, chunk.page === null ? chunk.section : 'page ' + chunk.page].filter(Boolean).join(' · ')
        return <CitationChip key={index} number={chunk.citation_id.slice(1)} source={source}
          onSelect={cite && (() => cite(chunk))} />
      }
    }
    if (/^\[W\d+\]$/.test(part)) {
      const source = web.find((candidate) => candidate.id === part.slice(1, -1))
      if (source) {
        return <CitationChip key={index} kind="web" number={source.id} source={source.title + ' · ' + source.domain}
          onSelect={citeWeb && (() => citeWeb(source))} />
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

/** Render answer text with bold spans, bullet lists, and citation chips. All text is escaped by React. */
export function AnswerText({ text, chunks = [], web = [], cite, citeWeb }: {
  text: string
  chunks?: RetrievedChunkOut[]
  web?: WebSourceOut[]
  cite?: Citations['cite']
  citeWeb?: Citations['citeWeb']
}) {
  const citations = { chunks, web, cite, citeWeb }
  return <div className="answer-text" dir="auto">
    {groupLines(text).map((block, index) => block.kind === 'list'
      ? <ul key={index}>{block.lines.map((line, number) => <li key={number}>{inline(line, citations)}</li>)}</ul>
      : <p key={index}>{inline(block.lines.join('\n'), citations)}</p>)}
  </div>
}

/** Where the answer came from. Web answers get the amber label so they stand out. */
function SourceLabel({ source }: { source: AnswerSource }) {
  if (source === 'none') return null
  return (
    <p className={'answer-source answer-source-' + source}>
      {source !== 'web' && <FileText size={14} aria-hidden="true" />}
      {source !== 'documents' && <Globe size={14} aria-hidden="true" />}
      {sourceLabels[source]}
    </p>
  )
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
  const [flash, setFlash] = useState<{ key: string; count: number } | null>(null)
  const rows = useRef(new Map<string, HTMLLIElement>())
  const totalTokens = result.prompt_tokens + result.completion_tokens
  const model = [result.model?.split('/').at(-1), result.provider].filter(Boolean).join(' · ')

  const registerRow = useCallback((key: string, element: HTMLLIElement | null) => {
    if (element) rows.current.set(key, element)
    else rows.current.delete(key)
  }, [])

  useEffect(() => {
    const row = flash && rows.current.get(flash.key)
    if (!row) return
    row.scrollIntoView({ block: 'nearest', behavior: prefersReducedMotion() ? 'auto' : 'smooth' })
    row.classList.remove('source-flash')
    row.getBoundingClientRect() // Restart the animation when the same citation is clicked again.
    row.classList.add('source-flash')
    const done = () => row.classList.remove('source-flash')
    row.addEventListener('animationend', done, { once: true })
    return () => row.removeEventListener('animationend', done)
  }, [flash])

  function highlight(key: string) {
    setSourcesOpen(true)
    setFlash((current) => ({ key, count: (current?.count ?? 0) + 1 }))
  }

  function cite(chunk: RetrievedChunkOut) {
    highlight(chunk.chunk_id)
    openSource(result.chunks, chunk.chunk_id)
  }

  function citeWeb(source: WebSourceOut) {
    highlight(source.id)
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

  const text = <AnswerText text={result.answer} chunks={result.chunks} web={result.web_sources}
    cite={cite} citeWeb={citeWeb} />
  return (
    <Card as="section" padded className="answer-card" aria-label="Answer">
      {result.refused
        ? <div className="refusal">
          {text}
          {result.refusal_reason && <p className="refusal-reason">
            {refusalLabels[result.refusal_reason] ?? 'Unable to answer'} · <code>{result.refusal_reason}</code>
          </p>}
        </div>
        : <>
          <SourceLabel source={result.answer_source} />
          {text}
        </>}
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
      <SourceList chunks={result.chunks} webSources={result.web_sources} webSearched={result.web_searched}
        answerSource={result.answer_source} lowMatch={result.low_match} open={sourcesOpen}
        setOpen={setSourcesOpen} registerRow={registerRow} />
    </Card>
  )
})
