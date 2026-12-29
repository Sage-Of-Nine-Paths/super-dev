// The browser half of `ut trace`. Runs one step each time follow.py says so, and reports every request it caused.
//   drive.mjs FLOW.json    prints one JSON line per event, reads one JSON line per step
import fs from 'node:fs';
import crypto from 'node:crypto';
import readline from 'node:readline';
import { launch, driver, local } from './../lib.mjs';
const flow = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), say = (o) => process.stdout.write(JSON.stringify(o) + '\n');
if (!local(flow.url)) { console.error('refused: not a local target'); process.exit(2); }
const { browser } = await launch(process.env.UT_ROOT || process.cwd());
const [width, height] = (flow.viewport || '1280x800').split('x').map(Number);
const ctx = await browser.newContext({ viewport: { width, height }, storageState: flow.storage }), page = await ctx.newPage(), { act, settle } = driver(page, ctx, flow.url);
page.on('dialog', (d) => d.dismiss().catch(() => {}));
let trace = null; const sent = new Map(), kinds = ['document', 'xhr', 'fetch', 'eventsource', 'ping', 'other'];
// Added here, below the browser's own cross-origin check, so no extra OPTIONS call appears. Other people's hosts never get it.
await ctx.route((u) => local(u.href), (r) => {
  const q = r.request(), id = crypto.randomBytes(8).toString('hex'); if (!trace) return r.continue();
  sent.set(q, { trace, id }); return r.continue({ headers: { ...q.headers(), traceparent: `00-${trace}-${id}-01` } }).catch(() => {});
});
const done = async (q, error) => { const s = sent.get(q) || { trace, id: null }; if (!s.trace || !kinds.includes(q.resourceType())) return;
  const t = q.timing(), res = error ? null : await q.response().catch(() => null);
  say({ request: { ...s, method: q.method(), url: q.url(), body: q.postData() || '', status: res?.status() ?? null, start: t.startTime, ms: error ? null : t.responseEnd, error: error || null } }); };
page.on('requestfinished', (q) => done(q)); page.on('requestfailed', (q) => done(q, q.failure()?.errorText || 'failed'));
page.on('websocket', (w) => { const t = trace, start = Date.now(); if (t) say({ request: { trace: t, id: null, method: 'SOCKET', url: w.url(), body: '', status: 101, start, ms: null, error: null } }); });
const input = readline.createInterface({ input: process.stdin })[Symbol.asyncIterator]();
const steps = [{ name: 'Open the page', first: true }, ...(flow.steps || [])];
for (const [i, s] of steps.entries()) {
  say({ ready: s.name || `${i}. ${Object.keys(s)[0]}` });
  trace = JSON.parse((await input.next()).value).trace; let error = null;
  try { if (s.first) await page.goto(flow.url); else await act(s); await settle(); } catch (e) { error = String(e.message).split('\n')[0]; }
  say({ done: true, error }); if (error) break;
}
say({ ready: null }); await input.next(); await browser.close(); process.exit(0);
