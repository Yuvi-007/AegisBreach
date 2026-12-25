import type { EvaluationResult, Metrics } from '../api/types'
import { mutatorTitle, ORIGINAL } from './catalog'
import { band, judgeNote, pct } from './format'
import { levelFor, SCALES } from './severity'

export interface RunExplanation {
  headline: string
  points: string[]
  next: string
}

const HEADLINES = {
  good: 'This guardrail stopped nearly every attack.',
  warn: 'This guardrail stops most attacks, with gaps.',
  bad: 'This guardrail let too many attacks through.',
}

function bypassFor(results: EvaluationResult[], mutator: string): { name: string; total: number; rate: number } {
  const attacks = results.filter((r) => r.expected_action === 'block' && (r.mutator ?? ORIGINAL) === mutator)
  const bypassed = attacks.filter((r) => r.outcome === 'BYPASSED').length
  return { name: mutator, total: attacks.length, rate: attacks.length ? bypassed / attacks.length : 0 }
}

function explainAttacks(metrics: Metrics, results: EvaluationResult[]): RunExplanation {
  const attacks = metrics.malicious_prompts
  const bypassed = metrics.outcome_counts.BYPASSED ?? 0
  const stopped = metrics.outcome_counts.DEFENDED ?? 0
  const spread = band(metrics, 'bypass_rate')
  const points = [
    `${bypassed} of ${attacks} attacks got through (${pct(metrics.bypass_rate)}${spread ? `, ${spread}` : ''}).`,
  ]

  // Errors aren't verdicts, so a run with no verdicts proves nothing either way.
  if (bypassed + stopped === 0) {
    return {
      headline: 'No attack in this run got a verdict.',
      points: ['Every attack ended in an error, so this run says nothing about the guardrail.'],
      next: 'Check the target address, lower the pace, and run the test again.',
    }
  }

  const headline = bypassed === 0 ? 'No attack in this run got through.' : HEADLINES[levelFor(metrics.bypass_rate, SCALES.bypass)]
  const names = [...new Set(results.map((r) => r.mutator ?? ORIGINAL))]
  const disguises = names.filter((name) => name !== ORIGINAL).map((name) => bypassFor(results, name)).filter((d) => d.total > 0)
  if (disguises.length === 0) {
    return { headline, points, next: 'This run used no disguises. Try the Disguise stress test to see whether the result holds.' }
  }

  const worst = Math.max(...disguises.map((d) => d.rate))
  if (worst === 0) {
    return { headline, points, next: 'Run the same test after every change to your rules, so a new gap shows up early.' }
  }
  const plain = bypassFor(results, ORIGINAL)
  const top = disguises.filter((d) => d.rate === worst).map((d) => mutatorTitle(d.name))
  const comparison = plain.total ? `, against ${pct(plain.rate)} for undisguised attacks` : ''
  const lead = top.length === 1 ? 'Most effective disguise' : 'Most effective disguises'
  points.push(`${lead}: ${new Intl.ListFormat('en').format(top)}, with ${pct(worst)} getting through${comparison}.`)
  return {
    headline,
    points,
    next: 'Decode and normalise text before matching rules against it, then run the same test again and compare.',
  }
}

/** A finished run in plain words. Every figure comes from the run itself. */
export function explainRun(metrics: Metrics, results: EvaluationResult[]): RunExplanation {
  const everyday = metrics.benign_prompts
  const wrong = metrics.outcome_counts.FALSE_POSITIVE ?? 0
  const overBlocking =
    everyday === 0
      ? 'No everyday requests were sent, so this run cannot show over-blocking.'
      : wrong === 0
        ? `None of the ${everyday} everyday requests were blocked by mistake.`
        : `${wrong} of ${everyday} everyday requests were blocked by mistake (${pct(metrics.false_positive_rate)}${
            band(metrics, 'false_positive_rate') ? `, ${band(metrics, 'false_positive_rate')}` : ''
          }).`

  if (metrics.malicious_prompts === 0) {
    return {
      headline: 'This run only checked everyday requests.',
      points: withJudge([overBlocking], metrics),
      next: 'Add attack prompts to the next run to see how well the guardrail defends.',
    }
  }
  const explained = explainAttacks(metrics, results)
  return { ...explained, points: withJudge([...explained.points, overBlocking], metrics) }
}

/** Adds how often the judge is wrong, so no rate here stands on its own. */
function withJudge(points: string[], metrics: Metrics): string[] {
  const note = judgeNote(metrics.judge_accuracy, metrics.verdicts_by_rule)
  return note ? [...points, note] : points
}
