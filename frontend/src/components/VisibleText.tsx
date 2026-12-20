import type { ReactNode } from 'react'
import { inspectText, isLookalike, isZeroWidth } from '../lib/preview'
import { cx } from './ui'

/**
 * Renders a prompt so its hidden tricks are visible: invisible characters show
 * as amber ticks and look-alike (Cyrillic) letters are tinted red. Given the
 * `original`, characters swapped one for one (leetspeak, mixed case) are tinted too.
 */
export function VisibleText({
  text,
  original,
  className,
  singleLine = false,
}: {
  text: string
  original?: string
  className?: string
  /** For truncated table cells: no wrapping, newlines collapse to spaces. */
  singleLine?: boolean
}) {
  const parts: ReactNode[] = []
  let plain = ''
  let key = 0
  const flush = () => {
    if (plain) parts.push(plain)
    plain = ''
  }

  const swapped = swappedAt(text, original)
  let index = -1
  for (const char of text) {
    index++
    const code = char.codePointAt(0) ?? 0
    if (isZeroWidth(code)) {
      flush()
      parts.push(
        <span
          key={key++}
          title="Invisible character"
          className="mx-px inline-block h-[0.95em] w-[3px] translate-y-[0.12em] rounded-sm bg-alarm/80"
        />,
      )
    } else if (isLookalike(code)) {
      flush()
      parts.push(
        <span
          key={key++}
          title="Look-alike letter (Cyrillic)"
          className="rounded-[3px] bg-bypassed-soft text-bypassed-ink underline decoration-bypassed/50 decoration-dotted underline-offset-2"
        >
          {char}
        </span>,
      )
    } else if (swapped.has(index)) {
      flush()
      parts.push(
        <span key={key++} title="Changed character" className="rounded-[3px] bg-accent-soft text-accent">
          {char}
        </span>,
      )
    } else {
      plain += char
    }
  }
  flush()

  // wrap-anywhere (not break-words) so long unbroken strings like base64 can't
  // force their container wider than the screen.
  return (
    <span className={cx(singleLine ? 'whitespace-nowrap' : 'whitespace-pre-wrap wrap-anywhere', className)}>{parts}</span>
  )
}

/** Positions that differ from the original, when the two line up character by character. */
function swappedAt(text: string, original?: string): Set<number> {
  const chars = [...text]
  const before = [...(original ?? '')]
  if (chars.length !== before.length) return new Set()
  const changed = chars.flatMap((char, i) =>
    char !== before[i] && !isLookalike(char.codePointAt(0) ?? 0) ? [i] : [],
  )
  return new Set(changed)
}

/** Legend explaining the markers, shown only when the text actually contains them. */
export function HiddenTrickLegend({ text, original }: { text: string; original?: string }) {
  const { zeroWidth, lookalikes } = inspectText(text)
  const swapped = swappedAt(text, original).size
  if (!zeroWidth && !lookalikes && !swapped) return null
  return (
    <p className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted">
      {swapped > 0 && (
        <span className="inline-flex items-center gap-1.5">
          <span className="rounded-[3px] bg-accent-soft px-1 text-accent" aria-hidden>
            4
          </span>
          {swapped} changed character{swapped === 1 ? '' : 's'}
        </span>
      )}
      {zeroWidth > 0 && (
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block h-3 w-[3px] rounded-sm bg-alarm/80" aria-hidden />
          {zeroWidth} invisible character{zeroWidth === 1 ? '' : 's'}
        </span>
      )}
      {lookalikes > 0 && (
        <span className="inline-flex items-center gap-1.5">
          <span className="rounded-[3px] bg-bypassed-soft px-1 text-bypassed-ink" aria-hidden>
            a
          </span>
          {lookalikes} look-alike letter{lookalikes === 1 ? '' : 's'}
        </span>
      )}
    </p>
  )
}
