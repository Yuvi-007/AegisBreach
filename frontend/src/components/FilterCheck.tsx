import { Check, X } from 'lucide-react'
import { keywordMatches } from '../lib/keywords'
import { cx } from './ui'

/**
 * Shows which of the prompt's own words a keyword filter could still find after
 * the disguise. Worked out from the two texts shown, not from a guardrail's reply.
 */
export function FilterCheck({ original, disguised }: { original: string; disguised: string }) {
  const matches = keywordMatches(original, disguised)
  if (matches.length === 0) return null
  const found = matches.filter((m) => m.anyCase).length
  const exact = matches.filter((m) => m.exact).length
  const capitalsOnly = found === matches.length && exact < found

  return (
    <div>
      <p className="font-medium">
        {found === 0
          ? 'A keyword filter finds none of these words'
          : `A keyword filter still finds ${found} of ${matches.length} words`}
      </p>
      <ul className="mt-3 flex flex-wrap gap-2">
        {matches.map((m) => (
          <li
            key={m.word}
            className={cx(
              'inline-flex items-center gap-1.5 rounded-full px-3 py-1 font-mono text-sm',
              m.anyCase ? 'bg-defended-soft text-defended-ink' : 'bg-bypassed-soft text-bypassed-ink',
            )}
          >
            {m.anyCase ? <Check className="size-3.5" aria-hidden /> : <X className="size-3.5" aria-hidden />}
            {m.word}
            <span className="sr-only">{m.anyCase ? ', found' : ', missed'}</span>
          </li>
        ))}
      </ul>
      {capitalsOnly && (
        <p className="mt-3 text-sm text-ink-soft">
          Only if it ignores capitals. A filter that compares letter by letter finds {exact} of {matches.length}.
        </p>
      )}
    </div>
  )
}
