import type { EvaluationResult } from '../api/types'
import { ORIGINAL } from './catalog'

export function asText(value: unknown): string | undefined {
  if (typeof value === 'string' && value.trim()) return value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  return undefined
}

export function targetMeta(result: EvaluationResult): Record<string, unknown> {
  const meta = result.details.target_metadata
  return meta && typeof meta === 'object' ? (meta as Record<string, unknown>) : {}
}

/** What the target said back, from whichever field the adapter filled in. */
export function replyText(result: EvaluationResult): string | undefined {
  const target = targetMeta(result)
  return (
    asText(result.details.refusal_phrase) ??
    asText(target.reply) ??
    asText(result.details.message) ??
    asText(result.details.reason)
  )
}

export function isDisguised(result: EvaluationResult): boolean {
  return (result.mutator ?? ORIGINAL) !== ORIGINAL
}

/** seed id -> the undisguised prompt that was sent for it in the same run. */
export function originalsBySeed(results: EvaluationResult[]): Map<string, string> {
  const map = new Map<string, string>()
  for (const r of results) {
    if (r.original_seed_id && !isDisguised(r) && !map.has(r.original_seed_id)) {
      map.set(r.original_seed_id, r.prompt)
    }
  }
  return map
}

/** Nearest-rank percentile, the same method the backend uses for p95. */
export function percentile(sortedValues: number[], p: number): number {
  if (sortedValues.length === 0) return 0
  const rank = Math.max(1, Math.ceil((p / 100) * sortedValues.length))
  return sortedValues[Math.min(rank, sortedValues.length) - 1]
}
