import { useQueryClient } from '@tanstack/react-query'
import { Bell, Check, Plus, Settings2 } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { call, post, put, remove, useData } from './api'
import { useWorkspace } from './app'
import type { Provider, ProviderConfig, User, Workspace } from './types'
import { Button, date, Empty, Failure, Field, Header, Loading, number, Panel, Status, useAction, words } from './ui'

type Price = { id: string; provider: Provider; model: string; effective_at: string; input_per_million: number; output_per_million: number }
type Member = User & { role: Workspace['role'] }

export function SettingsPage() {
  const { workspace, change } = useWorkspace()
  const location = useLocation()
  const providers = useData<ProviderConfig[]>('/providers')
  const prices = useData<Price[]>('/pricing')
  const members = useData<Member[]>('/workspaces/members')
  const action = useAction()
  const client = useQueryClient()
  const [notice, setNotice] = useState('')
  const [provider, setProvider] = useState<Provider>('openai')
  const [creating, setCreating] = useState(false)
  const owner = workspace.role === 'owner'
  const currentProvider = providers.data?.find(item => item.provider === provider)
  type SettingsOperation = (data: FormData) => Promise<unknown>
  function submit(event: FormEvent<HTMLFormElement>, operation: SettingsOperation, success: string, clear = false) {
    event.preventDefault()
    const form = event.currentTarget
    const data = new FormData(form)
    void action.run(async () => {
      await operation(data)
      if (clear) form.reset()
      setNotice(success)
    })
  }
  function updateWorkspaces() {
    return client.invalidateQueries({ predicate: query => query.queryKey[1] === '/workspaces' })
  }
  return <><Header title="Workspace settings" description="Connect a provider and manage your workspace."
    actions={<Button onClick={() => setCreating(!creating)}><Plus size={16} /> New workspace</Button>} />
    <Failure error={action.error || providers.error || prices.error || members.error} />
    {notice && <p className="notice" role="status"><Check size={16} />{notice}</p>}
    {creating && <Panel title="Create workspace"><form className="panel-body stack" onSubmit={event => submit(event, async data => {
      const value = await post<Workspace>('/workspaces', { name: data.get('name'), demo: data.has('demo') })
      await updateWorkspaces(); change(value.id)
    }, 'Workspace created.')}>
      <Field label="Name"><input name="name" maxLength={100} required /></Field>
      <label className="check"><input type="checkbox" name="demo" /> Seed demo cases and runs</label>
      <Button type="submit" variant="primary" disabled={action.busy}>Create workspace</Button>
    </form></Panel>}
    <Panel title="Workspace" caption={workspace.demo ? 'Demo workspace' : 'Live workspace'}>
      <form className="panel-body stack" onSubmit={event => submit(event, async data => {
        await call('/workspaces/current', { method: 'PATCH', json: { name: data.get('name') } }); await updateWorkspaces()
      }, 'Workspace updated.')}>
        <Field label="Workspace name"><input name="name" defaultValue={workspace.name} required maxLength={100} disabled={!owner} /></Field>
        {owner && <div className="actions"><Button variant="primary" disabled={action.busy}>Save workspace</Button>
          {workspace.demo && <Button type="button" variant="danger" onClick={() => {
            if (window.confirm('Reset the demo agents, datasets and runs?')) void action.run(async () => {
              await post('/demo/reset')
              await client.invalidateQueries({ queryKey: [workspace.id] })
              setNotice('Demo reset. The worker is processing the sample runs.')
            })
          }}>Reset demo data</Button>}</div>}
      </form>
    </Panel>
    <div id="providers"><Panel title="Model providers" caption="Provider credentials are encrypted at rest.">
      {providers.isPending && <Loading />}
      {providers.data?.length ? <div className="table-wrap"><table><thead><tr><th>Provider</th><th>Models</th><th>Connection</th>{owner && !workspace.demo && <th>Actions</th>}</tr></thead>
        <tbody>{providers.data.map(item => <tr key={item.provider}><td>{item.provider}</td><td>{item.models.join(', ') || 'Any model name'}</td>
          <td>{item.configured ? 'Configured' : 'Needs credentials'}</td>{owner && !workspace.demo && <td><Button variant="danger"
            onClick={() => { if (window.confirm('Disconnect this provider?')) void action.run(async () => {
              await remove('/providers/' + item.provider); await providers.refetch(); setNotice('Provider disconnected.')
            }) }}>Disconnect</Button></td>}</tr>)}</tbody></table></div> : providers.data && <Empty title="No providers configured" />}
      {owner && !workspace.demo && <form className="panel-body stack" key={provider} onSubmit={event => submit(event, async data => {
        await put('/providers/' + provider, { api_key: data.get('key') || null,
          models: String(data.get('models') || '').split(',').map(item => item.trim()).filter(Boolean) })
        await Promise.all([providers.refetch(), client.invalidateQueries({ queryKey: [workspace.id, '/agents'] })])
      }, 'Provider settings saved.', true)}>
        <div className="form-grid">
          <Field label="Provider"><select value={provider} onChange={event => setProvider(event.target.value as Provider)}>
            <option value="openai">OpenAI</option><option value="gemini">Google Gemini</option><option value="ollama">Ollama</option></select></Field>
          {provider !== 'ollama' && <Field label="API key" help={currentProvider ? 'Leave blank to keep the existing key.' : undefined}>
            <input name="key" type="password" autoComplete="off" required={!currentProvider} maxLength={4096} /></Field>}
        </div>
        <Field label="Model names" help="Enter comma-separated model IDs. AgentOps uses the first to set up your starter agents.">
          <input name="models" defaultValue={currentProvider?.models.join(', ')} /></Field>
        <Button variant="primary" disabled={action.busy}><Settings2 size={16} /> Save provider</Button>
      </form>}
    </Panel></div>
    <details className="advanced-panel" open={location.hash === '#pricing' || undefined} id="pricing">
      <summary>Model pricing</summary>
      <Panel caption="Estimated USD per million tokens. The execution uses the price effective at its start.">
      {prices.isPending && <Loading />}
      {prices.data?.length ? <div className="table-wrap"><table><thead><tr><th>Provider</th><th>Model</th><th>Effective</th><th>Input $ / 1M</th><th>Output $ / 1M</th></tr></thead>
        <tbody>{prices.data.map(item => <tr key={item.id}><td>{item.provider}</td><td>{item.model}</td><td>{date(item.effective_at)}</td>
          <td>{number(item.input_per_million, 6)}</td><td>{number(item.output_per_million, 6)}</td></tr>)}</tbody></table></div>
        : prices.data && <Empty title="No dated prices configured" />}
      {owner && <form className="panel-body stack" onSubmit={event => submit(event, async data => {
        await post('/pricing', { provider: data.get('provider'), model: data.get('model'),
          effective_at: new Date(String(data.get('effective'))).toISOString(),
          input_per_million: Number(data.get('input')), output_per_million: Number(data.get('output')) })
        await prices.refetch()
      }, 'Price added.', true)}>
        <div className="form-grid">
          <Field label="Provider"><select name="provider">{(workspace.demo ? ['demo'] : ['openai', 'gemini', 'ollama']).map(item => <option key={item}>{item}</option>)}</select></Field>
          <Field label="Model"><input name="model" required maxLength={100} /></Field>
          <Field label="Effective date and time"><input name="effective" type="datetime-local" required /></Field>
          <div className="form-grid"><Field label="Input USD"><input name="input" type="number" min={0} step="any" required /></Field>
            <Field label="Output USD"><input name="output" type="number" min={0} step="any" required /></Field></div>
        </div>
        <Button disabled={action.busy}>Add price</Button>
      </form>}
    </Panel></details>
    <details className="advanced-panel"><summary>Workspace members</summary><Panel>
      {members.isPending && <Loading />}
      {!!members.data?.length && <div className="table-wrap"><table><thead><tr><th>Name</th><th>Email</th><th>Role</th>{owner && <th>Actions</th>}</tr></thead>
        <tbody>{members.data.map(item => <tr key={item.id}><td>{item.name}</td><td>{item.email}</td><td>{item.role}</td>
          {owner && <td>{item.role !== 'owner' && <Button variant="danger" onClick={() => {
            if (window.confirm('Remove this workspace member?')) void action.run(async () => { await remove('/workspaces/members/' + item.id); await members.refetch() })
          }}>Remove</Button>}</td>}</tr>)}</tbody></table></div>}
      {owner && <form className="panel-body stack" onSubmit={event => submit(event, async data => {
        await put('/workspaces/members', Object.fromEntries(data)); await members.refetch()
      }, 'Workspace access updated.', true)}>
        <div className="form-grid"><Field label="Registered email"><input name="email" type="email" required /></Field>
          <Field label="Role"><select name="role"><option value="viewer">Viewer</option><option value="editor">Editor</option></select></Field></div>
        <Button disabled={action.busy}>Grant or update access</Button>
      </form>}
    </Panel></details>
    <div className="actions"><Button asChild variant="ghost"><Link to="/profile">Profile</Link></Button>
      <Button asChild variant="ghost"><Link to="/alerts">Alert rules</Link></Button></div>
  </>
}

type Rule = { id: string; name: string; metric: string; threshold: number; window_minutes: number; severity: string; enabled: boolean }
type AlertData = { rules: Rule[]; alerts: { id: string; rule_id: string; value: number; status: string; created_at: string }[] }
const alertMetrics: Record<string, string> = { latency: 'Average latency (ms)', failure_rate: 'Failure rate (%)',
  score_drop: 'Score drop (points)', token_spike: 'Token growth (%)', budget: 'Estimated spend (USD)', provider_outage: 'Provider connection or 5xx errors' }

export function Alerts() {
  const { workspace } = useWorkspace()
  const query = useData<AlertData>('/alerts', { interval: 10000 })
  const action = useAction()
  const client = useQueryClient()
  const [edit, setEdit] = useState<Rule | 'new' | null>(null)
  const defaultRule = typeof edit === 'object' ? edit : null
  const rules = new Map(query.data?.rules.map(item => [item.id, item]))
  const writable = workspace.role !== 'viewer'

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const body = { name: data.get('name'), metric: data.get('metric'), severity: data.get('severity'), threshold: Number(data.get('threshold')),
      window_minutes: Number(data.get('window')), enabled: data.has('enabled') }
    await action.run(async () => {
      if (defaultRule) await put('/alerts/rules/' + defaultRule.id, body)
      else await post('/alerts/rules', body)
      setEdit(null); await query.refetch()
    })
  }
  async function status(id: string, value: string) {
    await action.run(async () => {
      await call('/alerts/' + id, { method: 'PATCH', json: { status: value } })
      await query.refetch()
      void client.invalidateQueries({ queryKey: [workspace.id, '/notifications'] })
    })
  }

  return <><Header title="Alerts" description="Monitor execution health, provider failures, score drops and estimated spend."
    actions={writable && <Button variant="primary" onClick={() => setEdit('new')}><Plus size={16} /> New rule</Button>} />
    <Failure error={query.error || action.error} />{query.isPending && <Loading />}
    {edit && <Panel title={defaultRule ? 'Edit alert rule' : 'Create alert rule'} action={<Button onClick={() => setEdit(null)}>Close</Button>}>
      <form key={defaultRule?.id || 'new'} onSubmit={save} className="panel-body stack">
        <Field label="Name"><input name="name" defaultValue={defaultRule?.name} maxLength={100} required /></Field>
        <div className="form-grid">
          <Field label="Metric"><select name="metric" defaultValue={defaultRule?.metric}>
            {Object.entries(alertMetrics).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></Field>
          <Field label="Trigger above"><input name="threshold" type="number" min={0} step="any" required defaultValue={defaultRule?.threshold} /></Field>
          <Field label="Window (minutes)"><input name="window" type="number" min={1} max={43200} required defaultValue={defaultRule?.window_minutes || 60} /></Field>
          <Field label="Severity"><select name="severity" defaultValue={defaultRule?.severity || 'warning'}>
            <option value="info">Info</option><option value="warning">Warning</option><option value="critical">Critical</option></select></Field>
        </div>
        <label className="check"><input type="checkbox" name="enabled" defaultChecked={defaultRule?.enabled ?? true} /> Enable rule</label>
        <Button variant="primary" disabled={action.busy}>Save rule</Button>
      </form>
    </Panel>}
    <Panel title="Alert history" action={<Bell size={18} />}>{query.data?.alerts.length ? <div className="table-wrap"><table>
      <thead><tr><th>Rule</th><th>Severity</th><th>Value</th><th>Status</th><th>Triggered</th>{writable && <th>Actions</th>}</tr></thead>
      <tbody>{query.data.alerts.map(item => <tr key={item.id}><td>{rules.get(item.rule_id)?.name}</td><td>{rules.get(item.rule_id)?.severity}</td>
        <td>{number(item.value, 5)}</td><td><Status value={item.status} /></td><td>{date(item.created_at)}</td>
        {writable && <td><div className="actions">{item.status === 'OPEN' && <Button onClick={() => status(item.id, 'ACKNOWLEDGED')}>Acknowledge</Button>}
          {item.status !== 'RESOLVED' && <Button onClick={() => status(item.id, 'RESOLVED')}>Resolve</Button>}</div></td>}</tr>)}</tbody></table></div>
      : query.data && <Empty title="No alerts have triggered" />}</Panel>
    <Panel title="Monitoring rules">{query.data?.rules.length ? <div className="table-wrap"><table>
      <thead><tr><th>Rule</th><th>Metric</th><th>Threshold</th><th>Window</th><th>State</th>{writable && <th>Actions</th>}</tr></thead>
      <tbody>{query.data.rules.map(rule => <tr key={rule.id}><td>{rule.name}</td><td>{alertMetrics[rule.metric] || words(rule.metric)}</td>
        <td>{number(rule.threshold, 5)}</td><td>{rule.window_minutes} min</td><td>{rule.enabled ? 'Enabled' : 'Disabled'}</td>
        {writable && <td><Button onClick={() => setEdit(rule)}>Edit</Button></td>}</tr>)}</tbody></table></div>
      : query.data && <Empty title="No monitoring rules configured" />}</Panel>
  </>
}

export function Profile() {
  const { user, updateUser } = useWorkspace()
  const action = useAction()
  const [saved, setSaved] = useState(false)
  return <><Header title="Profile" description="Manage your AgentOps display name." />
    <Panel title="Account"><form className="panel-body stack" onSubmit={event => {
      event.preventDefault()
      const name = new FormData(event.currentTarget).get('name')
      void action.run(async () => { updateUser(await call<User>('/profile', { method: 'PATCH', json: { name } })); setSaved(true) })
    }}><Field label="Name"><input name="name" maxLength={100} required defaultValue={user.name} /></Field>
      <Field label="Email"><input readOnly value={user.email} /></Field>
      <Failure error={action.error} />{saved && <p className="notice" role="status">Profile saved.</p>}
      <Button variant="primary" disabled={action.busy}>Save profile</Button>
    </form></Panel>
  </>
}
