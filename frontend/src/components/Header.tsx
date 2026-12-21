import { KeyRound, Menu, Pause, Play, X } from 'lucide-react'
import { type FormEvent, type ReactNode, useEffect, useState } from 'react'
import { api, toApiError } from '../api/client'
import type { Health } from '../api/types'
import { maskKey, useApiKey } from '../lib/apiKey'
import { useMotion } from '../lib/motion'
import { onLinkClick, PAGES, type Route } from '../lib/router'
import type { Resource } from '../lib/useResource'
import { Button, cx, Dialog, Kbd, Notice } from './ui'

export function Wordmark({ className }: { className?: string }) {
  return (
    <span className={cx('inline-flex items-center gap-2.5 font-medium tracking-tight', className)}>
      <svg viewBox="0 0 32 32" className="size-7 shrink-0" aria-hidden>
        <path d="M16 2 4 6.5v8.2C4 22.4 9.1 28.2 16 30c6.9-1.8 12-7.6 12-15.3V6.5Z" fill="currentColor" />
        <path d="M16 7v18.4c-4-1.4-7-5.2-7-10.4V9.6Z" fill="var(--color-violet)" />
        <path d="M18.5 12.5h5M18.5 16h3.5M18.5 19.5h5" stroke="var(--color-paper)" strokeWidth="1.6" strokeLinecap="round" />
      </svg>
      AegisBreach
    </span>
  )
}

/** True once the page has scrolled far enough that the header floats over content. */
function useFloating(): boolean {
  const [floating, setFloating] = useState(false)
  useEffect(() => {
    const onScroll = () => setFloating(window.scrollY > 12)
    onScroll()
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [])
  return floating
}

export function Header({ route, health }: { route: Route; health: Resource<Health> }) {
  // The menu belongs to the page it was opened on, so navigating closes it.
  const [menuPage, setMenuPage] = useState<string | null>(null)
  const menuOpen = menuPage === route.page
  const activeRuns = health.data?.engine.active_runs ?? 0
  const floating = useFloating()

  return (
    <header className="sticky -top-px z-30 -mb-px bg-[linear-gradient(var(--color-canvas)_36px,transparent_36px)] px-2 pt-[9px]">
      <div
        className={cx(
          'on-night relative flex h-[68px] items-center gap-4 rounded-t-[28px] px-5 transition-shadow',
          (floating || menuOpen) && 'shadow-[0_18px_40px_-18px_rgb(18_13_43/0.7)]',
          floating && !menuOpen && 'rounded-b-[28px]',
        )}
      >
        <a href="/" onClick={onLinkClick} aria-label="AegisBreach home" className="rounded-sm text-[17px]">
          <Wordmark />
        </a>

        <nav
          aria-label="Main"
          data-floating={floating}
          className={cx(
            'on-light nav-tab absolute left-1/2 hidden -translate-x-1/2 items-center px-3 lg:flex',
            floating ? 'bottom-2 h-[52px] rounded-full' : 'bottom-0 h-[58px] rounded-t-[22px]',
          )}
        >
          <ul className="flex items-center gap-1 rounded-full border border-line-strong p-1">
            {PAGES.filter((p) => p.id !== 'home').map((page) => (
              <li key={page.id}>
                <NavLink href={page.path} current={route.page === page.id}>
                  {page.label}
                  {page.id === 'audit' && activeRuns > 0 && <ActiveCount count={activeRuns} />}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>

        <div className="ml-auto flex items-center gap-2">
          <HealthPill health={health} />
          <MotionSwitch />
          <ApiKeyButton />
          <button
            type="button"
            onClick={() => setMenuPage(menuOpen ? null : route.page)}
            aria-expanded={menuOpen}
            aria-controls="mobile-nav"
            aria-label={menuOpen ? 'Close menu' : 'Open menu'}
            className="grid size-9 place-items-center rounded-full border border-ink/20 lg:hidden"
          >
            {menuOpen ? <X className="size-4" aria-hidden /> : <Menu className="size-4" aria-hidden />}
          </button>
        </div>
      </div>

      {menuOpen && (
        <nav id="mobile-nav" aria-label="Main" className="on-night rounded-b-[28px] border-t border-line lg:hidden">
          <ul className="mx-auto max-w-[1240px] px-5 py-3 sm:px-8">
            {PAGES.map((page) => (
              <li key={page.id} className="border-b border-line last:border-0">
                <a
                  href={page.path}
                  onClick={onLinkClick}
                  aria-current={route.page === page.id ? 'page' : undefined}
                  className={cx(
                    'flex items-center justify-between py-3.5 text-2xl font-medium tracking-tight',
                    route.page === page.id ? 'text-ink' : 'text-muted',
                  )}
                >
                  {page.label}
                  {page.id === 'audit' && activeRuns > 0 && <ActiveCount count={activeRuns} />}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      )}
    </header>
  )
}

function NavLink({ href, current, children }: { href: string; current: boolean; children: ReactNode }) {
  return (
    <a
      href={href}
      onClick={onLinkClick}
      aria-current={current ? 'page' : undefined}
      className={cx(
        'relative inline-flex h-8 items-center gap-1.5 whitespace-nowrap rounded-full px-3.5 text-sm transition-colors',
        current ? 'bg-ink text-paper' : 'text-ink-soft hover:bg-sunken hover:text-ink',
      )}
    >
      {children}
    </a>
  )
}

function ActiveCount({ count }: { count: number }) {
  return (
    <span className="rounded-full bg-butter px-1.5 text-[11px] font-medium leading-[18px] text-night tabular" title={`${count} running`}>
      {count}
      <span className="sr-only"> running</span>
    </span>
  )
}

function HealthPill({ health }: { health: Resource<Health> }) {
  const online = Boolean(health.data) && !health.error
  const checking = health.loading && !health.data && !health.error
  const label = checking ? 'Checking' : online ? 'Online' : 'Offline'
  return (
    <span
      role="status"
      aria-label={`Backend ${label.toLowerCase()}`}
      title={online ? `Backend online, ${health.data?.engine.mutators} mutators loaded` : `Backend ${label.toLowerCase()}`}
      className="hidden items-center gap-2 px-2 text-sm text-muted sm:inline-flex"
    >
      <span
        className={cx('size-2 rounded-full', checking ? 'bg-line-strong' : online ? 'bg-defended' : 'bg-bypassed')}
        aria-hidden
      />
      <span className="hidden 2xl:inline">Backend {label.toLowerCase()}</span>
    </span>
  )
}

function MotionSwitch() {
  const { reduced, toggle } = useMotion()
  return (
    <button
      type="button"
      onClick={toggle}
      aria-pressed={reduced}
      title={reduced ? 'Animations are paused. Select to play them.' : 'Pause all animations'}
      className="inline-flex h-9 items-center gap-2 whitespace-nowrap rounded-full border border-ink/20 px-3 text-sm font-medium text-ink-soft transition-colors hover:border-ink hover:text-ink"
    >
      {reduced ? <Play className="size-3.5" aria-hidden /> : <Pause className="size-3.5" aria-hidden />}
      {/* Visible on tablets and wide screens; in between, the centred nav needs the room. */}
      <span className="sr-only sm:not-sr-only lg:sr-only 2xl:not-sr-only">{reduced ? 'Play motion' : 'Pause motion'}</span>
    </button>
  )
}

function ApiKeyButton() {
  const { apiKey, setDialogOpen } = useApiKey()
  return (
    <>
      <button
        type="button"
        onClick={() => setDialogOpen(true)}
        aria-label={apiKey ? 'API key saved. Change API key' : 'No API key. Add API key'}
        title={apiKey ? 'API key saved' : 'No API key'}
        className={cx(
          'relative inline-flex h-9 items-center gap-2 whitespace-nowrap rounded-full px-3 text-sm font-medium transition-colors',
          apiKey ? 'border border-line-strong text-ink-soft hover:border-lilac hover:text-ink' : 'bg-ink text-paper hover:bg-accent-hover',
        )}
      >
        <KeyRound className="size-4" aria-hidden />
        <span className="hidden md:inline lg:hidden xl:inline">{apiKey ? 'Key saved' : 'Add key'}</span>
      </button>
      <ApiKeyDialog />
    </>
  )
}

type CheckResult =
  | { tone: 'success'; title: string }
  | { tone: 'error' | 'warn'; title: string; offerSave?: boolean }

async function checkKey(key: string | null): Promise<CheckResult> {
  try {
    await api.mutators(key)
    return { tone: 'success', title: 'Key accepted and saved' }
  } catch (error) {
    const err = toApiError(error)
    if (err.isUnauthorized) return { tone: 'error', title: 'Key rejected by the backend' }
    if (err.isOffline) return { tone: 'warn', title: "Backend unreachable, couldn't test the key", offerSave: true }
    return { tone: 'error', title: err.message }
  }
}

function ApiKeyDialog() {
  const { dialogOpen, setDialogOpen } = useApiKey()
  // <Dialog> renders its children only while open, so the form starts fresh each time.
  return (
    <Dialog open={dialogOpen} onClose={() => setDialogOpen(false)} title="API key">
      <ApiKeyForm />
    </Dialog>
  )
}

function ApiKeyForm() {
  const { apiKey, saveKey, clearKey } = useApiKey()
  const [draft, setDraft] = useState('')
  const [reveal, setReveal] = useState(false)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<CheckResult | null>(null)

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    const key = draft.trim()
    if (!key) return
    setBusy(true)
    const outcome = await checkKey(key)
    setBusy(false)
    setResult(outcome)
    if (outcome.tone === 'success') {
      saveKey(key)
      setDraft('')
    }
  }

  return (
    <div className="space-y-4 text-sm">
        <p className="text-ink-soft">
          Must match <Kbd>AEGIS_API_KEY</Kbd> in the backend's <Kbd>.env</Kbd>. It's kept in this tab only and forgotten when you close it.
        </p>

        {apiKey && (
          <div className="flex items-center justify-between gap-3 border-y border-line py-2.5">
            <span className="flex items-center gap-2">
              <span className="size-2 rounded-full bg-defended" aria-hidden />
              <span className="font-mono">{maskKey(apiKey)}</span>
            </span>
            <div className="flex gap-1">
              <Button
                size="sm"
                variant="ghost"
                busy={busy}
                onClick={async () => {
                  setBusy(true)
                  setResult(await checkKey(apiKey))
                  setBusy(false)
                }}
              >
                Test
              </Button>
              <Button
                size="sm"
                variant="ghost"
                className="text-bypassed-ink"
                onClick={() => {
                  clearKey()
                  setResult(null)
                }}
              >
                Remove
              </Button>
            </div>
          </div>
        )}

        <form onSubmit={onSubmit} className="space-y-3">
          <label htmlFor="api-key-input" className="block font-medium">
            {apiKey ? 'Replace key' : 'Key'}
          </label>
          <div className="flex gap-2">
            <input
              id="api-key-input"
              autoFocus
              type={reveal ? 'text' : 'password'}
              autoComplete="off"
              spellCheck={false}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder="Paste your key"
              className="h-10 min-w-0 flex-1 rounded-xl border border-line-strong bg-paper px-3 font-mono text-sm outline-none focus:border-lilac"
            />
            <Button variant="ghost" onClick={() => setReveal((r) => !r)} aria-pressed={reveal}>
              {reveal ? 'Hide' : 'Show'}
            </Button>
          </div>
          <Button type="submit" variant="primary" busy={busy} disabled={!draft.trim()} className="w-full">
            Test and save
          </Button>
        </form>

        {result && (
          <Notice
            tone={result.tone}
            title={result.title}
            action={
              result.tone !== 'success' && result.offerSave && draft.trim() ? (
                <Button
                  size="sm"
                  onClick={() => {
                    saveKey(draft)
                    setResult({ tone: 'success', title: 'Saved without testing' })
                  }}
                >
                  Save anyway
                </Button>
              ) : undefined
            }
          />
        )}
      </div>
  )
}
