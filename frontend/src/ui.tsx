import { Slot } from '@radix-ui/react-slot'
import { Activity, AlertCircle, LoaderCircle } from 'lucide-react'
import { forwardRef, useState, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { clsx } from 'clsx'
import { twMerge } from 'tailwind-merge'

export const cn = (...values: Parameters<typeof clsx>) => twMerge(clsx(...values))
export const Button = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & {
  asChild?: boolean; variant?: 'primary' | 'ghost' | 'danger' | 'default'
}>(({ asChild, variant = 'default', className, ...props }, ref) => {
  const Component = asChild ? Slot : 'button'
  return <Component ref={ref} className={cn('button', 'button-' + variant, className)} {...props} />
})
Button.displayName = 'Button'

export function Header({ title, description, actions }: { title: string; description?: string; actions?: ReactNode }) {
  return <div className="page-heading"><div><h1>{title}</h1>{description && <p>{description}</p>}</div>
    {actions && <div className="actions">{actions}</div>}</div>
}
export function Panel({ title, caption, action, children }: { title?: string; caption?: string; action?: ReactNode; children: ReactNode }) {
  return <section className="panel">{(title || action) && <header className="panel-header"><div>{title && <h2>{title}</h2>}{caption && <p>{caption}</p>}</div>{action}</header>}{children}</section>
}
export function Empty({ title, detail, action }: { title: string; detail?: string; action?: ReactNode }) {
  return <div className="empty"><span className="empty-icon"><Activity size={21} /></span><strong>{title}</strong>{detail && <p>{detail}</p>}{action}</div>
}
export function Loading() { return <div className="loading" role="status"><LoaderCircle size={18} /> Loading…</div> }
export function Failure({ error }: { error: unknown }) {
  if (!error) return null
  return <p className="failure" role="alert"><AlertCircle size={16} />{error instanceof Error ? error.message : String(error)}</p>
}
export function Field({ label, help, children }: { label: string; help?: string; children: ReactNode }) {
  return <div className="field"><label className="field-control"><span>{label}</span>{children}</label>{help && <small>{help}</small>}</div>
}
export function Status({ value }: { value: string }) {
  return <span className={'status ' + value.toLowerCase()}><i />{value.toLowerCase().replaceAll('_', ' ')}</span>
}
export function useAction() {
  const [error, setError] = useState<unknown>()
  const [busy, setBusy] = useState(false)
  async function run<T>(operation: () => Promise<T>) {
    setError(null)
    setBusy(true)
    try { return await operation() }
    catch (failure) { setError(failure) }
    finally { setBusy(false) }
  }
  return { error, busy, run }
}
export const number = (value?: number | null, places = 0) => value == null ? '—' : new Intl.NumberFormat(undefined, { maximumFractionDigits: places }).format(value)
export const dollars = (value?: number | null) => value == null ? '—' : '$' + number(value, 6)
export const date = (value?: string | null) => value ? new Date(value.endsWith('Z') || /[+-]\d\d:\d\d$/.test(value) ? value : value + 'Z').toLocaleString() : '—'
export const words = (value: string) => value.replaceAll('_', ' ')
