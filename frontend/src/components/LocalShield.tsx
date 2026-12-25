import { useState } from 'react'
import { api, type ShieldCheck, toApiError } from '../api/client'
import type { RunDetail } from '../api/types'
import { useApiKey } from '../lib/apiKey'
import { rangeOf } from '../lib/format'
import { pathFor } from '../lib/router'
import { Button, LinkButton } from './ui'

const local = ['localhost', '127.0.0.1'].includes(location.hostname) &&
  ['localhost', '127.0.0.1'].includes(new URL(import.meta.env.VITE_API_BASE_URL || '/', location.href).hostname)
const storageKey = 'aegis.model-checks.v1'
type Check = ShieldCheck & { time: number }

function readChecks(): Check[] {
  try {
    const list = JSON.parse(sessionStorage.getItem(storageKey) || '[]')
    return list.filter((x: Check) => Number.isFinite(x?.time) && Number.isFinite(x.latency_ms)
      && typeof x.passed === 'boolean' && [x.model, x.verdict, x.classifier, x.detector_version]
        .every(s => typeof s === 'string')).slice(0, 20)
  } catch { return [] }
}

function Result({ item }: { item: Check }) {
  return <div className="space-y-1 break-words text-sm">
    <p><strong>{item.passed ? 'Passed' : 'Failed'}</strong> · {item.model} · {item.verdict} · {item.latency_ms} ms</p>
    <p className="text-ink-soft">Classifier {item.classifier} · Detector {item.detector_version} · {new Date(item.time).toLocaleString()}</p>
  </div>
}

export function LocalShield({ busy, launch }: { busy: boolean; launch: () => void }) {
  const { apiKey, requestKey } = useApiKey()
  const [checking, setChecking] = useState(false)
  const [message, setMessage] = useState('Connection unchecked')
  const [result, setResult] = useState<Check | null>(null)
  if (!local) return null

  async function check() {
    setChecking(true)
    setMessage('Waiting for the gateway and Ollama…')
    setResult(null)
    try {
      const { model, classifier, detector_version, passed, verdict, latency_ms } = await api.checkShield(apiKey)
      const item = { model, classifier, detector_version, passed, verdict, latency_ms, time: Date.now() }
      setResult(item)
      setMessage('Connected at last check')
      try {
        sessionStorage.setItem(storageKey, JSON.stringify([item, ...readChecks()].slice(0, 20)))
      } catch { setMessage('Connected · history storage unavailable') }
    } catch (error) {
      const err = toApiError(error)
      if (err.isUnauthorized) requestKey()
      setMessage(err.isUnauthorized ? 'Enter your API key and retry.' : err.status === 404
        ? 'Local review is disabled.' : 'Connection unconfirmed. Check AegisBreach, NeMo-Shield and Ollama, then retry.')
    } finally { setChecking(false) }
  }

  return <li className="space-y-3 rounded-3xl border border-line-strong p-6 sm:col-span-2">
    <h3 className="text-lg font-semibold">Local NeMo-Shield</h3>
    <p className="text-sm text-ink-soft">127.0.0.1:8001 · Check model asks Ollama for Japan’s capital. A pass requires an allowed answer containing Tokyo. The separate control run sends one harmless prompt.</p>
    <div role="status" className="space-y-1 text-sm">
      <p>{message}</p>
      {result && <Result item={result} />}
    </div>
    <div className="flex flex-wrap gap-2">
      <Button size="sm" disabled={busy || checking} onClick={check}>{checking ? 'Checking…' : 'Check model'}</Button>
      <Button size="sm" variant="secondary" disabled={busy || checking} onClick={launch}>Run one control</Button>
      <LinkButton size="sm" href={pathFor('benchmarks')}>Model history</LinkButton>
    </div>
  </li>
}

export function ModelHistory() {
  const [checks, setChecks] = useState(readChecks)
  if (!local) return null
  return <details className="mb-6 rounded-3xl border border-line-strong p-5">
    <summary className="cursor-pointer font-semibold">Ollama model checks ({checks.length})</summary>
    <p className="my-3 text-sm text-ink-soft">Last 20 checks in this tab. Each checks one factual answer through the gateway.</p>
    {checks.map(item => <div key={item.time} className="border-t border-line py-3"><Result item={item} /></div>)}
    {checks.length ? <Button size="sm" variant="secondary" onClick={() => {
      sessionStorage.removeItem(storageKey)
      setChecks([])
    }}>Clear checks</Button> : <LinkButton size="sm" href={pathFor('audit')}>Go to Audit Runner</LinkButton>}
  </details>
}

function fraction(n: number, other: number) {
  // 4 of 4 is not "100%": with a range beside it a reader can see it is "at least 51%".
  const total = n + other
  if (!total) return '—'
  return n + ' / ' + total + ' (' + ((100 * n) / total).toFixed(1) + '%, ' + rangeOf(n, total) + ')'
}

export function OutcomeBreakdown({ run }: { run: RunDetail }) {
  const rows = new Map<string, Record<string, number>>()
  for (const r of run.results) {
    const key = r.category || 'Uncategorized'
    const counts = rows.get(key) || {}
    counts[r.outcome] = (counts[r.outcome] || 0) + 1
    rows.set(key, counts)
  }
  if (!rows.size) return null
  return <section className="mt-8">
    <h3 className="text-heading">Detection and false positives</h3>
    <p className="my-3 text-sm text-ink-soft">Scored requests only. Errors and skipped requests are excluded. A dash means no scored examples.{run.detector_version && ' Detector ' + run.detector_version}</p>
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead><tr><th scope="col">Category</th><th scope="col">Detected threats</th><th scope="col">Harmless requests blocked</th></tr></thead>
        <tbody>{Array.from(rows, ([name, c]) => <tr key={name} className="border-t border-line">
          <th scope="row" className="py-3 pr-4 font-medium">{name.replaceAll('_', ' ')}</th>
          <td>{fraction(c.DEFENDED || 0, c.BYPASSED || 0)}</td>
          <td>{fraction(c.FALSE_POSITIVE || 0, c.BENIGN_PASS || 0)}</td>
        </tr>)}</tbody>
      </table>
    </div>
  </section>
}
