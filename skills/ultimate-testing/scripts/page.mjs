// Shared page probes for browser.mjs, and the Lighthouse runner behind `ut page`.
//   page.mjs run CONFIG.json      measure pages, write CONFIG.out
//   page.mjs serve DIR PORT       small static server for built files
import fs from 'node:fs'; import http from 'node:http'; import net from 'node:net'; import path from 'node:path'; import zlib from 'node:zlib'; import { pathToFileURL } from 'node:url';
import { launch, local } from './lib.mjs';

export const median = (v) => { const s = v.filter(Number.isFinite).sort((a, b) => a - b), m = s.length >> 1; return s.length ? s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2 : null; };
export const SLOW = { cpu: 4, latency: 150, down: 1.6e6 / 8, up: 750e3 / 8 }; // what Lighthouse uses for a phone on slow 4G
export const freePort = () => new Promise((ok) => { const s = net.createServer().listen(0, '127.0.0.1', () => { const { port } = s.address(); s.close(() => ok(port)); }); });
/** Google's layout shift score: the worst group of shifts, under 1 s apart and 5 s long at most. shifts: [[ms, value]] */
export function cls(shifts) {
  let worst = 0, sum = 0, first = -1e9, last = -1e9;
  for (const [at, v] of [...shifts].sort((a, b) => a[0] - b[0])) { if (at - last >= 1000 || at - first > 5000) { sum = 0; first = at; } last = at; sum += v; worst = Math.max(worst, sum); }
  return +worst.toFixed(3);
}

/** Runs inside the page before any of its code. Sends each entry out at once, so nothing is lost when the page is left. */
export const watch = ({ react }) => {
  if (window.top !== window) return;
  const send = (o) => { try { window.__utSend(JSON.stringify({ origin: performance.timeOrigin, url: location.href, ...o })); } catch {} };
  send({ t: 'nav', ttfb: performance.getEntriesByType('navigation')[0]?.responseStart, can: PerformanceObserver.supportedEntryTypes });
  let input = -1e9; const all = [];
  for (const k of ['pointerdown', 'mousedown', 'keydown', 'touchstart']) addEventListener(k, (e) => { input = e.timeStamp; }, { capture: true, passive: true });
  const on = (type, f, x = {}) => { try { const o = new PerformanceObserver((l) => l.getEntries().forEach(f)); o.observe({ type, buffered: true, ...x }); all.push([o, f]); } catch {} };
  on('paint', (e) => { if (e.name === 'first-contentful-paint') send({ t: 'fcp', v: e.startTime }); });
  on('largest-contentful-paint', (e) => send({ t: 'lcp', v: e.startTime }));
  // Chrome also sets hadRecentInput just after a phone-sized page first appears. Only a real touch or key excuses a shift.
  on('layout-shift', (e) => { if (!(e.hadRecentInput && e.startTime - input < 600)) send({ t: 'shift', s: e.startTime, v: e.value }); });
  const tap = (e) => { if (e.interactionId) send({ t: 'tap', s: e.startTime, id: e.interactionId, v: e.duration }); };
  on('event', tap, { durationThreshold: 16 }); on('first-input', tap);
  on('longtask', (e) => send({ t: 'task', s: e.startTime, v: Math.round(e.duration) }));
  on('long-animation-frame', (e) => send({ t: 'frame', s: e.startTime, v: Math.round(e.duration), blocked: Math.round(e.blockingDuration), scripts: [...e.scripts].sort((a, b) => b.duration - a.duration).slice(0, 3).map((s) => ({ ms: Math.round(s.duration), layout_ms: Math.round(s.forcedStyleAndLayoutDuration), by: s.invoker, fn: s.sourceFunctionName, src: s.sourceURL, char: s.sourceCharPosition })) }));
  on('soft-navigation', (e) => send({ t: 'soft', s: e.startTime, id: e.navigationId, v: e.duration, to: e.name }));
  on('interaction-contentful-paint', (e) => send({ t: 'softpaint', s: e.startTime, id: e.navigationId, v: (e.largestContentfulPaint?.startTime ?? e.startTime + e.duration) - e.startTime }));
  addEventListener('pagehide', () => all.forEach(([o, f]) => o.takeRecords().forEach(f)));
  if (!react) return;
  // React reports every update to this hook, in production builds too. It is how React DevTools listens.
  const same = (a, b) => { if (Object.is(a, b)) return true; if (!a || !b || typeof a !== 'object' || typeof b !== 'object') return false; const k = Object.keys(a); return k.length === Object.keys(b).length && k.every((x) => Object.is(a[x], b[x])); };
  const state = (f, p) => { if (f.tag === 1) return f.memoizedState === p.memoizedState; for (let a = f.memoizedState, b = p.memoizedState; a && b; a = a.next, b = b.next) if (a.queue && !Object.is(a.memoizedState, b.memoizedState)) return false; return true; };
  const context = (f, p) => { for (let a = f.dependencies?.firstContext, b = p.dependencies?.firstContext; a && b; a = a.next, b = b.next) if (!Object.is(a.memoizedValue, b.memoizedValue)) return false; return true; };
  const label = (t) => t?.displayName || t?.name || label2(t); const label2 = (t) => (t?.type || t?.render ? label(t.type || t.render) : '(no name)');
  window.__REACT_DEVTOOLS_GLOBAL_HOOK__ = { renderers: new Map(), supportsFiber: true, checkDCE() {}, onScheduleFiberRoot() {}, onCommitFiberUnmount() {}, onPostCommitFiberRoot() {},
    inject(r) { const id = this.renderers.size + 1; this.renderers.set(id, r); send({ t: 'react', dev: r.bundleType === 1, version: r.version }); return id; },
    onCommitFiberRoot(id, root) { let n = 0, waste = 0; const names = {};
      const walk = (f) => { for (; f; f = f.sibling) { const p = f.alternate;
        if ([0, 1, 11, 14, 15].includes(f.tag) && (f.flags & 1)) { const w = p && same(p.memoizedProps, f.memoizedProps) && state(f, p) && context(f, p), k = (names[label(f.type)] ||= [0, 0]); n++; k[0]++; if (w) { waste++; k[1]++; } }
        if (!p || p.child !== f.child) walk(f.child); } };
      try { walk(root.current.child); send({ t: 'commit', s: performance.now(), n, waste, names: Object.entries(names).sort((a, b) => b[1][1] - a[1][1] || b[1][0] - a[1][0]).slice(0, 20) }); } catch (e) { send({ t: 'commit-error', text: String(e) }); } } };
};
/** Attach the probe to a page. Returns the list that fills up. */
export async function listen(page, ctx, options = {}) {
  const got = [], cdp = await ctx.newCDPSession(page);
  cdp.on('Runtime.bindingCalled', (e) => { if (e.name === '__utSend') got.push(JSON.parse(e.payload)); });
  await cdp.send('Runtime.enable'); await cdp.send('Runtime.addBinding', { name: '__utSend' }); await page.addInitScript(watch, options);
  return { got, cdp };
}

export const DEV = [[/\/@vite\/client|\/@react-refresh|vite-hmr/, 'Vite dev server'], [/\/_next\/static\/development\/|_next\/webpack-hmr|\[turbopack\].*hmr|hmr-client/, 'Next dev server'], [/webpack-dev-server|__webpack_hmr|sockjs-node|webpack\/hot/, 'webpack dev server'], [/data-astro-source-file|astro\/dev-toolbar|\/@id\/astro/, 'Astro dev server'], [/react-refresh/, 'React hot reload']];
/** Open the page once: does it work, is it a dev build, which other computers does it call? */
async function inspect(browser, url, storage) {
  const ctx = await browser.newContext({ storageState: storage }), page = await ctx.newPage(), { got } = await listen(page, ctx, { react: true }), text = [], failed = [], hosts = new Set();
  page.on('request', (r) => { text.push(r.url()); if (/^http/.test(r.url()) && !local(r.url())) hosts.add(new URL(r.url()).hostname); });
  page.on('websocket', (w) => { text.push(w.url()); w.on('framereceived', (f) => text.push(String(f.payload).slice(0, 200))); });
  page.on('response', (r) => { if (r.status() >= 400 && !/favicon/.test(r.url())) failed.push(r.status() + ' ' + r.url()); }); page.on('requestfailed', (r) => failed.push('no answer ' + r.url()));
  try {
    const r = await page.goto(url, { timeout: 30000 }); await page.waitForTimeout(700);
    if (!r || r.status() >= 400) return { error: `the page answered ${r?.status()}` };
    text.push(await r.text().catch(() => ''));
    const signs = DEV.filter(([x]) => text.some((t) => x.test(t))).map(([, n]) => n); if (got.some((g) => g.t === 'react' && g.dev)) signs.push('React development build');
    return { dev: [...new Set(signs)], failed: failed.slice(0, 5), hosts: [...hosts].slice(0, 8), ended_at: page.url() };
  } catch (e) { return { error: String(e.message).split('\n')[0] }; } finally { await ctx.close(); }
}

const FORM = { phone: undefined, desktop: 'desktopConfig' };
function read(r) {
  const a = r.lhr.audits, num = (k) => a[k]?.numericValue ?? null, kb = (v) => (v == null ? null : +(v / 1024).toFixed(1)), of = (t) => a['resource-summary']?.details?.items?.find((i) => i.resourceType === t) || {}, score = (k) => (r.lhr.categories[k]?.score == null ? null : Math.round(r.lhr.categories[k].score * 100)), ms = (k) => (num(k) == null ? null : Math.round(num(k)));
  const shifts = r.artifacts.Trace?.traceEvents.filter((e) => e.name === 'LayoutShift' && e.args.data?.is_main_frame).map((e) => [e.ts / 1000, e.args.data.weighted_score_delta ?? e.args.data.score]);
  return { score: score('performance'), fcp: ms('first-contentful-paint'), lcp: ms('largest-contentful-paint'), tbt: ms('total-blocking-time'), speed_index: ms('speed-index'),
    cls: shifts ? cls(shifts) : null, // nobody touches the page during a load, so every shift counts. Lighthouse's own phone number drops early ones
    ttfb: ms('server-response-time'), page_size: kb(num('total-byte-weight')), js_size: kb(of('script').transferSize), unused_js: a['unused-javascript']?.details ? kb((a['unused-javascript'].details.items || []).reduce((n, i) => n + (i.wastedBytes || 0), 0)) : null, requests: of('total').requestCount ?? null, accessibility: score('accessibility'), seo: score('seo') };
}
function fixes(lhr) { // what Lighthouse says is wrong, biggest saving first
  const cat = {}; for (const c of ['performance', 'accessibility', 'seo', 'best-practices']) for (const ref of lhr.categories[c]?.auditRefs || []) if (ref.group !== 'metrics' && ref.group !== 'hidden' || ref.weight) cat[ref.id] ||= c;
  return Object.values(lhr.audits).filter((a) => cat[a.id] && a.score != null && a.score < 0.9 && a.scoreDisplayMode !== 'numeric' && !/^(first-contentful|largest-contentful|total-blocking|cumulative|speed-index|interactive|max-potential)/.test(a.id))
    .map((a) => ({ area: cat[a.id], id: a.id, fix: a.title + (a.displayValue ? `, ${a.displayValue}` : ''), saves_ms: Math.max(0, ...Object.entries(a.metricSavings || {}).filter(([k]) => k !== 'CLS').map(([, v]) => v || 0)),
      where: [...new Set((Array.isArray(a.details?.items) ? a.details.items : []).flatMap((i) => i.items || [i]).map((i) => i.node?.selector || i.source?.url || (typeof i.url === 'string' ? i.url : null)).filter(Boolean))].slice(0, 2) }))
    .sort((a, b) => b.saves_ms - a.saves_ms || ['performance', 'accessibility', 'seo', 'best-practices'].indexOf(a.area) - ['performance', 'accessibility', 'seo', 'best-practices'].indexOf(b.area)).slice(0, 8);
}
async function run(c) {
  const lh = await import(pathToFileURL(path.join(c.lighthouse, 'core/index.js'))), port = await freePort(), { browser } = await launch(c.project, { args: ['--remote-debugging-port=' + port] }), pages = [];
  try {
    for (const p of c.pages) {
      const out = { ...p, ...await inspect(browser, p.url, c.storage), forms: {} }; pages.push(out);
      if (out.error || (out.dev.length && !c.devOk)) continue;
      const jar = c.storage ? JSON.parse(fs.readFileSync(c.storage, 'utf8')).cookies.filter((k) => new URL(p.url).hostname.endsWith(k.domain.replace(/^\./, ''))).map((k) => `${k.name}=${k.value}`).join('; ') : '', all = {};
      for (let i = 0; i < c.runs; i++) for (const form of c.forms) { // take turns, so a slow minute hits both
        const r = await lh.default(p.url, { port, logLevel: 'silent', ...(jar && { extraHeaders: { Cookie: jar } }) }, lh[FORM[form]]);
        if (r.lhr.runtimeError?.code) { out.error = r.lhr.runtimeError.message; break; }
        (all[form] ||= []).push({ v: read(r), fixes: fixes(r.lhr) });
      }
      for (const [form, rs] of Object.entries(all)) { const f = out.forms[form] = { runs: rs.length, median: {}, range: {} };
        for (const k of Object.keys(rs[0].v)) { const v = rs.map((r) => r.v[k]).filter((x) => x != null); f.median[k] = median(v); if (v.length) f.range[k] = [Math.min(...v), Math.max(...v)]; }
        f.fixes = rs.toSorted((a, b) => Math.abs(a.v.lcp - f.median.lcp) - Math.abs(b.v.lcp - f.median.lcp))[0].fixes; }
    }
  } finally { await browser.close(); }
  fs.writeFileSync(c.out, JSON.stringify({ pages }, null, 1));
}
const TYPE = { html: 'text/html; charset=utf-8', js: 'text/javascript', mjs: 'text/javascript', css: 'text/css', svg: 'image/svg+xml', json: 'application/json', png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', webp: 'image/webp', avif: 'image/avif', gif: 'image/gif', ico: 'image/x-icon', woff2: 'font/woff2', woff: 'font/woff', txt: 'text/plain', wasm: 'application/wasm', xml: 'application/xml' };
function serve(dir, port) {
  const root = fs.realpathSync(dir), file = (f) => { try { const r = fs.realpathSync(f); return (r === root || r.startsWith(root + path.sep)) && fs.statSync(r).isFile() ? r : null; } catch { return null; } };
  http.createServer((q, s) => { let p; try { p = decodeURIComponent(new URL(q.url, 'http://x').pathname); } catch { s.writeHead(400); return s.end(); }
    const f = file(path.join(root, p)) || file(path.join(root, p, 'index.html')) || file(path.join(root, p + '.html')) || (path.extname(p) ? null : file(path.join(root, 'index.html'))); // a route of a single-page app gets the start page
    if (!f) { s.writeHead(404); return s.end('not found'); }
    const ext = path.extname(f).slice(1), zip = /^(html|m?js|css|svg|json|txt|xml)$/.test(ext) && /gzip/.test(q.headers['accept-encoding'] || ''), data = fs.readFileSync(f);
    s.writeHead(200, { 'content-type': TYPE[ext] || 'application/octet-stream', ...(zip && { 'content-encoding': 'gzip' }) }); s.end(zip ? zlib.gzipSync(data) : data); }).listen(+port, '127.0.0.1');
}
if (import.meta.url === pathToFileURL(process.argv[1] || '').href) {
  const [cmd, a, b] = process.argv.slice(2);
  if (cmd === 'run') await run(JSON.parse(fs.readFileSync(a, 'utf8'))); else if (cmd === 'serve') serve(a, b); else { console.error('page.mjs run CONFIG | serve DIR PORT'); process.exit(2); }
}
