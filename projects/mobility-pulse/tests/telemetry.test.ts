import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {normalize,p95,report,summarize} from '../src/telemetry.ts'

const fixture = () => JSON.parse(readFileSync(new URL('../public/telemetry.json', import.meta.url),'utf8'))
const anchor = '2026-11-30T16:00:00.000Z'
const payload = (events: unknown[]) => ({ schema:1,dataset:'synthetic',anchor,routes:[{id:'D01',name:'Loop'}],events })
const e = (id: string, at = anchor, latency = 80, outcome: 'ok'|'timeout' = 'ok') =>
  ({id, at, latency, outcome, route:'D01'})

test('normalization sorts out-of-order events, removes exact retries', () => {
  const a = e('a'), b = e('b','2026-11-30T15:58:00.000Z')
  const data = normalize(payload([a,b,a]))
  assert.deepEqual(data.events.map(x => x.id),['b','a'])
  assert.equal(data.duplicates,1)
})
test('same ID with conflicting values is rejected, not won by input order', () => {
  assert.throws(() => normalize(payload([e('a'),e('a',anchor,1)])), /Conflicting event IDs/)
})
test('rejects invalid metadata, timestamps, routes and latency', () => {
  assert.throws(() => normalize({...payload([]),schema:undefined}), /Unsupported/)
  assert.throws(() => normalize({...payload([]),anchor:'2026-11-31T16:00:00.000Z'}), /Invalid replay timestamp/)
  assert.throws(() => normalize(payload([e('a','2026-11-30T16:00:00.001Z')])), /Invalid sample timestamp/)
  assert.throws(() => normalize(payload([{...e('a'),route:'D99'}])), /Invalid telemetry/)
  assert.throws(() => normalize(payload([e('a',anchor,-7)])), /Invalid telemetry/)
})
test('empty and all-timeout data do not report a zero or made-up p95', () => {
  assert.deepEqual(summarize([]),{count:0,timeouts:0,timeoutRate:null,p95:null})
  assert.equal(summarize(normalize(payload([e('a',anchor,800,'timeout')])).events).p95,null)
})
test('p95 uses nearest rank without changing the input order', () => {
  const values = Array.from({length:20},(_,i) => 20-i)
  assert.equal(p95(values),19)
  assert.equal(values[0],20)
})
test('status boundaries, precedence and exact window edges', () => {
  assert.equal(report(normalize(payload([e('1','2026-11-30T15:58:00.000Z',240)])),15).statuses[0].health,'Degraded')
  assert.equal(report(normalize(payload([e('1','2026-11-30T15:57:59.999Z',240)])),15).statuses[0].health,'Offline')
  const scoped = report(normalize(payload([e('out','2026-11-30T15:44:59.999Z'),e('in','2026-11-30T15:45:00.000Z'),e('last')])),15)
  assert.equal(scoped.summary.count,2)
  assert.equal(scoped.trend[0].count,1)
  assert.equal(scoped.trend.at(-1)?.count,1)
  const rate = report(normalize(payload(Array.from({length:20},(_,i) => e(String(i),anchor,80,i === 0 ? 'timeout' : 'ok')))),15)
  assert.equal(rate.statuses[0].health,'Degraded')
  assert.equal(rate.statuses[0].timeoutRate,0.05)
})
test('seeded fixture retains the intended route incidents and filter semantics', () => {
  const data = normalize(fixture())
  const recent = report(data,15)
  assert.equal(data.events.length,581)
  assert.equal(data.duplicates,3)
  assert.equal(recent.statuses.find(r => r.id === 'D02')?.health,'Degraded')
  assert.equal(recent.statuses.find(r => r.id === 'D04')?.health,'Offline')
  assert.deepEqual(report(data,30,'D05').statuses.map(s => s.id),['D05'])
  assert.equal(report(data,30,'D05').summary.count,60)
  assert.ok(report(data,60).summary.count > recent.summary.count)
})
