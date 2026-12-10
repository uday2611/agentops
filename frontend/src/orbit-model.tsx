import { useEffect, useRef, useState } from 'react'

export function OrbitModel() {
  const host = useRef<HTMLDivElement>(null)
  const [ready, setReady] = useState(false)

  useEffect(() => {
    if (!host.current || typeof window.WebGL2RenderingContext === 'undefined') return
    const element: HTMLDivElement = host.current
    let disposed = false
    let destroy: (() => void) | undefined

    void import('./orbit-scene').then(({ mountOrbit }) => {
      if (disposed) return
      destroy = mountOrbit(element)
      if (destroy) setReady(true)
    }).catch(() => {})
    return () => { disposed = true; destroy?.() }
  }, [])

  return <div ref={host} className={'orbit-model' + (ready ? ' orbit-ready' : '')} aria-hidden="true">
    <div className="orbit-fallback"><span /><span /><i /></div>
  </div>
}
