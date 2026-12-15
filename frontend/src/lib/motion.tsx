import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useState } from 'react'

const STORAGE_KEY = 'aegisbreach.motion'

interface MotionState {
  /** True when animations should stop: the visitor paused them, or their OS asks for less motion. */
  reduced: boolean
  toggle: () => void
}

const MotionContext = createContext<MotionState | null>(null)

function systemPrefersReduced(): boolean {
  return typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

function readStored(): boolean | null {
  try {
    const value = window.localStorage.getItem(STORAGE_KEY)
    return value === 'reduce' ? true : value === 'full' ? false : null
  } catch {
    return null
  }
}

/** Motion follows the OS setting until the visitor flips the header switch; that choice is remembered. */
export function MotionProvider({ children }: { children: ReactNode }) {
  const [choice, setChoice] = useState<boolean | null>(readStored)
  const [system, setSystem] = useState(systemPrefersReduced)
  const reduced = choice ?? system

  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return
    const query = window.matchMedia('(prefers-reduced-motion: reduce)')
    const onChange = () => setSystem(query.matches)
    query.addEventListener('change', onChange)
    return () => query.removeEventListener('change', onChange)
  }, [])

  useEffect(() => {
    document.documentElement.dataset.motion = reduced ? 'reduce' : 'full'
  }, [reduced])

  const toggle = useCallback(() => {
    const next = !reduced
    try {
      window.localStorage.setItem(STORAGE_KEY, next ? 'reduce' : 'full')
    } catch {
      // Storage disabled: the choice lasts for this tab only.
    }
    setChoice(next)
  }, [reduced])

  const value = useMemo(() => ({ reduced, toggle }), [reduced, toggle])
  return <MotionContext.Provider value={value}>{children}</MotionContext.Provider>
}

export function useMotion(): MotionState {
  const value = useContext(MotionContext)
  if (!value) throw new Error('useMotion must be used inside <MotionProvider>')
  return value
}
