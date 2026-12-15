import { api } from '../api/client'
import type { MutatorInfo, RunDetail, RunSummary, SuiteInfo } from '../api/types'
import { isActive } from '../components/RunStatusBadge'
import { useApiKey } from './apiKey'
import { SUITE_GUIDE } from './catalog'
import { type Resource, useResource } from './useResource'

export interface Catalog {
  mutators: MutatorInfo[]
  suites: SuiteInfo[]
}

const KNOWN_SUITES = Object.keys(SUITE_GUIDE)
const suiteRank = (id: string) => (KNOWN_SUITES.includes(id) ? KNOWN_SUITES.indexOf(id) : KNOWN_SUITES.length)

/** Known suites in guide order (attacks first), then any others alphabetically. */
export function sortSuites(suites: SuiteInfo[]): SuiteInfo[] {
  return suites.toSorted((a, b) => suiteRank(a.suite_id) - suiteRank(b.suite_id) || a.suite_id.localeCompare(b.suite_id))
}

export function useCatalog(): Resource<Catalog> {
  const { apiKey } = useApiKey()
  return useResource(
    async (signal) => {
      const [mutators, suites] = await Promise.all([api.mutators(apiKey, signal), api.suites(apiKey, signal)])
      return { mutators, suites: sortSuites(suites) }
    },
    [apiKey],
  )
}

/** Recent runs, newest first. Polls every 2 s while any run is queued or running, else every 15 s. */
export function useRuns(limit = 50, refreshKey: string | null = null): Resource<RunSummary[]> {
  const { apiKey } = useApiKey()
  return useResource(
    (signal) => api.runs(apiKey, limit, signal),
    // refreshKey lets a page refetch at once when it knows the list changed (a run was just launched).
    [apiKey, limit, refreshKey],
    (runs, error) => (error?.isUnauthorized ? null : runs?.some((r) => isActive(r.status)) ? 2000 : 15_000),
  )
}

/** One run with its results. Polls every second until it finishes. */
export function useRun(runId: string | null): Resource<RunDetail | null> {
  const { apiKey } = useApiKey()
  return useResource(
    (signal) => (runId ? api.run(apiKey, runId, signal) : Promise.resolve(null)),
    [apiKey, runId],
    (run, error) => {
      if (!runId || error?.status === 404 || error?.isUnauthorized) return null
      if (error) return 3000 // offline or server error: retry, but gently
      if (run && !isActive(run.status)) return null
      return 1000
    },
  )
}

/** The run a results page should show: the one in the URL, else the newest finished run. */
export function pickRunId(requested: string | null, runs: RunSummary[] | undefined): string | null {
  if (requested) return requested
  return runs?.find((r) => r.status === 'COMPLETED')?.run_id ?? null
}
