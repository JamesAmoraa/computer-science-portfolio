// Tests only this project's bundled, localhost app. Requires Chromium.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { setTimeout as sleep } from 'node:timers/promises'

const root = new URL('../dist/', import.meta.url)
const MIME = { html:'text/html', js:'text/javascript', css:'text/css', json:'application/json' }
const profile = await mkdtemp(join(tmpdir(),'mobility-smoke-'))
let rejectReplay = true
const server = createServer(async (req, res) => {
  const path = (req.url ?? '').split('?')[0]
  if (!/^\/replay\/(?:[a-zA-Z0-9_.-]+|assets\/[a-zA-Z0-9_.-]+)?$/.test(path)) return res.writeHead(404).end()
  const filename = path.slice('/replay/'.length) || 'index.html'
  if (filename === '.' || filename === '..') return res.writeHead(404).end()
  if (rejectReplay && filename === 'telemetry.json') return res.writeHead(503).end()
  try { res.writeHead(200, {'Content-Type':MIME[filename.split('.').at(-1)] ?? 'application/octet-stream','Cache-Control':'no-store'}).end(await readFile(new URL(filename, root))) }
  catch { res.end() }
})
server.listen(0, '127.0.0.1')
await once(server,'listening')

const browser = spawn(process.env.CHROMIUM ?? 'chromium', [
  '--headless','--disable-gpu','--no-first-run','--no-default-browser-check',
  '--remote-debugging-port=0', '--no-proxy-server',
  '--user-data-dir=' + profile,
  ...(process.env.CHROMIUM_NO_SANDBOX === '1' ? ['--no-sandbox'] : []),
  'about:blank',
], {stdio:'ignore'})
browser.on('error', () => {})
let socket
try {
  async function awaitValue(fn) {
    for(let i=0;i<100;i++) {
      try {const value=await fn(); if(value) return value} catch {}
      await sleep(100)
    }
    throw new Error('Timed out waiting for browser or dashboard state.')
  }
  const port = await awaitValue(async () => (await readFile(join(profile,'DevToolsActivePort'),'utf8')).split('\n')[0])
  const tabs = await fetch('http://127.0.0.1:' + port + '/json/list').then(r => r.json())
  socket = new WebSocket(tabs.find(t => t.type === 'page').webSocketDebuggerUrl)
  await Promise.race([once(socket,'open'),sleep(5000).then(() => {throw new Error('Browser socket did not open.')})])
  let id = 0
  const pending = new Map()
  const exceptions = []
  socket.addEventListener('message', event => {
    const message = JSON.parse(event.data)
    if (message.method === 'Runtime.exceptionThrown') exceptions.push(message.params.exceptionDetails.text)
    const resolve = pending.get(message.id)
    if (resolve) {pending.delete(message.id); resolve(message)}
  })
  async function cdp(method, params = {}) {
    const request = ++id
    let timer
    try {
      const reply = await Promise.race([new Promise(resolve => {
        pending.set(request,resolve)
        socket.send(JSON.stringify({id:request,method,params}))
      }),new Promise((_,reject) => {timer=setTimeout(()=>reject(new Error(method+' timed out.')),5000)})])
      if (reply.error) throw new Error(reply.error.message)
      return reply.result
    } finally {clearTimeout(timer);pending.delete(request)}
  }
  async function evaluate(expression) {
    const result = await cdp('Runtime.evaluate',{expression,returnByValue:true})
    if(result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description ?? result.exceptionDetails.text)
    return result.result.value
  }
  async function viewport(width,height) {
    await cdp('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false})
  }
  const host = 'http://127.0.0.1:' + server.address().port + '/replay/'
  await cdp('Page.enable')
  await cdp('Runtime.enable')
  await viewport(1440,1320)
  await cdp('Page.navigate',{url:host})
  await awaitValue(() => evaluate("document.querySelector('[role=alert]')?.textContent"))
  rejectReplay = false
  await evaluate("document.querySelector('main button').click()")
  await awaitValue(() => evaluate("document.querySelector('h1')?.textContent==='Network overview.'"))
  assert.equal(await evaluate("document.querySelectorAll('.routes tbody tr').length"),5)
  assert.equal(await evaluate("document.querySelectorAll('.incident').length"),2)
  if (process.env.DASHBOARD_SCREENSHOT) {
    const image = await cdp('Page.captureScreenshot',{format:'png'})
    await writeFile(process.env.DASHBOARD_SCREENSHOT,Buffer.from(image.data,'base64'))
  }
  await evaluate("[...document.querySelectorAll('.inspect')].find(b=>b.textContent.includes('Arts District')).click()")
  assert.equal(await awaitValue(() => evaluate("document.querySelector('#route').value==='D02'")),true)
  assert.equal(await evaluate("document.querySelectorAll('.routes tbody tr').length"),1)
  assert.equal(await evaluate("document.activeElement.id"),"route")
  await evaluate("[...document.querySelectorAll('.range button')].find(b=>b.textContent==='60 min').click()")
  await awaitValue(() => evaluate("document.querySelector('.range [aria-pressed=true]').textContent==='60 min'"))
  await evaluate("document.querySelector('details summary').click()")
  assert.equal(await evaluate("document.querySelectorAll('details[open] tbody tr').length"),12)
  await viewport(390,844)
  assert.equal(await evaluate("document.documentElement.scrollWidth <= innerWidth"),true)
  assert.deepEqual(exceptions,[])
  console.log('Chromium smoke passed: subpath, error/retry, baseline incidents, route drilldown, time range, chart table, 390px layout; no uncaught UI errors.')
} finally {
  socket?.close()
  const closed = browser.exitCode === null && browser.pid ? once(browser,'exit').catch(()=>{}) : Promise.resolve()
  if (browser.exitCode === null) browser.kill()
  await Promise.race([closed,sleep(2000)])
  server.close()
  await rm(profile,{recursive:true,force:true,maxRetries:3})
}
