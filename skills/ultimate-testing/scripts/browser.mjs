#!/usr/bin/env node
// Drives a real browser through a flow and records every painted frame, API call, console error and leak signal.
//   browser.mjs flow.json --out DIR              one recorded run, then runs without recording for the timings
//   browser.mjs flow.json --out DIR --phone      phone size, real touch, slow processor and network
//   browser.mjs flow.json --out DIR --slow 3g      only a slow network: 4g or 3g
//   browser.mjs flow.json --out DIR --repeat 15  leak test: repeat, collect garbage, compare, name what holds the memory
//   browser.mjs --url URL --explore 60 --seed 1 --out DIR   seeded random clicking, local targets only
// Inside `ut exec` the numbers are saved as metrics, named after the flow file or --name.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import os from 'node:os';
import { execFileSync, spawnSync } from 'node:child_process';
import { parseArgs } from 'node:util';
import { launch, driver, reply, local, ut } from './lib.mjs';
import { listen, cls, median, DEV } from './page.mjs';
const { values: o, positionals } = parseArgs({ allowPositionals: true, options: {
  out: { type: 'string' }, url: { type: 'string' }, repeat: { type: 'string' }, explore: { type: 'string' }, seed: { type: 'string', default: '1' }, name: { type: 'string' },
  phone: { type: 'boolean', default: false }, slow: { type: 'string' }, times: { type: 'string', default: '3' }, // --times 0 for a flow that can only run once
  viewport: { type: 'string', default: '1280x800' }, project: { type: 'string', default: process.env.UT_ROOT || process.cwd() },
  'allow-host': { type: 'string' }, storage: { type: 'string' }, axe: { type: 'boolean', default: false }, headed: { type: 'boolean', default: false } } });
const flow = positionals[0] ? JSON.parse(fs.readFileSync(positionals[0], 'utf8')) : { url: o.url }; flow.steps ||= [];
const base = o.url || flow.url;
if (!base) { console.error('need a flow file or --url'); process.exit(2); }
if (!local(base) && o['allow-host'] !== new URL(base).hostname) { console.error('refused: not a local target. Get the user\'s OK, then pass --allow-host'); process.exit(2); }
const out = path.resolve(o.out || path.join(process.env.UT_RAW || os.tmpdir(), 'browser-' + Date.now()));
fs.mkdirSync(path.join(out, 'frames'), { recursive: true });

const flags = { headless: !o.headed, args: ['--enable-precise-memory-info'] }, times = +(o.times ?? (local(base) ? 3 : 0)); // on someone else's server, once is enough unless asked
const { browser, devices } = await launch(o.project, flags);
const [width, height] = o.viewport.split('x').map(Number);
/** A fresh, empty browser profile with the probe in it. */
async function visit(b, { react = false } = {}) {
  const ctx = await b.newContext({ ...(o.phone ? devices['Pixel 7'] : { viewport: { width, height } }), storageState: o.storage }), page = await ctx.newPage(), { got, cdp } = await listen(page, ctx, { react });
  page.on('dialog', (d) => reply(page, d));
  const d = driver(page, ctx, base, { touch: o.phone, allow: o['allow-host'] });
  if (o.phone) await cdp.send('Emulation.setCPUThrottlingRate', { rate: 4 }); // what Lighthouse uses for a phone
  if (o.slow || o.phone) await d.act({ slow: o.slow || '4g' });
  return { ctx, page, got, cdp, ...d };
}
const { page, got, cdp, act, settle } = await visit(browser, { react: true });
await cdp.send('Performance.enable'); await cdp.send('HeapProfiler.enable');

let step = 'load', action = 'load'; const marks = [[0, 'load']], seenUrls = [], calls = [], sent = new Map(), problems = [], asked = [], files = [], frames = [], t0 = Date.now(); let last = '';
const at = () => Date.now() - t0;
page.on('request', (r) => { seenUrls.push(r.url()); if (['xhr', 'fetch'].includes(r.resourceType())) { const c = { step, action, at: at(), method: r.method(), url: r.url(), body: r.postData() ? crypto.createHash('sha1').update(r.postData()).digest('hex').slice(0, 8) : '' }; calls.push(c); sent.set(r, c); } });
page.on('requestfinished', (r) => { const c = sent.get(r); if (!c) return; r.sizes().then((z) => { c.kb = Math.round(z.responseBodySize / 102.4) / 10; }).catch(() => {}); });
page.on('response', (r) => { const c = sent.get(r.request()); if (c) c.end = at(); if (r.status() >= 400) problems.push({ step, type: 'http ' + r.status(), text: r.url() }); });
page.on('console', (m) => { if (m.type() === 'error') problems.push({ step, type: 'console', text: m.text().slice(0, 300) }); });
page.on('pageerror', (e) => problems.push({ step, type: 'exception', text: String(e).slice(0, 300) }));
page.on('download', (d) => { const f = { step, name: d.suggestedFilename() }; files.push(f); d.failure().then((e) => { if (e) f.failed = e; }).catch(() => {}); });
page.on('dialog', (d) => asked.push({ step, type: d.type(), text: d.message().slice(0, 300), answer: d.type() === 'alert' ? 'OK' : page.utAnswer ?? 'cancelled, since the step gives no "answer"' }));
const leakMode = !!o.repeat, res = { url: base, ok: true };
cdp.on('Page.screencastFrame', (f) => { // Chrome sends one frame per paint, so in-between states are kept
  cdp.send('Page.screencastFrameAck', { sessionId: f.sessionId }).catch(() => {});
  const h = crypto.createHash('sha1').update(f.data).digest('hex'); if (h === last) return; last = h;
  const name = String(frames.length).padStart(5, '0') + '.jpg'; fs.writeFileSync(path.join(out, 'frames', name), Buffer.from(f.data, 'base64')); const ms = Math.round(f.metadata.timestamp * 1000 - t0); frames.push({ file: name, at: ms, step: marks.findLast(([t]) => t <= ms)?.[1] || 'load' });
});
const cast = (on) => cdp.send(on ? 'Page.startScreencast' : 'Page.stopScreencast', on ? { format: 'jpeg', quality: 55, maxWidth: 1000, everyNthFrame: 1 } : {});
async function runFlow() { for (const [i, s] of flow.steps.entries()) { step = nameOf(s, i); if (!s.expect && !s.wait) action = step; marks.push([at(), step]); await act(s); await settle(); } }
const nameOf = (s, i) => s.name || `${i + 1}:${Object.keys(s)[0]}`;
/** Turn what one run sent into numbers. runMarks: [[clock ms, step]] */
function digest(list, runMarks) {
  const docs = new Map(), taps = new Map(), slow = [], tasks = [], soft = [], paints = [], stepAt = (g) => runMarks.findLast(([t]) => t <= g.origin + g.s + 5)?.[1] || 'load';
  for (const g of list) {
    const d = docs.get(g.origin) || docs.set(g.origin, { url: g.url, shifts: [] }).get(g.origin);
    if (g.t === 'nav') { d.url = g.url; d.ttfb = g.ttfb; } else if (g.t === 'fcp' || g.t === 'lcp') d[g.t] = g.v; else if (g.t === 'shift') d.shifts.push([g.s, g.v]);
    else if (g.t === 'tap') { const k = g.origin + '/' + g.id, old = taps.get(k); if (!old || g.v > old.ms) taps.set(k, { step: stepAt(g), ms: g.v }); }
    else if (g.t === 'task') tasks.push(g.v); else if (g.t === 'frame') slow.push({ step: stepAt(g), ms: g.v, blocked_ms: g.blocked, scripts: g.scripts }); else if (g.t === 'soft') soft.push({ ...g, step: stepAt(g) }); else if (g.t === 'softpaint') paints.push(g);
  }
  const round = (v) => (v == null ? null : Math.round(v)), pages = [...docs.values()].map((d) => ({ url: d.url, ttfb_ms: round(d.ttfb), fcp_ms: round(d.fcp), lcp_ms: round(d.lcp), cls: cls(d.shifts) })), worst = (k) => { const v = pages.map((p) => p[k]).filter((x) => x != null); return v.length ? Math.max(...v) : null; }, steps = {};
  for (const t of taps.values()) steps[t.step] = Math.max(steps[t.step] || 0, t.ms);
  const pressed = flow.steps.some((s) => s.click || s.press || s.fill);
  return { ttfb_ms: worst('ttfb_ms'), fcp_ms: worst('fcp_ms'), lcp_ms: worst('lcp_ms'), cls: worst('cls'), worst_interaction_ms: taps.size ? Math.max(...[...taps.values()].map((t) => t.ms)) : pressed ? 16 : null, // Chrome lists nothing under 16 ms
    blocked_ms: slow.reduce((n, f) => n + f.blocked_ms, 0), long_tasks_ms: tasks, interaction_ms_by_step: steps, pages, slow_frames: slow.sort((a, b) => b.blocked_ms - a.blocked_ms || b.ms - a.ms).slice(0, 5),
    soft_navigations: list.some((g) => g.can?.includes('soft-navigation')) ? soft.map((s) => ({ to: s.to, step: s.step, first_paint_ms: round(s.v), lcp_ms: round(Math.max(s.v, ...paints.filter((p) => p.origin === s.origin && p.id === s.id && p.s === s.s).map((p) => p.v))) })) : 'not measured: needs Chrome 151 or newer' };
}
/** Play the flow again with nothing recording. */
async function replay(b, end = async () => {}) {
  const v = await visit(b), own = [[Date.now(), 'load']]; let now = 'load';
  try { await v.page.goto(base); await v.settle(); await v.page.waitForTimeout(500);
    for (const [i, s] of flow.steps.entries()) { now = nameOf(s, i); own.push([Date.now(), now]); await v.act(s); await v.settle(); }
    await v.page.waitForTimeout(1000); return await end(v) || digest(v.got, own); // late shifts and paints
  } catch (e) { throw new Error(`the flow worked once but failed on a repeat at "${now}": ${String(e.message).split('\n')[0]}. Reset the data it uses, or pass --times 0`); } finally { await v.ctx.close(); }
}
async function trace(root, categories) {
  const list = [], add = (e) => list.push(...e.value), done = new Promise((r) => root.once('Tracing.tracingComplete', r)); root.on('Tracing.dataCollected', add);
  await root.send('Tracing.start', { transferMode: 'ReportEvents', traceConfig: { includedCategories: categories, excludedCategories: ['*'], memoryDumpConfig: {} } });
  return async () => { await root.send('Tracing.end'); await done; root.off('Tracing.dataCollected', add); return list; };
}
/** Memory and garbage collection of one run, in a browser of its own so earlier runs do not count. */
async function memory() {
  const { browser: b } = await launch(o.project, flags), mb = (v) => +(v / 1048576).toFixed(1);
  try {
    const root = await b.newBrowserCDPSession(), stop = await trace(root, ['v8']), began = Date.now();
    return await replay(b, async (v) => {
      const seconds = (Date.now() - began) / 1000, events = await stop(), stopDump = await trace(root, ['disabled-by-default-memory-infra']);
      await root.send('Tracing.requestMemoryDump', { levelOfDetail: 'light' });
      const size = {}; for (const e of await stopDump()) if (e.ph === 'v') { const d = e.args.dumps, p = size[e.pid] ||= {}, hex = (x) => parseInt(x, 16); if (d.process_totals?.private_footprint_bytes) p.all = hex(d.process_totals.private_footprint_bytes); for (const k of ['v8', 'blink_gc']) if (d.allocators?.[k]?.attrs?.size) p[k] = hex(d.allocators[k].attrs.size.value); }
      const procs = (await root.send('SystemInfo.getProcessInfo')).processInfo, mine = procs.filter((p) => p.type === 'renderer' && size[p.id]?.all).sort((x, y) => size[y.id].all - size[x.id].all)[0]; if (!mine) throw new Error('Chrome gave no memory numbers');
      const gc = events.filter((e) => e.pid === mine.id && e.ph === 'X' && /^(Minor|Major)GC$/.test(e.name)).map((e) => e.dur / 1000), sum = gc.reduce((n, x) => n + x, 0);
      let rss = null; try { rss = +(execFileSync('ps', ['-o', 'rss=', '-p', String(mine.id)], { encoding: 'utf8' }) / 1024).toFixed(1); } catch {}
      await v.cdp.send('Performance.enable'); await v.cdp.send('HeapProfiler.enable'); await v.cdp.send('HeapProfiler.collectGarbage'); await v.cdp.send('DOM.enable');
      const m = Object.fromEntries((await v.cdp.send('Performance.getMetrics')).metrics.map((k) => [k.name, k.value])), detached = await v.cdp.send('DOM.getDetachedDomNodes').then((r) => r.detachedNodes.length, () => 'not measured: this Chrome is too old');
      return { page_mb: mb(size[mine.id].all), page_rss_mb: rss, whole_browser_mb: mb(procs.reduce((n, p) => n + (size[p.id]?.all || 0), 0)), v8_mb: mb(size[mine.id].v8), dom_mb: mb(size[mine.id].blink_gc), js_heap_after_gc_mb: mb(m.JSHeapUsedSize), dom_nodes: m.Nodes, detached_parts: detached, listeners: m.JSEventListeners,
        gc: { count: gc.length, total_ms: +sum.toFixed(2), longest_ms: +Math.max(0, ...gc).toFixed(2), seconds: +seconds.toFixed(1) } };
    });
  } finally { await b.close(); }
}
/** Three heap pictures around more repeats, then memlab says which path keeps the objects alive. */
async function holder() {
  const file = (n) => path.join(out, n + '.heapsnapshot'), names = ['baseline', 'target', 'final'], snap = async (n) => { const f = fs.openSync(file(n), 'w'), add = (e) => fs.writeSync(f, e.chunk); cdp.on('HeapProfiler.addHeapSnapshotChunk', add); await cdp.send('HeapProfiler.takeHeapSnapshot', { reportProgress: false }); cdp.off('HeapProfiler.addHeapSnapshotChunk', add); fs.closeSync(f); };
  try {
    for (const n of names) { if (n !== 'baseline') for (let i = 0; i < 3; i++) await runFlow(); await cdp.send('HeapProfiler.collectGarbage'); await snap(n); }
    fs.writeFileSync(file('filter') + '.cjs', 'module.exports = { leakFilter: (n) => n.retainedSize > 5000 };');
    for (const extra of [[], ['--leak-filter', file('filter') + '.cjs']]) { // removed page parts first, then anything that holds over 5 KB
      const r = spawnSync('python3', [path.join(import.meta.dirname, 'ut.py'), 'tool', 'memlab', '--', 'find-leaks', ...names.flatMap((n) => ['--' + n, file(n)]), '--work-dir', path.join(out, 'memlab'), ...extra], { encoding: 'utf8', timeout: 200000, stdio: ['ignore', 'pipe', 'pipe'], maxBuffer: 1e8 });
      const text = (r.stdout + '\n' + r.stderr).replace(/\x1b\[[0-9;]*[A-Za-z]/g, ''); if (r.error || r.status) throw new Error(r.error?.message || text.trim().split('\n').at(-1)); // the paths come on stderr
      const found = text.split(/--Similar leaks in this run: /).slice(1, 4).map((t) => ({ objects: parseInt(t), held: t.match(/Retained size of leaked objects: ([\d.]+\w+)/)?.[1], path: t.split('\n').slice(2).filter((l) => /^\s*(\[|--)/.test(l)).slice(0, 9).map((l) => l.replace(/\s*@\d+|\[[\d.]+(KB|MB|bytes| bytes)\]/g, '').replace(/\s+/g, ' ').trim()) }));
      if (found.length) return found;
    }
    return 'memlab found no holder';
  } catch (e) { return 'not found: ' + e.message.slice(0, 200); } finally { for (const n of [...names, 'filter']) for (const end of ['', '.cjs']) fs.rmSync(file(n) + end, { force: true }); fs.rmSync(path.join(out, 'memlab'), { recursive: true, force: true }); } // heap pictures hold the page's data
}
/** React components that ran, per step. "unneeded" ran with the same props, state and context as before. */
function react(list, runMarks) {
  const found = list.find((g) => g.t === 'react'); if (!found) return 'not measured: this page does not use React';
  const steps = {}, parts = {}; let renders = 0, unneeded = 0;
  for (const g of list.filter((x) => x.t === 'commit')) { const k = runMarks.findLast(([t]) => t <= g.origin + g.s + 5)?.[1] || 'load', s = steps[k] ||= { updates: 0, renders: 0, unneeded: 0 }; s.updates++; s.renders += g.n; s.unneeded += g.waste; renders += g.n; unneeded += g.waste; for (const [n, [r, w]] of g.names) { const p = parts[n] ||= { component: n, renders: 0, unneeded: 0 }; p.renders += r; p.unneeded += w; } }
  return { version: found.version, build: found.dev ? 'development' : 'production', renders, unneeded, steps, worst: Object.values(parts).filter((p) => p.unneeded).sort((a, b) => b.unneeded - a.unneeded).slice(0, 8), ...(!found.dev && { note: 'production builds shorten component names' }) };
}
try {
  if (!leakMode) await cast(true);
  await page.goto(base); await settle();
  if (o.explore) {
    let x = +o.seed >>> 0; const rnd = () => ((x = (Math.imul(x, 1664525) + 1013904223) >>> 0) / 2 ** 32);
    const skip = /delete|remove|pay|buy|purchase|send|publish|log ?out|sign ?out|unsubscribe|transfer/i, seen = new Map(), trail = [];
    for (let i = 0; i < +o.explore; i++) {
      if (new URL(page.url()).origin !== new URL(base).origin) { await page.goto(base); await settle(); }
      if (local(base) && !local(page.url()) && o['allow-host'] !== new URL(page.url()).hostname) { problems.push({ step, type: 'left the app', text: `the app sends the browser to ${new URL(page.url()).host}, which is not this computer. Nothing was pressed there` }); break; }
      const els = await page.locator('button:visible, a[href]:visible, input:visible, select:visible, textarea:visible, [role=button]:visible, [role=tab]:visible').all();
      if (!els.length) { problems.push({ step, type: 'dead end', text: page.url() + ' has nothing to interact with' }); await page.goto(base); continue; }
      const el = els[Math.floor(rnd() * els.length)];
      const info = await el.evaluate((e) => ({ tag: e.tagName, type: e.type, name: (e.innerText || e.getAttribute('aria-label') || e.name || e.placeholder || '').trim().slice(0, 40) })).catch(() => null);
      if (!info || skip.test(info.name)) continue;
      step = `${i}:${info.tag.toLowerCase()} ${info.name}`; trail.push(step); marks.push([at(), step]);
      const text = ['', 'a', 'José 王小明 👩‍👩‍👧‍👦', '-1', '0', '9'.repeat(30), '<b>x</b>', "O'Brien", ' '.repeat(5)];
      try { if (info.tag === 'TEXTAREA' || info.tag === 'INPUT' && !/^(button|submit|checkbox|radio|file|range|color|date.*|time)$/.test(info.type)) await el.fill(text[Math.floor(rnd() * text.length)], { timeout: 1000 });
        else if (info.tag === 'SELECT') await el.selectOption({ index: 0 }, { timeout: 1000 }); else await el.click({ timeout: 1000 }); } catch {}
      await page.waitForTimeout(30);
      const fp = await page.evaluate(() => location.pathname + '|' + [...document.querySelectorAll('h1,h2,button,input,dialog,[role=alert]')].filter((e) => e.offsetParent).map((e) => e.tagName + (e.innerText || '')).join('|')).catch(() => '');
      if (!seen.has(fp)) seen.set(fp, step);
    }
    res.explore = { seed: +o.seed, actions: trail.length, distinct_states: seen.size, trail };
  } else if (leakMode) {
    const pts = []; await runFlow();
    for (let i = 0; i <= +o.repeat; i++) {
      if (i) await runFlow();
      await cdp.send('HeapProfiler.collectGarbage');
      const m = Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.map((k) => [k.name, k.value]));
      pts.push({ heap_mb: +(m.JSHeapUsedSize / 1048576).toFixed(3), dom_nodes: m.Nodes, listeners: m.JSEventListeners });
    }
    const grow = (k) => { const v = pts.slice(Math.floor(pts.length / 3)).map((p) => p[k]), up = v.slice(1).filter((x, i) => x > v[i]).length; return { first: v[0], last: v.at(-1), per_loop: +((v.at(-1) - v[0]) / (v.length - 1)).toFixed(3), verdict: up >= (v.length - 1) * 0.7 && (k !== 'heap_mb' || v.at(-1) - v[0] > 0.2) ? 'growing' : 'stable' }; };
    res.leak = { loops: +o.repeat, heap_mb: grow('heap_mb'), dom_nodes: grow('dom_nodes'), listeners: grow('listeners') };
    if (Object.values(res.leak).some((k) => k.verdict === 'growing')) res.leak.held_by = await holder();
  } else await runFlow();
  if (o.axe) { await page.addScriptTag({ path: path.join(ut('axe-core'), 'axe.min.js') });
    res.accessibility = (await page.evaluate(() => axe.run())).violations.map((v) => ({ rule: v.id, impact: v.impact, count: v.nodes.length, first: v.nodes[0].target.join(' '), help: v.help })); }
} catch (e) { res.ok = false; res.failed_step = step; res.error = String(e.message).split('\n')[0]; }
if (!leakMode) await cast(false).catch(() => {});
const wall = marks.map(([t, n]) => [t + t0, n]), dev = got.some((g) => g.t === 'react' && g.dev) || seenUrls.some((x) => DEV.some(([r]) => r.test(x)));
res.react = react(got, wall);
await page.screenshot({ path: path.join(out, 'final.png'), fullPage: true }).catch(() => {});
/** Per action (a step that only waits is not one): how many calls, how much came back, and the most calls of which each began only after another was answered. */
const byStep = {}; for (const c of calls) { const s = byStep[c.action] ||= { calls: 0, in_a_row: 0, kb: 0, list: [] }; c.nth = 1 + Math.max(0, ...s.list.filter((x) => x.end <= c.at).map((x) => x.nth)); s.list.push(c); s.calls++; s.kb = Math.round((s.kb + (c.kb || 0)) * 10) / 10; s.in_a_row = Math.max(s.in_a_row, c.nth); }
for (const s of Object.values(byStep)) delete s.list;
const dup = {}; for (const c of calls) { const k = `${c.action} | ${c.method} ${c.url} ${c.body}`; dup[k] = (dup[k] || 0) + 1; }
Object.assign(res, { api_calls: calls.length, ...(calls.length && { calls_by_step: byStep }), ...(asked.length && { popups: asked.slice(0, 20) }), ...(files.length && { downloads: files.slice(0, 20) }), repeated_calls_in_one_step: Object.fromEntries(Object.entries(dup).filter(([, n]) => n > 1)), problems: [...new Map(problems.map((p) => [p.type + p.text, p])).values()].slice(0, 40), frames: frames.length, out });
if (frames.length) { // one picture of up to 24 states, so an agent reads one image
  const pick = [...new Set(Array.from({ length: 24 }, (_, i) => Math.round(i * (frames.length - 1) / 23)))].map((i) => frames[i]);
  const esc = (s) => s.replace(/[<&]/g, (c) => ({ '<': '&lt;', '&': '&amp;' })[c]);
  const html = `<body style="margin:8px;display:grid;grid-template-columns:repeat(4,1fr);gap:8px;align-content:start;font:12px sans-serif">` + pick.map((f) => `<div><img style="width:100%;border:1px solid #999" src="data:image/jpeg;base64,${fs.readFileSync(path.join(out, 'frames', f.file)).toString('base64')}"><br>${f.file} ${f.at}ms ${esc(f.step)}</div>`).join('');
  const sheet = await browser.newPage({ viewport: { width: 1600, height: 300 } }); await sheet.setContent(html); await sheet.screenshot({ path: path.join(out, 'contact-sheet.png'), fullPage: true });
}
const numbers = [], add = (kind, value, unit, better = 'lower') => { if (Number.isFinite(value)) numbers.push([kind, value, unit, better]); };
if (res.ok && !o.explore && !leakMode && times > 0) {
  try {
    const runs = []; for (let i = 0; i < times; i++) runs.push(await replay(browser));
    const keys = ['ttfb_ms', 'fcp_ms', 'lcp_ms', 'cls', 'worst_interaction_ms', 'blocked_ms'], mid = Object.fromEntries(keys.map((k) => [k, median(runs.map((r) => r[k] ?? NaN))]));
    res.vitals = { from: `middle of ${times} runs with nothing recording`, ...[...runs].sort((a, b) => Math.abs(a.lcp_ms - mid.lcp_ms) - Math.abs(b.lcp_ms - mid.lcp_ms))[0], ...mid, spread: Object.fromEntries(keys.map((k) => [k, runs.map((r) => r[k])])) };
    for (const f of res.vitals.slow_frames) for (const c of f.scripts) c.at = await place(c);
    if (dev) res.vitals.from += '. DEVELOPMENT BUILD: these times do not count and were not saved'; else for (const [k, m, unit] of [['ttfb', 'ttfb_ms', 'ms'], ['fcp', 'fcp_ms', 'ms'], ['lcp', 'lcp_ms', 'ms'], ['cls', 'cls', 'count'], ['inp', 'worst_interaction_ms', 'ms'], ['blocked', 'blocked_ms', 'ms']]) add(k, mid[m], unit);
    res.memory = await memory();
    if (!dev) { const m = res.memory; for (const [k, v, unit] of [['page_memory', m.page_mb, 'MB'], ['browser_memory', m.whole_browser_mb, 'MB'], ['js_heap', m.js_heap_after_gc_mb, 'MB'], ['dom_nodes', m.dom_nodes, 'count'], ['detached_nodes', m.detached_parts, 'count'], ['listeners', m.listeners, 'count']]) add(k, v, unit); res.gc = m.gc; }
  } catch (e) { res[res.vitals ? 'memory' : 'vitals'] = 'not measured: ' + e.message; }
} else res.vitals = { from: 'the same run as everything else here, so not saved as metrics', ...digest(got, wall) };
if (leakMode && res.leak) { add('heap_per_loop', res.leak.heap_mb.per_loop, 'MB'); add('nodes_per_loop', res.leak.dom_nodes.per_loop, 'count'); add('listeners_per_loop', res.leak.listeners.per_loop, 'count'); }
if (res.ok && !o.explore && !leakMode && res.react.build) { add('renders', res.react.renders, 'count'); add('unneeded_renders', res.react.unneeded, 'count'); }
/** file:line:column of a slow script, from Chrome's character position */
async function place(c) {
  if (!c.src || c.char < 0) return c.by; const p = await browser.newPage();
  try { const lines = (await (await p.request.get(c.src)).text()).slice(0, c.char).split('\n'); return `${new URL(c.src).pathname}:${lines.length}:${lines.at(-1).length + 1}`; } catch { return c.src; } finally { await p.close(); }
}
fs.writeFileSync(path.join(out, 'frames.json'), JSON.stringify(frames)); fs.writeFileSync(path.join(out, 'calls.json'), JSON.stringify(calls, null, 1));
await browser.close();
const save = path.join(out, 'result.json'), write = () => fs.writeFileSync(save, JSON.stringify(res, null, 2));
Object.assign(res, { name: (o.name || (positionals[0] ? path.parse(positionals[0]).name : 'page')) + '-flow' + (o.phone ? '-phone' : '') + (o.slow ? '-slow-' + o.slow : ''), numbers }); write();
if (process.env.UT_RUN && numbers.length) { // inside `ut exec`: keep the numbers for before and after
  try { res.saved = execFileSync('python3', [path.join(import.meta.dirname, 'ut.py'), '--run', process.env.UT_RUN, 'page', '--save', save], { encoding: 'utf8', cwd: process.env.UT_ROOT }).trim(); } catch (e) { res.saved = 'NOT SAVED: ' + String(e.stderr || e.message).trim().slice(-300); }
}
delete res.numbers; delete res.gc; write(); console.log(JSON.stringify(res, null, 2)); process.exit(res.ok ? 0 : 1);
