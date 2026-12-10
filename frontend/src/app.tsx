import { Activity, Bell, ChevronDown, FlaskConical, LayoutDashboard, LogOut, Menu,
  Moon, Play, Settings, Sun } from 'lucide-react'
import { useQueryClient } from '@tanstack/react-query'
import { createContext, useContext, useEffect, useState, type FormEvent } from 'react'
import { Link, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { call, post, refresh, setSession, setWorkspace, workspaceId, type Session, useData } from './api'
import type { User, Workspace } from './types'
import { Button, Failure, Field, Loading, useAction } from './ui'
import { Overview, Usage } from './overview'
import { Agents, AgentEditor, Evaluations, Playground, Traces } from './agent-pages'
import { Benchmarks, Datasets } from './data-pages'
import { Alerts, SettingsPage, Profile } from './settings-pages'
import { OrbitModel } from './orbit-model'

const navigation = [
  { name: 'Overview', icon: LayoutDashboard, views: [['Overview', '/']] },
  { name: 'Playground', icon: Play, views: [['Playground', '/playground'], ['Agents', '/agents']] },
  { name: 'Evaluations', icon: FlaskConical, views: [
    ['Benchmarks', '/benchmarks'], ['Datasets', '/datasets'], ['Compare models', '/comparison'],
  ], extra: ['/evaluations'] },
  { name: 'Runs', icon: Activity, views: [['Runs', '/traces'], ['Usage', '/analytics']], extra: ['/alerts'] },
  { name: 'Settings', icon: Settings, views: [['Workspace', '/settings']], extra: ['/profile'] },
] as const

type WorkspaceContextValue = { workspace: Workspace; user: User; change: (id: string) => void; updateUser: (user: User) => void }
const WorkspaceContext = createContext<WorkspaceContextValue | null>(null)
export function useWorkspace() {
  const context = useContext(WorkspaceContext)
  if (!context) throw new Error('Select a workspace')
  return context
}

function Brand() { return <div className="brand"><span><Activity size={21} strokeWidth={2.5} /></span>AgentOps</div> }

function SignIn({ finish }: { finish: (session: Session) => void }) {
  const [register, toggle] = useState(false)
  const action = useAction()
  async function sign(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    const body = { email: values.get('email'), password: values.get('password'), ...(register ? { name: values.get('name') } : {}) }
    const value = await action.run(() => post<Session>(register ? '/auth/register' : '/auth/login', body))
    if (value) finish(value)
  }
  return <main className="auth"><section className="auth-intro">
    <Brand /><div className="auth-model"><OrbitModel /></div>
    <div className="auth-message"><h1>Test your agents.<br />See what works.</h1>
      <p>Run a prompt, compare models, or inspect what happened along the way.</p></div>
  </section><section className="auth-form"><div className="auth-inner">
    <h2>{register ? 'Create your account' : 'Sign in to AgentOps'}</h2>
    <p>{register ? 'Your first workspace is created automatically.' : 'Access your agents, datasets and execution history.'}</p>
    <form className="stack" onSubmit={sign}>
      {register && <Field label="Name"><input name="name" required maxLength={100} autoComplete="name" /></Field>}
      <Field label="Email"><input name="email" type="email" required maxLength={254} autoComplete="email" /></Field>
      <Field label="Password" help={register ? 'Use at least 10 characters.' : undefined}><input name="password" type="password" required
        minLength={register ? 10 : 1} maxLength={128} autoComplete={register ? 'new-password' : 'current-password'} /></Field>
      <Failure error={action.error} />
      <Button variant="primary" disabled={action.busy}>{register ? 'Create account' : 'Sign in'}</Button>
    </form>
    <div className="auth-switch">{register ? 'Already have an account?' : 'New to AgentOps?'} <button onClick={() => toggle(!register)}>
      {register ? 'Sign in' : 'Create an account'}</button></div>
  </div></section></main>
}

function Shell({ session, signOut, updateUser }: { session: Session; signOut: () => void; updateUser: (user: User) => void }) {
  const workspaceList = useData<Workspace[]>('/workspaces')
  const navigate = useNavigate()
  const location = useLocation()
  const client = useQueryClient()
  const [current, select] = useState(workspaceId())
  const workspace = workspaceList.data?.find(item => item.id === current) || workspaceList.data?.[0]
  const [menu, setMenu] = useState(false)
  const [theme, setTheme] = useState(localStorage.getItem('agentops.theme') || 'dark')
  const action = useAction()
  function change(id: string, path = '/') {
    setWorkspace(id)
    select(id)
    setMenu(false)
    navigate(path)
  }
  useEffect(() => {
    if (workspace && workspaceId() !== workspace.id) { setWorkspace(workspace.id); select(workspace.id) }
  }, [workspace])
  useEffect(() => { document.documentElement.dataset.theme = theme; localStorage.setItem('agentops.theme', theme) }, [theme])
  useEffect(() => { setMenu(false) }, [location.pathname])
  const notifications = useData<{ id: string; message: string }[]>('/notifications', { enabled: Boolean(workspace) && workspace?.id === workspaceId(), interval: 15000 })

  async function createDemo() {
    if (action.busy) return
    const existing = workspaceList.data?.find(item => item.demo && item.name === 'AgentOps Demo')
    if (existing) { change(existing.id, '/playground'); return }
    const value = await action.run(() => post<Workspace>('/workspaces', { name: 'AgentOps Demo', demo: true }))
    if (value) {
      client.setQueryData<Workspace[]>([workspaceId(), '/workspaces'], old => [...(old || []), value])
      void client.invalidateQueries({ predicate: item => item.queryKey[1] === '/workspaces' })
      change(value.id, '/playground')
    }
  }
  if (workspaceList.isPending) return <Loading />
  if (workspaceList.error) return <Failure error={workspaceList.error} />
  if (!workspace || workspace.id !== workspaceId()) return <Loading />
  const section = navigation.find(item =>
    item.views.some(([, path]) => location.pathname === path || (path !== '/' && location.pathname.startsWith(path + '/'))) ||
    ('extra' in item && item.extra.some(path => location.pathname === path))) || navigation[0]
  const evaluationSection = navigation.find(item => item.name === 'Evaluations')!

  return <WorkspaceContext.Provider value={{ workspace, user: session.user, change, updateUser }}>
    <div className="shell">
      <aside className={'sidebar' + (menu ? ' sidebar-open' : '')}>
        <Link to="/" aria-label="AgentOps overview"><Brand /></Link>
        <div className="workspace-select"><span className="workspace-icon">{workspace.name.slice(0, 1).toUpperCase()}</span>
          <select aria-label="Workspace" value={workspace.id} onChange={event => change(event.target.value)}>
            {workspaceList.data?.map(item => <option value={item.id} key={item.id}>{item.name}</option>)}
          </select><ChevronDown className="workspace-chevron" size={14} /></div>
        <nav aria-label="Workspace navigation">{navigation.filter(item => item !== evaluationSection).map(item =>
          <Link to={item.views[0][1]} key={item.name} aria-current={section === item ? 'page' : undefined}
            className={section === item ? 'active' : undefined}><item.icon size={18} /><span>{item.name}</span></Link>)}
          <details className="sidebar-advanced" open={section === evaluationSection || undefined}>
            <summary>Advanced</summary>
            <Link to={evaluationSection.views[0][1]} aria-current={section === evaluationSection ? 'page' : undefined}
              className={section === evaluationSection ? 'active' : undefined}><FlaskConical size={18} />Evaluations</Link>
          </details>
        </nav>
        <div className="sidebar-bottom">
          <Link to="/profile" className="profile-link"><span className="avatar">{session.user.name[0].toUpperCase()}</span>
            <span><strong>{session.user.name}</strong><small>{workspace.role}</small></span></Link>
          <Button variant="ghost" className="icon" aria-label="Sign out" onClick={signOut}><LogOut size={17} /></Button>
        </div>
      </aside>
      <div className="shell-body">
        <header className="topbar">
          <Button variant="ghost" className="icon mobile-menu" aria-label="Toggle menu" onClick={() => setMenu(!menu)}><Menu size={20} /></Button>
          <div className="breadcrumbs"><strong>{section.name}</strong></div>
          <div className="top-actions">
            {workspace.demo && <span className="workspace-mode"><i /> Demo workspace</span>}
            {!!notifications.data?.length && <Button asChild variant="ghost" className="icon notification-button">
              <Link aria-label={`Alerts (${notifications.data.length} open)`} to="/alerts"><Bell size={18} /><i /></Link>
            </Button>}
            <Button variant="ghost" className="icon" aria-label="Toggle color theme" onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}>
              {theme === 'dark' ? <Sun size={18} /> : <Moon size={18} />}</Button>
          </div>
        </header>
        <main className="content" key={workspace.id}>
          {section.views.length > 1 && <nav className="section-tabs" aria-label={section.name + ' views'}>
            {section.views.map(([name, path]) => <NavLink key={path} to={path}>{name}</NavLink>)}
          </nav>}
          <Failure error={action.error} />
          <Routes>
            <Route path="/" element={<Overview openDemo={createDemo} />} />
            <Route path="/agents" element={<Agents />} />
            <Route path="/agents/new" element={<AgentEditor />} />
            <Route path="/agents/:id" element={<AgentEditor />} />
            <Route path="/playground" element={<Playground openDemo={createDemo} />} />
            <Route path="/evaluations" element={<Evaluations />} />
            <Route path="/datasets" element={<Datasets />} />
            <Route path="/datasets/:id" element={<Datasets />} />
            <Route path="/benchmarks" element={<Benchmarks />} />
            <Route path="/benchmarks/:id" element={<Benchmarks />} />
            <Route path="/comparison" element={<Benchmarks compare />} />
            <Route path="/comparison/:id" element={<Benchmarks compare />} />
            <Route path="/traces" element={<Traces />} />
            <Route path="/traces/:id" element={<Traces />} />
            <Route path="/analytics" element={<Usage />} />
            <Route path="/alerts" element={<Alerts />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/profile" element={<Profile />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
      </div>
    </div>
  </WorkspaceContext.Provider>
}

export function App() {
  const [session, set] = useState<Session | null>()
  const client = useQueryClient()
  const action = useAction()
  useEffect(() => {
    let mounted = true
    refresh().then(value => { if (mounted) set(value) }).catch(() => { if (mounted) set(null) })
    const expired = () => { client.clear(); set(null) }
    window.addEventListener('agentops:expired', expired)
    return () => { mounted = false; window.removeEventListener('agentops:expired', expired) }
  }, [client])
  if (session === undefined) return <Loading />
  if (!session) return <SignIn finish={value => { setSession(value); set(value) }} />
  async function signOut() {
    const success = await action.run(async () => { await call('/auth/logout', { method: 'POST' }); return true })
    if (success) { setSession(null); client.clear(); setWorkspace(''); set(null) }
  }
  return <><Failure error={action.error} /><Shell session={session} signOut={signOut} updateUser={user => set({ ...session, user })} /></>
}
