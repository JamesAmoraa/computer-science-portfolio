export type Route = { id: string; name: string }
export type Sample = { id: string; route: string; ms: number; latency: number; outcome: 'ok' | 'timeout' }
export type Dataset = { anchor: number; routes: Route[]; events: Sample[]; duplicates: number }
export type WindowMinutes = 15 | 30 | 60
export type Health = 'Healthy' | 'Degraded' | 'Offline'
export const TIMEOUT_LIMIT = 0.05
export const LATENCY_LIMIT = 240
export const STALE_MS = 120_000

const obj = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null
const timestamp = (v: unknown) => {
  if (typeof v !== 'string' || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/.test(v)) return NaN
  const ms = Date.parse(v)
  return Number.isFinite(ms) && new Date(ms).toISOString() === v ? ms : NaN
}
const required = (v: unknown): v is string => typeof v === 'string' && v.trim().length > 0 && v.length <= 80

export function normalize(payload: unknown): Dataset {
  if (!obj(payload) || payload.schema !== 1 || payload.dataset !== 'synthetic'
      || !Array.isArray(payload.routes) || !Array.isArray(payload.events)
      || payload.routes.length === 0 || payload.routes.length > 100 || payload.events.length > 20_000)
    throw new Error('Unsupported telemetry replay.')
  const anchor = timestamp(payload.anchor)
  if (!Number.isFinite(anchor)) throw new Error('Invalid replay timestamp.')
  const registered = new Set<string>()
  const routes = payload.routes.map((row): Route => {
    if (!obj(row) || !required(row.id) || !required(row.name) || registered.has(row.id))
      throw new Error('Invalid or duplicate route.')
    registered.add(row.id)
    return { id: row.id, name: row.name }
  })
  const seen = new Map<string, Sample>()
  let duplicates = 0
  for (const row of payload.events) {
    if (!obj(row) || !required(row.id) || !required(row.route) || !registered.has(row.route)
        || !Number.isInteger(row.latency) || (row.latency as number) < 1 || (row.latency as number) > 60_000
        || (row.outcome !== 'ok' && row.outcome !== 'timeout'))
      throw new Error('Invalid telemetry sample.')
    const ms = timestamp(row.at)
    if (!Number.isFinite(ms) || ms > anchor) throw new Error('Invalid sample timestamp.')
    const sample: Sample = { id: row.id, route: row.route, ms, latency: row.latency as number, outcome: row.outcome }
    const old = seen.get(sample.id)
    if (old) {
      if (old.route !== sample.route || old.ms !== sample.ms || old.latency !== sample.latency || old.outcome !== sample.outcome)
        throw new Error('Conflicting event IDs.')
      duplicates++
    } else seen.set(sample.id, sample)
  }
  return { anchor, routes, events: Array.from(seen.values()).sort((a, b) => a.ms - b.ms), duplicates }
}

export function p95(values: number[]): number | null {
  if (!values.length) return null
  const sorted = [...values].sort((a, b) => a - b)
  return sorted[Math.ceil(sorted.length * 0.95) - 1]
}

export function summarize(events: Sample[]) {
  const timeouts = events.filter(e => e.outcome === 'timeout').length
  return {
    count: events.length, timeouts,
    timeoutRate: events.length ? timeouts / events.length : null,
    p95: p95(events.filter(e => e.outcome === 'ok').map(e => e.latency)),
  }
}

export function report(data: Dataset, minutes: WindowMinutes, route = 'all') {
  const start = data.anchor - minutes * 60_000
  const routes = data.routes.filter(r => route === 'all' || r.id === route)
  const grouped = new Map<string, Sample[]>(routes.map(r => [r.id, []]))
  const history = new Map<string, Sample>()
  const scoped: Sample[] = []
  for (const e of data.events) {
    if (!grouped.has(e.route)) continue
    history.set(e.route, e)
    if (e.ms < start) continue
    grouped.get(e.route)!.push(e)
    scoped.push(e)
  }
  const statuses = routes.map(r => {
    const summary = summarize(grouped.get(r.id)!)
    const event = history.get(r.id)
    const age = event ? data.anchor - event.ms : null
    const stale = age === null || age > STALE_MS
    const health: Health = stale ? 'Offline'
      : (summary.timeoutRate ?? 0) >= TIMEOUT_LIMIT || (summary.p95 ?? 0) >= LATENCY_LIMIT
        ? 'Degraded' : 'Healthy'
    const reason = stale ? 'Missing heartbeat'
      : (summary.timeoutRate ?? 0) >= TIMEOUT_LIMIT ? 'Timeout rate above limit'
      : (summary.p95 ?? 0) >= LATENCY_LIMIT ? 'Slow successful responses' : 'Within thresholds'
    return { ...r, ...summary, age, health, reason }
  })
  const count = 12
  const width = minutes * 60_000 / count
  const buckets: Sample[][] = Array.from({length: count}, () => [])
  for (const sample of scoped) buckets[Math.min(count - 1, Math.floor((sample.ms - start) / width))].push(sample)
  const trend = buckets.map((group, i) => ({ at: start + i * width, ...summarize(group) }))
  return { summary: summarize(scoped), statuses, trend, events: scoped }
}
