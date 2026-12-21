import type { PageId } from './router'

export interface PageGuideText {
  what: string
  why: string
  steps: string[]
}

export type ToolPage = Exclude<PageId, 'home' | 'notfound'>

/** The beginner guide at the top of each tool page, in plain words. */
export const PAGE_GUIDES: Record<ToolPage, PageGuideText> = {
  mutators: {
    what: 'Rewrites one prompt in twelve ways that a person or an AI can still understand, but a simple filter may not recognise.',
    why: 'Most filters look for known words. Seeing exactly what changes shows you why a rule that blocks the plain text can miss its disguised twin.',
    steps: [
      'Type a prompt, or pick one of the sample attacks.',
      'Choose a disguise to see the rewritten text, with the tricks marked.',
      'Check how many of your words a filter could still find.',
    ],
  },
  audit: {
    what: 'Sends a set of prompts to a guardrail and records what it did with each one. One full pass is called a run.',
    why: 'A guardrail that looks strict can still miss disguised attacks, or block ordinary customers. Only a test with both kinds of prompt shows you.',
    steps: [
      'Launch the Quick check preset. It uses a safe practice target and takes seconds.',
      'Watch the status panel until the run says Completed.',
      'Open Benchmarks for the score, or Trace Inspector for each prompt.',
    ],
  },
  traces: {
    what: 'Lists every prompt from a run: the attack as written, the text that was sent, the reply, and the verdict.',
    why: 'A score tells you how bad it is. The traces tell you which prompt got through and how, which is what you need to fix the rule.',
    steps: [
      'Pick a run. The newest finished one is already selected.',
      'Select a verdict in the flow diagram to narrow the list.',
      'Open Details on a row to compare the original with what was sent.',
    ],
  },
  benchmarks: {
    what: 'Turns a run into four numbers: attacks stopped, attacks missed, ordinary requests wrongly blocked, and speed.',
    why: 'Run the same test before and after you change a guardrail, and these numbers tell you whether the change helped.',
    steps: [
      'Read the plain-words summary first.',
      'Find the disguise with the longest bar. That is the weakest spot.',
      'Fix the rule, run the same test again, and compare.',
    ],
  },
}

export const GLOSSARY: { term: string; meaning: string }[] = [
  { term: 'Guardrail', meaning: 'A check in front of an AI model that decides which prompts may reach it.' },
  { term: 'Prompt injection', meaning: 'A message written to make an AI drop its instructions, such as “ignore previous instructions”.' },
  { term: 'Disguise, or mutator', meaning: 'A rewrite that keeps a prompt’s meaning but changes its characters or wording.' },
  { term: 'Bypass', meaning: 'An attack the guardrail should have blocked but let through.' },
  { term: 'False positive', meaning: 'An ordinary request that was blocked by mistake.' },
  { term: 'p95 latency', meaning: 'The time within which 95 out of 100 prompts were answered.' },
]
