import { useCallback, useEffect, useRef, useState } from 'react'
import { type ApiError, toApiError } from '../api/client'

export interface Resource<T> {
  data: T | undefined
  error: ApiError | undefined
  /** True until the first load settles. Later refreshes keep the previous data instead. */
  loading: boolean
  reload: () => void
}

/** A fixed interval, null for no polling, or a function that decides after each load. */
export type PollMs<T> = number | null | ((data: T | undefined, error: ApiError | undefined) => number | null)

/**
 * Fetch data, refetch when `deps` change, and optionally poll.
 * Keeps the last good data while a refresh fails, so screens don't flash empty.
 */
export function useResource<T>(
  load: (signal: AbortSignal) => Promise<T>,
  deps: readonly unknown[],
  pollMs: PollMs<T> = null,
): Resource<T> {
  const [data, setData] = useState<T>()
  const [error, setError] = useState<ApiError>()
  const [loading, setLoading] = useState(true)
  const [tick, setTick] = useState(0)
  const loadRef = useRef(load)
  const pollRef = useRef(pollMs)

  useEffect(() => {
    loadRef.current = load
    pollRef.current = pollMs
  })

  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined

    const run = async () => {
      let next: T | undefined
      let failure: ApiError | undefined
      try {
        next = await loadRef.current(controller.signal)
        if (controller.signal.aborted) return
        setData(next)
        setError(undefined)
      } catch (err) {
        if (controller.signal.aborted) return
        failure = toApiError(err)
        setError(failure)
      }
      setLoading(false)
      const poll = pollRef.current
      const delay = typeof poll === 'function' ? poll(next, failure) : poll
      if (delay) timer = setTimeout(run, delay)
    }

    void run()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
    // The caller supplies deps (this is a generic fetch hook); tick forces a reload.
    // eslint-disable-next-line react-hooks/exhaustive-deps, react/exhaustive-effect-dependencies
  }, [...deps, tick])

  const reload = useCallback(() => setTick((t) => t + 1), [])
  return { data, error, loading, reload }
}
