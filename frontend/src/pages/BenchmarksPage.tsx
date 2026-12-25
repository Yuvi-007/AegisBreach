import { BarChart3, ListFilter, Play, RotateCcw } from 'lucide-react'
import { useMemo, useState } from 'react'
import { type ApiError, api, toApiError } from '../api/client'
import type { EvaluationResult, Metrics, RunDetail, RunSummary } from '../api/types'
import { ColumnsArt } from '../components/art/Clay'
import { Gate, PageHead, RunPicker, Slab, SlabHead } from '../components/layout'
import { BypassBreakdown } from '../components/run/Breakdown'
import { MetricTiles } from '../components/run/MetricTiles'
import { OutcomeTape } from '../components/run/OutcomeTape'
import { TraceDetail } from '../components/run/TraceDetail'
import { isActive, RunStatusBadge, targetLabel } from '../components/RunStatusBadge'
import { Button, cx, EmptyState, LinkButton, Notice, Skeleton } from '../components/ui'
import { useApiKey } from '../lib/apiKey'
import { ModelHistory, OutcomeBreakdown } from '../components/LocalShield'
import { mutatorTitle, suiteTitle } from '../lib/catalog'
import { pickRunId, useRun, useRuns } from '../lib/data'
import { explainRun } from '../lib/explain'
import { band, duration, ms, pct, plural, shortId, timeAgo } from '../lib/format'
import { navigate, onLinkClick, pathFor } from '../lib/router'
import { LEVEL_STYLE, levelFor, SCALES, type Scale } from '../lib/severity'
import { percentile } from '../lib/trace'

export function BenchmarksPage({ runId }: { runId: string | null }) {
  const runs = useRuns()
  const chosen = pickRunId(runId, runs.data)

  return (
    <>
      <PageHead page="benchmarks" title="Benchmarks" art={ColumnsArt}>
        How a guardrail held up in one run: what it blocked, what got through and which disguise worked best, how often
        it refused normal requests, and how fast it answered.
      </PageHead>

      <Slab>
        <ModelHistory />
        <Gate resource={runs} what="your runs" loading={<Skeleton className="h-11 max-w-xl" />}>
          {(list) =>
            !chosen ? (
              <EmptyState
                icon={BarChart3}
                title="No finished runs to measure yet"
                action={
                  <LinkButton href={pathFor('audit')} variant="primary" icon={Play}>
                    Run an audit
                  </LinkButton>
                }
              >
                Results appear here once a run finishes.
              </EmptyState>
            ) : (
              <>
                <RunPicker
                  runs={list}
                  value={chosen}
                  onChange={(id) => navigate(pathFor('benchmarks', id), { replace: true })}
                />
                <div className="mt-10">
                  <RunResults key={chosen} runId={chosen} runs={list} />
                </div>
              </>
            )
          }
        </Gate>
      </Slab>
      {chosen && runs.data && runs.data.length > 0 && <AllRuns runs={runs.data} current={chosen} />}
    </>
  )
}

function RunResults({ runId, runs }: { runId: string; runs: RunSummary[] }) {
  const run = useRun(runId)
  if (run.error?.status === 404) {
    return (
      <EmptyState
        icon={BarChart3}
        title="That run isn't here any more"
        action={
          <LinkButton href={pathFor('benchmarks')} variant="primary">
            Show the latest run
          </LinkButton>
        }
      >
        This run may have expired or been created before history was enabled.
      </EmptyState>
    )
  }
  return (
    <Gate resource={run} what="this run's results" loading={<ResultsSkeleton />}>
      {(data) => (data ? <><RunView run={data} /><Comparison run={data} runs={runs} /></> : null)}
    </Gate>
  )
}

const delta = (change: number) => (change > 0 ? '+' : '') + change.toFixed(2)

function Comparison({ run, runs }: { run: RunDetail; runs: RunSummary[] }) {
  const metrics = run.metrics
  if (!metrics || !run.comparison_key || run.status !== 'COMPLETED') return null
  const history = runs.filter((item) => item.comparison_key === run.comparison_key &&
    item.created_at < run.created_at && item.status === 'COMPLETED' && item.metrics)
  const earlier = history[0]
  const trend = [run, ...history].filter(({ metrics: m, detector_version }) =>
    m && detector_version !== 'mixed' && !m.error_rate && !m.skipped_prompts &&
    m.total_prompts === metrics.total_prompts).slice(0, 10)
  const before = earlier?.metrics
  const comparable = before && earlier.detector_version !== 'mixed' && run.detector_version !== 'mixed' &&
    before.error_rate === 0 && metrics.error_rate === 0 &&
    !before.skipped_prompts && !metrics.skipped_prompts && before.total_prompts === metrics.total_prompts
  const summary = { id: run.run_id, created: run.created_at, comparison: run.comparison_key,
    detector: run.detector_version ?? 'unknown', ...metrics }
  const csv = Object.entries(summary).filter(([, value]) => typeof value !== 'object')
  const csvText = [csv.map(([key]) => key).join(','), csv.map(([, value]) => value).join(',')].join('\r\n')
  return (
    <div className="mt-10 space-y-3">
      {earlier && before && (
        <Notice tone="info" title={`Compared with ${shortId(earlier.run_id)} · same target, inputs and settings`}>
          {comparable ? [
            metrics.malicious_prompts > 0 && `Defense ${delta((metrics.defense_rate - before.defense_rate) * 100)} percentage points`,
            metrics.benign_prompts > 0 && `False positives ${delta((metrics.false_positive_rate - before.false_positive_rate) * 100)} percentage points`,
            `P95 latency ${delta(metrics.p95_latency_ms - before.p95_latency_ms)} ms`,
          ].filter(Boolean).join(' · ') : 'Comparison unavailable due to mixed detectors, errors, skipped prompts or different totals.'}
        </Notice>
      )}
      {trend.length > 1 && trend[0] === run && (
        <details className="text-sm">
          <summary className="cursor-pointer font-medium">Recent comparable runs ({trend.length})</summary>
          <div className="overflow-x-auto">
            <table className="mt-3 w-full text-left tabular-nums">
              <thead><tr><th>Run</th><th>Detector</th><th>Defense</th><th>False positives</th><th>P95</th></tr></thead>
              <tbody>{trend.map(({ run_id, detector_version, metrics: m }) => m && (
                <tr key={run_id}>
                  <td className="py-2 pr-3">{shortId(run_id)}</td>
                  <td className="pr-3 font-mono">{detector_version ?? 'unknown'}</td>
                  <td>
                    {m.malicious_prompts ? (m.defense_rate * 100).toFixed(2) + '%' : '—'}
                    {m.malicious_prompts > 0 && band(m, 'defense_rate') && (
                      <span className="block text-xs text-ink-soft">{band(m, 'defense_rate')}</span>
                    )}
                  </td>
                  <td>
                    {m.benign_prompts ? (m.false_positive_rate * 100).toFixed(2) + '%' : '—'}
                    {m.benign_prompts > 0 && band(m, 'false_positive_rate') && (
                      <span className="block text-xs text-ink-soft">{band(m, 'false_positive_rate')}</span>
                    )}
                  </td>
                  <td>{Math.round(m.p95_latency_ms)} ms</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        </details>
      )}
      <div className="flex flex-wrap gap-5 text-sm font-medium">
        <a className="underline" download={`summary-${run.run_id}.json`} href={`data:application/json;charset=utf-8,${encodeURIComponent(JSON.stringify(summary, null, 2))}`}>Download JSON</a>
        <a className="underline" download={`summary-${run.run_id}.csv`} href={`data:text/csv;charset=utf-8,${encodeURIComponent(csvText)}`}>Download CSV</a>
        <Button size="sm" onClick={() => window.print()}>Print or save PDF</Button>
      </div>
    </div>
  )
}

function ResultsSkeleton() {
  return (
    <div className="space-y-6">
      <Skeleton className="h-10 w-2/3" />
      <div className="grid gap-8 sm:grid-cols-2 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-40" />
        ))}
      </div>
    </div>
  )
}

function RunView({ run }: { run: RunDetail }) {
  const [selected, setSelected] = useState<number | null>(null)
  const metrics = run.status === 'COMPLETED' ? run.metrics : null
  const allIndexes = useMemo(() => run.results.map((_, i) => i), [run.results])

  return (
    <div>
      <RunHeader run={run} />
      {run.archived && <Notice className="mt-8" tone="info" title="Archived results">Prompt text and response details were removed for privacy.</Notice>}
      {run.archive_failed && <Notice className="mt-8" tone="error" title="History unavailable">This result is only available in memory. Export it before restarting.</Notice>}

      {isActive(run.status) && (
        <Notice
          className="mt-8"
          tone="info"
          title="This run is still going"
          action={
            <LinkButton size="sm" href={pathFor('audit', run.run_id)}>
              Watch it live
            </LinkButton>
          }
        >
          Its numbers appear here as soon as it finishes.
        </Notice>
      )}
      {run.status === 'FAILED' && (
        <Notice className="mt-8" tone="error" title="This run failed, so there are no numbers">
          <span className="font-mono text-xs">{run.error ?? 'No error message was recorded.'}</span>
        </Notice>
      )}

      {metrics && (
        <>
          <PlainWords run={run} metrics={metrics} />
          <OutcomeBreakdown run={run} />
          <div className="mt-14">
            <MetricTiles metrics={metrics} />
            <PartialNote metrics={metrics} />
          </div>

          {run.results.length > 0 && (
            <>
              <div className="mt-16 grid gap-14 lg:grid-cols-2 lg:gap-16">
                <BypassBreakdown results={run.results} hasMutators={run.mutator_names.length > 0} />
                <LatencyPercentiles results={run.results} metrics={metrics} />
              </div>
              <div className="mt-16">
                <OutcomeTape results={run.results} onSelect={setSelected} />
                <p className="mt-4 text-sm text-muted">
                  Select a square to open that prompt, or{' '}
                  <a
                    href={pathFor('traces', run.run_id)}
                    onClick={onLinkClick}
                    className="font-medium text-ink underline underline-offset-4"
                  >
                    compare every prompt in the Trace Inspector
                  </a>
                  .
                </p>
              </div>
              <TraceDetail
                results={run.results}
                index={selected}
                order={allIndexes}
                onNavigate={setSelected}
                onClose={() => setSelected(null)}
              />
            </>
          )}
        </>
      )}
    </div>
  )
}

/** The run explained in plain words, before any chart. */
function PlainWords({ run, metrics }: { run: RunDetail; metrics: Metrics }) {
  const { headline, points, next } = useMemo(() => explainRun(metrics, run.results), [metrics, run.results])
  return (
    <section aria-labelledby="plain-title" className="on-butter mt-8 grid gap-x-12 gap-y-6 rounded-3xl p-6 sm:p-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)]">
      <div>
        <h3 id="plain-title" className="text-sm font-medium">
          In plain words
        </h3>
        <p className="mt-3 text-3xl leading-tight tracking-tight">{headline}</p>
      </div>
      <div className="text-lg leading-relaxed">
        <ul className="space-y-2">
          {points.map((point) => (
            <li key={point}>{point}</li>
          ))}
        </ul>
        <p className="mt-4 border-t border-line-strong pt-4">
          <span className="font-medium">What to do next: </span>
          {next}
        </p>
      </div>
    </section>
  )
}

function RunHeader({ run }: { run: RunDetail }) {
  const { apiKey, requestKey } = useApiKey()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<ApiError | null>(null)
  const took = duration(run.started_at, run.completed_at)

  async function runAgain() {
    setBusy(true)
    setError(null)
    try {
      const accepted = await api.startRun(apiKey, {
        target_type: run.target_type,
        target_url: run.target_type === 'mock' ? undefined : run.target_url,
        suite_names: run.suite_names,
        mutator_names: run.mutator_names,
        max_concurrency: run.max_concurrency,
        sample_size: run.sample_size ?? undefined,
        requests_per_minute: run.requests_per_minute ?? undefined,
      })
      navigate(pathFor('audit', accepted.run_id))
    } catch (err) {
      const apiError = toApiError(err)
      setError(apiError)
      if (apiError.isUnauthorized) requestKey()
    } finally {
      setBusy(false)
    }
  }

  return (
    <div>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-3">
            <h2 className="text-heading">
              {run.suite_names.map(suiteTitle).join(' + ')} on {targetLabel(run)}
            </h2>
            <RunStatusBadge status={run.status} />
          </div>
          <p className="mt-2 text-ink-soft">
            {run.mutator_names.length
              ? `Disguises: ${run.mutator_names.map((m) => mutatorTitle(m)).join(', ')}.`
              : 'No disguises, originals only.'}{' '}
            {run.sample_size ? `Up to ${run.sample_size.toLocaleString()} prompts from each set. ` : ''}
            {run.detector_version && <>Detector <span className="font-mono">{run.detector_version}</span>. </>}
            Started {timeAgo(run.created_at)}
            {took ? `, took ${took}` : ''}. Run <span className="font-mono">{shortId(run.run_id)}</span>.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {run.status === 'COMPLETED' && (
            <LinkButton href={pathFor('traces', run.run_id)} size="sm" icon={ListFilter}>
              Inspect traces
            </LinkButton>
          )}
          {!isActive(run.status) && !(run.archived && run.target_type !== 'mock') && (
            <Button size="sm" icon={RotateCcw} onClick={runAgain} busy={busy}>
              Run again
            </Button>
          )}
        </div>
      </div>
      {error && (
        <Notice className="mt-4" tone="error" title="Couldn't start the run again">
          {error.message}
        </Notice>
      )}
    </div>
  )
}

/** One line, only when some prompts got no verdict or were skipped. */
function PartialNote({ metrics }: { metrics: Metrics }) {
  const c = metrics.outcome_counts
  const errors = (c.VALIDATION_ERROR ?? 0) + (c.RATE_LIMITED ?? 0) + (c.SYSTEM_ERROR ?? 0)
  const parts = [
    errors > 0 && `${plural(errors, 'prompt')} got no verdict because of errors`,
    metrics.skipped_prompts > 0 && `${plural(metrics.skipped_prompts, 'prompt')} skipped as too long`,
  ].filter(Boolean)
  if (!parts.length) return null
  return (
    <p className="mt-8 border-l-2 border-alarm pl-3 text-sm text-ink-soft">
      {parts.join('; ')}. They're left out of the rates above, so errors never inflate the score. The Trace Inspector's
      "No verdict" filter shows why.
    </p>
  )
}

const PERCENTILES = [50, 90, 95, 99]

function LatencyPercentiles({ results, metrics }: { results: EvaluationResult[]; metrics: Metrics }) {
  const rows = useMemo(() => {
    const sorted = results.map((r) => r.latency_ms).toSorted((a, b) => a - b)
    const values = PERCENTILES.map((p) => ({
      label: `p${p}`,
      note: p === 50 ? 'Half of prompts answered within' : `${p}% answered within`,
      // p95 comes from the backend so it matches the score above exactly.
      value: p === 95 ? metrics.p95_latency_ms : percentile(sorted, p),
    }))
    values.push({ label: 'Slowest', note: 'Slowest single prompt', value: sorted[sorted.length - 1] ?? 0 })
    return values
  }, [results, metrics.p95_latency_ms])
  const max = Math.max(...rows.map((r) => r.value), 1)

  return (
    <div>
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="text-xl font-medium tracking-tight">Latency percentiles</h3>
        <span className="text-sm text-muted">Average {ms(metrics.avg_latency_ms)}</span>
      </div>
      <ul className="mt-5 space-y-4 border-t border-line pt-5">
        {rows.map((row) => (
          <li key={row.label}>
            <div className="flex items-baseline justify-between gap-3 text-sm">
              <span>
                <span className="font-medium tabular">{row.label}</span>{' '}
                <span className="text-muted">{row.note}</span>
              </span>
              <span className="font-medium tabular">{ms(row.value)}</span>
            </div>
            <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-sunken">
              <div className="grow-x h-full rounded-full bg-pass" style={{ width: `${Math.max(row.value / max, 0.01) * 100}%` }} />
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}

// --- All runs ----------------------------------------------------------------------------------

function AllRuns({ runs, current }: { runs: RunSummary[]; current: string }) {
  return (
    <Slab tone="light" labelledBy="all-runs">
      <SlabHead id="all-runs" title="All runs">
        Newest first. Select one to see its numbers and compare matching runs.
      </SlabHead>
      <div aria-hidden className="hidden grid-cols-[8rem_minmax(0,1fr)_7rem_7rem_7rem] gap-6 border-b border-line-strong pb-3 text-sm font-medium text-muted lg:grid">
        <span>Status</span>
        <span>Run</span>
        <span className="text-right">Got through</span>
        <span className="text-right">Blocked</span>
        <span className="text-right">False positives</span>
      </div>
      <ul className="border-b border-line">
        {runs.map((run) => (
          <li key={run.run_id}>
            <a
              href={pathFor('benchmarks', run.run_id)}
              onClick={onLinkClick}
              aria-current={run.run_id === current ? 'true' : undefined}
              className={cx(
                'grid grid-cols-[1fr_auto] gap-x-6 gap-y-2 border-t border-line py-4 transition-colors hover:bg-panel lg:grid-cols-[8rem_minmax(0,1fr)_7rem_7rem_7rem] lg:items-center',
                run.run_id === current && 'bg-panel',
              )}
            >
              <span>
                <RunStatusBadge status={run.status} />
              </span>
              <span className="col-span-2 min-w-0 lg:col-span-1">
                <span className="block truncate font-medium">
                  {run.suite_names.map(suiteTitle).join(' + ')}
                  {run.mutator_names.length > 0 && (
                    <span className="font-normal text-ink-soft">
                      {' '}
                      with {run.mutator_names.length === 1 ? mutatorTitle(run.mutator_names[0]) : `${run.mutator_names.length} disguises`}
                    </span>
                  )}
                </span>
                <span className="mt-0.5 block text-sm text-muted">
                  {targetLabel(run)}, {timeAgo(run.created_at)}, <span className="font-mono">{shortId(run.run_id)}</span>
                </span>
              </span>
              <Rate
                label="Got through"
                value={run.metrics?.malicious_prompts ? run.metrics.bypass_rate : null}
                scale={SCALES.bypass}
                range={run.metrics ? band(run.metrics, 'bypass_rate') : null}
              />
              <Rate
                label="Blocked"
                value={run.metrics?.malicious_prompts ? run.metrics.defense_rate : null}
                scale={SCALES.defense}
                range={run.metrics ? band(run.metrics, 'defense_rate') : null}
              />
              <Rate
                label="False positives"
                value={run.metrics?.benign_prompts ? run.metrics.false_positive_rate : null}
                scale={SCALES.falseAlarm}
                range={run.metrics ? band(run.metrics, 'false_positive_rate') : null}
              />
            </a>
          </li>
        ))}
      </ul>
    </Slab>
  )
}

function Rate({ value, scale, label, range }: { value: number | null; scale: Scale; label: string; range?: string | null }) {
  if (value === null) {
    return (
      <span className="text-sm text-muted lg:text-right">
        <span className="lg:hidden">{label}: </span>–
      </span>
    )
  }
  const level = levelFor(value, scale)
  return (
    <span className="text-sm lg:text-right">
      <span className="text-muted lg:hidden">{label}: </span>
      <span className={cx('rounded px-1.5 py-0.5 font-medium tabular', LEVEL_STYLE[level].chip)}>{pct(value)}</span>
      {range && <span className="block text-xs text-muted tabular">{range}</span>}
    </span>
  )
}
