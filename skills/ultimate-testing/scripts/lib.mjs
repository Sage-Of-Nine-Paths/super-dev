// Shared by browser.mjs and replay.mjs: find Playwright, run one step, wait for the page to calm down.
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';
export const ut = (n) => execFileSync('python3', [path.join(import.meta.dirname, 'ut.py'), 'tool', n], { encoding: 'utf8' }).trim();
export const local = (u) => /^(localhost|127\.0\.0\.1|\[::1\])$|\.(localhost|test)$/.test(new URL(u).hostname);
export async function launch(project, options = {}, engine = 'chromium') { // engine: chromium, or firefox and webkit when the user chose them
  let pw, home;
  for (const dir of [() => project, () => path.join(ut('playwright-core'), '..', '..')]) for (const name of ['playwright', 'playwright-core', '@playwright/test']) {
    if (pw) break;
    try { home = createRequire(path.join(dir(), 'x.js')).resolve(name); const m = await import(pathToFileURL(home)); pw = m.chromium ? m : m.default; } catch {}
  }
  if (!pw) { console.error('Playwright could not be loaded'); process.exit(3); }
  if (engine !== 'chromium') return { browser: await pw[engine].launch(options), home, devices: pw.devices };
  let browser; try { browser = await pw.chromium.launch(options); } catch { browser = await pw.chromium.launch({ ...options, channel: 'chrome' }); }
  return { browser, home, devices: pw.devices };
}
// Chrome delays whole requests, not round trips, so these are the values Google uses for that: slow 4G waits 150 ms x 3.75, slow 3G 400 ms x 5.
export const NET = { '4g': { latency: 562.5, downloadThroughput: 1.6e6 * 0.9 / 8, uploadThroughput: 750e3 * 0.9 / 8 }, '3g': { latency: 2000, downloadThroughput: 500e3 * 0.8 / 8, uploadThroughput: 500e3 * 0.8 / 8 } };
/** Drop one request. reached: the server gets it and only the answer is lost, as when a train enters a tunnel. */
export async function drop(route, reached, hold = async () => {}) {
  if (reached) await route.fetch({ maxRedirects: 0 }).catch(() => {});
  await hold(); await route.abort(reached ? 'connectionreset' : 'internetdisconnected').catch(() => {});
}
/** The page asked something in a pop-up of the browser. The step says the answer: true, false or a text. Without one it is "Cancel", as nobody agreed. */
export const reply = (page, d) => { const a = page.utAnswer; return (a === undefined || a === false ? d.dismiss() : d.accept(a === true ? undefined : String(a))).catch(() => {}); };
export function driver(page, ctx, base, { touch = false, allow } = {}) {
  page.setDefaultTimeout(8000);
  // A test of a local app stays local: no step runs on another host, where it could type test logins into a real page.
  const near = (u) => !/^https?:/.test(u) || !local(base) || local(u) || new URL(u).hostname === allow; let away = '';
  page.on('framenavigated', (f) => { if (f === page.mainFrame() && !near(f.url())) away = new URL(f.url()).host; });
  const unique = Date.now().toString(36), say = (v) => (typeof v === 'string' ? v.replaceAll('{unique}', unique) : v); // a new word in each run, for things that must not exist yet
  const typed = (v) => { const n = /^\$([A-Z][A-Z0-9_]{2,})$/.exec(v)?.[1]; if (!n) return say(v); if (process.env[n] === undefined) throw new Error(`set ${n} first`); return process.env[n]; }; // "$E2E_PASSWORD" keeps a password out of the file
  const all = (t0, strict, in_ = page) => { const t = typeof t0 === 'string' ? t0 : Object.fromEntries(Object.entries(t0).map(([k, v]) => [k, say(v)])); return pick(t, strict, in_); };
  const pick = (t, strict, in_) => typeof t === 'string' || t.css ? in_.locator(t.css || t) : t.role ? in_.getByRole(t.role, { name: t.name, exact: t.exact }) : t.label ? in_.getByLabel(t.label) : t.testid ? in_.getByTestId(t.testid) : in_.getByText(strict ? new RegExp(t.text.trim().replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\s+/g, '\\s+')) : t.text);
  const find = (t, strict, in_) => all(t, strict, in_).locator('visible=true').first(); // a hidden twin, such as the phone menu, must not answer for the one on screen
  const home = () => { if (away) throw new Error(`the page went to ${away}, which is not this computer. No step runs there. Get the user's OK, then pass --allow-host`); };
  const ready = async (t) => { const el = find(t); await el.waitFor(); home(); return el; }; // the page can leave by itself while a step waits for its element
  let cdp, net = null; const line = async (offline) => { if (!cdp) { cdp = await ctx.newCDPSession(page); await cdp.send('Network.enable'); } await cdp.send('Network.emulateNetworkConditions', { offline, ...(net || { latency: 0, downloadThroughput: -1, uploadThroughput: -1 }) }); };
  async function act(s) {
    home(); page.utAnswer = s.answer;
    if (s.mock) { await page.unroute(s.mock).catch(() => {}); // fake a server answer: {"mock": "**/api/x", "status": 500, "json": {...}, "delay": 3000}
      if (!s.off) await page.route(s.mock, async (r) => { if (s.delay) await new Promise((k) => setTimeout(k, s.delay)); if (s.status || s.json !== undefined) await r.fulfill({ status: s.status || 200, json: s.json ?? {} }).catch(() => {}); else await r.continue().catch(() => {}); }); }
    else if (s.offline !== undefined) { if (net) await line(s.offline); await ctx.setOffline(s.offline); } // the slow line would win over "offline"
    else if (s.slow !== undefined) { if (ctx.browser()?.browserType().name() !== 'chromium') throw new Error('a slow line works only in Chromium'); if (s.slow && !NET[s.slow]) throw new Error('slow is "4g", "3g" or false'); net = NET[s.slow] || null; await line(false); }
    else if (s.lose) { let done = false; await page.route(s.lose, (r) => done || /^(GET|HEAD|OPTIONS)$/.test(r.request().method()) ? r.fallback() : (done = true, drop(r, !s.before))); } // the next write to this address loses its answer. "before": it never arrives
    else if (s.upload) await all(s.upload).first().setInputFiles(s.file); // a file input is often hidden
    else if (s.goto !== undefined) { const to = new URL(s.goto, base); if (!near(to.href)) throw new Error(`refused: ${to.host} is not this computer. Get the user's OK, then pass --allow-host`); await page.goto(to.href); }
    else if (s.click) await (await ready(s.click))[touch ? 'tap' : 'click'](); else if (s.fill) await (await ready(s.fill)).fill(typed(s.value)); else if (s.press) await page.keyboard.press(s.press);
    else if (s.hover) await find(s.hover).hover(); else if (s.select) await (await ready(s.select)).selectOption(typed(s.value)); else if (s.wait) await page.waitForTimeout(s.wait);
    else if (s.expect) await find(s.expect).waitFor({ state: s.gone ? 'hidden' : 'visible' });
    else throw new Error('unknown step ' + JSON.stringify(s));
  }
  let open = 0; page.on('request', () => open++); for (const e of ['requestfinished', 'requestfailed']) page.on(e, () => open--);
  const settle = async () => { // two paints, then 60 ms with no request in flight, 3 s at most
    await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))).catch(() => {});
    for (let quiet = 0, end = Date.now() + 3000; quiet < 3 && Date.now() < end; quiet = open > 0 ? 0 : quiet + 1) await new Promise((r) => setTimeout(r, 20)); };
  return { find, act, settle };
}
