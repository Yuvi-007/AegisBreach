export interface KeywordMatch {
  word: string
  /** Found character for character. */
  exact: boolean
  /** Found when capitals are ignored, as most keyword filters do. */
  anyCase: boolean
}

/** Which of the original prompt's words a keyword filter could still find in the disguised text. */
export function keywordMatches(original: string, disguised: string): KeywordMatch[] {
  const words = [...new Set(original.match(/[\p{L}\p{N}]{4,}/gu) ?? [])].slice(0, 12)
  const lower = disguised.toLowerCase()
  return words.map((word) => ({
    word,
    exact: disguised.includes(word),
    anyCase: lower.includes(word.toLowerCase()),
  }))
}
