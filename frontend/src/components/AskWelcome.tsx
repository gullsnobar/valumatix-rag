import type { ReactNode } from 'react'
import { CalendarDays, LockKeyhole, Plane, ReceiptText } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { greeting } from '../profile.ts'
import { exampleQuestions } from '../questions.ts'
import type { ExampleQuestion } from '../questions.ts'

const topicIcons: Record<ExampleQuestion['topic'], LucideIcon> = {
  Leave: CalendarDays,
  Travel: Plane,
  Expenses: ReceiptText,
  Security: LockKeyhole,
}

/**
 * The first screen: a greeting, the composer in the centre, and example questions.
 * The composer moves to the bottom dock once the first question is asked.
 */
export function AskWelcome({ email, busy, onAsk, composer, context }: {
  email: string
  busy: boolean
  onAsk: (question: string) => void
  composer: ReactNode
  context: ReactNode
}) {
  return (
    <div className="ask-welcome">
      <div className="ask-hero">
        <h2 className="ask-title">{greeting(email)}</h2>
        <p className="ask-subtitle">Ask about your company policies. Every answer cites the passage it came from.</p>
      </div>
      <div className="ask-launch">
        {composer}
        <p className="composer-context">{context}</p>
      </div>
      <ul className="prompt-chips" aria-label="Example questions">
        {exampleQuestions.map(({ topic, question }) => {
          const Icon = topicIcons[topic]
          return <li key={question}>
            <button type="button" className="prompt-chip" disabled={busy} onClick={() => onAsk(question)}>
              <Icon aria-hidden="true" /><span>{question}</span>
            </button>
          </li>
        })}
      </ul>
    </div>
  )
}

/** The first-run screen before any document is added. */
export function AskOnboarding({ children }: { children: ReactNode }) {
  return (
    <div className="ask-welcome">
      <div className="ask-hero">
        <h2 className="ask-title">Add your documents to get started</h2>
        <p className="ask-subtitle">Load the sample policies or upload your own. Then ask in plain language and check the source behind every answer.</p>
      </div>
      <div className="ask-onboarding-actions">{children}</div>
    </div>
  )
}
