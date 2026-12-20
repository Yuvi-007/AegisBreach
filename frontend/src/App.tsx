import { RefreshCw, ServerOff } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { api } from './api/client'
import { ClayFilters } from './components/art/Clay'
import { Header } from './components/Header'
import { BACKEND_COMMAND, SiteFooter, Slab } from './components/layout'
import { Button, Kbd, LinkButton } from './components/ui'
import { ApiKeyProvider } from './lib/apiKey'
import { MotionProvider } from './lib/motion'
import { PAGES, type Route, useRoute } from './lib/router'
import { useResource } from './lib/useResource'
import { AuditPage } from './pages/AuditPage'
import { BenchmarksPage } from './pages/BenchmarksPage'
import { HomePage } from './pages/HomePage'
import { MutationLabPage } from './pages/MutationLabPage'
import { TracesPage } from './pages/TracesPage'

export default function App() {
  return (
    <MotionProvider>
      <ApiKeyProvider>
        <Shell />
      </ApiKeyProvider>
    </MotionProvider>
  )
}

function Shell() {
  const route = useRoute()
  const health = useResource((signal) => api.health(signal), [], 10_000)
  const offline = Boolean(health.error?.isOffline)
  const mainRef = useRef<HTMLElement>(null)
  const firstRender = useRef(true)

  useEffect(() => {
    const label = PAGES.find((p) => p.id === route.page)?.label
    document.title = route.page === 'home' || !label ? 'AegisBreach: red-team testing for LLM guardrails' : `${label} | AegisBreach`
    // Move focus to the new page for keyboard and screen-reader users (not on first load).
    if (firstRender.current) firstRender.current = false
    else mainRef.current?.focus({ preventScroll: true })
  }, [route.page])

  return (
    <div className="flex min-h-screen flex-col">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-full focus:bg-butter focus:px-4 focus:py-2 focus:text-night"
      >
        Skip to content
      </a>
      <ClayFilters />

      {offline && (
        <div role="alert" className="on-butter mx-2 mt-2 rounded-2xl">
          <div className="mx-auto flex max-w-[1240px] flex-wrap items-center gap-x-3 gap-y-2 px-5 py-2.5 text-sm sm:px-8">
            <ServerOff className="size-4 shrink-0 text-bypassed-ink" aria-hidden />
            <span className="font-medium">The backend is offline.</span>
            <span className="text-ink-soft">
              Pages that need it will wait. Start it with <Kbd>{BACKEND_COMMAND}</Kbd>
            </span>
            <Button size="sm" variant="ghost" icon={RefreshCw} onClick={health.reload} className="ml-auto">
              Check again
            </Button>
          </div>
        </div>
      )}
      <Header route={route} health={health} />

      <main id="main" ref={mainRef} tabIndex={-1} className="flex flex-1 flex-col gap-2 px-2 pb-2 outline-none">
        <Page route={route} />
      </main>
      <SiteFooter />
    </div>
  )
}

function Page({ route }: { route: Route }) {
  switch (route.page) {
    case 'home':
      return <HomePage />
    case 'mutators':
      return <MutationLabPage />
    case 'audit':
      return <AuditPage runId={route.runId} />
    case 'traces':
      return <TracesPage runId={route.runId} />
    case 'benchmarks':
      return <BenchmarksPage runId={route.runId} />
    case 'notfound':
      return <NotFound />
  }
}

function NotFound() {
  return (
    <Slab joined>
      <h1 className="text-title font-semibold">There's no page here</h1>
      <p className="mt-4 max-w-xl text-lg text-ink-soft">The address may be mistyped, or the page has moved.</p>
      <div className="mt-8 flex flex-wrap gap-3">
        <LinkButton href="/" variant="primary">
          Go to the home page
        </LinkButton>
        <LinkButton href="/audit">Open the Audit Runner</LinkButton>
      </div>
    </Slab>
  )
}
