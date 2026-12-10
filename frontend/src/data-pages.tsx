import { useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Database, Download, Play, Plus, Upload } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { CartesianGrid, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis } from 'recharts'
import { call, download, post, put, remove, useData } from './api'
import { useWorkspace } from './app'
import { defaultEvaluation, EvaluationFields, MetricsTable, ModelFields } from './agent-pages'
import { Graph, Stat } from './overview'
import type { Agent, Benchmark, BenchmarkDetail, Choice, Dataset, EvaluationConfig, ProviderConfig, TestCase } from './types'
import { Button, date, dollars, Empty, Failure, Field, Header, Loading, number, Panel, Status, useAction } from './ui'

export function Datasets() {
  const { id } = useParams()
  return id ? <DatasetDetail key={id} id={id} /> : <DatasetList />
}
function DatasetList() {
  const { workspace } = useWorkspace()
  const data = useData<Dataset[]>('/datasets')
  const action = useAction()
  const navigate = useNavigate()
  const [creating, create] = useState(false)
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const value = await action.run(() => post<Dataset>('/datasets', Object.fromEntries(form)))
    if (value) { void data.refetch(); navigate('/datasets/' + value.id) }
  }
  async function seed() {
    const value = await action.run(() => post<Dataset>('/datasets/sample'))
    if (value) { void data.refetch(); navigate('/datasets/' + value.id) }
  }
  return <><Header title="Datasets" description="Manage reference prompts, expected answers and validation cases."
    actions={workspace.role !== 'viewer' && <><Button onClick={seed} disabled={action.busy}>Import sample dataset</Button>
      <Button variant="primary" onClick={() => create(!creating)}><Plus size={16} /> New dataset</Button></>} />
    <Failure error={data.error || action.error} />
    {creating && <Panel title="Create dataset"><form className="panel-body stack" onSubmit={save}>
      <Field label="Name"><input name="name" required maxLength={100} /></Field><Field label="Description"><textarea name="description" rows={3} maxLength={2000} /></Field>
      <Button variant="primary" disabled={action.busy}>Create dataset</Button></form></Panel>}
    {data.isPending && <Loading />}
    {data.data?.length ? <div className="agent-grid">{data.data.map(item => <Link className="agent-card panel" key={item.id} to={'/datasets/' + item.id}>
      <div className="card-icon"><Database size={21} /></div><h2>{item.name}</h2><p>{item.description}</p><div className="tags"><span>{item.case_count} test cases</span></div>
    </Link>)}</div> : data.data && <Panel><Empty title="No datasets in this workspace" detail="Import a sample or create a dataset for your own benchmarks." /></Panel>}
  </>
}

function CaseForm({ initial, save, busy }: { initial?: TestCase; save: (value: TestCase) => Promise<void>; busy: boolean }) {
  const [error, setError] = useState<unknown>()
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const read = (name: string) => String(data.get(name) || '').trim()
    try {
      const json = (name: string, fallback: unknown) => {
        const text = read(name)
        try { return text ? JSON.parse(text) : fallback }
        catch { throw new Error(name + ' must contain valid JSON') }
      }
      setError(null)
      await save({ prompt: read('prompt'), reference: read('reference') || null,
        context: read('context').split(/\n\s*\n/).filter(Boolean), output_format: read('format') || null,
        schema_definition: json('JSON Schema', null), expected_tools: json('Expected tools', null), metadata: json('Metadata', {}) })
    } catch (failure) { setError(failure) }
  }
  return <form className="stack" onSubmit={submit}>
    <Field label="Prompt"><textarea name="prompt" rows={3} required maxLength={24000} defaultValue={initial?.prompt} /></Field>
    <Field label="Reference answer"><textarea name="reference" rows={2} maxLength={24000} defaultValue={initial?.reference || ''} /></Field>
    <Field label="Context" help="Separate excerpts with a blank line."><textarea name="context" rows={3} defaultValue={initial?.context.join('\n\n')} /></Field>
    <Field label="Output format"><select name="format" defaultValue={initial?.output_format || ''}><option value="">Any format</option><option value="text">Text</option><option value="json">JSON</option></select></Field>
    <details><summary>Advanced case fields</summary><div className="stack detail-content">
      <Field label="JSON Schema"><textarea name="JSON Schema" rows={3} defaultValue={initial?.schema_definition ? JSON.stringify(initial.schema_definition, null, 2) : ''} /></Field>
      <Field label="Expected tools (JSON array)"><textarea name="Expected tools" rows={3} defaultValue={initial?.expected_tools ? JSON.stringify(initial.expected_tools, null, 2) : ''} /></Field>
      <Field label="Metadata (JSON object)"><textarea name="Metadata" rows={3} defaultValue={JSON.stringify(initial?.metadata || {}, null, 2)} /></Field>
    </div></details>
    <Failure error={error} /><Button disabled={busy} variant="primary">{initial ? 'Save case' : 'Add case'}</Button>
  </form>
}

function DatasetDetail({ id }: { id: string }) {
  const { workspace } = useWorkspace()
  const [page, setPage] = useState(0)
  const path = '/datasets/' + id
  const data = useData<Dataset>(path + '?limit=25&offset=' + page * 25)
  const action = useAction()
  const navigate = useNavigate()
  const client = useQueryClient()
  const [editing, edit] = useState(false)
  const [caseId, setCaseId] = useState('')
  const [notice, setNotice] = useState('')
  if (data.error) return <Failure error={data.error} />
  const dataset = data.data
  if (!dataset) return <Loading />
  const writable = workspace.role !== 'viewer'
  const refresh = () => { void data.refetch(); void client.invalidateQueries({ queryKey: [workspace.id, '/datasets'] }) }
  async function saveCase(value: TestCase) {
    const result = await action.run(() => caseId === 'new' ? post(path + '/test-cases', value) : put(path + '/test-cases/' + caseId, value))
    if (result) { setCaseId(''); refresh() }
  }
  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const result = await action.run(() => call<{ imported: number }>(path + '/upload', { method: 'POST', body: new FormData(form) }))
    if (result) { setNotice(result.imported + ' cases imported.'); form.reset(); refresh() }
  }
  return <>
    <Link className="back-link" to="/datasets"><ArrowLeft size={15} /> Datasets</Link>
    <Header title={dataset.name} description={dataset.description || dataset.case_count + ' test cases'}
      actions={<><Button onClick={() => void action.run(() => download(path + '/export', dataset.name + '.jsonl'))}><Download size={15} /> Export JSONL</Button>
        {writable && <><Button onClick={() => edit(!editing)}>Edit dataset</Button><Button variant="primary" onClick={() => setCaseId('new')}><Plus size={16} /> Add case</Button></>}</>} />
    <Failure error={action.error} />{notice && <p className="notice" role="status">{notice}</p>}
    {editing && <Panel title="Dataset settings"><form className="panel-body stack" onSubmit={event => {
      event.preventDefault()
      const body = Object.fromEntries(new FormData(event.currentTarget))
      void action.run(async () => { await put(path, body); edit(false); refresh() })
    }}><Field label="Name"><input name="name" required maxLength={100} defaultValue={dataset.name} /></Field>
      <Field label="Description"><textarea name="description" maxLength={2000} defaultValue={dataset.description} /></Field>
      <div className="actions"><Button variant="primary">Save</Button><Button type="button" variant="danger" onClick={() => {
        if (window.confirm('Delete this dataset and its test cases?')) void action.run(async () => { await remove(path); refresh(); navigate('/datasets') })
      }}>Delete dataset</Button></div></form></Panel>}
    {writable && <Panel title="Upload test cases" caption="CSV or JSONL · UTF-8 · up to 2 MB and 500 rows"><form className="panel-body actions" onSubmit={upload}>
      <input type="file" name="file" accept=".csv,.jsonl" required aria-label="Test cases file" /><Button disabled={action.busy}><Upload size={15} /> Upload</Button>
    </form></Panel>}
    {caseId && <Panel title={caseId === 'new' ? 'New test case' : 'Edit test case'} action={<Button onClick={() => setCaseId('')}>Close</Button>}>
      <div className="panel-body"><CaseForm key={caseId} initial={dataset.cases?.find(item => item.id === caseId)} save={saveCase} busy={action.busy} /></div>
    </Panel>}
    <Panel title={'Test cases (' + dataset.case_count + ')'}>
      {dataset.cases?.length ? <div className="table-wrap"><table><thead><tr><th>Prompt</th><th>Expected answer</th><th>Passages</th>{writable && <th>Actions</th>}</tr></thead>
        <tbody>{dataset.cases.map(item => <tr key={item.id}><td>{item.prompt}</td><td>{item.reference || '—'}</td><td>{item.context.length}</td>
          {writable && <td><div className="actions"><Button onClick={() => setCaseId(item.id || '')}>Edit</Button><Button variant="danger" onClick={() => {
            if (window.confirm('Delete this test case?')) void action.run(async () => { await remove(path + '/test-cases/' + item.id); refresh() })
          }}>Delete</Button></div></td>}</tr>)}</tbody></table></div> : <Empty title="No cases on this page" />}
      {dataset.case_count > 25 && <div className="panel-body actions"><Button disabled={!page} onClick={() => setPage(page - 1)}>Previous</Button><span>Page {page + 1}</span>
        <Button disabled={(page + 1) * 25 >= dataset.case_count} onClick={() => setPage(page + 1)}>Next</Button></div>}
    </Panel>
  </>
}

export function Benchmarks({ compare = false }: { compare?: boolean }) {
  const { id } = useParams()
  return id ? <BenchmarkResults id={id} compare={compare} /> : <BenchmarkList key={String(compare)} compare={compare} />
}
function BenchmarkList({ compare }: { compare: boolean }) {
  const { workspace } = useWorkspace()
  const path = compare ? '/models/compare' : '/benchmarks'
  const base = compare ? '/comparison' : '/benchmarks'
  const list = useData<Benchmark[]>(path, { interval: 6000 })
  const agents = useData<Agent[]>('/agents')
  const datasets = useData<Dataset[]>('/datasets')
  const providers = useData<ProviderConfig[]>('/providers')
  const [create, setCreate] = useState(false)
  const [agent, setAgent] = useState('')
  const [dataset, setDataset] = useState('')
  const [models, setModels] = useState<(Choice | null)[]>([null, null])
  const [evaluation, setEvaluation] = useState<EvaluationConfig | null>(null)
  const action = useAction()
  const navigate = useNavigate()
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const value = await action.run(() => post<Benchmark>(compare ? path : path + '/run', {
      agent_id: agent, dataset_id: dataset || null, models: compare ? models.filter(Boolean) : [], evaluation,
    }))
    if (value) navigate(base + '/' + value.id)
  }
  return <><Header title={compare ? 'Model comparison' : 'Benchmarks'}
    description={compare ? 'Compare configured models with identical prompts and evaluation criteria.' : 'Run an agent against all cases in a reference dataset.'}
    actions={workspace.role !== 'viewer' && <Button variant="primary" onClick={() => setCreate(!create)}><Plus size={16} />{compare ? 'New comparison' : 'New benchmark'}</Button>} />
    <Failure error={list.error || agents.error || datasets.error || providers.error || action.error} />
    {create && <Panel title={compare ? 'Configure comparison' : 'Configure benchmark'}><form onSubmit={submit} className="panel-body stack">
      <div className="form-grid">
        <Field label="Agent"><select required value={agent} onChange={event => { setAgent(event.target.value); setDataset(''); setEvaluation(null) }}>
          <option value="">Select agent</option>{agents.data?.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></Field>
        <Field label="Dataset"><select value={dataset} required={!agents.data?.find(item => item.id === agent)?.dataset_id} onChange={event => setDataset(event.target.value)}>
          <option value="">{agents.data?.find(item => item.id === agent)?.dataset_id ? 'Use assigned dataset' : 'Select dataset'}</option>
          {datasets.data?.map(item => <option key={item.id} value={item.id}>{item.name} ({item.case_count})</option>)}</select></Field>
      </div>
      {compare && <>{models.map((value, index) => <div className="model-choice" key={index}><ModelFields prefix={'Model ' + (index + 1) + ' '}
        providers={providers.data || []} value={value} onChange={next => setModels(old => old.map((item, i) => index === i ? next : item))} />
        {index >= 2 && <Button type="button" onClick={() => setModels(old => old.filter((_, i) => index !== i))}>Remove</Button>}</div>)}
        {models.length < 8 && <Button type="button" onClick={() => setModels([...models, null])}><Plus size={15} /> Add model</Button>}</>}
      <label className="check"><input type="checkbox" checked={!!evaluation} onChange={event =>
        setEvaluation(event.target.checked ? agents.data?.find(item => item.id === agent)?.evaluation || defaultEvaluation : null)} /> Override agent evaluation settings</label>
      {evaluation && <EvaluationFields value={evaluation} onChange={setEvaluation} providers={providers.data || []} />}
      <Button variant="primary" disabled={action.busy}><Play size={15} /> Start run</Button>
    </form></Panel>}
    {list.isPending && <Loading />}
    <Panel title="Run history">{list.data?.length ? <div className="table-wrap"><table>
      <thead><tr><th>Run</th><th>Dataset</th><th>Models</th><th>Created</th></tr></thead>
      <tbody>{list.data.map(item => <tr key={item.id}><td><Link to={base + '/' + item.id}>{item.name}</Link></td>
        <td>{item.config.dataset}</td><td>{item.config.models.map(model => model.model).join(', ')}</td>
        <td>{date(item.created_at)}</td></tr>)}</tbody></table></div> : list.data && <Empty title={compare ? 'No comparisons yet' : 'No benchmarks yet'} />}</Panel>
  </>
}

function BenchmarkResults({ id, compare }: { id: string; compare: boolean }) {
  const base = compare ? '/comparison' : '/benchmarks'
  const data = useData<BenchmarkDetail>((compare ? '/models/compare/' : '/benchmarks/') + id, {
    interval: run => run && run.summary.finished === run.summary.total ? false : 4000,
  })
  const action = useAction()
  const [output, setOutput] = useState('json')
  const [shown, setShown] = useState(25)
  const [chartsOpen, setChartsOpen] = useState(false)
  async function report() {
    await action.run(async () => {
      const request = await post<{ download_url: string }>('/reports/generate', { benchmark_id: id, format: output })
      await download(request.download_url.replace(/^\/api\/v1/, ''), 'agentops-' + id.slice(0, 8) + '.' + output)
    })
  }
  if (data.error) return <Failure error={data.error} />
  if (!data.data) return <Loading />
  const run = data.data
  const summary = run.summary
  const modelPoints = run.models.filter(item => item.score != null && item.estimated_cost != null)
  const resultGroups = new Map<string, BenchmarkDetail['results']>()
  for (const result of run.results) {
    const group = resultGroups.get(result.case_key) || []
    group.push(result)
    resultGroups.set(result.case_key, group)
  }
  return <><Link className="back-link" to={base}><ArrowLeft size={15} /> {compare ? 'Comparisons' : 'Benchmarks'}</Link>
    <Header title={run.name} description={summary.finished + ' of ' + summary.total + ' executions finished'}
      actions={<><select aria-label="Report format" value={output} onChange={event => setOutput(event.target.value)}>
        <option value="json">JSON</option><option value="csv">CSV</option><option value="pdf">PDF</option></select>
        <Button disabled={action.busy} onClick={report}><Download size={16} /> Download report</Button></>} />
    <Failure error={action.error} />
    <div className="stats-grid">
      <Stat label="Test cases" value={summary.cases} icon={<Database size={16} />} />
      <Stat label="Passed executions" value={summary.passed} icon={null} />
      <Stat label="Failed executions" value={summary.failed} icon={null} note={summary.unscored + ' unscored · ' + summary.cancelled + ' cancelled'} />
      <Stat label="Overall score" value={number(summary.score, 1)} icon={null} />
    </div>
    <Panel title={compare ? 'Model ranking' : 'Model performance'}>
      <div className="table-wrap"><table><thead><tr><th>Model</th><th>Score</th>
        <th>Latency (ms)</th><th>Est. cost</th><th>Failure rate</th></tr></thead>
        <tbody>{run.models.map(item => <tr key={item.provider + '/' + item.model}><td>{item.provider}/{item.model}</td>
          <td>{number(item.score, 1)}</td><td>{number(item.latency_ms)}</td><td>{dollars(item.estimated_cost)}</td>
          <td>{item.failure_rate == null ? '—' : number(item.failure_rate * 100, 1) + '%'}</td></tr>)}</tbody></table></div>
    </Panel>
    {compare && <details className="advanced-panel" onToggle={event => setChartsOpen(event.currentTarget.open)}>
      <summary>Comparison charts</summary>{chartsOpen && <div className="chart-grid"><Panel title="Evaluation score by model">
      <Graph data={run.models.map(item => ({ ...item, label: item.model }))} fields={[{ key: 'score', color: 'var(--accent)' }]} chartId="ranking" bars />
    </Panel><Panel title="Cost versus quality">{modelPoints.length
      ? <div className="graph"><ResponsiveContainer><ScatterChart margin={{ top: 12, bottom: 14, right: 20, left: 4 }}>
        <CartesianGrid stroke="var(--border)" /><XAxis type="number" dataKey="estimated_cost" name="Estimated USD" stroke="var(--muted)" />
        <YAxis type="number" dataKey="score" name="Score" domain={[0, 100]} stroke="var(--muted)" />
        <ZAxis type="category" dataKey="model" name="Model" /><Tooltip contentStyle={{ background: 'var(--panel)', border: '1px solid var(--border)' }} />
        <Scatter data={modelPoints} fill="var(--accent)" isAnimationActive={false} /></ScatterChart></ResponsiveContainer></div> : <Empty title="No paired cost and score measurements" />}</Panel></div>}</details>}
    <Panel title="Case-by-case results"><div className="panel-body stack">{[...resultGroups.entries()].slice(0, shown).map(([key, rows]) =>
      <details key={key}><summary>{rows[0].case.prompt}</summary><div className="case-comparison">{rows.map(item =>
        <div key={item.id} className="case-result stack"><div className="actions"><strong>{item.model}</strong><Status value={item.status} />
          <Link to={'/traces/' + item.id}>{number(item.score, 1)} / 100 · trace</Link></div>
          <div className="result-text">{item.output || item.error || 'Waiting for result…'}</div>
          <MetricsTable items={item.metrics} />
        </div>)}</div></details>)}
      {shown < resultGroups.size && <Button onClick={() => setShown(shown + 25)}>Show more cases</Button>}</div></Panel>
  </>
}
