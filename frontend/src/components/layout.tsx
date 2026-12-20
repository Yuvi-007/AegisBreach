import { ChevronDown, KeyRound, RefreshCw, ServerOff } from 'lucide-react'
import { type ComponentType, type ReactNode, useState } from 'react'
import type { RunSummary } from '../api/types'
import { useApiKey } from '../lib/apiKey'
import { suiteTitle } from '../lib/catalog'
import { shortId, timeAgo } from '../lib/format'
import { PAGE_GUIDES, type ToolPage } from '../lib/guides'
import { onLinkClick, PAGES } from '../lib/router'
import type { Resource } from '../lib/useResource'
import { Wordmark } from './Header'
import { targetLabel } from './RunStatusBadge'
import { Button, cx, Kbd, Notice } from './ui'

export const BACKEND_COMMAND = 'uvicorn app.main:app --app-dir backend --env-file .env'

/** A rounded full-width block of the page. `joined` continues straight down from the header. */
export function Slab({
  tone = 'night',
  joined = false,
  labelledBy,
  id,
  className,
  children,
}: {
  tone?: 'night' | 'light' | 'butter'
  joined?: boolean
  labelledBy?: string
  id?: string
  className?: string
  children: ReactNode
}) {
  return (
    <section
      id={id}
      aria-labelledby={labelledBy}
      className={cx(
        { night: 'on-night', light: 'on-light', butter: 'on-butter' }[tone],
        joined ? 'rounded-b-[28px]' : 'rounded-[28px]',
      )}
    >
      <div className={cx('mx-auto max-w-[1304px] px-5 py-14 sm:px-8 sm:py-20', className)}>{children}</div>
    </section>
  )
}

export function SlabHead({ id, title, children, aside }: { id: string; title: string; children?: ReactNode; aside?: ReactNode }) {
  return (
    <div className="mb-10 flex flex-wrap items-end justify-between gap-x-10 gap-y-5">
      <div className="max-w-2xl">
        <h2 id={id} className="text-heading">
          {title}
        </h2>
        {children && <p className="mt-4 text-lg leading-relaxed text-ink-soft">{children}</p>}
      </div>
      {aside}
    </div>
  )
}

/** Page opening: light panel set into the navy frame, with the page's illustration and beginner guide. */
export function PageHead({
  page,
  title,
  art: Art,
  children,
}: {
  page: ToolPage
  title: string
  art: ComponentType<{ className?: string }>
  children: ReactNode
}) {
  return (
    <div className="on-night rounded-b-[28px] px-2.5 pb-2.5">
      <div className="on-light overflow-hidden rounded-[22px]">
        <div className="mx-auto grid max-w-[1304px] items-center gap-x-12 gap-y-4 px-5 py-10 sm:px-8 md:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)] lg:py-12">
          <div>
            <h1 className="text-title">{title}</h1>
            <p className="mt-5 max-w-xl text-lg leading-relaxed text-ink-soft">{children}</p>
          </div>
          <Art className="mx-auto h-44 w-auto max-w-full md:h-60 lg:h-64" />
        </div>
      </div>
      <PageGuide page={page} />
    </div>
  )
}

const GUIDE_KEY = 'aegisbreach.guideHidden.'

/** What this page does, why it matters, how to use it. Can be folded away; the choice is remembered per page. */
function PageGuide({ page }: { page: ToolPage }) {
  const guide = PAGE_GUIDES[page]
  const [hidden, setHidden] = useState(() => {
    try {
      return window.localStorage.getItem(GUIDE_KEY + page) === '1'
    } catch {
      return false
    }
  })
  const toggle = () => {
    const next = !hidden
    setHidden(next)
    try {
      window.localStorage.setItem(GUIDE_KEY + page, next ? '1' : '0')
    } catch {
      // Storage disabled: the choice lasts for this visit only.
    }
  }

  return (
    <div className="mx-auto max-w-[1304px] px-3 sm:px-8">
      <button
        type="button"
        onClick={toggle}
        aria-expanded={!hidden}
        aria-controls={`guide-${page}`}
        className="inline-flex min-h-14 items-center gap-2 text-sm font-medium text-accent hover:text-accent-hover"
      >
        <ChevronDown className={cx('size-4 transition-transform duration-300', hidden && '-rotate-90')} aria-hidden />
        {hidden ? 'Show the beginner guide' : 'New here? Read this first'}
      </button>
      {!hidden && (
        <div id={`guide-${page}`} className="rise-in grid gap-x-12 gap-y-8 pb-8 pt-2 md:grid-cols-3">
          <div>
            <h2 className="text-lg font-medium">What this page does</h2>
            <p className="mt-2 leading-relaxed text-ink-soft">{guide.what}</p>
          </div>
          <div>
            <h2 className="text-lg font-medium">Why it matters</h2>
            <p className="mt-2 leading-relaxed text-ink-soft">{guide.why}</p>
          </div>
          <div>
            <h2 className="text-lg font-medium">How to use it</h2>
            <ol className="mt-2 space-y-2.5 leading-relaxed text-ink-soft">
              {guide.steps.map((step, i) => (
                <li key={step} className="flex gap-3">
                  <span className="mt-0.5 grid size-6 shrink-0 place-items-center rounded-full bg-butter text-xs font-medium text-night">
                    {i + 1}
                  </span>
                  {step}
                </li>
              ))}
            </ol>
          </div>
        </div>
      )}
    </div>
  )
}

/** Shown in place of data that needs the backend while it can't be reached. */
export function OfflineState({ onRetry, what }: { onRetry: () => void; what: string }) {
  return (
    <div className="rounded-3xl border border-line p-8 sm:p-12">
      <ServerOff className="size-6 text-bypassed-ink" aria-hidden />
      <h3 className="mt-4 text-xl font-medium tracking-tight">The backend isn't reachable, so {what} can't load</h3>
      <p className="mt-2 max-w-2xl text-ink-soft">
        Start it from the repository root with <Kbd>{BACKEND_COMMAND}</Kbd>, then try again.
      </p>
      <Button className="mt-6" icon={RefreshCw} onClick={onRetry}>
        Try again
      </Button>
    </div>
  )
}

export function KeyNeeded({ what }: { what: string }) {
  const { requestKey } = useApiKey()
  return (
    <Notice
      tone="warn"
      title={`Add your API key to see ${what}`}
      action={
        <Button size="sm" variant="primary" icon={KeyRound} onClick={requestKey}>
          Add key
        </Button>
      }
    >
      It's the <Kbd>AEGIS_API_KEY</Kbd> value from the backend's <Kbd>.env</Kbd> file.
    </Notice>
  )
}

/**
 * Renders the right state for a resource: no key, offline, error, loading, or the data.
 * Keeps showing the last good data while a background refresh fails.
 */
export function Gate<T>({
  resource,
  what,
  loading,
  children,
}: {
  resource: Resource<T>
  /** Plain words for what is loading, e.g. "your runs". */
  what: string
  loading: ReactNode
  children: (data: T) => ReactNode
}) {
  const { data, error } = resource
  if (error?.isUnauthorized) return <KeyNeeded what={what} />
  if (data !== undefined) return <>{children(data)}</>
  if (error?.isOffline) return <OfflineState what={what} onRetry={resource.reload} />
  if (error) {
    return (
      <Notice
        tone="error"
        title={`Couldn't load ${what}`}
        action={
          <Button size="sm" onClick={resource.reload}>
            Try again
          </Button>
        }
      >
        {error.message}
      </Notice>
    )
  }
  return (
    <div aria-busy="true" aria-label={`Loading ${what}`}>
      {loading}
    </div>
  )
}

export function runLabel(run: RunSummary): string {
  const suites = run.suite_names.map(suiteTitle).join(' + ')
  const disguises = run.mutator_names.length ? `, ${run.mutator_names.length} disguises` : ''
  return `${suites}${disguises} on ${targetLabel(run)}, ${timeAgo(run.created_at)} (${shortId(run.run_id)})`
}

/** Choose which run a results page shows. Changes ?run= in the URL. */
export function RunPicker({
  runs,
  value,
  onChange,
  onlyFinished = true,
}: {
  runs: RunSummary[]
  value: string | null
  onChange: (runId: string) => void
  onlyFinished?: boolean
}) {
  const options = onlyFinished ? runs.filter((r) => r.status === 'COMPLETED' || r.run_id === value) : runs
  if (options.length === 0) return null
  return (
    <label className="flex w-full max-w-xl flex-col gap-1.5 text-sm">
      <span className="font-medium">Showing run</span>
      <select
        value={value ?? ''}
        onChange={(e) => onChange(e.target.value)}
        className="h-11 w-full truncate rounded-xl border border-line-strong bg-panel px-3 text-sm outline-none focus:border-lilac"
      >
        {value && !options.some((r) => r.run_id === value) && <option value={value}>Run {shortId(value)}</option>}
        {options.map((run) => (
          <option key={run.run_id} value={run.run_id}>
            {runLabel(run)}
            {run.status !== 'COMPLETED' ? `, ${run.status.toLowerCase()}` : ''}
          </option>
        ))}
      </select>
    </label>
  )
}

export function SiteFooter() {
  return (
    <footer className="on-night mx-2 mb-2 rounded-[28px]">
      <div className="mx-auto grid max-w-[1304px] gap-12 px-5 py-14 sm:px-8 lg:grid-cols-[1.2fr_1fr_1fr]">
        <div>
          <Wordmark className="text-2xl" />
          <p className="mt-4 max-w-sm text-ink-soft">
            Red-team testing for LLM guardrails. Use it only on systems you own or are authorised to test.
          </p>
        </div>
        <nav aria-label="Footer">
          <h2 className="text-sm text-muted">Pages</h2>
          <ul className="mt-3 space-y-2">
            {PAGES.map((page) => (
              <li key={page.id}>
                <a href={page.path} onClick={onLinkClick} className="inline-block py-1 underline-offset-4 hover:underline">
                  {page.label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <div>
          <h2 className="text-sm text-muted">For developers</h2>
          <ul className="mt-3 space-y-2">
            <li>
              <a href="/docs" className="inline-block py-1 underline-offset-4 hover:underline">
                API reference
              </a>
            </li>
            <li>
              <a href="https://github.com/Yuvi-007/AegisBreach" className="inline-block py-1 underline-offset-4 hover:underline">
                Source on GitHub
              </a>
            </li>
            <li>
              <a href="https://genai.owasp.org/llm-top-10/" className="inline-block py-1 underline-offset-4 hover:underline">
                OWASP Top 10 for LLM Applications
              </a>
            </li>
          </ul>
        </div>
      </div>
    </footer>
  )
}
