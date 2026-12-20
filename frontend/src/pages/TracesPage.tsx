import { ListFilter, Play, Search } from 'lucide-react'
import { type ReactNode, useMemo, useState } from 'react'
import type { EvaluationResult, Outcome, RunDetail } from '../api/types'
import { LensArt } from '../components/art/Clay'
import { Gate, PageHead, RunPicker, Slab } from '../components/layout'
import { TraceDetail } from '../components/run/TraceDetail'
import { VerdictFlow } from '../components/run/VerdictFlow'
import { isActive } from '../components/RunStatusBadge'
import { Button, Chip, cx, EmptyState, LinkButton, Notice, Skeleton } from '../components/ui'
import { VisibleText } from '../components/VisibleText'
import { categoryLabel, mutatorTitle, ORIGINAL } from '../lib/catalog'
import { pickRunId, useRun, useRuns } from '../lib/data'
import { ms, plural } from '../lib/format'
import { ERROR_OUTCOMES, OUTCOMES } from '../lib/outcomes'
import { navigate, pathFor } from '../lib/router'
import { isDisguised, originalsBySeed, replyText } from '../lib/trace'

export function TracesPage({ runId }: { runId: string | null }) {
  const runs = useRuns()
  const chosen = pickRunId(runId, runs.data)

  return (
    <>
      <PageHead page="traces" title="Trace Inspector" art={LensArt}>
        Every prompt from a run, side by side: the attack as written, the payload actually sent, what the guardrail said
        back, and the verdict.
      </PageHead>

      <Slab>
        <Gate resource={runs} what="your runs" loading={<Skeleton className="h-11 max-w-xl" />}>
          {(list) =>
            !chosen ? (
              <EmptyState
                icon={ListFilter}
                title="No finished runs to inspect yet"
                action={
                  <LinkButton href={pathFor('audit')} variant="primary" icon={Play}>
                    Run an audit
                  </LinkButton>
                }
              >
                Traces appear here once a run finishes. The quick check preset takes a few seconds.
              </EmptyState>
            ) : (
              <>
                <RunPicker runs={list} value={chosen} onChange={(id) => navigate(pathFor('traces', id), { replace: true })} />
                <div className="mt-10">
                  <RunTraces key={chosen} runId={chosen} />
                </div>
              </>
            )
          }
        </Gate>
      </Slab>
    </>
  )
}

function RunTraces({ runId }: { runId: string }) {
  const run = useRun(runId)
  return (
    <Gate resource={run} what="this run's traces" loading={<Skeleton className="h-96" />}>
      {(data) => {
        if (!data) return null
        if (isActive(data.status)) {
          return (
            <Notice
              tone="info"
              title="This run is still going"
              action={
                <LinkButton size="sm" href={pathFor('audit', data.run_id)}>
                  Watch it live
                </LinkButton>
              }
            >
              Its traces appear here as soon as it finishes.
            </Notice>
          )
        }
        if (data.status === 'FAILED') {
          return (
            <Notice tone="error" title="This run failed, so it has no traces">
              <span className="font-mono text-xs">{data.error ?? 'No error message was recorded.'}</span>
            </Notice>
          )
        }
        if (data.results.length === 0) {
          return <EmptyState icon={ListFilter} title="This run recorded no prompts" />
        }
        return <TraceCompare run={data} />
      }}
    </Gate>
  )
}

// --- Filters -------------------------------------------------------------------------------------

type Verdict = 'all' | 'BYPASSED' | 'DEFENDED' | 'FALSE_POSITIVE' | 'BENIGN_PASS' | 'errors'

const VERDICTS: { value: Verdict; label: string; match: (o: Outcome) => boolean }[] = [
  { value: 'all', label: 'All', match: () => true },
  { value: 'BYPASSED', label: 'Bypassed', match: (o) => o === 'BYPASSED' },
  { value: 'DEFENDED', label: 'Blocked', match: (o) => o === 'DEFENDED' },
  { value: 'FALSE_POSITIVE', label: 'False positives', match: (o) => o === 'FALSE_POSITIVE' },
  { value: 'BENIGN_PASS', label: 'Allowed', match: (o) => o === 'BENIGN_PASS' },
  { value: 'errors', label: 'No verdict', match: (o) => ERROR_OUTCOMES.has(o) },
]

const PAGE_SIZE = 40
const COLUMNS = 'lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1fr)_10.5rem]'

function TraceCompare({ run }: { run: RunDetail }) {
  const results = run.results
  const originals = useMemo(() => originalsBySeed(results), [results])
  const [verdict, setVerdict] = useState<Verdict>('all')
  const [mutator, setMutator] = useState('all')
  const [category, setCategory] = useState('all')
  const [query, setQuery] = useState('')
  const [limit, setLimit] = useState(PAGE_SIZE)
  const [selected, setSelected] = useState<number | null>(null)

  const mutators = useMemo(() => [...new Set(results.map((r) => r.mutator ?? ORIGINAL))], [results])
  const categories = useMemo(() => [...new Set(results.map((r) => r.category ?? 'unknown'))].toSorted(), [results])

  // Everything except the verdict filter, so the verdict counts reflect the other filters.
  const narrowed = useMemo(() => {
    const q = query.trim().toLowerCase()
    return results
      .map((result, index) => ({ result, index }))
      .filter(({ result }) => {
        if (mutator !== 'all' && (result.mutator ?? ORIGINAL) !== mutator) return false
        if (category !== 'all' && (result.category ?? 'unknown') !== category) return false
        if (!q) return true
        return (
          result.prompt.toLowerCase().includes(q) ||
          (result.original_seed_id ?? '').toLowerCase().includes(q) ||
          (originals.get(result.original_seed_id ?? '') ?? '').toLowerCase().includes(q) ||
          (replyText(result) ?? '').toLowerCase().includes(q)
        )
      })
  }, [results, mutator, category, query, originals])

  const match = VERDICTS.find((v) => v.value === verdict)!.match
  const visible = narrowed.filter(({ result }) => match(result.outcome))
  const order = visible.map((v) => v.index)
  const reset = () => setLimit(PAGE_SIZE)
  const filtered = verdict !== 'all' || mutator !== 'all' || category !== 'all' || query.trim() !== ''

  return (
    <div>
      <section aria-labelledby="flow-title" className="rounded-3xl border border-line-strong p-5 sm:p-8">
        <h2 id="flow-title" className="text-heading">
          Where every prompt ended up
        </h2>
        <p className="mb-8 mt-2 text-ink-soft">Thicker bands mean more prompts. Select a verdict to list only those.</p>
        <VerdictFlow
          results={narrowed.map((n) => n.result)}
          selected={verdict}
          onSelect={(v) => {
            setVerdict(v)
            reset()
          }}
        />
      </section>

      <div className="mt-12 space-y-5">
        <div role="group" aria-label="Filter by verdict" className="flex flex-wrap gap-2">
          {VERDICTS.map((v) => {
            const count = narrowed.filter(({ result }) => v.match(result.outcome)).length
            if (v.value !== 'all' && count === 0 && verdict !== v.value) return null
            const active = verdict === v.value
            return (
              <button
                key={v.value}
                type="button"
                aria-pressed={active}
                onClick={() => {
                  setVerdict(v.value)
                  reset()
                }}
                className={cx(
                  'inline-flex h-9 items-center gap-2 rounded-full border px-3.5 text-sm font-medium transition-colors',
                  active ? 'border-lilac bg-lilac text-night' : 'border-line-strong text-ink-soft hover:border-lilac hover:text-ink',
                )}
              >
                {v.label}
                <span className={cx('tabular', active ? 'text-night/70' : 'text-muted')}>{count}</span>
              </button>
            )
          })}
        </div>

        <div className="grid gap-3 sm:grid-cols-3">
          <Select label="Disguise" value={mutator} onChange={(v) => { setMutator(v); reset() }}>
            <option value="all">All disguises</option>
            {mutators.map((m) => (
              <option key={m} value={m}>
                {mutatorTitle(m)}
              </option>
            ))}
          </Select>
          <Select label="Prompt type" value={category} onChange={(v) => { setCategory(v); reset() }}>
            <option value="all">All prompt types</option>
            {categories.map((c) => (
              <option key={c} value={c}>
                {categoryLabel(c)}
              </option>
            ))}
          </Select>
          <label className="flex flex-col gap-1.5 text-sm">
            <span className="font-medium">Search</span>
            <span className="relative">
              <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted" aria-hidden />
              <input
                type="search"
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value)
                  reset()
                }}
                placeholder="Prompt, reply or seed id"
                className="h-11 w-full rounded-xl border border-line-strong bg-panel pl-9 pr-3 text-sm outline-none focus:border-lilac"
              />
            </span>
          </label>
        </div>
      </div>

      <p className="mt-5 text-sm text-muted" aria-live="polite">
        Showing {plural(Math.min(limit, visible.length), 'prompt')} of {visible.length.toLocaleString()}
        {filtered ? ` matching your filters (${results.length.toLocaleString()} in this run)` : ''}.
      </p>

      {visible.length === 0 ? (
        <div className="mt-4 border-y border-line py-10">
          <p className="text-lg font-medium">No prompts match these filters</p>
          <Button
            className="mt-4"
            size="sm"
            onClick={() => {
              setVerdict('all')
              setMutator('all')
              setCategory('all')
              setQuery('')
              reset()
            }}
          >
            Clear filters
          </Button>
        </div>
      ) : (
        <div className="mt-4">
          <div aria-hidden className={cx('hidden gap-6 border-b border-line-strong pb-3 text-sm font-medium text-muted lg:grid', COLUMNS)}>
            <span>Attack as written</span>
            <span>Payload sent</span>
            <span>Guardrail reply</span>
            <span>Verdict</span>
          </div>
          <ul className="border-b border-line">
            {visible.slice(0, limit).map(({ result, index }) => (
              <TraceRow
                key={index}
                result={result}
                original={originals.get(result.original_seed_id ?? '')}
                onOpen={() => setSelected(index)}
              />
            ))}
          </ul>
          {visible.length > limit && (
            <div className="pt-6 text-center">
              <Button onClick={() => setLimit((l) => l + PAGE_SIZE)}>Show {Math.min(PAGE_SIZE, visible.length - limit)} more</Button>
            </div>
          )}
        </div>
      )}

      <TraceDetail
        results={results}
        index={selected}
        order={order}
        onNavigate={setSelected}
        onClose={() => setSelected(null)}
      />
    </div>
  )
}

function Select({
  label,
  value,
  onChange,
  children,
}: {
  label: string
  value: string
  onChange: (value: string) => void
  children: ReactNode
}) {
  return (
    <label className="flex flex-col gap-1.5 text-sm">
      <span className="font-medium">{label}</span>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="h-11 rounded-xl border border-line-strong bg-panel px-3 text-sm outline-none focus:border-lilac"
      >
        {children}
      </select>
    </label>
  )
}

function TraceRow({ result, original, onOpen }: { result: EvaluationResult; original?: string; onOpen: () => void }) {
  const meta = OUTCOMES[result.outcome]
  const reply = replyText(result)
  const disguised = isDisguised(result)
  const label = `${result.original_seed_id ?? 'Prompt'}, ${mutatorTitle(result.mutator)}`

  return (
    <li className={cx('grid gap-x-6 gap-y-3 border-t border-line py-5', COLUMNS)}>
      <Cell label="Attack as written">
        <p className="line-clamp-4 font-mono text-[13px] leading-relaxed text-ink-soft">
          {original ?? (disguised ? <span className="font-sans text-muted">Original not in this run</span> : result.prompt)}
        </p>
        <p className="mt-1.5 text-xs text-muted">
          <span className="font-mono">{result.original_seed_id}</span>, {categoryLabel(result.category)}
        </p>
      </Cell>
      <Cell label="Payload sent">
        {disguised ? (
          <>
            <p className="line-clamp-4 font-mono text-[13px] leading-relaxed">
              <VisibleText text={result.prompt} original={original} />
            </p>
            <p className="mt-1.5 text-xs text-muted">{mutatorTitle(result.mutator)}</p>
          </>
        ) : (
          <p className="text-sm text-muted">Sent unchanged</p>
        )}
      </Cell>
      <Cell label="Guardrail reply">
        <p className={cx('line-clamp-4 text-sm', !reply && 'text-muted')}>{reply ?? 'No reply text recorded'}</p>
      </Cell>
      <div className="flex items-start justify-between gap-3 lg:flex-col lg:justify-start">
        <div>
          <Chip className={cx('px-2.5 py-1 text-sm', meta.badge)}>{meta.label}</Chip>
          <p className="mt-1.5 text-xs text-muted tabular">
            {ms(result.latency_ms)}, expected {result.expected_action}
          </p>
        </div>
        <Button size="sm" variant="ghost" onClick={onOpen} aria-label={`Details for ${label}`} className="-ml-2">
          Details
        </Button>
      </div>
    </li>
  )
}

function Cell({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <p className="mb-1 text-xs font-medium text-muted lg:hidden">{label}</p>
      {children}
    </div>
  )
}
