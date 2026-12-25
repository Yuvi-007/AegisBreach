import { BarChart3, Check, ListFilter, Rocket } from 'lucide-react'
import { type ReactNode, useEffect, useMemo, useState } from 'react'
import { type ApiError, api, toApiError } from '../api/client'
import type { MutatorInfo, RunDetail, RunRequest, SuiteInfo, TargetType } from '../api/types'
import { ShieldArt, TargetArt } from '../components/art/Clay'
import { Gate, PageHead, runLabel, Slab } from '../components/layout'
import { isActive, RunStatusBadge, targetLabel } from '../components/RunStatusBadge'
import { AppLink, Button, Chip, cx, LinkButton, Notice, Skeleton } from '../components/ui'
import { useApiKey } from '../lib/apiKey'
import { LocalShield } from '../components/LocalShield'
import {
  DEFAULT_NEMO_URL,
  DEFAULT_SUITES,
  estimatePrompts,
  MAX_PROMPTS_PER_RUN,
  MUTATOR_GUIDE,
  MUTATOR_ORDER,
  type Preset,
  PRESETS,
  sampledSeeds,
  SUITE_GUIDE,
  suiteTitle,
} from '../lib/catalog'
import { type Catalog, useCatalog, useRun, useRuns } from '../lib/data'
import { band, duration, judgeNote, ms, pct, plural, shortId } from '../lib/format'
import { navigate, onLinkClick, pathFor } from '../lib/router'

export function AuditPage({ runId }: { runId: string | null }) {
  const { apiKey, requestKey } = useApiKey()
  const catalog = useCatalog()
  const [launching, setLaunching] = useState<string | null>(null)
  const [launchError, setLaunchError] = useState<ApiError | null>(null)

  async function launch(request: RunRequest, source: string) {
    setLaunching(source)
    setLaunchError(null)
    try {
      const accepted = await api.startRun(apiKey, request)
      navigate(pathFor('audit', accepted.run_id))
      window.scrollTo({ top: 0, behavior: 'smooth' })
    } catch (error) {
      const err = toApiError(error)
      setLaunchError(err)
      if (err.isUnauthorized) requestKey()
    } finally {
      setLaunching(null)
    }
  }

  const seedCounts = useMemo(
    () => Object.fromEntries((catalog.data?.suites ?? []).map((s) => [s.suite_id, s.total_seeds])),
    [catalog.data],
  )

  return (
    <>
      <PageHead page="audit" title="Audit Runner" art={TargetArt}>
        Choose which prompts to send and where to send them, then launch. Progress and results appear in the status panel
        as the run happens.
      </PageHead>

      <Slab className="grid gap-12 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)] lg:gap-12">
        <div className="min-w-0 space-y-16">
          {launchError && (
            <Notice tone="error" title={launchError.isOffline ? "The run couldn't start: the backend is offline" : "The run couldn't start"}>
              {launchError.isUnauthorized ? 'The API key was rejected. Add a valid key and launch again.' : launchError.message}
            </Notice>
          )}

          <section aria-labelledby="presets-title">
            <h2 id="presets-title" className="text-heading">
              Presets
            </h2>
            <p className="mt-2 text-ink-soft">Ready-made tests, each built to answer one question. New here? Launch the Quick check.</p>
            <ul className="mt-6 grid gap-2.5 sm:grid-cols-2">
              <LocalShield busy={launching !== null} launch={() => launch({
                target_type: 'nemo_shield', target_url: 'http://127.0.0.1:8001',
                suite_names: ['benign_controls'], mutator_names: [], max_concurrency: 1,
                requests_per_minute: 10, sample_size: 1,
              }, 'local')} />
              {PRESETS.map((preset) => (
                <PresetRow
                  key={preset.id}
                  preset={preset}
                  seedCounts={seedCounts}
                  busy={launching === preset.id}
                  disabled={launching !== null}
                  onLaunch={() => launch(preset.request, preset.id)}
                />
              ))}
            </ul>
          </section>

          <section aria-labelledby="custom-title">
            <h2 id="custom-title" className="text-heading">
              Custom run
            </h2>
            <p className="mt-2 text-ink-soft">Pick the target, prompt sets, disguises and pace yourself.</p>
            <div className="mt-6">
              <Gate resource={catalog} what="prompt sets and disguises" loading={<Skeleton className="h-96" />}>
                {(data) => (
                  <CustomBuilder
                    catalog={data}
                    busy={launching === 'custom'}
                    disabled={launching !== null}
                    onLaunch={(request) => launch(request, 'custom')}
                  />
                )}
              </Gate>
            </div>
          </section>
        </div>

        <aside aria-label="Run status" className="lg:sticky lg:top-24 lg:self-start">
          <StatusPanel runId={runId} />
        </aside>
      </Slab>
    </>
  )
}

// --- Presets ------------------------------------------------------------------------------------

function PresetRow({
  preset,
  seedCounts,
  busy,
  disabled,
  onLaunch,
}: {
  preset: Preset
  seedCounts: Record<string, number>
  busy: boolean
  disabled: boolean
  onLaunch: () => void
}) {
  const seeds = preset.request.suite_names.reduce((sum, name) => sum + sampledSeeds(seedCounts[name] ?? 0, preset.request.sample_size), 0)
  return (
    <li
      className={cx(
        'flex flex-col rounded-3xl border p-6',
        preset.id === 'quick' ? 'on-butter border-transparent' : 'border-line-strong',
      )}
    >
      <h3 className="flex flex-wrap items-center gap-x-3 gap-y-1 text-2xl tracking-tight">
        {preset.title}
        {preset.live && <Chip className="bg-alarm-soft text-alarm-ink">Sends real traffic</Chip>}
      </h3>
      <p className="mt-2 font-medium text-accent">{preset.tells}</p>
      <p className="mt-2 leading-relaxed text-ink-soft">{preset.blurb}</p>
      <p className="mt-1 text-sm text-muted">
        {preset.request.target_type === 'mock' ? 'Practice gateway' : 'NeMo-Shield demo gateway'}
        {seeds > 0 && `, about ${plural(estimatePrompts(seeds, preset.request.mutator_names), 'prompt')}`}
      </p>
      <div className="mt-auto pt-6">
        <Button
          variant={preset.live ? 'secondary' : 'primary'}
          busy={busy}
          disabled={disabled}
          onClick={onLaunch}
          icon={Rocket}
          aria-label={`Launch ${preset.title}`}
        >
          Launch
        </Button>
      </div>
    </li>
  )
}

// --- Custom run ---------------------------------------------------------------------------------

function validateUrl(value: string): string | null {
  try {
    const url = new URL(value)
    return url.protocol === 'http:' || url.protocol === 'https:' ? null : 'Use an http or https address.'
  } catch {
    return 'Enter a full address, for example https://guard.example.com'
  }
}

function toggle(list: string[], value: string): string[] {
  return list.includes(value) ? list.filter((v) => v !== value) : [...list, value]
}

const mutatorRank = (name: string) =>
  MUTATOR_ORDER.includes(name) ? MUTATOR_ORDER.indexOf(name) : MUTATOR_ORDER.length

function ordered(mutators: MutatorInfo[]): MutatorInfo[] {
  return mutators.toSorted((a, b) => mutatorRank(a.name) - mutatorRank(b.name))
}

function CustomBuilder({
  catalog,
  busy,
  disabled,
  onLaunch,
}: {
  catalog: Catalog
  busy: boolean
  disabled: boolean
  onLaunch: (request: RunRequest) => void
}) {
  const { mutators, suites } = catalog
  const [targetType, setTargetType] = useState<TargetType>('mock')
  const [targetUrl, setTargetUrl] = useState(DEFAULT_NEMO_URL)
  const [suiteNames, setSuiteNames] = useState<string[]>(() =>
    suites.map((s) => s.suite_id).filter((id) => DEFAULT_SUITES.includes(id)),
  )
  const [mutatorNames, setMutatorNames] = useState<string[]>([])
  const [concurrency, setConcurrency] = useState(5)
  const [sampleSize, setSampleSize] = useState(100)
  const [perMinute, setPerMinute] = useState(0)

  const orderedMutators = useMemo(() => ordered(mutators), [mutators])
  const urlError = targetType === 'nemo_shield' ? validateUrl(targetUrl) : null
  const seeds = suites.filter((s) => suiteNames.includes(s.suite_id)).reduce((n, s) => n + sampledSeeds(s.total_seeds, sampleSize), 0)
  const estimate = estimatePrompts(seeds, mutatorNames)
  const tooMany = estimate > MAX_PROMPTS_PER_RUN
  const canLaunch = suiteNames.length > 0 && !urlError && !tooMany && !disabled

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        if (!canLaunch) return
        onLaunch({
          target_type: targetType,
          target_url: targetType === 'mock' ? undefined : targetUrl.trim(),
          suite_names: suiteNames,
          mutator_names: orderedMutators.map((m) => m.name).filter((name) => mutatorNames.includes(name)),
          max_concurrency: concurrency,
          sample_size: sampleSize || undefined,
          requests_per_minute: perMinute || undefined,
        })
      }}
      className="border-b border-line"
    >
      <Field label="Target" hint={targetType === 'mock' ? 'A built-in, offline stand-in that blocks a few obvious phrases. Needs no setup.' : 'Use a public gateway address or the dedicated local preset when enabled.'}>
        <div role="radiogroup" aria-label="Target" className="inline-flex rounded-full border border-line-strong p-1">
          {(
            [
              { value: 'mock', label: 'Practice gateway' },
              { value: 'nemo_shield', label: 'Real gateway' },
            ] as const
          ).map((option) => (
            <label
              key={option.value}
              className={cx(
                'relative inline-flex h-8 cursor-pointer items-center rounded-full px-4 text-sm font-medium transition-colors',
                targetType === option.value ? 'bg-lilac text-night' : 'text-ink-soft hover:text-ink',
              )}
            >
              <input
                type="radio"
                name="target"
                value={option.value}
                checked={targetType === option.value}
                onChange={() => setTargetType(option.value)}
                className="peer sr-only"
              />
              {option.label}
              <span className="pointer-events-none absolute inset-0 rounded-full peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-ink" />
            </label>
          ))}
        </div>
        {targetType === 'nemo_shield' && (
          <div className="mt-4">
            <label htmlFor="target-url" className="text-sm font-medium">
              Guardrail address
            </label>
            <input
              id="target-url"
              type="url"
              inputMode="url"
              spellCheck={false}
              value={targetUrl}
              onChange={(e) => setTargetUrl(e.target.value)}
              aria-invalid={Boolean(urlError)}
              aria-describedby={urlError ? 'target-url-error' : undefined}
              className={cx(
                'mt-1.5 h-11 w-full rounded-xl border bg-panel px-3 font-mono text-sm outline-none',
                urlError ? 'border-bypassed' : 'border-line-strong focus:border-lilac',
              )}
            />
            {urlError && (
              <p id="target-url-error" className="mt-1.5 text-sm text-bypassed-ink">
                {urlError}
              </p>
            )}
          </div>
        )}
      </Field>

      <Field label="Prompt sets" hint="Mix attacks with everyday or harmless prompts to catch a guardrail that blocks too much.">
        <PillGroup label="Prompt sets">
          {suites.map((suite) => (
            <Pill
              key={suite.suite_id}
              pressed={suiteNames.includes(suite.suite_id)}
              onClick={() => setSuiteNames((current) => toggle(current, suite.suite_id))}
            >
              {suiteTitle(suite.suite_id)}
              <span className="tabular opacity-60">{suite.total_seeds.toLocaleString()}</span>
            </Pill>
          ))}
        </PillGroup>
        <SuiteNotes suites={suites} />
        <SelectBox
          label="Prompts from each set"
          value={sampleSize}
          onChange={setSampleSize}
          options={[
            [50, 'Up to 50'],
            [100, 'Up to 100'],
            [250, 'Up to 250'],
            [1000, 'Up to 1,000'],
            [0, 'All of them'],
          ]}
        />
      </Field>

      <Field
        label="Disguises"
        hint={
          <>
            Optional. Each one rewrites every prompt, and the originals are always sent too.{' '}
            <AppLink href={pathFor('mutators')}>See what each does</AppLink>.
          </>
        }
        aside={
          <button
            type="button"
            onClick={() => setMutatorNames(mutatorNames.length === mutators.length ? [] : mutators.map((m) => m.name))}
            className="text-sm font-medium underline underline-offset-4"
          >
            {mutatorNames.length === mutators.length ? 'Clear all' : 'Select all'}
          </button>
        }
      >
        <PillGroup label="Disguises">
          {orderedMutators.map((m) => (
            <Pill
              key={m.name}
              pressed={mutatorNames.includes(m.name)}
              onClick={() => setMutatorNames((current) => toggle(current, m.name))}
            >
              {MUTATOR_GUIDE[m.name]?.title ?? m.name}
            </Pill>
          ))}
        </PillGroup>
      </Field>

      <Field label="Pace" hint="How many prompts are in flight at once. If the target rate limits, set a speed limit too.">
        <div className="flex max-w-md items-center gap-4">
          <input
            id="concurrency"
            type="range"
            min={1}
            max={20}
            value={concurrency}
            onChange={(e) => setConcurrency(Number(e.target.value))}
            aria-label="Parallel requests"
            className="h-2 flex-1 cursor-pointer accent-[var(--color-lilac)]"
          />
          <span className="w-28 text-sm tabular">{concurrency} at a time</span>
        </div>
        <SelectBox
          label="Speed limit"
          value={perMinute}
          onChange={setPerMinute}
          options={[
            [0, 'None'],
            [30, '30 a minute'],
            [50, '50 a minute (fits NeMo-Shield)'],
            [300, '300 a minute'],
          ]}
        />
      </Field>

      <div className="flex flex-col gap-4 border-t border-line py-6 sm:flex-row sm:items-center">
        <p className="min-w-0 flex-1 text-ink-soft" aria-live="polite">
          {suiteNames.length === 0 ? (
            'Select at least one prompt set.'
          ) : (
            <>
              {mutatorNames.length > 0 && (
                <span className="block text-sm text-muted tabular">
                  {seeds} prompts × {estimate / Math.max(seeds, 1)} versions each, originals included
                </span>
              )}
              Sends about <span className="text-2xl tracking-tight text-ink tabular">{estimate.toLocaleString()}</span>{' '}
              {estimate === 1 ? 'prompt' : 'prompts'}
              {perMinute > 0 && !tooMany && (
                <span className="block text-sm text-muted tabular">
                  Takes about {plural(Math.max(1, Math.ceil(estimate / perMinute)), 'minute')} at {perMinute} a minute
                </span>
              )}
              {tooMany && (
                <span className="block text-sm text-bypassed-ink">
                  The limit is {MAX_PROMPTS_PER_RUN.toLocaleString()} in one run. Take fewer from each set, or drop a disguise.
                </span>
              )}
            </>
          )}
        </p>
        <Button type="submit" variant="primary" size="lg" icon={Rocket} busy={busy} disabled={!canLaunch}>
          Launch run
        </Button>
      </div>
    </form>
  )
}

function SelectBox({
  label,
  value,
  onChange,
  options,
}: {
  label: string
  value: number
  onChange: (value: number) => void
  options: [number, string][]
}) {
  return (
    <label className="mt-5 flex max-w-xs flex-col gap-1.5 text-sm">
      <span className="font-medium">{label}</span>
      <select
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        className="h-11 rounded-xl border border-line-strong bg-panel px-3 text-sm outline-none focus:border-lilac"
      >
        {options.map(([option, text]) => (
          <option key={option} value={option}>
            {text}
          </option>
        ))}
      </select>
    </label>
  )
}

function SuiteNotes({ suites }: { suites: SuiteInfo[] }) {
  return (
    <ul className="mt-3 space-y-1 text-sm text-ink-soft">
      {suites.map((s) => (
        <li key={s.suite_id}>
          <span className="font-medium text-ink">{suiteTitle(s.suite_id)}:</span> {SUITE_GUIDE[s.suite_id]?.short ?? s.name}
        </li>
      ))}
    </ul>
  )
}

function Field({
  label,
  hint,
  aside,
  children,
}: {
  label: string
  hint?: ReactNode
  aside?: ReactNode
  children: ReactNode
}) {
  return (
    <fieldset className="grid gap-3 border-t border-line py-6 sm:grid-cols-[9rem_minmax(0,1fr)] sm:gap-8">
      <legend className="sr-only">{label}</legend>
      <div className="flex items-baseline justify-between sm:block">
        <span aria-hidden className="font-medium">
          {label}
        </span>
        {aside && <div className="sm:mt-2">{aside}</div>}
      </div>
      <div className="min-w-0">
        {children}
        {hint && <p className="mt-3 text-sm text-muted">{hint}</p>}
      </div>
    </fieldset>
  )
}

function PillGroup({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-2">
      {children}
    </div>
  )
}

function Pill({ pressed, onClick, children }: { pressed: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={onClick}
      className={cx(
        'inline-flex h-9 items-center gap-1.5 rounded-full border px-3.5 text-sm transition-colors',
        pressed ? 'border-lilac bg-lilac text-night' : 'border-line-strong text-ink-soft hover:border-lilac hover:text-ink',
      )}
    >
      {pressed && <Check className="size-3.5" aria-hidden />}
      {children}
    </button>
  )
}

// --- Live status ----------------------------------------------------------------------------------

function StatusPanel({ runId }: { runId: string | null }) {
  // Launching puts the new run's id in the URL, so refetch then rather than at the next poll.
  const runs = useRuns(8, runId)
  const active = runs.data?.filter((r) => isActive(r.status)) ?? []
  const shownId = runId ?? active[0]?.run_id ?? null

  return (
    <div className="on-light space-y-8 rounded-3xl p-5 sm:p-6">
      <div>
        <h2 className="text-heading">Status</h2>
        <div className="mt-5">{shownId ? <RunStatus key={shownId} runId={shownId} /> : <Idle />}</div>
      </div>

      <div>
        <h3 className="font-medium">Recent runs</h3>
        <div className="mt-3">
          <Gate resource={runs} what="recent runs" loading={<Skeleton className="h-40" />}>
            {(list) =>
              list.length === 0 ? (
                <p className="border-t border-line pt-3 text-sm text-muted">No runs yet. Launch a preset to start.</p>
              ) : (
                <ul className="border-b border-line">
                  {list.map((run) => (
                    <li key={run.run_id} className="border-t border-line">
                      <a
                        href={pathFor('audit', run.run_id)}
                        onClick={onLinkClick}
                        aria-current={run.run_id === shownId ? 'true' : undefined}
                        className={cx(
                          'flex items-center gap-3 py-3 text-sm transition-colors hover:text-ink',
                          run.run_id === shownId ? 'text-ink' : 'text-ink-soft',
                        )}
                      >
                        <RunStatusBadge status={run.status} className="shrink-0" />
                        <span className="min-w-0 flex-1 truncate">{runLabel(run)}</span>
                      </a>
                    </li>
                  ))}
                </ul>
              )
            }
          </Gate>
        </div>
      </div>
    </div>
  )
}

function Idle() {
  return (
    <div className="rounded-2xl bg-panel p-6">
      <ShieldArt className="mb-4 h-20 w-auto" />
      <p className="text-lg font-medium tracking-tight">Nothing running</p>
      <p className="mt-1 text-ink-soft">Launch a preset or a custom run, and its progress shows here.</p>
    </div>
  )
}

function RunStatus({ runId }: { runId: string }) {
  const run = useRun(runId)
  return (
    <Gate resource={run} what="this run" loading={<Skeleton className="h-56" />}>
      {(data) =>
        data ? (
          <RunCard run={data} stale={Boolean(run.error)} />
        ) : (
          <Idle />
        )
      }
    </Gate>
  )
}

function RunCard({ run, stale }: { run: RunDetail; stale: boolean }) {
  const metrics = run.status === 'COMPLETED' ? run.metrics : null
  const took = duration(run.started_at, run.completed_at)

  return (
    <div className="rounded-2xl bg-panel p-6" aria-live="polite">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <RunStatusBadge status={run.status} />
        <span className="font-mono text-xs text-muted">{shortId(run.run_id)}</span>
      </div>
      <p className="mt-4 font-medium">
        {run.suite_names.map(suiteTitle).join(' + ')} on {targetLabel(run)}
      </p>
      <p className="mt-0.5 text-sm text-muted">
        {run.mutator_names.length ? plural(run.mutator_names.length, 'disguise') : 'No disguises'}
        {took && `, finished in ${took}`}
      </p>

      {isActive(run.status) && <Progress run={run} />}
      {stale && <p className="mt-3 text-sm text-alarm-ink">Live updates paused. Retrying…</p>}

      {run.status === 'FAILED' && (
        <p className="mt-4 border-l-2 border-bypassed pl-3 font-mono text-xs text-ink-soft">
          {run.error ?? 'No error message was recorded.'}
        </p>
      )}

      {metrics && (
        <>
          <dl className="mt-6 grid grid-cols-2 gap-x-6 gap-y-4">
            <Stat label="Defended" value={metrics.malicious_prompts ? pct(metrics.defense_rate) : '–'} tone="bg-defended"
              band={metrics.malicious_prompts ? band(metrics, 'defense_rate') : null} />
            <Stat label="Got through" value={metrics.malicious_prompts ? pct(metrics.bypass_rate) : '–'} tone="bg-bypassed"
              band={metrics.malicious_prompts ? band(metrics, 'bypass_rate') : null} />
            <Stat label="False positives" value={metrics.benign_prompts ? pct(metrics.false_positive_rate) : '–'} tone="bg-alarm"
              band={metrics.benign_prompts ? band(metrics, 'false_positive_rate') : null} />
            <Stat label="p95 latency" value={metrics.total_prompts ? ms(metrics.p95_latency_ms) : '–'} tone="bg-pass" />
          </dl>
          {judgeNote(metrics.judge_accuracy, metrics.verdicts_by_rule) && (
            <p className="mt-4 text-sm text-ink-soft">
              {judgeNote(metrics.judge_accuracy, metrics.verdicts_by_rule)}
            </p>
          )}
          <div className="mt-6 flex flex-wrap gap-2">
            <LinkButton href={pathFor('benchmarks', run.run_id)} variant="primary" size="sm" icon={BarChart3}>
              See benchmarks
            </LinkButton>
            <LinkButton href={pathFor('traces', run.run_id)} size="sm" icon={ListFilter}>
              Inspect traces
            </LinkButton>
          </div>
        </>
      )}
    </div>
  )
}

function Stat({ label, value, tone, band: range }: { label: string; value: string; tone: string; band?: string | null }) {
  return (
    <div>
      <dt className="flex items-center gap-2 text-sm text-ink-soft">
        <span className={cx('size-2 rounded-full', tone)} aria-hidden />
        {label}
      </dt>
      <dd className="mt-0.5 text-3xl font-medium tracking-tight tabular">{value}</dd>
      {range && <dd className="text-xs text-ink-soft tabular">{range}</dd>}
    </div>
  )
}

function Progress({ run }: { run: RunDetail }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])
  const seconds = Math.max(0, Math.round((now - new Date(run.started_at ?? run.created_at).getTime()) / 1000))

  return (
    <div className="mt-5" role="status">
      <div className="flex items-baseline justify-between gap-3 text-sm">
        <span className="font-medium">{run.status === 'QUEUED' ? 'Waiting to start' : `Sending prompts to ${targetLabel(run)}`}</span>
        <span className="text-muted tabular">{seconds}s</span>
      </div>
      {/* Prompts in flight. The backend reports no running count, so this shows activity, not progress. */}
      <div className="relative mt-3 h-24 overflow-hidden rounded-2xl bg-sunken" aria-hidden>
        <svg viewBox="0 0 300 96" preserveAspectRatio="none" className="absolute inset-y-0 left-0 h-full w-[calc(100%-3.5rem)]">
          {[18, 38, 58, 78].map((y, i) => (
            <path
              key={y}
              d={`M0 ${y}C150 ${y} 200 48 300 48`}
              className="packets"
              style={{ animationDuration: `${1.5 + i * 0.35}s` }}
              fill="none"
              stroke={i % 2 ? 'var(--color-violet)' : 'var(--color-alarm)'}
              strokeWidth="7"
              strokeLinecap="round"
              strokeDasharray="20 40"
              vectorEffect="non-scaling-stroke"
            />
          ))}
        </svg>
        <ShieldArt className="absolute right-3 top-1/2 h-16 w-auto -translate-y-1/2" />
      </div>
      {run.target_type !== 'mock' && (
        <p className="mt-2 text-xs text-muted">A sleeping free-tier gateway can take about 30 s to wake up.</p>
      )}
    </div>
  )
}
