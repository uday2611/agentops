import { Activity, ArrowRight, ArrowUpRight, BadgeCheck, Box, CircleDollarSign, Clock3, Play, Sparkles } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Area, AreaChart, Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useData } from './api'
import { useWorkspace } from './app'
import type { Agent, Analytics } from './types'
import { Button, date, dollars, Empty, Failure, Header, Loading, number, Panel, Status } from './ui'

const marks = { total: 'Executions', successful: 'Successful', failed: 'Failed', latency_ms: 'Latency',
  tokens: 'Tokens', estimated_cost: 'Estimated cost', score: 'Evaluation score' }

export function Graph({ data, fields, bars = false, chartId }: {
  data: object[]; fields: { key: keyof typeof marks; color: string }[]; bars?: boolean; chartId: string
}) {
  if (!data.length || !data.some(value => fields.some(({ key }) => (value as Record<string, unknown>)[key] != null))) {
    return <Empty title="No measurements in this period" detail="Execution data appears here after your agents run." />
  }
  const common = <>
    <CartesianGrid vertical={false} stroke="var(--border)" strokeDasharray="4 4" />
    <XAxis dataKey="label" stroke="var(--muted)" axisLine={false} tickLine={false} tick={{ fontSize: 11 }} minTickGap={16} />
    <YAxis stroke="var(--muted)" axisLine={false} tickLine={false} tick={{ fontSize: 11 }} width={46} />
    <Tooltip contentStyle={{ background: 'var(--panel)', border: '1px solid var(--border)', borderRadius: 8 }}
      formatter={(value: number) => number(value, 6)} />
  </>
  return <div className="graph" role="img" aria-label={fields.map(field => marks[field.key]).join(', ') + ' chart'}>
    <ResponsiveContainer width="100%" height="100%">
      {bars ? <BarChart data={data} margin={{ right: 10, top: 12 }}>{common}
        {fields.map(({ key, color }) => <Bar key={key} dataKey={key} name={marks[key]} fill={color} radius={[4, 4, 0, 0]}
          maxBarSize={46} isAnimationActive={false} />)}
      </BarChart> : <AreaChart data={data} margin={{ right: 12, top: 12 }}>
        <defs>{fields.map(({ key, color }) => <linearGradient key={key} id={chartId + key} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={color} stopOpacity={0.32} /><stop offset="100%" stopColor={color} stopOpacity={0.02} />
        </linearGradient>)}</defs>
        {common}{fields.map(({ key, color }) => <Area key={key} dataKey={key} name={marks[key]} type="monotone"
          stroke={color} fill={'url(#' + chartId + key + ')'} strokeWidth={2} dot={data.length === 1} isAnimationActive={false} />)}
      </AreaChart>}
    </ResponsiveContainer>
  </div>
}

export function Stat({ label, value, icon, note }: { label: string; value: ReactNode; icon: ReactNode; note?: string }) {
  return <div className="stat"><div className="stat-header">{label}<span>{icon}</span></div><strong>{value}</strong>{note && <small>{note}</small>}</div>
}


function useAnalytics(cost = false) {
  const [days, setDays] = useState('30')
  const params = new URLSearchParams()
  if (days !== '30') {
    const start = new Date()
    start.setUTCDate(start.getUTCDate() - Number(days))
    params.set('start', start.toISOString().slice(0, 10) + 'T00:00:00Z')
  }
  const query = useData<Analytics>('/analytics/' + (cost ? 'cost' : 'overview') + '?' + params, { interval: 5000 })
  return { query, days, setDays }
}

function DateRange({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  return <select aria-label="Date range" value={value} onChange={event => onChange(event.target.value)}>
    <option value="7">Last 7 days</option><option value="30">Last 30 days</option><option value="90">Last 90 days</option>
  </select>
}

export function Overview({ openDemo }: { openDemo: () => void }) {
  const { workspace } = useWorkspace()
  const { query, days, setDays } = useAnalytics()
  const agents = useData<Agent[]>('/agents')
  const names = new Map(agents.data?.map(agent => [agent.id, agent.name]))
  const summary = query.data?.summary
  const recent = query.data?.recent.slice(0, 5) || []
  return <>
    <Header title="Overview" actions={<>
      <Button asChild variant="primary"><Link to="/playground"><Play size={16} />Open Playground</Link></Button>
      {!workspace.demo && <Button onClick={openDemo}>Open demo</Button>}
    </>} />
    <Failure error={query.error || agents.error} />
    {query.isPending && <Loading />}
    {summary && <>
      <div className="dashboard-title"><h2>Run summary</h2><DateRange value={days} onChange={setDays} /></div>
      <div className="stats-grid dashboard-stats">
        <Stat label="Total executions" value={number(summary.total)} icon={<Activity size={17} />} />
        <Stat label="Successful" value={number(summary.successful)} icon={<BadgeCheck size={17} />} note="Completed executions" />
        <Stat label="Average score" value={number(summary.score, 1)} icon={<Sparkles size={17} />} note="Out of 100" />
        <Stat label="Estimated cost" value={dollars(summary.estimated_cost)} icon={<CircleDollarSign size={17} />} />
      </div>
      <Panel title="Recent runs" action={<Button asChild variant="ghost"><Link to="/traces">View all <ArrowRight size={15} /></Link></Button>}>
          {recent.length ? <ul className="run-list">{recent.map(row => <li key={row.id}>
            <Link to={'/traces/' + row.id}>
              <span className="run-icon"><Box size={17} /></span>
              <span className="run-name"><strong>{names.get(row.agent_id) || row.model}</strong><small>{date(row.created_at)}</small></span>
              <Status value={row.status} />
            </Link>
          </li>)}</ul> : <Empty title="No runs yet" detail="Run an agent to see its result and trace here." />}
      </Panel>
    </>}
  </>
}

export function Usage() {
  const { query, days, setDays } = useAnalytics(true)
  const data = query.data
  const summary = data?.summary
  return <>
    <Header title="Usage" description="Reported tokens and estimated model costs."
      actions={<DateRange value={days} onChange={setDays} />} />
    <Failure error={query.error} />{query.isPending && <Loading />}
    {summary && <div className="stats-grid">
      <Stat label="Estimated cost" value={dollars(summary.estimated_cost)} icon={<CircleDollarSign size={17} />}
        note={summary.cost_coverage + ' priced executions'} />
      <Stat label="Input tokens" value={number(summary.input_tokens)} icon={<ArrowRight size={17} />} />
      <Stat label="Output tokens" value={number(summary.output_tokens)} icon={<ArrowUpRight size={17} />} />
      <Stat label="Average latency" value={summary.latency_ms == null ? '?' : number(summary.latency_ms) + ' ms'} icon={<Clock3 size={17} />} />
    </div>}
    <Panel title="Usage by model" action={<Button asChild variant="ghost"><Link to="/settings#pricing">Pricing</Link></Button>}>
      {data?.models.length ? <div className="table-wrap"><table><thead><tr><th>Model</th><th>Runs</th><th>Tokens</th><th>Estimated USD</th></tr></thead>
        <tbody>{data.models.map(row => <tr key={row.label}><td>{row.label}</td><td>{row.total}</td>
          <td>{number(row.tokens)}</td><td>{dollars(row.estimated_cost)}</td></tr>)}</tbody></table></div>
        : !query.isPending && <Empty title="No model usage to display" />}
    </Panel>
  </>
}
