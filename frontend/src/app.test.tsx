// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { App } from './app'
import { setSession, setWorkspace } from './api'

function renderApp(path = '/') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  return render(<QueryClientProvider client={client}><MemoryRouter initialEntries={[path]}
    future={{ v7_startTransition: true, v7_relativeSplatPath: true }}><App /></MemoryRouter></QueryClientProvider>)
}
const user = { id: 'user', name: 'Taylor', email: 'taylor@example.com' }
const summary = { total: 0, successful: 0, failed: 0, latency_ms: null, tokens: null, input_tokens: null,
  output_tokens: null, estimated_cost: null, score: null, hallucination_rate: null, hallucination_coverage: 0,
  token_coverage: 0, cost_coverage: 0 }
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

afterEach(() => { cleanup(); vi.unstubAllGlobals(); setWorkspace(''); setSession(null) })

describe('AgentOps shell', () => {
  it('requires a registration password of at least ten characters', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({}, 401)))
    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: 'Create an account' }))
    expect(screen.getByRole('heading', { name: 'Create your account' })).toBeInTheDocument()
    expect(screen.getByLabelText('Password')).toHaveAttribute('minlength', '10')
  })

  it('sends authentication, renders persisted dashboard counts, and navigates to agents', async () => {
    const mocked = vi.fn(async (url: string, request?: RequestInit) => {
      if (url.endsWith('/auth/refresh')) return json({ access_token: 'session', user })
      if (url.endsWith('/workspaces')) return json([{ id: 'workspace', name: 'Taylor’s workspace', demo: false, role: 'owner' }])
      if (url.includes('/analytics/overview')) {
        expect(new Headers(request?.headers).get('X-Workspace-ID')).toBe('workspace')
        expect(new Headers(request?.headers).get('Authorization')).toBe('Bearer session')
        return json({ summary, daily: [], monthly: [], agents: [], models: [], latency: [], recent: [] })
      }
      return json([])
    })
    vi.stubGlobal('fetch', mocked)
    renderApp()
    expect(await screen.findByRole('heading', { name: 'Overview' })).toBeInTheDocument()
    expect(await screen.findByText('Total executions')).toBeInTheDocument()
    expect(screen.getByText('No runs yet')).toBeInTheDocument()
    const navigation = screen.getByRole('navigation', { name: 'Workspace navigation' })
    expect(within(navigation).getByText('Advanced').closest('details')).not.toHaveAttribute('open')
    fireEvent.click(within(navigation).getByRole('link', { name: 'Playground' }))
    expect(await screen.findByRole('heading', { name: 'Playground' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('link', { name: 'Agents' }))
    expect(await screen.findByRole('heading', { name: 'Agents' })).toBeInTheDocument()
    await waitFor(() => expect(screen.getByText('No agents in this workspace')).toBeInTheDocument())
  })
})
