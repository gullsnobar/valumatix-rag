import { useId, useState } from 'react'
import type { Ref } from 'react'
import { ChevronRight, ExternalLink } from 'lucide-react'
import type { AnswerSource, RetrievedChunkOut, WebSourceOut } from '../api/types.ts'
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

/** Only http(s) addresses become links. The API already drops anything else; this is a second check. */
function isWebAddress(url: string): boolean {
  return /^https?:\/\//i.test(url)
}

/** A citation marker: document passages show their number, web results their W id with an outline. */
export function CitationChip({ number, source, onSelect, kind = 'document' }: {
  number: string
  source?: string
  onSelect?: () => void
  kind?: 'document' | 'web'
}) {
  const className = kind === 'web' ? 'citation-chip citation-chip-web' : 'citation-chip'
  const label = kind === 'web' ? 'web source ' + number : 'source ' + number
  if (!onSelect) return <span className={className} aria-label={'Citation, ' + label}>{number}</span>
  return (
    <Tooltip content={source}>
      {(describedBy) => <button type="button" className={className} aria-label={'Show ' + label}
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

/** One web search result. All text is rendered as text; the link opens the page in a new tab. */
export function WebSourceRow({ source, rowRef }: { source: WebSourceOut; rowRef?: Ref<HTMLLIElement> }) {
  return (
    <li ref={rowRef} className="source-row web-source">
      <CitationChip kind="web" number={source.id} />
      <span className="web-source-title" title={source.title} dir="auto">{source.title}</span>
      {isWebAddress(source.url) && <a className="web-source-link" href={source.url} target="_blank"
        rel="noopener noreferrer nofollow" title={'Open ' + source.domain + ' in a new tab'}>
        <ExternalLink size={14} aria-hidden="true" />
        <span className="sr-only">Open {source.title} on {source.domain} in a new tab</span>
      </a>}
      <p className="web-source-meta">
        <span className="web-source-domain">{source.domain}</span>
        {source.cited && <Badge tone="success">Cited</Badge>}
        {source.flagged && <Tooltip content="This result contained instructions aimed at the AI, so its text was removed before the model saw it.">
          {(describedBy) => <span tabIndex={0} aria-describedby={describedBy}><Badge tone="warning">Content removed</Badge></span>}
        </Tooltip>}
      </p>
      <p className={source.flagged ? 'web-source-snippet muted' : 'web-source-snippet'} dir="auto">{source.snippet}</p>
    </li>
  )
}

function webNote(webSearched: boolean, answerSource: AnswerSource): string {
  if (webSearched) return 'The web search returned no usable results.'
  if (answerSource === 'documents') return 'Web search was not needed: the documents answered this.'
  return 'The web was not searched for this question.'
}

/** The collapsible sources area under an answer: document passages and web sources, kept apart. */
export function SourceList({ chunks, webSources, webSearched, answerSource, lowMatch, open, setOpen, registerRow }: {
  chunks: RetrievedChunkOut[]
  webSources: WebSourceOut[]
  webSearched: boolean
  answerSource: AnswerSource
  lowMatch: boolean
  open: boolean
  setOpen: (open: boolean) => void
  /** Rows are keyed by chunk ID for passages and by W id for web sources, which never collide. */
  registerRow: (key: string, element: HTMLLIElement | null) => void
}) {
  const listId = useId()
  const documentsId = useId()
  const webId = useId()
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
        <span>Sources · <span className="tabular">{chunks.length}</span> {chunks.length === 1 ? 'passage' : 'passages'}
          {' · '}<span className="tabular">{webSources.length}</span> web</span>
      </Button>
      {open && <div className="source-groups" id={listId}>
        <section className="source-group" aria-labelledby={documentsId}>
          <h3 className="source-group-title" id={documentsId}>
            Document passages (<span className="tabular">{chunks.length}</span>)
            {lowMatch && chunks.length > 0 && <Tooltip content="No passage closely matches the question. This is information only: the model decided whether the passages answer it.">
              {(describedBy) => <span tabIndex={0} aria-describedby={describedBy}><Badge>Low match</Badge></span>}
            </Tooltip>}
          </h3>
          {chunks.length > 0
            ? <ul className="source-list">
              {chunks.map((chunk) => <SourceRow key={chunk.chunk_id} chunk={chunk}
                expanded={expanded.has(chunk.chunk_id)} onToggle={() => toggle(chunk.chunk_id)}
                rowRef={(element) => registerRow(chunk.chunk_id, element)} />)}
            </ul>
            : <p className="source-group-note">No passages from your documents.</p>}
        </section>
        <section className="source-group" aria-labelledby={webId}>
          <h3 className="source-group-title" id={webId}>Web sources (<span className="tabular">{webSources.length}</span>)</h3>
          {webSources.length > 0
            ? <ul className="source-list">
              {webSources.map((source) => <WebSourceRow key={source.id} source={source}
                rowRef={(element) => registerRow(source.id, element)} />)}
            </ul>
            : <p className="source-group-note">{webNote(webSearched, answerSource)}</p>}
        </section>
      </div>}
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
