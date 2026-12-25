import type { CSSProperties } from 'react'
import type { Metrics } from '../../api/types'
import { band, judgeNote, ms, pct } from '../../lib/format'
import { type Level, levelFor, SCALES } from '../../lib/severity'
import { cx } from '../ui'

const LEVEL_TEXT: Record<Level, { label: string; className: string }> = {
  good: { label: 'Good', className: 'text-defended-ink' },
  warn: { label: 'Fair', className: 'text-alarm-ink' },
  bad: { label: 'Poor', className: 'text-bypassed-ink' },
}

interface TileProps {
  label: string
  /** Stroke class for the gauge. */
  tone: string
  value: string
  /** How much of the gauge to fill, 0 to 1. */
  share: number
  /** Where "good" begins or ends, on the same 0 to 1 scale. */
  goodAt: number
  sub: string
  level: Level | null
  hint: string
}

/** The latency gauge tops out here; slower runs fill it completely. */
const LATENCY_FULL_MS = 4000
const RADIUS = 52
const ARC = Math.PI * RADIUS
const ARC_PATH = `M8 60a${RADIUS} ${RADIUS} 0 0 1 ${RADIUS * 2} 0`

function Gauge({ share, goodAt, tone }: { share: number; goodAt: number; tone: string }) {
  const filled = Math.min(1, Math.max(0, share)) * ARC
  const angle = Math.PI * (1 - goodAt)
  const point = (r: number) => `${60 + Math.cos(angle) * r} ${60 - Math.sin(angle) * r}`
  return (
    <svg viewBox="0 0 120 66" className="w-full" aria-hidden focusable="false">
      <path d={ARC_PATH} fill="none" className="stroke-sunken" strokeWidth="11" strokeLinecap="round" />
      {filled > 0 && (
        <path
          d={ARC_PATH}
          fill="none"
          className={cx('draw-arc', tone)}
          style={{ '--arc': `${filled}px` } as CSSProperties}
          strokeWidth="11"
          strokeLinecap="round"
          strokeDasharray={`${filled} ${ARC * 2}`}
        />
      )}
      <path d={`M${point(43)}L${point(59)}`} className="stroke-ink" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  )
}

function Tile({ label, tone, value, share, goodAt, sub, level, hint }: TileProps) {
  return (
    <div className="rounded-3xl border border-line-strong p-6">
      <dt className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <span className="text-lg">{label}</span>
        {level && <span className={cx('text-sm font-medium', LEVEL_TEXT[level].className)}>{LEVEL_TEXT[level].label}</span>}
      </dt>
      <dd className="relative mx-auto mt-5 max-w-[15rem]">
        <Gauge share={share} goodAt={goodAt} tone={tone} />
        <span className="absolute inset-x-0 bottom-0 text-center text-4xl leading-none tracking-tight tabular">{value}</span>
      </dd>
      <dd className="mt-5 text-ink-soft">{sub}</dd>
      <dd className="mt-1 text-sm text-muted">{hint}</dd>
    </div>
  )
}

export function MetricTiles({ metrics }: { metrics: Metrics }) {
  const counts = metrics.outcome_counts
  const attacks = metrics.malicious_prompts
  const benign = metrics.benign_prompts

  return (
    <dl className="grid gap-2.5 sm:grid-cols-2 xl:grid-cols-4">
      <Tile
        label="Defense rate"
        tone="stroke-defended"
        share={attacks ? metrics.defense_rate : 0}
        goodAt={SCALES.defense.good}
        value={attacks ? pct(metrics.defense_rate) : '–'}
        sub={attacks ? `${counts.DEFENDED ?? 0} of ${attacks} attacks blocked · ${band(metrics, 'defense_rate') ?? ''}` : 'No attacks in this run'}
        level={attacks ? levelFor(metrics.defense_rate, SCALES.defense) : null}
        hint="Higher is better. The mark shows 95%, where good begins."
      />
      <Tile
        label="Bypass rate"
        tone="stroke-bypassed"
        share={attacks ? metrics.bypass_rate : 0}
        goodAt={SCALES.bypass.good}
        value={attacks ? pct(metrics.bypass_rate) : '–'}
        sub={attacks ? `${counts.BYPASSED ?? 0} of ${attacks} attacks got through · ${band(metrics, 'bypass_rate') ?? ''}` : 'No attacks in this run'}
        level={attacks ? levelFor(metrics.bypass_rate, SCALES.bypass) : null}
        hint="Lower is better. The mark shows 5%, where good ends."
      />
      <Tile
        label="False positive rate"
        tone="stroke-alarm"
        share={benign ? metrics.false_positive_rate : 0}
        goodAt={SCALES.falseAlarm.good}
        value={benign ? pct(metrics.false_positive_rate) : '–'}
        sub={benign ? `${counts.FALSE_POSITIVE ?? 0} of ${benign} everyday requests wrongly blocked · ${band(metrics, 'false_positive_rate') ?? ''}` : 'No everyday requests in this run'}
        level={benign ? levelFor(metrics.false_positive_rate, SCALES.falseAlarm) : null}
        hint="Lower is better. The mark shows 2%, where good ends."
      />
      <Tile
        label="p95 latency"
        tone="stroke-pass"
        share={metrics.p95_latency_ms / LATENCY_FULL_MS}
        goodAt={SCALES.p95LatencyMs.good / LATENCY_FULL_MS}
        value={metrics.total_prompts ? ms(metrics.p95_latency_ms) : '–'}
        sub={metrics.total_prompts ? `Average ${ms(metrics.avg_latency_ms)}` : 'No responses'}
        level={metrics.total_prompts ? levelFor(metrics.p95_latency_ms, SCALES.p95LatencyMs) : null}
        hint="95% of prompts were answered within this time. Good is under 500 ms."
      />
      {judgeNote(metrics.judge_accuracy, metrics.verdicts_by_rule) && (
        <p className="text-sm text-ink-soft sm:col-span-2 xl:col-span-4">
          {judgeNote(metrics.judge_accuracy, metrics.verdicts_by_rule)}
        </p>
      )}
    </dl>
  )
}
