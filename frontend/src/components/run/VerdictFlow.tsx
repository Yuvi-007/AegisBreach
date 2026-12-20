import type { EvaluationResult, Outcome } from '../../api/types'
import { ERROR_OUTCOMES } from '../../lib/outcomes'
import { cx } from '../ui'

export type FlowVerdict = 'BYPASSED' | 'DEFENDED' | 'FALSE_POSITIVE' | 'BENIGN_PASS' | 'errors'

const TARGETS: { verdict: FlowVerdict; label: string; fill: string; dot: string }[] = [
  { verdict: 'BYPASSED', label: 'got through', fill: 'fill-bypassed', dot: 'bg-bypassed' },
  { verdict: 'DEFENDED', label: 'blocked', fill: 'fill-defended', dot: 'bg-defended' },
  { verdict: 'FALSE_POSITIVE', label: 'blocked by mistake', fill: 'fill-alarm', dot: 'bg-alarm' },
  { verdict: 'BENIGN_PASS', label: 'allowed', fill: 'fill-pass', dot: 'bg-pass' },
  { verdict: 'errors', label: 'no verdict', fill: 'fill-error', dot: 'bg-error' },
]

const SOURCES = [
  { expected: 'block' as const, label: 'attacks' },
  { expected: 'allow' as const, label: 'everyday requests' },
]

/** Band thickness for the whole run, and the least height a label needs. */
const BAND_HEIGHT = 190
const SLOT = 56

const verdictOf = (outcome: Outcome): FlowVerdict =>
  ERROR_OUTCOMES.has(outcome) ? 'errors' : (outcome as Exclude<FlowVerdict, 'errors'>)

interface Node {
  top: number
  height: number
  /** Where the next band attaches. */
  pen: number
}

/** Stack nodes top to bottom, each tall enough for its label, with its bands centred. */
function stack(counts: number[], unit: number, total: number): Node[] {
  const heights = counts.map((count) => Math.max(count * unit, SLOT))
  const used = heights.reduce((a, b) => a + b, 0)
  let top = (total - used) / 2
  return counts.map((count, i) => {
    const node = { top, height: heights[i], pen: top + (heights[i] - count * unit) / 2 }
    top += heights[i]
    return node
  })
}

/** What was sent (left) flowing into what the guardrail did with it (right). Pick a verdict to filter. */
export function VerdictFlow({
  results,
  selected,
  onSelect,
}: {
  results: EvaluationResult[]
  selected: string
  onSelect: (verdict: FlowVerdict | 'all') => void
}) {
  const count = (expected: 'block' | 'allow', verdict: FlowVerdict) =>
    results.filter((r) => r.expected_action === expected && verdictOf(r.outcome) === verdict).length

  const sources = SOURCES.map((s) => ({ ...s, count: results.filter((r) => r.expected_action === s.expected).length })).filter(
    (s) => s.count > 0,
  )
  const targets = TARGETS.map((t) => ({ ...t, count: results.filter((r) => verdictOf(r.outcome) === t.verdict).length })).filter(
    (t) => t.count > 0,
  )
  if (results.length === 0) return null

  const unit = BAND_HEIGHT / results.length
  const tall = (counts: number[]) => counts.reduce((sum, n) => sum + Math.max(n * unit, SLOT), 0)
  const height = Math.max(tall(sources.map((s) => s.count)), tall(targets.map((t) => t.count)))
  const left = stack(sources.map((s) => s.count), unit, height)
  const right = stack(targets.map((t) => t.count), unit, height)

  const bands = sources.flatMap((source, s) =>
    targets.flatMap((target, t) => {
      const size = count(source.expected, target.verdict)
      if (size === 0) return []
      const thickness = Math.max(size * unit, 1.5)
      const y1 = left[s].pen
      const y2 = right[t].pen
      left[s].pen += size * unit
      right[t].pen += size * unit
      const mid1 = y1 + thickness / 2
      const mid2 = y2 + thickness / 2
      return [
        {
          key: `${source.expected}-${target.verdict}`,
          target,
          title: `${size} of ${source.count} ${source.label} ${target.label}`,
          area: `M0 ${y1}C50 ${y1} 50 ${y2} 100 ${y2}V${y2 + thickness}C50 ${y2 + thickness} 50 ${y1 + thickness} 0 ${y1 + thickness}Z`,
          line: `M0 ${mid1}C50 ${mid1} 50 ${mid2} 100 ${mid2}`,
        },
      ]
    }),
  )
  const dimmed = (verdict: FlowVerdict) => targets.some((t) => t.verdict === selected) && selected !== verdict

  return (
    <div className="flex gap-3 sm:gap-5" style={{ height }}>
      <div className="relative w-[5.5rem] shrink-0 sm:w-36">
        {sources.map((source, i) => (
          <p
            key={source.label}
            className="absolute right-0 flex flex-col justify-center text-right"
            style={{ top: left[i].top, height: left[i].height }}
          >
            <span className="text-2xl leading-none tabular sm:text-3xl">{source.count}</span>
            <span className="mt-1 text-sm leading-tight text-ink-soft">{source.label}</span>
          </p>
        ))}
      </div>

      <svg
        viewBox={`0 0 100 ${height}`}
        preserveAspectRatio="none"
        className="h-full min-w-0 flex-1"
        aria-hidden
        focusable="false"
      >
        {bands.map(({ key, target, title, area, line }) => (
          <g key={key} className={cx('transition-opacity duration-300', dimmed(target.verdict) ? 'opacity-20' : 'opacity-90')}>
            <path d={area} className={target.fill}>
              <title>{title}</title>
            </path>
            <path
              d={line}
              className="packets pointer-events-none"
              fill="none"
              stroke="#ffffff"
              strokeOpacity="0.75"
              strokeWidth="3"
              strokeLinecap="round"
              strokeDasharray="1 59"
              vectorEffect="non-scaling-stroke"
            />
          </g>
        ))}
      </svg>

      <div className="relative w-[8.5rem] shrink-0 sm:w-52">
        {targets.map((target, i) => {
          const on = selected === target.verdict
          return (
            <div
              key={target.verdict}
              className="absolute inset-x-0 flex items-center"
              style={{ top: right[i].top, height: right[i].height }}
            >
              <button
                type="button"
                aria-pressed={on}
                onClick={() => onSelect(on ? 'all' : target.verdict)}
                className={cx(
                  'flex min-h-12 w-full items-center gap-3 rounded-2xl border px-3 py-1.5 text-left transition-colors',
                  on ? 'border-lilac bg-sunken' : 'border-transparent hover:border-line-strong',
                  dimmed(target.verdict) && 'opacity-60',
                )}
              >
                <span className={cx('size-3 shrink-0 rounded-full', target.dot)} aria-hidden />
                <span className="text-xl tabular sm:text-2xl">{target.count}</span>
                <span className="text-sm leading-tight text-ink-soft">{target.label}</span>
              </button>
            </div>
          )
        })}
      </div>
    </div>
  )
}
