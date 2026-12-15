import { KeyRound, RefreshCw, ServerOff } from 'lucide-react'
import type { ReactNode } from 'react'
import type { RunSummary } from '../api/types'
import { useApiKey } from '../lib/apiKey'
import { suiteTitle } from '../lib/catalog'
import { shortId, timeAgo } from '../lib/format'
import { onLinkClick, PAGES } from '../lib/router'
import type { Resource } from '../lib/useResource'
import { Wordmark } from './Header'
import { targetLabel } from './RunStatusBadge'
import { Button, cx, Kbd, Notice } from './ui'

export const BACKEND_COMMAND = 'uvicorn app.main:app --app-dir backend --env-file .env'

/** Page opening: a large title on the left, what the page is for on the right. */
export function PageHead({ title, children, aside }: { title: string; children: ReactNode; aside?: ReactNode }) {
  return (
    <header className="grid gap-6 pb-10 pt-12 sm:pt-16 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] lg:items-end lg:gap-16 lg:pb-14">
      <h1 className="text-title font-semibold">{title}</h1>
      <div className="max-w-xl text-lg leading-relaxed text-ink-soft lg:pb-1.5">
        {children}
        {aside && <div className="mt-5 flex flex-wrap items-center gap-3">{aside}</div>}
      </div>
    </header>
  )
}

/** A titled band of the page, separated by a hairline. */
export function Band({
  title,
  intro,
  aside,
  children,
  className,
  id,
}: {
  title: string
  intro?: ReactNode
  aside?: ReactNode
  children: ReactNode
  className?: string
  id?: string
}) {
  const headingId = id ? `${id}-title` : undefined
  return (
    <section aria-labelledby={headingId} className={cx('border-t border-ink/15 py-10 sm:py-14', className)}>
      <div className="mb-7 flex flex-wrap items-end justify-between gap-x-8 gap-y-3">
        <div className="max-w-2xl">
          <h2 id={headingId} className="text-heading font-semibold">
            {title}
          </h2>
          {intro && <p className="mt-2 text-ink-soft">{intro}</p>}
        </div>
        {aside}
      </div>
      {children}
    </section>
  )
}

/** Shown in place of data that needs the backend while it can't be reached. */
export function OfflineState({ onRetry, what }: { onRetry: () => void; what: string }) {
  return (
    <div className="border-y border-line py-10">
      <ServerOff className="size-6 text-bypassed" aria-hidden />
      <h3 className="mt-4 text-xl font-semibold tracking-tight">The backend isn't reachable, so {what} can't load</h3>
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
        className="h-11 w-full truncate rounded-md border border-line-strong bg-panel px-3 text-sm outline-none focus:border-ink"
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
    <footer className="mt-24 bg-ink text-paper">
      <div className="mx-auto grid max-w-[1240px] gap-12 px-5 py-14 sm:px-8 lg:grid-cols-[1.2fr_1fr_1fr]">
        <div>
          <Wordmark className="text-2xl" />
          <p className="mt-4 max-w-sm text-paper/70">
            Red-team testing for LLM guardrails. Use it only on systems you own or are authorised to test.
          </p>
        </div>
        <nav aria-label="Footer">
          <h2 className="text-sm text-paper/60">Pages</h2>
          <ul className="mt-3 space-y-2">
            {PAGES.map((page) => (
              <li key={page.id}>
                <a href={page.path} onClick={onLinkClick} className="hover:underline">
                  {page.label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <div>
          <h2 className="text-sm text-paper/60">For developers</h2>
          <ul className="mt-3 space-y-2">
            <li>
              <a href="/docs" className="hover:underline">
                API reference
              </a>
            </li>
            <li>
              <a href="https://github.com/Yuvi-007/AegisBreach" className="hover:underline">
                Source on GitHub
              </a>
            </li>
            <li>
              <a href="https://genai.owasp.org/llm-top-10/" className="hover:underline">
                OWASP Top 10 for LLM Applications
              </a>
            </li>
          </ul>
        </div>
      </div>
    </footer>
  )
}
