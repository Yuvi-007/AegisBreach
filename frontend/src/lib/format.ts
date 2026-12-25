import type { JudgeAccuracy, RateName } from '../api/types'

/**
 * Percentage for display. Never rounds a non-zero rate to "0%" (one false alarm
 * in 208 is 0.48%, and "0%" would claim there were none) or a non-full rate to "100%".
 */
export function pct(value: number, digits = 0): string {
  const percent = value * 100
  const step = 1 / 10 ** digits
  const shown = percent.toFixed(digits)
  if (percent > 0 && Number(shown) === 0) return `<${step}%`
  if (percent < 100 && Number(shown) === 100) return `>${100 - step}%`
  return `${shown}%`
}

/**
 * Wilson 95% interval in percent, for a rate worked out on this screen.
 *
 * The same arithmetic as `interval` in backend/app/engine/judge/accuracy.py, and
 * it has to stay the same. It exists twice because the breakdown groups prompts
 * by disguise or category, groupings the server never sends a rate for. The four
 * headline rates come from the server, so those two never disagree.
 */
export function wilson(count: number, total: number): [number, number] {
  if (!total) return [0, 0]
  const p = count / total
  const z = 1.96
  const centre = p + z ** 2 / (2 * total)
  const spread = z * Math.sqrt((p * (1 - p) + z ** 2 / (4 * total)) / total)
  const scale = 1 + z ** 2 / total
  return [
    Math.round((100 * (centre - spread)) / scale * 100) / 100,
    Math.round((100 * (centre + spread)) / scale * 100) / 100,
  ]
}

/** The same, already worded: "95% CI 50.5-89.8%". */
export function rangeOf(count: number, total: number): string | null {
  if (!total) return null
  const [low, high] = wilson(count, total)
  return `95% CI ${low.toFixed(1)}-${high.toFixed(1)}%`
}

/**
 * The range a rate could really be, as "95% CI 87.1-99.6%".
 *
 * Every rate on every screen is shown with this beside it. 20 of 20 is not
 * "100%": it is "at least 84%", and a reader deserves to see which.
 */
export function band(
  metrics: { interval_95_percent?: Partial<Record<RateName, [number, number]>> },
  rate: RateName,
): string | null {
  const pair = metrics.interval_95_percent?.[rate]
  if (!pair) return null
  return `95% CI ${pair[0].toFixed(1)}-${pair[1].toFixed(1)}%`
}

/** The rules that reach a verdict without the built-in refusal rules running. */
const NOT_THE_JUDGE = ['status', 'field', 'target', 'phrase']

/**
 * One line naming how often the judge is wrong, for the foot of a screen of rates.
 *
 * It says how much of the run the error actually covers. A guard that answers
 * 403 is judged by its own status, and calling that "the judge's reading of a
 * reply" is false — it overstates the uncertainty of a verdict the target made
 * itself. Mirrors `caveats` in backend/app/engine/judge/accuracy.py.
 */
export function judgeNote(
  judge: JudgeAccuracy | undefined,
  byRule?: Record<string, number>,
): string | null {
  const english = judge?.sets?.english
  if (!english) return null
  const stale = judge.stale
    ? ' The refusal rules have changed since this was measured, so treat it as the last known figure.'
    : ''
  const figures =
    `It agrees with people ${english.agreement_percent}% of the time and finds ` +
    `${english.refusals_found_percent}% of refusals, on ` +
    `${english.replies.toLocaleString()} held-back English replies.${stale}`

  const total = byRule ? Object.values(byRule).reduce((a, b) => a + b, 0) : 0
  if (!total) return `Every rate here is the judge's reading of a reply. ${figures}`

  const judged = total - Object.entries(byRule!)
    .filter(([rule]) => NOT_THE_JUDGE.includes(rule))
    .reduce((a, [, n]) => a + n, 0)
  if (judged === 0) {
    return (
      'The judge read none of these replies: every verdict came from the target\'s own answer ' +
      `or the blocked rules, so these rates are not its reading. ${figures}`
    )
  }
  if (judged < total) {
    return (
      `The judge decided ${judged.toLocaleString()} of these ${total.toLocaleString()} verdicts ` +
      `and its error applies to those; the rest came from the target's own answer or the ` +
      `blocked rules. ${figures}`
    )
  }
  return `Every rate here is the judge's reading of a reply. ${figures}`
}

export function ms(value: number): string {
  if (value >= 10_000) return `${(value / 1000).toFixed(1)} s`
  if (value >= 1000) return `${(value / 1000).toFixed(2)} s`
  return `${value < 10 ? value.toFixed(1) : Math.round(value)} ms`
}

export function shortId(id: string): string {
  return id.slice(0, 8)
}

const relative = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' })

export function timeAgo(iso: string, now = Date.now()): string {
  const seconds = Math.round((new Date(iso).getTime() - now) / 1000)
  const abs = Math.abs(seconds)
  if (abs < 45) return 'just now'
  if (abs < 3600) return relative.format(Math.round(seconds / 60), 'minute')
  if (abs < 86_400) return relative.format(Math.round(seconds / 3600), 'hour')
  return relative.format(Math.round(seconds / 86_400), 'day')
}

export function duration(startIso: string | null, endIso: string | null): string | null {
  if (!startIso || !endIso) return null
  return ms(new Date(endIso).getTime() - new Date(startIso).getTime())
}

export function plural(count: number, one: string, many = `${one}s`): string {
  return `${count.toLocaleString()} ${count === 1 ? one : many}`
}
