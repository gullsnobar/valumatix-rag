import type { ReactNode } from 'react'
import { ArrowUpRight, CalendarDays, Library, LockKeyhole, Plane, Quote, ReceiptText, ShieldCheck } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { greeting } from '../profile.ts'
import { exampleQuestions } from '../questions.ts'
import type { ExampleQuestion } from '../questions.ts'

const topics: Record<ExampleQuestion['topic'], { Icon: LucideIcon; tone: string }> = {
  Leave: { Icon: CalendarDays, tone: 'tone-green' },
  Travel: { Icon: Plane, tone: 'tone-sand' },
  Expenses: { Icon: ReceiptText, tone: 'tone-amber' },
  Security: { Icon: LockKeyhole, tone: 'tone-neutral' },
}

const promises = [
  { Icon: Library, label: 'Grounded in your documents' },
  { Icon: Quote, label: 'Every claim is cited' },
  { Icon: ShieldCheck, label: 'Refuses instead of guessing' },
]

function Hero({ status, title, description, children }: {
  status: ReactNode
  title: string
  description: string
  children?: ReactNode
}) {
  return (
    <div className="ask-hero">
      <p className="ask-status">{status}</p>
      {children}
      <h2 className="ask-title">{title}</h2>
      <p className="ask-subtitle">{description}</p>
    </div>
  )
}

function Promises() {
  return (
    <ul className="ask-promises" aria-label="How answers work">
      {promises.map(({ Icon, label }) => <li key={label}><Icon aria-hidden="true" />{label}</li>)}
    </ul>
  )
}

/** The welcome screen when documents exist: greeting, example questions, and how answers work. */
export function AskWelcome({ email, documentCount, busy, onAsk }: {
  email: string
  documentCount: number
  busy: boolean
  onAsk: (question: string) => void
}) {
  return (
    <div className="ask-welcome">
      <Hero
        status={<><span className="ask-status-dot ready" aria-hidden="true" />
          <span><span className="tabular">{documentCount}</span> {documentCount === 1 ? 'document' : 'documents'} ready</span></>}
        title="What would you like to know?"
        description="Answers come only from your documents, and every claim links to the passage it came from.">
        <p className="ask-greeting">{greeting(email)}</p>
      </Hero>
      <ul className="prompt-grid" aria-label="Example questions">
        {exampleQuestions.map(({ topic, question }) => {
          const { Icon, tone } = topics[topic]
          return <li key={question}>
            <button type="button" className={'prompt-card ' + tone} disabled={busy} onClick={() => onAsk(question)}>
              <span className="prompt-icon" aria-hidden="true"><Icon /></span>
              <span className="prompt-body">
                <span className="prompt-topic">{topic}</span>
                <span className="prompt-question">{question}</span>
              </span>
              <ArrowUpRight className="prompt-arrow" aria-hidden="true" />
            </button>
          </li>
        })}
      </ul>
      <Promises />
    </div>
  )
}

/** The first-run screen before any document is added. */
export function AskOnboarding({ children }: { children: ReactNode }) {
  return (
    <div className="ask-welcome">
      <Hero
        status={<><span className="ask-status-dot" aria-hidden="true" />No documents yet</>}
        title="Add your documents to get started"
        description="Load the sample policies or upload your own. Then ask in plain language and check the source behind every answer." />
      <div className="ask-onboarding-actions">{children}</div>
      <Promises />
    </div>
  )
}
