import { useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Bot, Copy, Play, Plus, Search, Square, Trash2 } from 'lucide-react'
import { useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { finished, post, put, remove, useData, useExecution, workspaceId } from './api'
import { useWorkspace } from './app'
import type { Agent, Choice, Dataset, Evaluation, EvaluationConfig, Execution, Metric, Provider, ProviderConfig } from './types'
import { Button, date, dollars, Empty, Failure, Field, Header, Loading, number, Panel, Status, useAction, words } from './ui'

export const metrics = ['correctness', 'relevance', 'faithfulness', 'context_precision', 'context_recall', 'hallucination',
  'semantic_similarity', 'tool_accuracy', 'task_completion', 'format']
export const defaultEvaluation: EvaluationConfig = { metrics, threshold: 70, weights: {} }
const kinds: Record<string, string> = { chat: 'Conversational', rag: 'Retrieval augmented', tools: 'Tool using', graph: 'Multi-step graph' }

function AgentSelect({ agents, value, onChange }: { agents?: Agent[]; value: string; onChange: (value: string) => void }) {
  return <Field label="Agent"><select required value={value} onChange={event => onChange(event.target.value)}>
    <option value="">Select an agent</option>{agents?.map(agent => <option key={agent.id} value={agent.id}>{agent.name}</option>)}
  </select></Field>
}
export function ModelFields({ providers, value, onChange, prefix = '', optional = false }: {
  providers: ProviderConfig[]; value?: Choice | null; onChange: (value: Choice | null) => void; prefix?: string; optional?: boolean
}) {
  const models = providers.find(item => item.provider === value?.provider)?.models || []
  return <div className="form-grid">
    <Field label={prefix + 'Provider'}><select value={value?.provider || ''} required={!optional}
      onChange={event => {
        const provider = event.target.value as Provider
        onChange(provider ? { provider, model: providers.find(item => item.provider === provider)?.models[0] || '' } : null)
      }}>
      <option value="">{optional ? 'Disabled' : 'Select provider'}</option>
      {providers.map(item => <option value={item.provider} key={item.provider}>{item.provider}</option>)}
    </select></Field>
    <Field label={prefix + 'Model'}>{models.length ? <select required={!!value?.provider} value={value?.model || ''}
      onChange={event => value && onChange({ ...value, model: event.target.value })}>
      <option value="">Select model</option>{models.map(model => <option value={model} key={model}>{model}</option>)}</select>
      : <input maxLength={100} disabled={!value?.provider} required={!!value?.provider} value={value?.model || ''}
        onChange={event => value && onChange({ ...value, model: event.target.value })} />}</Field>
  </div>
}
export function EvaluationFields({ value, onChange, providers }: { value: EvaluationConfig; onChange: (value: EvaluationConfig) => void; providers: ProviderConfig[] }) {
  const real = providers.filter(item => item.provider !== 'demo')
  return <div className="stack">
    <Field label="Passing score" help="Overall score out of 100"><input type="number" min="0" max="100" step="0.1" value={value.threshold}
      onChange={event => onChange({ ...value, threshold: Number(event.target.value) })} /></Field>
    <div className="metric-picker">
      {metrics.map(metric => <div key={metric} className="metric-pick">
        <label><input type="checkbox" checked={value.metrics.includes(metric)} onChange={event => {
          onChange({ ...value, metrics: event.target.checked ? [...value.metrics, metric] : value.metrics.filter(item => item !== metric) })
        }} />{words(metric)}</label>
        <input type="number" min="0" max="100" step="0.1" disabled={!value.metrics.includes(metric)} aria-label={words(metric) + ' weight'}
          value={value.weights[metric] ?? 1} onChange={event => onChange({ ...value, weights: { ...value.weights, [metric]: Number(event.target.value) } })} />
      </div>)}
    </div>
    {real.length > 0 && <>
      <ModelFields providers={real} value={value.judge} prefix="Judge " optional onChange={judge => onChange({ ...value, judge })} />
      <ModelFields providers={real} value={value.embedding} prefix="Embedding " optional onChange={embedding => onChange({ ...value, embedding })} />
    </>}
  </div>
}

export function Agents() {
  const { workspace } = useWorkspace()
  const agents = useData<Agent[]>('/agents')
  return <><Header title="Agents" description="Configure and version the agents you want to evaluate."
    actions={workspace.role !== 'viewer' && <Button asChild variant="primary"><Link to="/agents/new"><Plus size={16} /> New agent</Link></Button>} />
    <Failure error={agents.error} />{agents.isPending && <Loading />}
    {agents.data?.length ? <div className="agent-grid">{agents.data.map(agent => <Link className="agent-card panel" key={agent.id} to={'/agents/' + agent.id}>
      <div className="card-icon"><Bot size={21} /></div><h2>{agent.name}</h2>
      <p>{agent.description || kinds[agent.kind]}</p><div className="tags"><span>{agent.model}</span><span>{kinds[agent.kind]}</span></div>
    </Link>)}</div> : agents.data && <Panel><Empty title="No agents in this workspace" detail="Create an agent to start recording executions."
      action={workspace.role !== 'viewer' && <Button asChild variant="primary"><Link to="/agents/new">Create agent</Link></Button>} /></Panel>}</>
}

export function AgentEditor() {
  const { id } = useParams()
  const agent = useData<Agent>('/agents/' + id, { enabled: !!id })
  const providers = useData<ProviderConfig[]>('/providers')
  const datasets = useData<Dataset[]>('/datasets')
  if (providers.error || datasets.error || agent.error) return <Failure error={providers.error || datasets.error || agent.error} />
  if (!providers.data || !datasets.data || (id && !agent.data)) return <Loading />
  return <EditorForm key={id || 'new'} existing={agent.data} providers={providers.data} datasets={datasets.data} />
}

function EditorForm({ existing, providers, datasets }: { existing?: Agent; providers: ProviderConfig[]; datasets: Dataset[] }) {
  const { workspace } = useWorkspace()
  const action = useAction()
  const client = useQueryClient()
  const navigate = useNavigate()
  const [agent, setAgent] = useState<Agent>(existing || {
    id: '', name: '', description: '', instructions: '', provider: providers[0]?.provider || 'openai',
    model: providers[0]?.models[0] || '', kind: 'chat', temperature: .2, max_tokens: 1024, timeout: 60,
    retries: 0, tools: [], knowledge: [], memory: false, evaluation: defaultEvaluation, dataset_id: null,
  })
  const [knowledge, setKnowledge] = useState(agent.knowledge.join('\n\n'))
  const update = <K extends keyof Agent>(field: K, value: Agent[K]) => setAgent(old => ({ ...old, [field]: value }))
  const writable = workspace.role !== 'viewer'
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const { id, revision: _revision, sample: _sample, ...body } = agent
    const { created_at: _created, ...clean } = body as typeof body & { created_at?: string }
    const payload = { ...clean, knowledge: knowledge.split(/\n\s*\n/).map(item => item.trim()).filter(Boolean) }
    const value = await action.run(() => id ? put<Agent>('/agents/' + id, payload) : post<Agent>('/agents', payload))
    if (value) {
      client.setQueryData([workspace.id, '/agents/' + value.id], value)
      void client.invalidateQueries({ queryKey: [workspace.id, '/agents'] })
      navigate('/agents/' + value.id)
    }
  }
  async function archive() {
    if (!existing || !window.confirm('Archive this agent? Its execution history will remain available.')) return
    const result = await action.run(async () => { await remove('/agents/' + existing.id); return true })
    if (result) { void client.invalidateQueries({ queryKey: [workspace.id, '/agents'] }); navigate('/agents') }
  }
  async function duplicate() {
    const result = await action.run(() => post<Agent>('/agents/' + existing?.id + '/duplicate'))
    if (result) { void client.invalidateQueries({ queryKey: [workspace.id, '/agents'] }); navigate('/agents/' + result.id) }
  }
  return <>
    <Link className="back-link" to="/agents"><ArrowLeft size={15} /> Agents</Link>
    <Header title={existing?.name || 'Create agent'} description={existing ? 'Revision ' + existing.revision : 'Choose a model and configure how your agent runs.'}
      actions={existing && writable && <><Button asChild><Link to={'/playground?agent=' + existing.id}><Play size={15} /> Playground</Link></Button>
        <Button onClick={duplicate}><Copy size={15} /> Duplicate</Button><Button variant="danger" onClick={archive}><Trash2 size={15} /> Archive</Button></>} />
    {!providers.length && <Panel><Empty title="Connect a model provider first" detail="Add provider credentials or configure a local Ollama server."
      action={<Button asChild variant="primary"><Link to="/settings">Provider settings</Link></Button>} /></Panel>}
    {(providers.length > 0 || existing) && <form className="stack" onSubmit={save}>
      <fieldset disabled={!writable} className="stack">
        <Panel title="Agent and model"><div className="panel-body stack">
          <Field label="Agent name"><input required maxLength={100} value={agent.name} onChange={event => update('name', event.target.value)} /></Field>
          <ModelFields providers={providers} value={agent} onChange={value => value && setAgent(old => ({ ...old, ...value }))} />
          <Field label="Instructions (optional)"><textarea rows={4} maxLength={12000} value={agent.instructions}
            onChange={event => update('instructions', event.target.value)} /></Field>
        </div></Panel>
        <details className="advanced-panel"><summary>Advanced settings</summary><div className="stack">
          <Field label="Description"><input maxLength={2000} value={agent.description} onChange={event => update('description', event.target.value)} /></Field>
          <Field label="Agent type"><select value={agent.kind} onChange={event => update('kind', event.target.value)}>
            {Object.entries(kinds).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></Field>
          <div className="form-grid four">{([['temperature', 'Temperature', 0, 2, .1], ['max_tokens', 'Max output tokens', 1, 32768, 1],
            ['timeout', 'Timeout (seconds)', 2, 300, 1], ['retries', 'Provider retries', 0, 3, 1]] as const).map(([key, label, min, max, increment]) =>
            <Field key={key} label={label}><input required type="number" min={min} max={max} step={increment} value={agent[key]}
              onChange={event => update(key, Number(event.target.value))} /></Field>)}</div>
          <Field label="Assigned dataset"><select value={agent.dataset_id || ''} onChange={event => update('dataset_id', event.target.value || null)}>
            <option value="">None</option>{datasets.map(dataset => <option key={dataset.id} value={dataset.id}>{dataset.name}</option>)}</select></Field>
          <label className="check"><input type="checkbox" checked={agent.memory} onChange={event => update('memory', event.target.checked)} /> Enable playground conversation memory</label>
          {['tools', 'graph'].includes(agent.kind) && <div className="inline-checks">{['calculator', 'word_count'].map(tool => <label key={tool} className="check">
            <input type="checkbox" checked={agent.tools.includes(tool)} onChange={event => update('tools',
              event.target.checked ? [...agent.tools, tool] : agent.tools.filter(value => value !== tool))} />{words(tool)}</label>)}</div>}
          {['rag', 'graph'].includes(agent.kind) && <Field label="Knowledge passages" help="Separate passages with a blank line."><textarea rows={5} value={knowledge} onChange={event => setKnowledge(event.target.value)} /></Field>}
        </div></details>
        <details className="advanced-panel"><summary>Evaluation settings</summary>
          <EvaluationFields value={agent.evaluation} onChange={value => update('evaluation', value)} providers={providers} />
        </details>
      </fieldset>
      <Failure error={action.error} />
      <div className="actions">{writable && <Button variant="primary" disabled={action.busy}>
        {existing ? 'Save changes' : 'Create agent'}</Button>}</div>
    </form>}
  </>
}

export function Playground({ openDemo }: { openDemo: () => void }) {
  const [params] = useSearchParams()
  const agents = useData<Agent[]>('/agents')
  const { workspace } = useWorkspace()
  const [agent, setAgent] = useState(params.get('agent') || '')
  const [id, setId] = useState('')
  const [prompt, setPrompt] = useState('')
  const [memoryEnabled, setMemoryEnabled] = useState(false)
  const promptInput = useRef<HTMLTextAreaElement>(null)
  const referenceInput = useRef<HTMLTextAreaElement>(null)
  const contextInput = useRef<HTMLTextAreaElement>(null)
  const referenceDetails = useRef<HTMLDetailsElement>(null)
  const action = useAction()
  const execution = useExecution(id)
  const selectedAgent = agents.data?.find(item => item.id === agent)
  const starters = (agents.data || []).flatMap(item => item.sample ? [{ agent: item, sample: item.sample }] : [])
    .sort((a, b) => a.sample.order - b.sample.order)

  function selectAgent(value: string) {
    setAgent(value)
    setMemoryEnabled(false)
    setId('')
  }

  function loadExample(item: Agent, sample: NonNullable<Agent['sample']>) {
    selectAgent(item.id)
    setPrompt(sample.prompt)
    if (referenceInput.current) referenceInput.current.value = sample.reference || ''
    if (contextInput.current) contextInput.current.value = sample.context.join('\n\n')
    if (referenceDetails.current) referenceDetails.current.open = Boolean(sample.context.length)
    promptInput.current?.focus()
  }

  async function execute(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    const result = await action.run(() => post<Execution>('/executions', { agent_id: agent, case: {
      prompt, reference: String(fields.get('reference') || '').trim() || null,
      context: String(fields.get('context') || '').split(/\n\s*\n/).map(item => item.trim()).filter(Boolean),
    }, previous_id: memoryEnabled && execution.data?.status === 'COMPLETED' ? id : null }))
    if (result) setId(result.id)
  }
  return <><Header title="Playground" description="Choose an agent, run a prompt, and inspect the result." />
    <Failure error={agents.error || action.error || execution.error} />
    {agents.isPending && <Loading />}
    {agents.data?.length === 0 && <Panel><Empty title="No agents to run" detail={workspace.role === 'owner' && !workspace.demo
      ? 'Save a provider with a model ID to add three starter agents, or open the demo to try examples right away.' : undefined}
      action={<div className="actions">
        {!workspace.demo && <Button variant="primary" onClick={openDemo}>Open demo</Button>}
        {workspace.role === 'owner' && !workspace.demo && <Button asChild><Link to="/settings#providers">Connect a model</Link></Button>}
        {workspace.role !== 'viewer' && <Button asChild><Link to="/agents/new">Create agent</Link></Button>}
      </div>} /></Panel>}
    {!!starters.length && <section aria-labelledby="starter-agents-heading" className="starter-agents">
      <h2 id="starter-agents-heading">Starter agents</h2>
      <div className="agent-grid">{starters.map(({ agent: item, sample }) =>
        <button key={item.id} type="button" className="panel starter-card" onClick={() => loadExample(item, sample)}
          aria-pressed={agent === item.id} disabled={action.busy}>
          <span><strong>{item.name}</strong><small>{item.description}</small></span><Play size={16} aria-hidden="true" />
        </button>)}</div>
    </section>}
    {!!agents.data?.length && <div className="split">
      <Panel title="Input"><form className="panel-body stack" onSubmit={execute}>
        <AgentSelect agents={agents.data} value={agent} onChange={selectAgent} />
        <Field label="Prompt"><textarea ref={promptInput} required rows={7} maxLength={24000} placeholder="Enter a prompt or load a starter example…" value={prompt}
          onChange={event => setPrompt(event.target.value)} /></Field>
        <details ref={referenceDetails}><summary>Reference answer and context</summary><div className="stack detail-content">
          <Field label="Expected answer"><textarea ref={referenceInput} name="reference" rows={2} maxLength={24000} /></Field>
          <Field label="Reference context" help="Separate excerpts with a blank line."><textarea ref={contextInput} name="context" rows={3} /></Field>
        </div></details>
        {selectedAgent?.memory && <label className="check"><input type="checkbox" checked={memoryEnabled}
          onChange={event => setMemoryEnabled(event.target.checked)} /> Continue the previous execution</label>}
        <Button variant="primary" disabled={action.busy || workspace.role === 'viewer' || (!!id && !finished(execution.data?.status))}><Play size={15} /> Run agent</Button>
      </form></Panel>
      <Panel title="Response" action={execution.data && <Status value={execution.data.status} />}>
        {execution.data ? <div className="panel-body stack">
          <pre className="result-text">{execution.data.output || execution.data.error || 'Waiting for the model response…'}</pre>
          <div className="actions"><Button asChild><Link to={'/traces/' + id}>Inspect trace</Link></Button>
            {!finished(execution.data.status) && workspace.role !== 'viewer' && <Button onClick={() => void action.run(async () => {
              await post('/executions/' + id + '/cancel'); await execution.refetch()
            })}><Square size={14} /> Cancel</Button>}</div>
        </div> : id ? <Loading /> : <Empty title="No response yet" detail="Submit a prompt to see your agent’s response." />}
      </Panel>
    </div>}
  </>
}

export function MetricsTable({ items }: { items: Metric[] }) {
  if (!items.length) return <Empty title="No metrics selected" />
  return <div className="table-wrap"><table><thead><tr><th>Metric</th><th>Score</th><th>Method</th><th>Explanation</th></tr></thead>
    <tbody>{items.map(item => <tr key={item.id}>
      <td>{words(item.metric)}</td><td>{number(item.score, 3)}</td><td>{words(item.method)}</td>
      <td>{item.explanation}{!!item.evidence.length && <details><summary>Source evidence</summary>
        <pre>{JSON.stringify(item.evidence, null, 2)}</pre></details>}</td>
    </tr>)}</tbody></table></div>
}

export function Evaluations() {
  const { workspace } = useWorkspace()
  const [params] = useSearchParams()
  const providers = useData<ProviderConfig[]>('/providers')
  const executions = useData<Execution[]>('/executions?status=COMPLETED')
  const evaluations = useData<Evaluation[]>('/evaluations')
  const [id, setId] = useState(params.get('execution') || '')
  const [config, setConfig] = useState(defaultEvaluation)
  const action = useAction()
  return <><Header title="Evaluations" description="Set metric weights and passing thresholds, then evaluate a completed execution." />
    <Failure error={action.error || providers.error || executions.error || evaluations.error} />
    {(providers.isPending || executions.isPending || evaluations.isPending) && <Loading />}
    {workspace.role !== 'viewer' && <Panel title="Run evaluation"><form className="panel-body stack" onSubmit={event => {
      event.preventDefault()
      void action.run(async () => { await post('/evaluations/run', { execution_id: id, config }); await evaluations.refetch() })
    }}>
      <Field label="Execution"><select required value={id} onChange={event => setId(event.target.value)}>
        <option value="">Select a completed execution</option>{executions.data?.map(row =>
          <option key={row.id} value={row.id}>{row.case.prompt.slice(0, 75)} · {row.id.slice(0, 8)}</option>)}</select></Field>
      <EvaluationFields value={config} onChange={setConfig} providers={providers.data || []} />
      <Button variant="primary" disabled={!id || action.busy}>Run evaluation</Button>
    </form></Panel>}
    <Panel title="Evaluation history">{evaluations.data?.length ? <div className="panel-body stack">{evaluations.data.map(item =>
      <details key={item.id}><summary>{date(item.created_at)} · {number(item.score, 1)} / 100 · {item.passed == null ? 'Unscored' : item.passed ? 'Passed' : 'Failed'}</summary>
        <Link className="back-link" to={'/traces/' + item.execution_id}>Inspect execution</Link><MetricsTable items={item.metrics} /></details>)}</div>
      : <Empty title="No evaluations recorded" />}</Panel>
  </>
}

export function Traces() {
  const { id } = useParams()
  return id ? <TraceDetails id={id} /> : <TraceList />
}
function TraceList() {
  const [params, setParams] = useSearchParams()
  const q = params.get('q') || ''
  const agents = useData<Agent[]>('/agents')
  const [status, setStatus] = useState('')
  const [model, setModel] = useState('')
  const [agent, setAgent] = useState('')
  const [slow, setSlow] = useState('')
  const [page, setPage] = useState(0)
  const path = '/traces?' + new URLSearchParams({ q, status, model, agent, ...(slow ? { slow_ms: slow } : {}),
    limit: '30', offset: String(page * 30) })
  const traces = useData<Execution[]>(path, { interval: 6000 })
  return <><Header title="Run history" description="Open a run to see its output, trace and score." />
    <div className="filters">
      <Field label="Search"><div className="input-icon"><Search size={15} /><input value={q} onChange={event => {
        setPage(0); setParams(event.target.value ? { q: event.target.value } : {}, { replace: true })
      }} placeholder="Prompt, output or ID" /></div></Field>
      <Field label="Status"><select value={status} onChange={event => { setStatus(event.target.value); setPage(0) }}>
        <option value="">All statuses</option>{['COMPLETED', 'FAILED', 'TIMED_OUT', 'CANCELLED', 'RUNNING', 'QUEUED'].map(item => <option key={item}>{item}</option>)}</select></Field>
    </div>
    <details className="advanced-panel"><summary>More filters</summary><div className="form-grid">
      <Field label="Agent"><select value={agent} onChange={event => { setAgent(event.target.value); setPage(0) }}>
        <option value="">All agents</option>{agents.data?.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></Field>
      <Field label="Model"><input value={model} onChange={event => { setModel(event.target.value); setPage(0) }} /></Field>
      <Field label="Minimum latency (ms)"><input type="number" min={0} value={slow} onChange={event => { setSlow(event.target.value); setPage(0) }} /></Field>
    </div></details>
    <Failure error={traces.error || agents.error} />{traces.isPending && <Loading />}
    <Panel title="Execution history">{traces.data?.length ? <div className="table-wrap"><table>
      <thead><tr><th>Execution</th><th>Prompt</th><th>Model</th><th>Status</th><th>Latency</th><th>Created</th></tr></thead>
      <tbody>{traces.data.map(item => <tr key={item.id}><td><Link className="mono" to={'/traces/' + item.id}>{item.id.slice(0, 8)}</Link></td>
        <td className="truncate-cell">{item.case.prompt}</td><td>{item.model}</td><td><Status value={item.status} /></td>
        <td>{number(item.latency_ms)} ms</td><td>{date(item.created_at)}</td></tr>)}</tbody></table></div>
      : traces.data && <Empty title="No executions match these filters" />}
    {Boolean(page || traces.data?.length === 30) && <div className="panel-body actions"><Button disabled={!page} onClick={() => setPage(page - 1)}>Previous</Button>
      <span>Page {page + 1}</span><Button disabled={traces.data?.length !== 30} onClick={() => setPage(page + 1)}>Next</Button></div>}</Panel>
  </>
}

function TraceDetails({ id }: { id: string }) {
  const trace = useExecution(id)
  const agents = useData<Agent[]>('/agents')
  const { workspace } = useWorkspace()
  const action = useAction()
  const client = useQueryClient()
  if (trace.error) return <Failure error={trace.error} />
  const row = trace.data
  if (!row) return <Loading />
  const agent = agents.data?.find(item => item.id === row.agent_id)
  return <><Link className="back-link" to="/traces"><ArrowLeft size={15} /> Traces</Link>
    <Header title={'Execution ' + id.slice(0, 8)} description={(agent?.name || 'Agent ' + row.agent_id.slice(0, 8)) + ' · ' + row.provider + '/' + row.model}
      actions={<><Status value={row.status} />{workspace.role !== 'viewer' && !finished(row.status) && <Button variant="danger" disabled={action.busy}
        onClick={() => void action.run(async () => {
          await post('/executions/' + row.id + '/cancel')
          await client.invalidateQueries({ queryKey: [workspaceId(), '/traces/' + id] })
        })}>Cancel run</Button>}</>} />
    <Failure error={action.error || row.error} />
    <div className="split"><Panel title="Input"><div className="panel-body result-text">{row.case.prompt}</div></Panel>
      <Panel title="Output"><div className="panel-body result-text">{row.output || 'No output recorded.'}</div></Panel></div>
    <Panel title="Measurements"><dl className="definition-grid panel-body">
      <div><dt>Latency</dt><dd>{number(row.latency_ms)} ms</dd></div><div><dt>Input tokens</dt><dd>{number(row.input_tokens)}</dd></div>
      <div><dt>Output tokens</dt><dd>{number(row.output_tokens)}</dd></div><div><dt>Estimated cost</dt><dd>{dollars(row.estimated_cost)}</dd></div>
      <div><dt>Started</dt><dd>{date(row.started_at)}</dd></div><div><dt>Finished</dt><dd>{date(row.finished_at)}</dd></div>
      <div><dt>Execution ID</dt><dd className="mono">{row.id}</dd></div><div><dt>Correlation ID</dt><dd className="mono">{row.correlation_id}</dd></div>
    </dl></Panel>
    <Panel title="Timeline">{row.events?.length ? <ol className="timeline">{row.events.map(event =>
      <li key={event.id}><details><summary><strong>{words(event.type)}</strong><span>{date(event.created_at)} · {event.status}
        {event.duration_ms != null ? ' · ' + number(event.duration_ms, 1) + ' ms' : ''}</span></summary>
        <pre>{JSON.stringify(event.details, null, 2)}</pre></details></li>)}</ol> : <Empty title="No events recorded yet" />}</Panel>
    <Panel title="Evaluation results" action={workspace.role !== 'viewer' && row.status === 'COMPLETED' &&
      <Button asChild variant="ghost"><Link to={'/evaluations?execution=' + row.id}>Re-evaluate</Link></Button>}>
      {row.evaluations?.length ? <div className="panel-body stack">{row.evaluations.map(item =>
      <details key={item.id} open={item === row.evaluations?.[0]}><summary>{number(item.score, 1)} / 100 · {item.passed == null ? 'Unscored' : item.passed ? 'Passed' : 'Failed'}</summary>
        <MetricsTable items={item.metrics} /></details>)}</div> : <Empty title="No evaluation results" />}</Panel>
  </>
}
