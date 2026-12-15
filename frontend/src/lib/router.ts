import { type MouseEvent, useEffect, useState } from 'react'

export type PageId = 'home' | 'mutators' | 'audit' | 'traces' | 'benchmarks' | 'notfound'

export interface Route {
  page: PageId
  /** ?run=<id> on Audit Runner, Trace Inspector and Benchmarks. */
  runId: string | null
}

export const PAGES: { id: Exclude<PageId, 'notfound'>; path: string; label: string }[] = [
  { id: 'home', path: '/', label: 'Home' },
  { id: 'mutators', path: '/mutators', label: 'Mutation Lab' },
  { id: 'audit', path: '/audit', label: 'Audit Runner' },
  { id: 'traces', path: '/traces', label: 'Trace Inspector' },
  { id: 'benchmarks', path: '/benchmarks', label: 'Benchmarks' },
]

const RUN_ID = /^[\w-]{1,64}$/
const NAVIGATE_EVENT = 'aegis:navigate'

function cleanRunId(value: string | null): string | null {
  return value && RUN_ID.test(value) ? value : null
}

/**
 * Links from the old dashboard used the hash (#/runs, #/runs/<id>) and the
 * backend's own tests still visit /runs/<id>. Both now open Benchmarks.
 */
function legacyRedirect(location: Location): string | null {
  const hash = location.hash.replace(/^#/, '')
  const fromHash = hash.startsWith('/') ? hash : null
  const path = fromHash ?? location.pathname
  const run = /^\/runs\/([\w-]{1,64})\/?$/.exec(path)
  if (run) return `/benchmarks?run=${run[1]}`
  if (path === '/runs' || path === '/runs/') return '/benchmarks'
  if (fromHash !== null) return '/' // #/ was the old "new test" page
  return null
}

export function parseLocation(location: Location): Route {
  const path = location.pathname.replace(/\/+$/, '') || '/'
  const page = PAGES.find((p) => p.path === path)?.id ?? 'notfound'
  const runId = cleanRunId(new URLSearchParams(location.search).get('run'))
  return { page, runId }
}

export function pathFor(page: Exclude<PageId, 'notfound'>, runId?: string | null): string {
  const base = PAGES.find((p) => p.id === page)!.path
  return runId ? `${base}?run=${encodeURIComponent(runId)}` : base
}

export function navigate(href: string, { replace = false }: { replace?: boolean } = {}): void {
  if (replace) window.history.replaceState(null, '', href)
  else window.history.pushState(null, '', href)
  window.dispatchEvent(new Event(NAVIGATE_EVENT))
}

/** Path router on the History API. FastAPI and Vite both serve index.html for these paths. */
export function useRoute(): Route {
  const [route, setRoute] = useState<Route>(() => {
    const redirect = legacyRedirect(window.location)
    if (redirect) window.history.replaceState(null, '', redirect)
    return parseLocation(window.location)
  })

  useEffect(() => {
    const onChange = () => {
      setRoute((previous) => {
        const next = parseLocation(window.location)
        if (next.page !== previous.page) window.scrollTo({ top: 0 })
        return next.page === previous.page && next.runId === previous.runId ? previous : next
      })
    }
    window.addEventListener('popstate', onChange)
    window.addEventListener(NAVIGATE_EVENT, onChange)
    return () => {
      window.removeEventListener('popstate', onChange)
      window.removeEventListener(NAVIGATE_EVENT, onChange)
    }
  }, [])

  return route
}

/** Click handler for <a> elements: client-side navigation for plain left clicks only. */
export function onLinkClick(event: MouseEvent<HTMLAnchorElement>): void {
  const anchor = event.currentTarget
  if (
    event.defaultPrevented ||
    event.button !== 0 ||
    event.metaKey ||
    event.ctrlKey ||
    event.shiftKey ||
    event.altKey ||
    anchor.target === '_blank' ||
    anchor.origin !== window.location.origin
  ) {
    return
  }
  event.preventDefault()
  navigate(anchor.pathname + anchor.search)
}
