import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client.ts'
import type { RecentMetricOut } from '../api/types.ts'
import { useShell } from '../hooks/shell.ts'
import { PageActions } from './PageActions.tsx'
import { Badge } from './ui/Badge.tsx'
import { Button } from './ui/Button.tsx'
import { Card } from './ui/Card.tsx'
import { EmptyState } from './ui/EmptyState.tsx'
import { Skeleton, SkeletonLine } from './ui/Skeleton.tsx'

const clock = new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' })
const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'short', timeStyle: 'medium' })
const count = new Intl.NumberFormat()
const percent = new Intl.NumberFormat(undefined, { style: 'percent', maximumFractionDigits: 1 })
const currency = new Intl.NumberFormat(undefined, { style: 'currency', currency: 'USD', maximumFractionDigits: 4 })
const latency = (value: number) => count.format(Math.round(value)) + ' ms'
const seconds = new Intl.NumberFormat(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
// Stat tiles are narrow, so long latencies read as seconds instead of wrapping.
const latencyStat = (value: number) => value < 1000 ? latency(value) : seconds.format(value / 1000) + ' s'
const providerNames: Record<string, string> = { groq: 'Groq', 'groq-fallback': 'Groq fallback', ollama: 'Ollama' }
const providerClasses: Record<string, string> = { groq: 'provider-groq', 'groq-fallback': 'provider-fallback', ollama: 'provider-ollama' }

function providerName(provider: string | null): string {
  return provider ? providerNames[provider] ?? provider : 'No provider'
}

function providerClass(provider: string | null): string {
  return (provider && providerClasses[provider]) || 'provider-other'
}

function LatencyChart({ rows }: { rows: RecentMetricOut[] }) {
  if (!rows.length) return <EmptyState compact title="No requests yet" description="Ask a question to record its latency." />
  const ordered = [...rows].reverse()
  const maximum = Math.max(100, ...ordered.map((row) => row.latency_ms))
  const outer = 700
  const top = 10
  const bottom = 142
  const points = ordered.map((row, index) => ({
    row,
    x: ordered.length === 1 ? outer / 2 : 8 + index * (outer - 16) / (ordered.length - 1),
    y: bottom - row.latency_ms / maximum * (bottom - top),
  }))
  const linePoints = points.map(({ x, y }) => x + ',' + y).join(' ')
  const providers = [...new Set(ordered.map((row) => row.provider))]
  return (
    <figure>
      <div className="chart-body">
        <div className="chart-axis tabular" aria-hidden="true">
          <span>{latency(maximum)}</span><span>{latency(maximum / 2)}</span><span>0 ms</span>
        </div>
        <svg className="latency-chart" viewBox="0 0 700 152" preserveAspectRatio="none"
          role="img" aria-label="Latency by recent request, with refused requests marked by crosses">
          {[top, (bottom + top) / 2, bottom].map((y) => <line key={y} x1="0" x2="700" y1={y} y2={y} className="chart-grid" />)}
          {points.length > 1 && <>
            <polygon className="chart-area" points={`${points[0].x},${bottom} ${linePoints} ${points[points.length - 1].x},${bottom}`} />
            <polyline className="chart-line" points={linePoints} />
          </>}
          {points.map(({ row, x, y }, index) => (
            <g key={row.created_at + '-' + index} className={providerClass(row.provider)}>
              <title>{[dateTime.format(new Date(row.created_at)), latency(row.latency_ms), providerName(row.provider),
                row.refused && 'Refused'].filter(Boolean).join(' · ')}</title>
              {row.refused
                ? <path d={`M ${x - 4} ${y - 4} l 8 8 M ${x - 4} ${y + 4} l 8 -8`} className="chart-cross" />
                : <circle cx={x} cy={y} r="3.5" className="chart-point" />}
            </g>
          ))}
        </svg>
      </div>
      <div className="chart-time tabular" aria-hidden="true">
        <span>{clock.format(new Date(ordered[0].created_at))}</span>
        <span>{ordered.length > 1 && clock.format(new Date(ordered[ordered.length - 1].created_at))}</span>
      </div>
      <figcaption className="chart-legend">
        {providers.map((provider) => <span key={provider ?? 'none'} className={providerClass(provider)}>
          <i className="legend-dot" />{providerName(provider)}
        </span>)}
        <span><span className="chart-refused" aria-hidden="true">×</span> Refused</span>
      </figcaption>
      <ol className="sr-only">
        {ordered.map((row, index) => <li key={row.created_at + '-' + index}>
          {dateTime.format(new Date(row.created_at))}, {latency(row.latency_ms)}, {providerName(row.provider)}
          {row.refused ? ', refused' : ''}
        </li>)}
      </ol>
    </figure>
  )
}

function Providers({ counts }: { counts: Record<string, number> }) {
  const entries = Object.keys(counts).sort((first, second) => counts[second] - counts[first])
  const total = Object.values(counts).reduce((sum, value) => sum + value, 0)
  if (!entries.length) return <EmptyState compact title="No answers yet" description="Providers appear after the first answer." />
  return (
    <div className="provider-breakdown">
      <div className="provider-track" aria-hidden="true">
        {entries.map((provider) => <span key={provider} className={providerClass(provider)}
          style={{ width: total ? (counts[provider] / total) * 100 + '%' : '0%' }} />)}
      </div>
      <ul>
        {entries.map((provider) => <li key={provider}>
          <span className={providerClass(provider)}><i className="legend-dot" />{providerName(provider)}</span>
          <span className="tabular">{count.format(counts[provider])}</span>
        </li>)}
      </ul>
    </div>
  )
}

export function InsightsPage() {
  const { ownerId } = useShell()
  const metrics = useQuery({
    queryKey: ['metrics', ownerId],
    queryFn: ({ signal }) => api.metrics(signal), refetchInterval: 15_000,
  })
  const recent = useQuery({
    queryKey: ['metrics-recent', ownerId],
    queryFn: ({ signal }) => api.recentMetrics(signal), refetchInterval: 15_000,
  })
  const data = metrics.data
  const stats = [
    ['Requests', data && count.format(data.total_requests)],
    ['p50 latency', data && latencyStat(data.p50_latency_ms)],
    ['p95 latency', data && latencyStat(data.p95_latency_ms)],
    ['Error rate', data && percent.format(data.error_rate)],
    ['Refusal rate', data && percent.format(data.refusal_rate)],
    ['Web search rate', data && percent.format(data.web_search_rate)],
    ['Avg web search', data && (data.web_search_rate > 0 ? latencyStat(data.avg_web_search_ms) : '–')],
    ['Estimated cost', data && currency.format(data.estimated_cost_usd)],
  ]
  return (
    <div className="page-container standard-page">
      {data?.window === 'last_7_days' && <PageActions><Badge>Last 7 days</Badge></PageActions>}
      {metrics.isError && <EmptyState tone="error" title="Could not load metrics."
        actions={<Button size="sm" onClick={() => { void metrics.refetch() }}>Retry</Button>} />}
      <Card>
        <dl className="stats-grid" aria-busy={metrics.isPending}>
          {stats.map(([label, value]) => <div className="stat" key={label}>
            <dt>{label}</dt>
            <dd>{metrics.isPending ? <SkeletonLine /> : value ?? '–'}</dd>
          </div>)}
        </dl>
      </Card>
      <div className="insight-grid">
        <Card as="section" padded className="insight-panel">
          <div className="section-heading"><h2>Recent latency</h2><span className="muted text-xs">Last 50 requests</span></div>
          {recent.isPending && <Skeleton lines={4} label="Loading recent latency" />}
          {recent.isError && <EmptyState compact tone="error" title="Could not load recent latency."
            actions={<Button size="sm" onClick={() => { void recent.refetch() }}>Retry</Button>} />}
          {recent.isSuccess && <LatencyChart rows={recent.data} />}
        </Card>
        <Card as="section" padded className="insight-panel">
          <div className="section-heading"><h2>Providers</h2></div>
          {metrics.isPending ? <Skeleton lines={2} label="Loading providers" /> : <Providers counts={data?.provider_counts ?? {}} />}
        </Card>
      </div>
    </div>
  )
}
