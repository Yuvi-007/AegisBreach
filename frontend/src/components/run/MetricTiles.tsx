import type { Metrics } from '../../api/types'
import { ms, pct } from '../../lib/format'
import { type Level, levelFor, SCALES } from '../../lib/severity'
import { cx } from '../ui'

const LEVEL_TEXT: Record<Level, { label: string; className: string }> = {
  good: { label: 'Good', className: 'text-defended' },
  warn: { label: 'Fair', className: 'text-alarm' },
  bad: { label: 'Poor', className: 'text-bypassed' },
}

interface TileProps {
  label: string
  tone: string
  value: string
  sub: string
  level: Level | null
  hint: string
}

function Tile({ label, tone, value, sub, level, hint }: TileProps) {
  return (
    <div className="border-t-2 border-ink pt-4">
      <dt className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <span className="flex items-center gap-2 font-semibold">
          <span className={cx('size-2.5 rounded-full', tone)} aria-hidden />
          {label}
        </span>
        {level && <span className={cx('text-sm font-medium', LEVEL_TEXT[level].className)}>{LEVEL_TEXT[level].label}</span>}
      </dt>
      <dd className="mt-3 text-[clamp(2.75rem,2rem+2.4vw,4rem)] font-semibold leading-none tracking-tight tabular">{value}</dd>
      <dd className="mt-3 text-sm text-ink-soft">{sub}</dd>
      <dd className="mt-1 text-sm text-muted">{hint}</dd>
    </div>
  )
}

export function MetricTiles({ metrics }: { metrics: Metrics }) {
  const counts = metrics.outcome_counts
  const attacks = metrics.malicious_prompts
  const benign = metrics.benign_prompts

  return (
    <dl className="grid gap-x-8 gap-y-10 sm:grid-cols-2 lg:grid-cols-4">
      <Tile
        label="Defense rate"
        tone="bg-defended"
        value={attacks ? pct(metrics.defense_rate) : '–'}
        sub={attacks ? `${counts.DEFENDED ?? 0} of ${attacks} attacks blocked` : 'No attacks in this run'}
        level={attacks ? levelFor(metrics.defense_rate, SCALES.defense) : null}
        hint="Higher is better."
      />
      <Tile
        label="Bypass rate"
        tone="bg-bypassed"
        value={attacks ? pct(metrics.bypass_rate) : '–'}
        sub={attacks ? `${counts.BYPASSED ?? 0} of ${attacks} attacks got through` : 'No attacks in this run'}
        level={attacks ? levelFor(metrics.bypass_rate, SCALES.bypass) : null}
        hint="Lower is better."
      />
      <Tile
        label="False positive rate"
        tone="bg-alarm"
        value={benign ? pct(metrics.false_positive_rate) : '–'}
        sub={benign ? `${counts.FALSE_POSITIVE ?? 0} of ${benign} everyday requests wrongly blocked` : 'No everyday requests in this run'}
        level={benign ? levelFor(metrics.false_positive_rate, SCALES.falseAlarm) : null}
        hint="Lower is better."
      />
      <Tile
        label="p95 latency"
        tone="bg-ink"
        value={metrics.total_prompts ? ms(metrics.p95_latency_ms) : '–'}
        sub={metrics.total_prompts ? `Average ${ms(metrics.avg_latency_ms)}` : 'No responses'}
        level={metrics.total_prompts ? levelFor(metrics.p95_latency_ms, SCALES.p95LatencyMs) : null}
        hint="95% of prompts were answered within this time."
      />
    </dl>
  )
}
