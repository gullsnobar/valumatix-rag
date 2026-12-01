import type { ReactNode } from 'react'
import type { RetrievedChunkOut } from '../api/types.ts'
import handbookPhoto from '../assets/policy-handbook.jpg'
import { AnswerText } from './Answer.tsx'
import { Brand } from './Brand.tsx'
import { SourceRow } from './Sources.tsx'
import { Card } from './ui/Card.tsx'

const headline = 'Answers you can trace back to the page.'
const supportingLine = 'Ask about your company policies. Every answer cites the passage it came from.'
const previewQuestion = 'What is the hotel limit per night in Karachi?'
const previewSource: RetrievedChunkOut = {
  citation_id: 'C1',
  chunk_id: 'preview-chunk',
  document_id: 'preview-document',
  filename: 'expense_policy.pdf',
  page: 1,
  section: null,
  text: '',
  similarity: 0.71,
  keyword_rank: 1,
  rrf_score: 0,
  cited: true,
}

/** A static example built from the same components as the Ask screen. */
function ProductPreview() {
  return (
    <Card as="figure" padded className="auth-preview" role="img"
      aria-label={`Example: “${previewQuestion}” answered with a citation to expense_policy.pdf, page 1.`}>
      <p className="turn-question">{previewQuestion}</p>
      <AnswerText text="The limit is PKR 15,000 per night, with pre-approval. [C1]" chunks={[previewSource]} />
      <ul className="source-list"><SourceRow chunk={previewSource} expanded={false} /></ul>
    </Card>
  )
}

export function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <main className="auth-screen">
      <aside className="auth-aside" aria-label="About PolicyDesk RAG">
        <Brand />
        <div className="auth-story">
          <img className="auth-photo" src={handbookPhoto} width={1536} height={1024}
            alt="A magnifying glass over a highlighted passage in an open handbook." />
          <div>
            <h2 className="auth-headline">{headline}</h2>
            <p className="auth-supporting">{supportingLine}</p>
          </div>
          <ProductPreview />
        </div>
        <p className="auth-footer">© 2026 Tarnwick Consulting · Fictional demo company</p>
      </aside>
      <div className="auth-form-area">
        <Card padded className="auth-panel">
          <div className="auth-mobile-brand">
            <p className="brand-name">PolicyDesk RAG</p>
            <p className="muted">{headline}</p>
          </div>
          {children}
        </Card>
      </div>
    </main>
  )
}
