// web_search runs only when the model decides to search; writing follows a search.
const stages: Record<string, string> = {
  guard_input: 'Checking the question',
  retrieve: 'Searching documents',
  agent_decide: 'Deciding whether to search the web',
  web_search: 'Searching the web',
  writing: 'Writing the answer',
  validate_output: 'Verifying citations',
  refuse: 'Preparing the response',
}
const route = Object.keys(stages).filter((stage) => stage !== 'refuse')

export function PipelineProgress({ completed }: { completed: string[] }) {
  const current = completed.at(-1)
  const done = completed.slice(0, -1)
  const label = current ? stages[current] ?? 'Working on the question' : 'Sending the question'
  return (
    <div className="pipeline-progress" role="status" aria-label={label}>
      <span className="pipeline-steps" aria-hidden="true">
        {route.map((stage) => <span key={stage} title={stages[stage]}
          className={done.includes(stage) ? 'pipeline-dot complete' : stage === current ? 'pipeline-dot current' : 'pipeline-dot'} />)}
      </span>
      <span>{label}</span>
    </div>
  )
}
