import { memo, useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { Link } from 'react-router'
import type { RetrievedChunkOut } from '../api/types.ts'
import type { Notify } from '../hooks/notices.ts'
import { useShell } from '../hooks/shell.ts'
import type { LiveStore, Turn } from '../hooks/useConversation.ts'
import { useDocuments } from '../hooks/useDocuments.ts'
import { useMediaQuery } from '../hooks/useMediaQuery.ts'
import { Answer, AnswerText } from './Answer.tsx'
import { AskOnboarding, AskWelcome } from './AskWelcome.tsx'
import { Composer } from './Composer.tsx'
import { PipelineProgress } from './PipelineProgress.tsx'
import { SourcesDrawer } from './Sources.tsx'
import type { SourceSelection } from './Sources.tsx'
import { SampleProgress, UploadRows } from './UploadZone.tsx'
import { Button } from './ui/Button.tsx'
import { Card } from './ui/Card.tsx'
import { EmptyState } from './ui/EmptyState.tsx'
import { Skeleton } from './ui/Skeleton.tsx'

/** The only turn that re-renders while an answer streams. */
function LiveTurn({ question, live }: { question: string; live: LiveStore }) {
  const { stages, draft } = useSyncExternalStore(live.subscribe, live.get)
  return (
    <article className="turn">
      <p className="turn-question" dir="auto">{question}</p>
      <Card padded className="draft" aria-busy="true">
        <PipelineProgress completed={stages} />
        {draft && <AnswerText text={draft} />}
      </Card>
    </article>
  )
}

const FinishedTurn = memo(function FinishedTurn({ turn, busy, notify, openSource, retry }: {
  turn: Turn
  busy: boolean
  notify: Notify
  openSource: (chunks: RetrievedChunkOut[], chunkId: string) => void
  retry: (turn: Turn) => void
}) {
  return (
    <article className="turn">
      <p className="turn-question" dir="auto">{turn.question}</p>
      {turn.result
        ? <Answer result={turn.result} duration={turn.duration} notify={notify} openSource={openSource} />
        : <Card padded className="turn-status">
          <p className="muted">{turn.status === 'stopped' ? 'Question stopped.' : 'The answer could not be completed.'}</p>
          <Button size="sm" disabled={busy} onClick={() => retry(turn)}>Retry</Button>
        </Card>}
    </article>
  )
})

export function AskPage() {
  const {
    ownerId, userEmail, uploads, conversation, notify, pickFiles, draft, setDraft, addingSamples, loadSamples,
  } = useShell()
  const { turns, activeId, live, ask, stop } = conversation
  const [source, setSource] = useState<SourceSelection | null>(null)
  const scroller = useRef<HTMLElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const pinned = useRef(true)
  // Only a conversation follows new content; the welcome screen stays at the top.
  const following = useRef(false)
  const wide = useMediaQuery('(width >= 1024px)')
  const documents = useDocuments(ownerId)
  const count = documents.data?.total
  const hasDocuments = (count ?? 0) > 0
  const busy = activeId !== null
  const welcome = turns.length === 0 && hasDocuments
  const wasWelcome = useRef(welcome)

  useLayoutEffect(() => {
    following.current = turns.length > 0
  }, [turns.length])

  // Follow the conversation while the reader is at the bottom, including while text streams in.
  useEffect(() => {
    const element = scroller.current
    const body = content.current
    if (!element || !body) return
    const observer = new ResizeObserver(() => {
      if (pinned.current && following.current) element.scrollTop = element.scrollHeight
    })
    observer.observe(body)
    return () => observer.disconnect()
  }, [])

  // Keep typing focus when the composer moves from the centre to the bottom dock.
  useEffect(() => {
    if (wasWelcome.current && !welcome) document.getElementById('policy-question')?.focus({ preventScroll: true })
    wasWelcome.current = welcome
  }, [welcome])

  const openSource = useCallback((chunks: RetrievedChunkOut[], chunkId: string) => {
    if (wide) setSource({ chunks, chunkId })
  }, [wide])

  const retry = useCallback((turn: Turn) => {
    pinned.current = true
    void ask(turn.question, turn.id)
  }, [ask])

  function send(question: string) {
    if (!question.trim() || busy) return
    pinned.current = true
    setDraft('')
    void ask(question)
  }

  const context = count === 0
    ? <>No documents yet · <button className="text-link" type="button" onClick={pickFiles}>Upload</button></>
    : count === undefined ? documents.isError
      ? <>Documents unavailable · <Link className="text-link" to="/documents">Manage</Link></>
      : 'Checking your documents…'
      : <>Searching <span className="tabular">{count}</span> {count === 1 ? 'document' : 'documents'}
        {' · '}<Link className="text-link" to="/documents">Manage</Link></>
  // Rendered in exactly one place: centred on the welcome screen, otherwise docked at the bottom.
  const composer = <Composer value={draft} change={setDraft} busy={busy}
    onSend={() => send(draft)} onStop={stop} onAttach={pickFiles} />

  return (
    <>
      <section className="page-scroll conversation-scroll" aria-label="Ask PolicyDesk RAG" ref={scroller} onScroll={() => {
        const element = scroller.current
        if (element) pinned.current = element.scrollHeight - element.scrollTop - element.clientHeight < 56
      }}>
        <div className="page-container ask-column" ref={content}>
          {turns.length === 0
            ? <div className="ask-empty">
              {documents.isPending && <Card padded className="ask-intro"><Skeleton lines={4} label="Loading documents" /></Card>}
              {documents.isError && !hasDocuments && <EmptyState tone="error" title="Could not load documents."
                actions={<Button size="sm" onClick={() => { void documents.refetch() }}>Retry</Button>} />}
              {documents.isSuccess && !hasDocuments && <AskOnboarding>
                <Button variant="primary" loading={addingSamples} onClick={loadSamples}>Load sample documents</Button>
                <Button onClick={pickFiles}>Upload my own</Button>
              </AskOnboarding>}
              {welcome && <AskWelcome email={userEmail} busy={busy} onAsk={send} composer={composer} context={context} />}
            </div>
            : <div className="conversation">
              {turns.map((turn) => turn.status === 'running'
                ? <LiveTurn key={turn.id} question={turn.question} live={live} />
                : <FinishedTurn key={turn.id} turn={turn} busy={turn.result ? false : busy}
                  notify={notify} openSource={openSource} retry={retry} />)}
            </div>}
          {addingSamples && <SampleProgress />}
          <UploadRows queue={uploads} />
        </div>
      </section>
      {!welcome && <div className="page-container composer-dock">
        <p className="composer-context">{context}</p>
        {composer}
      </div>}
      <SourcesDrawer selection={source} close={() => setSource(null)} />
    </>
  )
}
