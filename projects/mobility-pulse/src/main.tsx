import { useEffect, useId, useMemo, useRef, useState, StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { normalize, report, type Dataset, type WindowMinutes } from './telemetry'
import './styles.css'

const time = new Intl.DateTimeFormat('en-US', {timeZone: 'UTC', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'})
const pct = (n: number | null) => n === null ? '—' : (n * 100).toFixed(1) + '%'
const latency = (n: number | null) => n === null ? '—' : n + ' ms'
const age = (ms: number | null) => ms === null ? 'Never' : ms < 60_000 ? ms / 1000 + 's ago' : Math.floor(ms / 60_000) + 'm ' + ms % 60_000 / 1000 + 's ago'

async function load(signal: AbortSignal) {
  const result = await fetch(import.meta.env.BASE_URL + 'telemetry.json', {signal, credentials: 'same-origin'})
  if (!result.ok) throw new Error('Replay unavailable')
  return normalize(await result.json())
}

function Trend({result}: {result: ReturnType<typeof report>}) {
  const gradient = useId()
  const width = 640, height = 196, startX = 45, endX = 610, top = 20, bottom = 160
  const max = Math.max(250, Math.ceil(Math.max(...result.trend.map(p => p.p95 ?? 0)) / 50) * 50)
  const points = result.trend.map((p, i) => ({
    x: startX + i * (endX - startX) / (result.trend.length - 1),
    y: p.p95 === null ? null : bottom - (bottom - top) * p.p95 / max,
  }))
  const segments: {x:number;y:number}[][] = []
  let part: {x:number;y:number}[] = []
  for (const p of points) {
    if (p.y === null) { if (part.length) segments.push(part); part = [] }
    else part.push({x:p.x,y:p.y})
  }
  if (part.length) segments.push(part)
  return <>
    <svg className="trend" viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Successful-response p95 latency by time bucket. Gaps have no successful samples.">
      <defs><linearGradient id={gradient} x1="0" x2="0" y1="0" y2="1" gradientUnits="objectBoundingBox"><stop offset="0%" stopColor="#66efbd" stopOpacity=".34"/><stop offset="100%" stopColor="#66efbd" stopOpacity="0"/></linearGradient></defs>
      {[0,.25,.5,.75,1].map(f => <g key={f}><text x={0} y={bottom-(bottom-top)*f+4}>{Math.round(max*f)}</text><path d={`M ${startX} ${bottom-(bottom-top)*f} H ${endX}`} className="grid-line"/></g>)}
      {segments.map((s,i) => <g key={s[0].x}>
        {s.length > 1 && <><polygon points={[...s,{x:s.at(-1)!.x,y:bottom},{x:s[0].x,y:bottom}].map(p => `${p.x},${p.y}`).join(' ')} fill={`url(#${gradient})`}/><polyline points={s.map(p => `${p.x},${p.y}`).join(' ')} className="signal"/></>}
        {s.map(p => <circle key={p.x} cx={p.x} cy={p.y} r={s.length === 1 || i === segments.length-1 && p.x === s.at(-1)!.x ? 4 : 2.5} fill="#66efbd"/>)}
      </g>)}
      {[0,3,7,11].map(i => <text key={i} x={points[i].x} y={185} textAnchor="middle">{time.format(result.trend[i].at)}</text>)}
    </svg>
    <details><summary>View chart data</summary><div className="scroll"><table><thead><tr><th>Bucket (UTC)</th><th>p95</th><th>Samples</th><th>Timeouts</th></tr></thead><tbody>{result.trend.map(row => <tr key={row.at}><td>{time.format(row.at)}</td><td>{latency(row.p95)}</td><td>{row.count}</td><td>{row.timeouts}</td></tr>)}</tbody></table></div></details>
  </>
}

function Dashboard({data}: {data: Dataset}) {
  const [minutes, setMinutes] = useState<WindowMinutes>(15)
  const [route, setRoute] = useState('all')
  const routeFilter = useRef<HTMLSelectElement>(null)
  const view = useMemo(() => report(data,minutes,route),[data,minutes,route])
  const issues = view.statuses.filter(r => r.health !== 'Healthy').sort((a,b) => Number(b.health === 'Offline') - Number(a.health === 'Offline'))
  const label = data.routes.find(r => r.id === route)?.name ?? 'All routes'
  return <main className="wrap">
    <header className="hero">
      <div><div className="kicker">Dallas fleet telemetry</div><h1>Network overview<span>.</span></h1><p>Find slow routes and missing heartbeats in a repeatable incident replay.</p></div>
      <div className="replay"><span/> Synthetic data <small>{time.format(data.anchor)} UTC replay end</small></div>
    </header>
    <section className="controls" aria-label="Replay filters">
      <label htmlFor="route">Route <select ref={routeFilter} id="route" value={route} onChange={e => setRoute(e.target.value)}><option value="all">All routes</option>{data.routes.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}</select></label>
      <div className="range"><span>Window</span><div role="group" aria-label="Time window">{([15,30,60] as const).map(n => <button key={n} aria-pressed={minutes === n} onClick={() => setMinutes(n)}>{n} min</button>)}</div></div>
    </section>
    <section className="cards" aria-label="Telemetry summary" aria-live="polite">
      <div className="metric"><span>Samples received</span><strong>{view.summary.count.toLocaleString('en-US')}</strong><small>Unique events in selected window</small></div>
      <div className="metric"><span>p95 latency</span><strong>{latency(view.summary.p95)}</strong><small>Successful responses only</small></div>
      <div className="metric"><span>Timeout rate</span><strong>{pct(view.summary.timeoutRate)}</strong><small>{view.summary.timeouts} timeout{view.summary.timeouts === 1 ? '' : 's'} in selected window</small></div>
      <div className="metric"><span>Routes needing attention</span><strong>{issues.length}<em> / {view.statuses.length}</em></strong><small>Degraded or offline</small></div>
    </section>
    <div className="middle">
      <section className="panel"><div className="panel-heading"><div className="kicker">Latency · milliseconds</div><h2>Through the window</h2><p>{label} · {minutes}-minute replay · UTC</p></div><Trend result={view}/></section>
      <section className="panel"><div className="panel-heading"><div className="kicker">Triage</div><h2>Needs attention</h2><p>Offline routes take priority.</p></div>
        {!issues.length && <p className="empty">No routes need attention in this view.</p>}
        {issues.map(r => <article key={r.id} className="incident"><div className="incident-top"><strong>{r.name}</strong><span className={`status ${r.health.toLowerCase()}`}>{r.health}</span></div><p>{r.reason}</p><small>{r.health === 'Offline' ? 'Last heartbeat: ' + age(r.age) : pct(r.timeoutRate) + ' timeouts · p95 ' + latency(r.p95)}</small>{route === 'all' && <button onClick={() => {setRoute(r.id); routeFilter.current?.focus()}} className="inspect">Inspect {r.name} <svg aria-hidden="true" viewBox="0 0 12 12" width="12" height="12"><path d="M2.5 9.5 9 3m-5 0h5v5" fill="none" stroke="currentColor" strokeLinecap="round"/></svg></button>}</article>)}
      </section>
    </div>
    <section className="panel routes"><div className="panel-heading"><div className="kicker">Inventory</div><h2>Route health</h2><p>Offline after more than 2 minutes without a heartbeat. Degraded at ≥5% timeouts or ≥240 ms p95.</p></div>
      <div className="scroll"><table><caption className="sr-only">Route health for the selected replay window</caption><thead><tr><th scope="col">Route</th><th scope="col">Status</th><th scope="col">Samples</th><th scope="col">Timeouts</th><th scope="col">p95</th><th scope="col">Last seen</th></tr></thead><tbody>{view.statuses.map(r => <tr key={r.id}><th scope="row"><span className="route-id">{r.id}</span>{r.name}</th><td><span className={`status ${r.health.toLowerCase()}`}>{r.health}</span></td><td>{r.count}</td><td>{pct(r.timeoutRate)}</td><td>{latency(r.p95)}</td><td>{age(r.age)}</td></tr>)}</tbody></table></div>
    </section>
    <footer>Replay integrity: {data.events.length.toLocaleString('en-US')} unique samples · {data.duplicates} duplicate deliveries removed. No real transit-system data.</footer>
  </main>
}

function App() {
  const [data, setData] = useState<Dataset | null>(null)
  const [error, setError] = useState(false)
  const [attempt, retry] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    load(controller.signal).then(value => { if (!controller.signal.aborted) setData(value) })
      .catch(() => { if (!controller.signal.aborted) setError(true) })
    return () => controller.abort()
  },[attempt])
  return <><div className="bar"><div className="wrap bar-inner"><div className="brand"><svg aria-hidden="true" viewBox="0 0 40 40"><path d="M6 21h8l4-10 6 17 4-7h6" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"/></svg>Mobility Pulse</div><div className="edition">OPERATIONS / REPLAY 01</div></div></div>
    {data ? <Dashboard data={data}/> : <main className="wrap loading">{error ? <><h1>Could not load the replay.</h1><p role="alert">Check that telemetry.json is available, then retry.</p><button onClick={() => { setError(false); retry(n => n+1) }}>Retry</button></> : <p role="status">Loading the synthetic replay…</p>}</main>}</>
}

createRoot(document.getElementById('root')!).render(<StrictMode><App/></StrictMode>)
