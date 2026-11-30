import { useId, useState } from 'react'
import type { Ref } from 'react'
import { ChevronRight } from 'lucide-react'
import type { RetrievedChunkOut } from '../api/types.ts'
import { SlideOver } from './SlideOver.tsx'
import { Badge } from './ui/Badge.tsx'
import { Button } from './ui/Button.tsx'
import { Tooltip } from './ui/Tooltip.tsx'

export interface SourceSelection {
  chunkId: string
  chunks: RetrievedChunkOut[]
}

const sourceTerms = {
  Match: 'How closely this passage matches your question, from 0 to 1.',
  'Keyword rank': 'Position in the keyword search results.',
  'Combined score': 'Final ranking after combining meaning-based and keyword search.',
}

function citationNumber(chunk: RetrievedChunkOut): string {
  return chunk.citation_id.slice(1)
}

function sourceLocation(chunk: RetrievedChunkOut): string {
  return chunk.page !== null ? 'page ' + chunk.page : chunk.section ?? 'document'
}

export function CitationChip({ number, source, onSelect }: {
  number: string
  source?: string
  onSelect?: () => void
}) {
  if (!onSelect) return <span className="citation-chip" aria-label={'Citation ' + number}>{number}</span>
  return (
    <Tooltip content={source}>
      {(describedBy) => <button type="button" className="citation-chip" aria-label={'Show source ' + number}
        aria-describedby={describedBy} onClick={onSelect}>{number}</button>}
    </Tooltip>
  )
}

function SourceTerm({ term }: { term: keyof typeof sourceTerms }) {
  return (
    <Tooltip content={sourceTerms[term]}>
      {(describedBy) => <span className="source-term" tabIndex={0} aria-describedby={describedBy}>{term}</span>}
    </Tooltip>
  )
}

export function MatchBar({ value }: { value: number }) {
  const fraction = Math.max(0, Math.min(1, value))
  return (
    <span className="match">
      <span className="match-track" aria-hidden="true"><span className="match-fill" style={{ width: fraction * 100 + '%' }} /></span>
      <span>Match {fraction.toFixed(2)}</span>
    </span>
  )
}

/** One retrieved passage: a compact row that expands to the passage text and its scores. */
export function SourceRow({ chunk, expanded, onToggle, highlighted = false, rowRef }: {
  chunk: RetrievedChunkOut
  expanded: boolean
  onToggle?: () => void
  highlighted?: boolean
  rowRef?: Ref<HTMLLIElement>
}) {
  const bodyId = useId()
  const header = <>
    <CitationChip number={citationNumber(chunk)} />
    <span className="source-title">
      <span className="source-name" title={chunk.filename}>{chunk.filename}</span>
      <span className="source-location">· {sourceLocation(chunk)}</span>
    </span>
    <MatchBar value={chunk.similarity} />
  </>
  return (
    <li ref={rowRef} className={highlighted ? 'source-row source-highlighted' : 'source-row'}>
      {onToggle
        ? <button type="button" className="source-header" aria-expanded={expanded} aria-controls={bodyId}
          onClick={onToggle}>{header}</button>
        : <div className="source-header">{header}</div>}
      {expanded && <div className="source-body" id={bodyId}>
        <p className="source-text" dir="auto">{chunk.text}</p>
        <dl className="source-scores">
          <div><dt><SourceTerm term="Match" /></dt><dd>{chunk.similarity.toFixed(3)}</dd></div>
          <div><dt><SourceTerm term="Keyword rank" /></dt><dd>{chunk.keyword_rank ?? '–'}</dd></div>
          <div><dt><SourceTerm term="Combined score" /></dt><dd>{chunk.rrf_score.toFixed(4)}</dd></div>
          {chunk.cited && <div><dt className="sr-only">Status</dt><dd><Badge tone="success">Cited</Badge></dd></div>}
        </dl>
      </div>}
    </li>
  )
}

/** The collapsible "Sources found" list under an answer. */
export function SourceList({ chunks, count, open, setOpen, registerRow }: {
  chunks: RetrievedChunkOut[]
  count: number
  open: boolean
  setOpen: (open: boolean) => void
  registerRow: (chunkId: string, element: HTMLLIElement | null) => void
}) {
  const listId = useId()
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(() => new Set())

  function toggle(chunkId: string) {
    setExpanded((current) => {
      const next = new Set(current)
      if (!next.delete(chunkId)) next.add(chunkId)
      return next
    })
  }

  return (
    <div className="sources">
      <Button variant="ghost" size="sm" icon={ChevronRight} className="sources-toggle"
        aria-expanded={open} aria-controls={listId} onClick={() => setOpen(!open)}>
        <span>Sources found (<span className="tabular">{count}</span>)</span>
      </Button>
      {open && (chunks.length > 0
        ? <ul className="source-list" id={listId}>
          {chunks.map((chunk) => <SourceRow key={chunk.chunk_id} chunk={chunk}
            expanded={expanded.has(chunk.chunk_id)} onToggle={() => toggle(chunk.chunk_id)}
            rowRef={(element) => registerRow(chunk.chunk_id, element)} />)}
        </ul>
        : <p className="muted text-sm" id={listId}>No sources found.</p>)}
    </div>
  )
}

/** Full passages for one answer, opened from a citation on wide screens. */
export function SourcesDrawer({ selection, close }: { selection: SourceSelection | null; close: () => void }) {
  return (
    <SlideOver open={selection !== null} title="Sources" onClose={close}>
      <ul className="source-list drawer-sources">
        {selection?.chunks.map((chunk) => {
          const highlighted = chunk.chunk_id === selection.chunkId
          return <SourceRow key={chunk.chunk_id} chunk={chunk} expanded highlighted={highlighted}
            rowRef={highlighted ? (element) => element?.scrollIntoView({ block: 'nearest' }) : undefined} />
        })}
      </ul>
    </SlideOver>
  )
}
