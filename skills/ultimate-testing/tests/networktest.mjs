// Checks `ut network` on a shop that breaks in known ways and on one that does it right. Run: node tests/networktest.mjs
import http from 'node:http'; import fs from 'node:fs'; import os from 'node:os'; import path from 'node:path'; import assert from 'node:assert/strict'; import { spawn, execFileSync } from 'node:child_process';
const home = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'ut-net-'))), UT = path.join(import.meta.dirname, '../scripts/ut.py'), git = (...a) => execFileSync('git', a, { cwd: home, stdio: 'pipe' });
git('init', '-q'); fs.writeFileSync(path.join(home, 'a.js'), '1\n'); git('add', '.'); git('-c', 'user.name=t', '-c', 'user.email=t@t.invalid', 'commit', '-qm', 'x');
const orders = {}, keys = new Set(), page = (kind) => `<!doctype html><title>Shop</title><h1>Shop</h1><ul id=l></ul><label>Card name <input id=n></label><button id=b>Pay</button><p id=m role=status></p><script>
const $ = (i) => document.getElementById(i), good = ${kind === 'good'}, key = crypto.randomUUID();
async function load(n = 0) { try { const r = await (await fetch('/list')).json(); $('l').innerHTML = r.map((x) => '<li>' + x).join(''); } catch (e) { if (!good) throw e; if (n < 3) return setTimeout(load, 300, n + 1); $('l').textContent = 'Could not load. Reload the page.'; } }
load();
$('b').onclick = async () => { const who = $('n').value; if (good) $('b').disabled = true; $('m').textContent = ${kind === 'mute'} ? '' : 'Paying…'; ${kind === 'wipe' ? "$('n').value = '';" : ''}
  try { const r = await fetch('/buy/${kind}', { method: 'POST', headers: good ? { 'idempotency-key': key } : {}, body: who }); if (r.ok) $('m').textContent = 'Order placed'; }
  catch (e) { if (!good) throw e; $('m').textContent = 'No connection. Your order may not be complete. Press Pay again, you will not be charged twice.'; }
  if (good) $('b').disabled = false; };</script>`;
const app = http.createServer((q, r) => { const [, a, kind] = q.url.split('/'); if (a === 'list') return r.end(JSON.stringify(['Red shoe', 'Blue shoe', 'Hat'])); if (a === 'count') return r.end(String(orders[kind] || 0));
  if (a === 'buy') { const k = q.headers['idempotency-key']; if (!k || !keys.has(k)) orders[kind] = (orders[kind] || 0) + 1; if (k) keys.add(k); q.resume(); return q.on('end', () => r.end('{}')); }
  r.setHeader('content-type', 'text/html; charset=utf-8'); r.end(page(a)); }).listen(0, '127.0.0.1'); await new Promise((ok) => app.on('listening', ok)); const at = `http://127.0.0.1:${app.address().port}`;
const ut = (...a) => new Promise((ok) => { const p = spawn('python3', [UT, ...a], { cwd: home }); let t = ''; for (const s of [p.stdout, p.stderr]) s.on('data', (x) => { t += x; }); p.on('exit', (code) => ok({ code, text: t })); });
await ut('init', '--feature', 'shop', '--goal', 'Pay once'); const run = path.join(home, '.ultimate-testing/runs', fs.readdirSync(path.join(home, '.ultimate-testing/runs')).filter((x) => x !== 'latest').at(-1));
const net = async (kind, name, extra = [], change = {}) => { const f = path.join(home, `${name}.json`); fs.writeFileSync(f, JSON.stringify({ url: `${at}/${kind}`, count: `curl -s ${at}/count/${kind}`, done: { text: 'Order placed' }, steps: [{ name: 'Type name', fill: '#n', value: 'Ann' }, { name: 'Pay', click: '#b', important: true }], ...change }));
  const r = await ut('network', f, '--kind', 'payment', ...extra), all = JSON.parse(fs.readFileSync(path.join(run, 'network.json'))).find((x) => x.name === name); return { ...r, all, by: Object.fromEntries((all?.cases || []).map((c) => [c.case, c])) }; };
const t0 = Date.now(), [good, poor, mute, wipe, look] = await Promise.all([net('good', 'good'), net('poor', 'poor'), net('mute', 'mute', ['--cases', 'offline'], { count: undefined }), net('wipe', 'wipe', ['--cases', 'cut']),
  net('good', 'look', ['--kind', 'read'], { count: undefined, done: undefined, steps: [] })]); console.log([good, poor, mute, wipe, look].map((r) => r.text).join('\n'));
console.log(`${((Date.now() - t0) / 1000).toFixed(0)} s`);
assert.equal(good.code, 0, 'a shop that does it right must stay clean'); for (const c of good.all.cases) assert.equal(c.status, 'good', c.case + ': ' + c.what);
assert.equal(good.by.cut.back, 'again'); assert.equal(good.by.cut.stored, 1); assert.match(good.by.cut.said.join(), /No connection/);
const ms = (r, c, i) => r.by[c].rows[i].ms; assert.ok(ms(good, 'slow-4g', 2) >= 560 && ms(good, 'slow-4g', 2) < 1500 && ms(good, 'slow-3g', 2) >= 2000 && ms(good, 'slow-3g', 2) < 4000, 'one request waits 0.56 s on slow 4G and 2 s on slow 3G');
assert.equal(poor.code, 1); assert.equal(poor.by.cut.stored, 2, 'the order whose answer got lost is placed again'); assert.match(poor.by.cut.what.join(), /saved it 2 times[^]*stays on "Paying…"/);
assert.match(poor.by.offline.what.join(), /stays on "Paying…"/); assert.equal(poor.by.offline.stored, 1, 'a request that never arrived is not a double order'); assert.match(poor.by['slow-3g'].what.join(), /Pressing twice[^]*saved it 2 times/);
assert.match(mute.by.offline.what.join(), /Nothing on the page says/); assert.match(wipe.by.cut.what.join(), /typed is gone: Card name/);
{ const f = path.join(home, 'r.json'), out = path.join(home, 'r'); fs.mkdirSync(out); fs.writeFileSync(f, JSON.stringify({ flow: { url: `${at}/mute`, steps: [{ name: 'Slow line', slow: '4g' }, { name: 'The answer gets lost', lose: '**/buy/*' }, { name: 'Pay', click: '#b' }, { wait: 800 }, { name: 'Pay again', click: '#b' }], bug: { see: { css: "#m:text(\"Order placed\")" }, note: 'x' } } }));
  const was = orders.mute, code = await new Promise((ok) => spawn('node', [path.join(import.meta.dirname, '../scripts/replay.mjs'), f, '--out', out], { stdio: 'ignore' }).on('exit', ok)); assert.equal(code, 0); assert.equal(orders.mute - was, 4, 'two tries, and in each the lost order and the second one'); }
assert.deepEqual(look.all.cases.map((c) => c.case), ['slow-4g', 'slow-3g'], 'a page that only shows things needs the two slow lines'); assert.equal(look.code, 0);
assert.match(poor.by.unstable.what.join(), /stayed empty/);
{ const D = (await ut('dashboard')).text.match(/dashboard: (.*)/)[1], { launch } = await import('../scripts/lib.mjs'), { browser } = await launch(home), p = await browser.newPage({ viewport: { width: 375, height: 800 } }), errs = []; p.on('pageerror', (e) => errs.push(e)); await p.goto('file://' + D + '#network'); const t = await p.innerText('main');
  assert.deepEqual(errs, []); assert.equal(await p.evaluate(() => document.documentElement.scrollWidth), 375); assert.match(t, /^Poor/, 'the flow with the most broken cases comes first'); assert.match(t, /saved it 2 times/); assert.match(t, /Slow 3G/); assert.ok(await p.locator('.net a.th').count() >= 8); await browser.close(); }
app.closeAllConnections(); app.close(); if (process.env.KEEP) console.log('kept', home); else fs.rmSync(home, { recursive: true, force: true }); console.log('ok');
