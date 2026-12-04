import { API_DOCS_URL } from '../api/client.ts'
import { exampleQuestions } from '../questions.ts'
import { Button } from './ui/Button.tsx'

export function HowItWorks({ chooseQuestion }: { chooseQuestion: (question: string) => void }) {
  return <div className="guide-content">
    <section>
      <h3>What PolicyDesk RAG does</h3>
      <p>PolicyDesk RAG answers questions about the company policies you add. Every answer shows the passage or web page it came from.</p>
    </section>
    <section>
      <h3>How to use it</h3>
      <ol className="numbered-steps">
        <li>Add your documents or load the samples.</li>
        <li>Ask a question in everyday words.</li>
        <li>Read the answer. The small numbers are sources.</li>
        <li>Click a number to see the exact passage.</li>
      </ol>
    </section>
    <section>
      <h3>How to read a source</h3>
      <p>Match is a score from 0 to 1 for how closely a passage matches your question. Use the file and page, when available, to find the passage in the original document.</p>
    </section>
    <section>
      <h3>When PolicyDesk RAG searches the web</h3>
      <p>Your documents always come first. The AI model reads the matching passages and decides whether they answer the question. Only when they don’t does it search the public web, and then it answers from the search results alone.</p>
      <p>A label above each answer says where it came from. Web answers are marked “From the web”, their citations read W1, W2 with an outline, and the pages are listed under Web sources with a link to each.</p>
    </section>
    <section>
      <h3>When PolicyDesk RAG says it can’t answer</h3>
      <p>If neither your documents nor the web results support an answer, PolicyDesk RAG says so and gives you a reason instead of guessing.</p>
    </section>
    <section>
      <h3>What you can try</h3>
      <p>Load the sample documents and pick a question to fill the composer. The France question isn’t in the documents, so it shows a web answer.</p>
      <ul className="guide-questions">
        {[...exampleQuestions.map(({ question }) => question), 'What is the capital of France?'].map((question) => <li key={question}>
          <Button variant="ghost" className="suggestion" onClick={() => chooseQuestion(question)}>{question}</Button>
        </li>)}
      </ul>
    </section>
    <section>
      <h3>For developers</h3>
      <p>React and FastAPI run the app, with LangGraph, PostgreSQL and pgvector, Ollama or Jina embeddings, Groq for answers, and Tavily for web search through LLM tool calling.</p>
      <p><a href={API_DOCS_URL} target="_blank" rel="noopener noreferrer" className="text-link">API documentation</a></p>
    </section>
  </div>
}
