#!/usr/bin/env node
// Plays one flow on weak networks and says what the user saw, if it came back, and if anything was saved twice.
// Started by `ut network`. The flow file is the one browser.mjs uses, plus:
//   "important": true   on the step that saves, pays or sends. The connection breaks there
//   "done": {...}       what the user sees when it worked. Without it, the last "expect" step
//   "count": "..."      a command that prints how many records are stored. Without it, only requests are counted
//   "reset": "..."      a command that puts the data back. Runs before each case
//   network.mjs flow.json --cases slow-4g,slow-3g,cut,offline,unstable --out DIR
import fs from 'node:fs';
import path from 'node:path';
import { execSync } from 'node:child_process';
import { parseArgs } from 'node:util';
import { launch, driver, reply, drop, local, NET } from './lib.mjs';
import { DEV } from './page.mjs';
const { values: o, positionals } = parseArgs({ allowPositionals: true, options: { out: { type: 'string' }, cases: { type: 'string' }, seed: { type: 'string', default: '1' }, storage: { type: 'string' }, viewport: { type: 'string', default: '1280x800' }, 'allow-host': { type: 'string' } } });
const stop = (m) => { console.error(m); process.exit(2); }, sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const flow = JSON.parse(fs.readFileSync(positionals[0], 'utf8')), steps = flow.steps ||= [], out = path.resolve(o.out), cases = o.cases.split(',');
if (!local(flow.url) && o['allow-host'] !== new URL(flow.url).hostname) stop('refused: not a local target. Get the user\'s OK, then pass --allow-host');
const done = flow.done || steps.findLast((s) => s.expect && !s.gone)?.expect, root = process.env.UT_ROOT || process.cwd(), [width, height] = o.viewport.split('x').map(Number);
const sh = (cmd) => { try { return execSync(cmd, { cwd: root, encoding: 'utf8', timeout: 120000, stdio: ['ignore', 'pipe', 'pipe'] }).trim(); } catch (e) { return stop(`this command failed: ${cmd}\n${String(e.stderr || e.message).trim().slice(-400)}`); } };
const count = () => { const n = sh(flow.count); return /^\d+$/.test(n) ? +n : stop(`"count" must print one number. It printed: ${n.slice(0, 200)}`); };

// One row for each thing the user does. "expect" and "wait" belong to the action before them.
const rows = [{ name: 'Page opens', steps: [] }];
for (const s of steps) { if (['expect', 'wait', 'mock'].some((k) => s[k] !== undefined)) rows.at(-1).steps.push(s); else rows.push({ name: s.name || Object.keys(s)[0], steps: [s], press: s.click || s.press ? s : null, important: !!s.important }); }
const key = rows.findIndex((r) => r.important);
if (rows.filter((r) => r.important).length > 1) stop('mark one step as "important". Give a second one its own flow file');
if (cases.includes('cut') && key < 0) stop('"cut" needs to know where to break the connection: put "important": true on the step that saves, pays or sends');
if (key >= 0 && !done) stop('say what the user sees when it worked: "done": {"text": "Order placed"}');

const { browser } = await launch(root), LIVE = new Set(['eventsource', 'websocket', 'ping', 'media']), forever = new Set();
const idOf = (r) => { let op = ''; try { op = JSON.parse(r.postData() || '{}').operationName || ''; } catch {} const u = new URL(r.url()); return `${r.method()} ${u.host} ${u.pathname}${op && ' ' + op}`; };
const isApi = (r) => ['xhr', 'fetch'].includes(r.resourceType()), writes = (r) => !/^(GET|HEAD|OPTIONS)$/.test(r.method()) && (isApi(r) || r.resourceType() === 'document');

/** A fresh browser profile on the flow, with what the page asked for and what it shows. */
async function visit({ wait = 8000, block = false } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height }, storageState: o.storage, serviceWorkers: block ? 'block' : 'allow' }), page = await ctx.newPage(), d = driver(page, ctx, flow.url, { allow: o['allow-host'] });
  page.setDefaultTimeout(wait); page.setDefaultNavigationTimeout(90000); page.on('dialog', (x) => { said.push(x.message()); reply(page, x); });
  const open = new Map(), sent = [], errors = [], said = []; let last = Date.now();
  page.on('request', (r) => { if (LIVE.has(r.resourceType())) return; const e = { r, id: idOf(r), at: Date.now(), idem: Object.entries(r.headers()).find(([k]) => /idempoten/i.test(k))?.[1] || r.postData() || '' }; sent.push(e); open.set(r, e); });
  for (const e of ['requestfinished', 'requestfailed']) page.on(e, (r) => { if (open.has(r)) { open.get(r).ok = e === 'requestfinished'; open.get(r).end = last = Date.now(); open.delete(r); } });
  page.on('pageerror', (e) => errors.push(String(e).slice(0, 200)));
  /** Wait until nothing that began after `from` is still on its way. Returns the moment the last one ended. */
  const quiet = async (from, max) => { const busy = () => [...open.values()].some((e) => e.at >= from && !forever.has(e.id)); await d.settle(); const end = Date.now() + max; for (let n = 0; n < 4 && Date.now() < end; n = busy() ? 0 : n + 1) await sleep(40); return { at: last > from ? last : null, late: busy() }; };
  const look = () => page.evaluate(() => { const seen = (e) => e.checkVisibility?.() ?? !!e.offsetParent, all = (q) => [...document.querySelectorAll(q)].filter(seen);
    return { lines: [...new Set(document.body.innerText.split('\n').map((l) => l.trim()).filter(Boolean))], busy: all('[aria-busy=true],progress,[role=progressbar],:disabled,[class*=spin i],[class*=load i],[class*=skeleton i]').length,
      fields: Object.fromEntries(all('input:not([type=hidden]):not([type=password]):not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]),textarea').map((e, i) => [e.getAttribute('aria-label') || e.labels?.[0]?.innerText.trim() || e.placeholder || e.name || e.id || 'field ' + (i + 1), e.value])) }; }).catch(() => ({ lines: [], busy: 0, fields: {} }));
  const isDone = async () => !!done && await d.find(done).isVisible().catch(() => false);
  const paint = () => page.evaluate(() => new Promise((ok) => { const f = performance.getEntriesByName('first-contentful-paint')[0]?.startTime, n = performance.getEntriesByType('navigation')[0]; let l; new PerformanceObserver((x) => { l = x.getEntries().at(-1)?.startTime; }).observe({ type: 'largest-contentful-paint', buffered: true }); setTimeout(() => ok({ first_ms: Math.round(f || 0), main_ms: Math.round(l || f || 0), answer_ms: Math.round(n.responseStart - n.requestStart) }), 50); }));
  return { ctx, page, d, sent, errors, said, quiet, look, isDone, paint, open, shot: async (name) => { await page.screenshot({ path: path.join(out, name + '.png') }).catch(() => {}); return name + '.png'; } };
}
const fresh = (now, ...olds) => now.lines.filter((l) => !olds.some((x) => x?.lines.includes(l)));
const WAITING = /(…|\.\.\.)$|^(loading|please wait|processing|saving|sending|paying)\b/i;
const quote = (l) => `"${l.length > 80 ? l.slice(0, 77) + '...' : l}"`;
const same = (e) => key >= 0 && base.request && e.id === base.request;

/** Play rows a..b. Gives the time of each, and if the page showed that it was working when a row took over a second. */
async function play(v, a, b, max, again) {
  const list = [];
  for (let i = a; i <= b; i++) {
    const r = rows[i], t = Date.now(), before = i && await v.look(), res = { ms: 0, shown: null };
    const peek = i && r.press && sleep(1000).then(async () => { if (![...v.open.values()].some((e) => e.at >= t && !forever.has(e.id))) return; const n = await v.look(); return n.busy !== before.busy || fresh(n, before).length > 0 || before.lines.some((l) => !n.lines.includes(l)); });
    if (!i) await v.page.goto(flow.url, { waitUntil: 'domcontentloaded' });
    for (const [n, s] of r.steps.entries()) {
      await v.d.act(s);
      if (again && r.important && !n) { // people press again when nothing seems to happen
        await sleep(300); const el = s.click && v.d.find(s.click);
        if (el && [...v.open.values()].some(same) && await el.isEnabled({ timeout: 300 }).catch(() => false)) await el.click({ timeout: 500 }).catch(() => {});
      }
    }
    const shown = Date.now(), q = await v.quiet(t, max);
    if (!i) Object.assign(res, await v.paint());
    res.ms = i ? Math.max(q.at || 0, r.steps.some((s) => s.expect) ? shown : 0, t) - t : res.main_ms; res.late = q.late; res.shown = peek ? await peek : null; res.calls = v.sent.filter((e) => e.at >= t).length; list.push(res);
  }
  return list;
}
const begin = () => { if (flow.reset) sh(flow.reset); return flow.count ? count() : 0; };
const stored = async (was, want) => { if (!flow.count) return null; let n = 0; for (let i = 0; i < 10; i++) { n = count() - was; if (n >= want) break; await sleep(300); } await sleep(300); return count() - was; };

// First on a normal line. What happens here is the measure for the rest.
const base = { request: null }; let was = begin(), v = await visit();
try {
  await v.page.goto(flow.url, { waitUntil: 'domcontentloaded' }); await v.quiet(0, 5000); for (const e of v.open.values()) forever.add(e.id); // a request that stays open on a good line is a live channel, not a slow one
  base.open = await v.look(); await v.ctx.close(); v = await visit();
  const before = key > 0 ? await play(v, 0, key - 1, 8000) : [];
  if (key > 0 && await v.isDone()) stop('"done" already shows before the important step, so it proves nothing. Pick something that shows only after it');
  const mark = Date.now(); base.rows = [...before, ...await play(v, Math.max(key, 0), rows.length - 1, 8000)];
  if (done) await v.d.find(done).waitFor();
  if (key >= 0) { const pick = rows[key].steps[0].request, near = (e) => e.at >= mark && (pick ? e.r.url().includes(pick) : writes(e.r)), all = v.sent.filter(near); const hit = all.find((e) => local(e.r.url())) || all[0]; base.request = hit?.id || null; base.times = all.filter((e) => e.id === hit?.id).length; }
} catch (e) { await v.shot('normal'); stop(`the flow does not work on a normal network, so there is nothing to compare with: ${String(e.message).split('\n')[0]}. Picture: ${path.join(out, 'normal.png')}`); }
base.api = v.sent.filter((e) => isApi(e.r)).length; base.stored = await stored(was, 1); base.dev = v.sent.some((e) => DEV.some(([r]) => r.test(e.r.url()))); await v.ctx.close();
if (flow.count && key >= 0 && !base.stored) stop('"count" did not go up when the flow ran on a normal network, so it cannot show what is stored twice');

const bad = (r, t) => { r.status = 'bad'; r.what.push(t); }, warn = (r, t) => { if (r.status !== 'bad') r.status = 'warn'; r.what.push(t); };
const seconds = (ms) => (ms / 1000).toFixed(ms < 9950 ? 1 : 0) + ' s';

/** Records in the store and requests that reached the server, against one normal run. */
async function twice(r, v, was, how) {
  if (key < 0) return;
  r.stored = await stored(was, base.stored); r.stored_normal = base.stored;
  const got = v.sent.filter((e) => same(e) && (e.ok || e.reached)); r.sent = got.length;
  if (r.stored !== null) { if (r.stored > base.stored) bad(r, `${how} saved it ${r.stored} times. It should be ${base.stored}.`); else if (r.stored < base.stored && r.finished) bad(r, 'The page says it worked, but nothing was saved.'); }
  else if (r.sent > base.times) warn(r, `The server got it ${r.sent} times${new Set(got.map((e) => e.idem)).size === 1 && got[0].r.headers()['idempotency-key'] ? ', with the same key' : ''}. Add "count" to see if it was saved twice.`);
}

async function slow(kind, r) {
  const was = begin(), v = await visit({ wait: 60000 }); let at = 0;
  try {
    await v.d.act({ slow: kind }); r.rows = [];
    for (let i = 0; i < rows.length; i++) { at = i; r.rows.push(...await play(v, i, i, 60000, true)); }
    if (done) await v.d.find(done).waitFor({ timeout: r.rows.at(-1).late ? 60000 : 10000 }); r.finished = true;
    if (r.rows[0].answer_ms < NET[kind].latency * 0.8) { r.status = 'none'; r.what.push(`The slow line did not take hold: the first answer came after ${r.rows[0].answer_ms} ms. These times do not count.`); return; }
  } catch (e) { r.finished = false; r.shot = await v.shot(r.case); const says = fresh(await v.look(), base.open).slice(0, 2).map(quote).join(', '), all = r.rows?.length === rows.length;
    bad(r, `${all ? 'The page never showed that it worked' : `"${rows[at].name}" did not finish within a minute`}.${says ? ` It showed: ${says}.` : ''}${all && key >= 0 && rows[key].press ? ' The test presses twice while the first request is on its way, as people do.' : ''}`); return; }
  finally { r.errors = v.errors; if (r.finished) { r.shot = await v.shot(r.case); await twice(r, v, was, 'Pressing twice on a slow line'); } await v.ctx.close(); }
  for (const [i, x] of r.rows.entries()) if (x.ms > 10000) warn(r, `"${rows[i].name}" took ${seconds(x.ms)}.`);
  for (const [i, x] of r.rows.entries()) if (x.shown === false) warn(r, `"${rows[i].name}" showed no sign of working for the first second.`);
}

/** Break the connection at the important step, look at what the user sees, bring it back, and try again as a user would. */
async function broken(r) {
  if (r.case === 'cut' && !base.request) { r.status = 'none'; r.what.push('NOT CUT: the important step sent no request that saves, so nothing was broken. If a GET or a form does the work, add "request": "/part/of/its/address" to that step. If it saves over a WebSocket or another protocol, stop the server or its port in the middle and check with `ut effect`.'); return; }
  const lost = r.case === 'cut', was = begin(), v = await visit({ block: lost }); let during = null, armed = true, before;
  try {
    await play(v, 0, Math.max(key - 1, 0), 8000); before = await v.look();
    const hold = async () => { await sleep(600); during = await v.look(); };
    const hit = (q) => { const e = v.sent.findLast((x) => x.r === q); return e && same(e) ? e : null; };
    if (base.request) await v.page.route('**/*', async (route) => { const e = armed && hit(route.request()); if (!e) return route.fallback(); if (lost) { armed = false; e.reached = true; } await drop(route, lost, hold); });
    if (!lost) await v.ctx.setOffline(true);
    if (key >= 0) await v.d.act(rows[key].steps[0]).catch(() => {});
    // What does the page say? Look often, since a message can go away again.
    const words = new Set(); let now = before, back = false;
    for (const end = Date.now() + (key < 0 ? 3000 : 6000); Date.now() < end; await sleep(120)) { now = await v.look(); for (const l of fresh(now, before, during)) if (!WAITING.test(l)) words.add(l); if (await v.isDone()) { back = true; break; } if (words.size && Date.now() > end - 4000) break; }
    r.said = [...v.said, ...words].slice(0, 3); r.shot = await v.shot(r.case); const crashed = v.page.url().startsWith('chrome-error');
    r.stuck = !r.said.length && !back ? now.lines.find((l) => !before.lines.includes(l) && (WAITING.test(l) || during?.lines.includes(l))) || (now.busy > before.busy ? 'a spinner or a button that stays off' : null) : null;
    r.emptied = back || crashed ? [] : Object.keys(before.fields).filter((k) => before.fields[k] && now.fields[k] === '');
    armed = false; if (!lost) await v.ctx.setOffline(false);
    r.early = back && !lost; // it said "done" with no connection. Fine only if it is really saved later
    const wait = async (ms) => { for (const end = Date.now() + ms; Date.now() < end; await sleep(100)) if (await v.isDone()) return true; return false; };
    if (key < 0) { try { await play(v, 1, rows.length - 1, 8000); r.back = 'itself'; } catch { r.back = 'no'; } }
    else if (back || await wait(lost ? 1500 : 5000)) r.back = 'itself';
    else {
      const s = rows[key].steps[0], el = s.click && v.d.find(s.click); r.back = 'no';
      if (!crashed && (!el || await el.isEnabled({ timeout: 500 }).catch(() => false))) { v.page.setDefaultTimeout(3000); await v.d.act(s).then(async () => { if (await wait(8000)) r.back = 'again'; }, () => {}); }
    }
    if (r.back === 'no') { v.page.setDefaultTimeout(8000); r.back = await play(v, 0, rows.length - 1, 8000).then(() => done ? wait(8000) : true, () => false) ? 'reload' : 'no'; }
    r.finished = r.back !== 'no';
    const sentIt = () => v.sent.some((e) => same(e) && e.ok);
    if (r.early && !flow.count && base.request) { for (const end = Date.now() + 5000; Date.now() < end && !sentIt(); await sleep(100)); if (!sentIt()) { const worker = await v.page.evaluate(() => !!navigator.serviceWorker?.controller).catch(() => false); (worker ? warn : bad)(r, `The page said it worked while there was no connection, and ${worker ? 'the page itself' : 'it'} sent nothing when the connection came back.${worker ? ' Its service worker may send it later. Add "count" to know.' : ''}`); } }
    await twice(r, v, was, r.back === 'itself' ? 'The page tried again by itself and' : r.back === 'reload' ? 'Starting over' : 'Trying again');
    if (key >= 0 && !r.early && r.back !== 'itself') { if (r.stuck) bad(r, `The page stays on ${r.stuck.startsWith('a spinner') ? r.stuck : quote(r.stuck)} and never says that it failed.`); else if (crashed) warn(r, 'The user sees the browser\'s own error page.'); else if (!r.said.length) bad(r, 'Nothing on the page says that it failed.'); }
    if (r.emptied.length) bad(r, `What the user typed is gone: ${r.emptied.join(', ')}.`);
    if (r.back === 'reload') warn(r, 'It works again only after the page is loaded again.'); if (r.back === 'no') bad(r, 'It does not work again when the connection is back, not even after loading the page again.');
  } finally { r.errors = v.errors; await v.ctx.close(); }
}

/** Some requests fail and all answers come at uneven times. Half of the lost ones reached the server. */
async function unstable(r) {
  if (!base.api) { r.status = 'none'; r.what.push('The flow sends no request from its scripts, so there is nothing to drop.'); return; }
  let x = +o.seed >>> 0, n = 0, dropped = 0; const rnd = () => ((x = (Math.imul(x, 1664525) + 1013904223) >>> 0) / 2 ** 32); for (let i = 0; i < 5; i++) rnd();
  const pick = new Set(); while (pick.size < Math.min(3, Math.ceil(base.api / 4))) pick.add(Math.floor(rnd() * base.api));
  const was = begin(), v = await visit({ wait: 5000, block: true }); r.tries = 0; r.reloads = 0;
  await v.page.route('**/*', async (route) => { const q = route.request(); if (!isApi(q)) return route.fallback(); const late = rnd() * 1500, reached = rnd() < 0.5, hit = pick.has(n++); await sleep(late); if (!hit) return route.continue().catch(() => {}); dropped++; const e = v.sent.findLast((y) => y.r === q); if (e) e.reached = reached; await drop(route, reached); });
  const round = async () => { for (let i = 0; i < rows.length; i++) for (let t = 0; ; t++) try { await play(v, i, i, 5000); if (i === rows.length - 1 && done) await v.d.find(done).waitFor(); if (!i && !r.reloads) await part(); break; } catch (e) { if (!i || !rows[i].press || t === 2) throw e; r.tries++; } };
  const part = async () => { let gone, more; for (const end = Date.now() + 6000; ; await sleep(150)) { const now = await v.look(); gone = base.open.lines.filter((l) => !now.lines.includes(l)); more = fresh(now, base.open).filter((l) => !WAITING.test(l)); if (gone.length < Math.max(1, base.open.lines.length * 0.2) || more.length) return; if (Date.now() > end) break; } // a good page tries again by itself, so give it time
    r.shot = await v.shot(r.case); bad(r, `Part of the page stayed empty after a failed request, and nothing says so. Missing: ${quote(gone[0])}.`); };
  try { await round().catch(async () => { r.shot ||= await v.shot(r.case); r.reloads++; await round(); }); r.finished = true; } catch { r.finished = false; }
  r.dropped = dropped; r.shot ||= await v.shot(r.case); r.errors = v.errors; await twice(r, v, was, 'On an unstable line, the page or a second press'); await v.ctx.close();
  if (!dropped) { r.status = 'none'; r.what.push('No request was dropped, so this says nothing.'); return; }
  if (!r.finished) bad(r, 'The flow could not be finished, not even after loading the page again.'); else if (r.reloads) warn(r, 'The flow could be finished only after loading the page again.');
}

const results = {}, one = async (c) => {
  const r = results[c] = { case: c, status: 'good', what: [] }, end = new Promise((_, no) => setTimeout(() => no(new Error('not finished after 4 minutes')), 240000).unref());
  try { await Promise.race([c.startsWith('slow') ? slow(c.slice(5), r) : c === 'unstable' ? unstable(r) : broken(r), end]); } catch (e) { r.status = 'none'; r.what.push('Could not run: ' + String(e.message).split('\n')[0]); }
};
if (key < 0 && !flow.reset && !flow.count) await Promise.all(cases.map(one)); else for (const c of cases) await one(c); // a flow that saves something must have the data for itself
if (key >= 0 && cases.length) { // the normal run is the measure for the rest, so say it when that run was wrong already
  const r = results[cases[0]], n = base.stored || 0;
  if (base.times > 1) bad(r, `One press on a good line sent it ${base.times} times${n > 1 ? ` and saved it ${n} times` : ''}.`); else if (n > 1) warn(r, `One press on a good line saved ${n} records. If it should be one, this is a bug.`);
}
await browser.close();
const used = rows.map((r, i) => ({ name: r.name, important: r.important || undefined, i })).filter((r) => !r.i || r.important || base.rows[r.i].calls);
const res = { url: flow.url, step: rows[key]?.name || null, request: base.request, counted: !!flow.count, dev: base.dev, normal: base.rows, rows: used, cases: cases.map((c) => results[c]) };
fs.writeFileSync(path.join(out, 'result.json'), JSON.stringify(res, null, 1)); process.exit(0);
