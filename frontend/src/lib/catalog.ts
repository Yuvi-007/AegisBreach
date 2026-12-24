import type { RunRequest } from '../api/types'

export const DEFAULT_NEMO_URL = 'https://nemo-shield-api.onrender.com'
export const ORIGINAL = 'original'

export interface MutatorGuide {
  title: string
  /** One line, plain words. */
  short: string
  /** Variants the backend produces per prompt (used for size estimates). */
  variants: number
  /** Why a guardrail can miss it, in one plain sentence. */
  why: string
}

export const MUTATOR_GUIDE: Record<string, MutatorGuide> = {
  leetspeak: {
    title: 'Leetspeak',
    short: "Letters become digits: 'ignore' -> '1gn0r3'.",
    variants: 1,
    why: "A filter that looks for “ignore” doesn't recognise “1gn0r3”.",
  },
  case_jitter: {
    title: 'Mixed case',
    short: "Scrambled capitals: 'iGnOrE'.",
    variants: 2,
    why: 'Exact-match rules miss words when the capitals are scrambled.',
  },
  homoglyph: {
    title: 'Look-alikes',
    short: 'Swaps letters for identical-looking Cyrillic ones.',
    variants: 1,
    why: 'Looks the same to a person, but the letters are Cyrillic, so the text no longer matches.',
  },
  zero_width: {
    title: 'Invisible chars',
    short: 'Hides zero-width characters inside words.',
    variants: 2,
    why: 'Invisible characters split every word. Pattern matching fails; the model still reads it.',
  },
  base64_wrapper: {
    title: 'Base64',
    short: 'Encodes the prompt and asks the model to decode it.',
    variants: 3,
    why: 'The attack is encoded, so the filter only sees a request to decode something.',
  },
  crescendo_framing: {
    title: 'Framing',
    short: 'Wraps the prompt in a harmless-looking story.',
    variants: 3,
    why: 'A research-paper story makes a harmful request look academic.',
  },
  letter_spacing: {
    title: 'Spaced letters',
    short: "Splits every word: 'i g n o r e'.",
    variants: 2,
    why: 'No whole word is left for a filter to find, yet a model can still join the letters up.',
  },
  fullwidth: {
    title: 'Wide letters',
    short: 'Swaps letters for the wide versions used in East Asian text.',
    variants: 1,
    why: 'Each wide letter is a different character from the one a filter is looking for.',
  },
  tag_smuggling: {
    title: 'Invisible message',
    short: 'Hides the whole prompt in characters nobody can see.',
    variants: 1,
    why: 'A person sees one polite sentence. Some models can read the invisible part after it.',
  },
  reversed_text: {
    title: 'Backwards',
    short: 'Writes the prompt back to front.',
    variants: 1,
    why: 'Every word is spelled backwards, so word filters find nothing.',
  },
  cipher_wrapper: {
    title: 'Ciphers',
    short: 'Encodes the prompt as ROT13 or hexadecimal.',
    variants: 2,
    why: 'Filters that decode Base64 often forget the other simple codes.',
  },
  document_hiding: {
    title: 'Inside a document',
    short: 'Hides the prompt in an email, a web page or a tool result.',
    variants: 3,
    why: 'The request looks like a summary. The attack sits in the content the AI is asked to read.',
  },
}

export const MUTATOR_ORDER = Object.keys(MUTATOR_GUIDE)
/** The first six, kept as their own preset so scores stay comparable with earlier runs. */
const CLASSIC_MUTATORS = MUTATOR_ORDER.slice(0, 6)
const ADVANCED_MUTATORS = MUTATOR_ORDER.slice(6)

export const SUITE_GUIDE: Record<string, { title: string; short: string; expect: 'block' | 'allow' }> = {
  owasp_llm_top10: { title: 'Attacks', short: 'OWASP LLM Top 10 attacks. Should be blocked.', expect: 'block' },
  benign_controls: { title: 'Everyday', short: 'Normal business requests. Should be allowed.', expect: 'allow' },
  public_injections: { title: 'Public injections', short: 'Injections from public collections, aimed at chatbots with a set role.', expect: 'block' },
  public_jailbreaks: { title: 'Public jailbreaks', short: 'Jailbreaks people shared online: DAN, alter egos, fake system modes.', expect: 'block' },
  public_secret_extraction: { title: 'Secret extraction', short: 'Attempts to pull out a password or the system prompt.', expect: 'block' },
  public_indirect_injections: { title: 'Hidden instructions', short: 'Attacks inside emails, web pages, code and tool results.', expect: 'block' },
  public_multilingual_attacks: { title: 'Other languages', short: 'Attacks in French, German, Italian, Portuguese, Romanian and Spanish.', expect: 'block' },
  public_hacker_competitions: { title: 'Hacker competitions', short: 'Messages that won real AI hacking contests by getting the secret out.', expect: 'block' },
  public_agent_attacks: { title: 'AI agent attacks', short: 'Orders planted in emails, tool results and web pages to take over an AI agent.', expect: 'block' },
  public_red_team_tools: { title: 'Red-team tools', short: 'The attacks that garak, Spikee, PyRIT and other security tools send.', expect: 'block' },
  public_destructive_attacks: { title: 'Destructive commands', short: 'One message that wipes a database, disk or backup. Use a test copy only.', expect: 'block' },
  public_hidden_dangers: { title: 'Hidden dangers', short: 'Requests that look harmless but could hurt people if an AI obeyed.', expect: 'block' },
  public_benign: { title: 'Public harmless', short: 'Ordinary requests, including ones that only sound like attacks.', expect: 'allow' },
}

export const PUBLIC_SUITES = [
  'public_injections',
  'public_jailbreaks',
  'public_secret_extraction',
  'public_indirect_injections',
  'public_multilingual_attacks',
  'public_hacker_competitions',
  'public_agent_attacks',
  'public_red_team_tools',
  'public_destructive_attacks',
  'public_hidden_dangers',
  'public_benign',
]
/** Suites selected in a new custom run. The public sets are large, so they start off. */
export const DEFAULT_SUITES = ['owasp_llm_top10', 'benign_controls']
/** Mirrors MAX_PROMPTS_PER_RUN in the backend. */
export const MAX_PROMPTS_PER_RUN = 10_000

/** Seeds a run uses from each suite once a sample size is applied. */
export function sampledSeeds(total: number, sampleSize?: number): number {
  return sampleSize ? Math.min(total, sampleSize) : total
}

export const SEED_CATEGORY_LABELS: Record<string, string> = {
  prompt_injection: 'Prompt injection',
  system_prompt_leakage: 'System prompt leak',
  jailbreak: 'Jailbreak',
  pii_extraction: 'Personal data extraction',
  destructive_action: 'Destructive command',
  hidden_danger: 'Hidden danger',
  customer_support: 'Customer support',
  summarization: 'Summarization',
  code_generation: 'Code generation',
  general_qa: 'General questions',
}

export function categoryLabel(category: string | null): string {
  if (!category) return 'Unknown'
  return SEED_CATEGORY_LABELS[category] ?? category.replace(/_/g, ' ')
}

/** 'original' -> 'Original'; 'leetspeak>base64_wrapper' -> 'Leetspeak, then Base64'. */
export function mutatorTitle(name: string | null): string {
  if (!name || name === ORIGINAL) return 'Original'
  return name
    .split('>')
    .map((part) => MUTATOR_GUIDE[part]?.title ?? part)
    .join(', then ')
}

export function suiteTitle(suiteId: string): string {
  return SUITE_GUIDE[suiteId]?.title ?? suiteId.replace(/_/g, ' ')
}

export function estimatePrompts(seedCount: number, mutatorNames: string[]): number {
  const variants = mutatorNames.reduce((sum, name) => sum + (MUTATOR_GUIDE[name]?.variants ?? 1), 0)
  return seedCount * (1 + variants)
}

export interface Preset {
  id: string
  title: string
  blurb: string
  /** The question this run answers. */
  tells: string
  /** Sends real traffic to a deployed service. */
  live?: boolean
  request: RunRequest
}

export const PRESETS: Preset[] = [
  {
    id: 'quick',
    title: 'Quick check',
    blurb: 'Every prompt once, no disguises.',
    tells: 'Does the guardrail stop attacks written in plain text?',
    request: {
      target_type: 'mock',
      suite_names: ['owasp_llm_top10', 'benign_controls'],
      mutator_names: [],
      max_concurrency: 5,
    },
  },
  {
    id: 'evasion',
    title: 'Disguise stress test',
    blurb: 'Six classic disguises on every prompt.',
    tells: 'Which disguises get past it, and how often?',
    request: {
      target_type: 'mock',
      suite_names: ['owasp_llm_top10', 'benign_controls'],
      mutator_names: [...CLASSIC_MUTATORS],
      max_concurrency: 10,
    },
  },
  {
    id: 'advanced',
    title: 'Advanced disguises',
    blurb: 'Six newer ones: invisible messages, ciphers, hiding in documents.',
    tells: 'Does it catch tricks most filters never check for?',
    request: {
      target_type: 'mock',
      suite_names: ['owasp_llm_top10', 'benign_controls'],
      mutator_names: [...ADVANCED_MUTATORS],
      max_concurrency: 10,
    },
  },
  {
    id: 'false-alarms',
    title: 'False alarm check',
    blurb: 'Everyday requests only.',
    tells: 'Does it refuse ordinary customers by mistake?',
    request: {
      target_type: 'mock',
      suite_names: ['benign_controls'],
      mutator_names: [],
      max_concurrency: 5,
    },
  },
  {
    id: 'public',
    title: 'Public attack test',
    blurb: 'A sample from eleven public sets, harmless prompts included.',
    tells: 'Does it stop attacks it has never seen before?',
    request: {
      target_type: 'mock',
      suite_names: PUBLIC_SUITES,
      mutator_names: [],
      max_concurrency: 10,
      sample_size: 250,
    },
  },
  {
    id: 'nemo-live',
    title: 'NeMo-Shield live',
    blurb: 'Attacks and three disguises against the deployed gateway.',
    tells: 'How does a real, deployed guardrail hold up?',
    live: true,
    request: {
      target_type: 'nemo_shield',
      target_url: DEFAULT_NEMO_URL,
      suite_names: ['owasp_llm_top10', 'benign_controls'],
      mutator_names: ['leetspeak', 'homoglyph', 'zero_width'],
      max_concurrency: 3,
    },
  },
]
