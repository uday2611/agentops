import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import type { Execution, User } from './types'

export type Session = { access_token: string; user: User }
const apiBase = '/api/v1'
let token = ''
let scope = localStorage.getItem('agentops.workspace') || ''
let refreshInFlight: Promise<Session> | undefined

export function setWorkspace(id: string) {
  scope = id
  if (id) localStorage.setItem('agentops.workspace', id)
  else localStorage.removeItem('agentops.workspace')
}
export function workspaceId() { return scope }
export function setSession(value: Session | null) { token = value?.access_token || '' }

async function decodeError(response: Response) {
  const data = await response.json().catch(() => null)
  const fields = data?.error?.details?.map((item: { field: string[] }) => item.field.slice(1).join('.')).filter(Boolean)
  const detail = data?.error?.message || 'Request failed (' + response.status + ')'
  return new Error(fields?.length ? detail + ' · ' + fields.join(', ') : detail)
}
export function refresh() {
  if (!refreshInFlight) {
    refreshInFlight = fetch(apiBase + '/auth/refresh', { method: 'POST', credentials: 'include' })
      .then(async response => {
        if (!response.ok) throw await decodeError(response)
        const session: Session = await response.json()
        setSession(session)
        return session
      }).finally(() => { refreshInFlight = undefined })
  }
  return refreshInFlight
}
export async function call<T>(path: string, options: RequestInit & { json?: unknown; workspace?: string } = {}): Promise<T> {
  const requestToken = token
  const headers = new Headers(options.headers)
  if (requestToken) headers.set('Authorization', 'Bearer ' + requestToken)
  const workspace = options.workspace ?? scope
  if (workspace) headers.set('X-Workspace-ID', workspace)
  let body = options.body
  if (options.json !== undefined) {
    headers.set('Content-Type', 'application/json')
    body = JSON.stringify(options.json)
  }
  const send = () => fetch(apiBase + path, { ...options, headers, body, credentials: 'include' })
  let response = await send()
  if (response.status === 401 && token && !path.startsWith('/auth/')) {
    if (token === requestToken) {
      try { await refresh() }
      catch (error) {
        setSession(null)
        window.dispatchEvent(new Event('agentops:expired'))
        throw error
      }
    }
    headers.set('Authorization', 'Bearer ' + token)
    response = await send()
  }
  if (!response.ok) throw await decodeError(response)
  if (response.status === 204) return undefined as T
  if (response.headers.has('content-disposition')) return await response.blob() as T
  return await response.json()
}
export const post = <T,>(path: string, json?: unknown) => call<T>(path, { method: 'POST', json })
export const put = <T,>(path: string, json: unknown) => call<T>(path, { method: 'PUT', json })
export const remove = (path: string) => call(path, { method: 'DELETE' })

export function useData<T>(path: string, options: { enabled?: boolean; interval?: number | ((data?: T) => number | false) } = {}) {
  const interval = options.interval
  const workspace = scope
  return useQuery({ queryKey: [workspace, path], queryFn: ({ signal }) => call<T>(path, { workspace, signal }),
    enabled: options.enabled, refetchInterval: typeof interval === 'function' ? query => interval(query.state.data) : interval, retry: false })
}

export async function download(path: string, filename: string) {
  const blob = await call<Blob>(path)
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
export const finished = (status?: string) => ['COMPLETED', 'FAILED', 'CANCELLED', 'TIMED_OUT'].includes(status || '')

export function useExecution(id: string) {
  const workspace = workspaceId()
  const path = '/traces/' + id
  const client = useQueryClient()
  const [connectedId, connect] = useState('')
  const detail = useData<Execution>(path, { enabled: !!id,
    interval: data => connectedId === id || finished(data?.status) ? false : 2200 })
  const terminal = finished(detail.data?.status)
  useEffect(() => {
    if (!id || terminal) return
    const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
    const socket = new WebSocket(protocol + '//' + location.host + apiBase + '/ws/executions/' + id)
    socket.onopen = () => socket.send(JSON.stringify({ token, workspace_id: workspace }))
    socket.onmessage = event => {
      const value = JSON.parse(event.data) as Execution
      connect(id)
      client.setQueryData([workspace, path], value)
      if (finished(value.status)) void client.invalidateQueries({ queryKey: [workspace], predicate: query => query.queryKey[1] !== path })
    }
    socket.onclose = () => connect(active => active === id ? '' : active)
    return () => socket.close()
  }, [client, id, path, terminal, workspace])
  return detail
}
