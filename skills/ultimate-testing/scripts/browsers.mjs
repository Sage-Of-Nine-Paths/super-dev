#!/usr/bin/env node
// Plays one flow in Chromium, then in Firefox or WebKit, and lists what differs. Chromium is the reference.
//   browsers.mjs flow.json --out DIR --with firefox,webkit [--phone] [--url URL] [--reset COMMAND] [--fetch]
// Exit: 0 same, 1 something is broken in one browser, 3 cannot tell, 4 a browser is missing.
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync, execSync } from 'node:child_process';
import { parseArgs } from 'node:util';
import { launch, driver, local } from './lib.mjs';

const { values: o, positionals } = parseArgs({ allowPositionals: true, options: {
  out: { type: 'string' }, with: { type: 'string' }, url: { type: 'string' }, reset: { type: 'string' },
  phone: { type: 'boolean', default: false }, fetch: { type: 'boolean', default: false } } });
const flow = JSON.parse(fs.readFileSync(positionals[0], 'utf8'));
const base = o.url || flow.url, root = process.env.UT_ROOT || process.cwd();
if (!local(base)) { console.error('refused: not a local target'); process.exit(2); }
const PHONE = { chromium: 'Pixel 7', webkit: 'iPhone 14' };
const [width, height] = (flow.viewport || '1280x800').split('x').map(Number);

const MISSING = /executable doesn't exist|please run/i, engines = o.with.split(',');

/** Browsers that Playwright does not have on this computer. Nothing is downloaded without --fetch. */
const missing = [];
for (const engine of engines) try { await (await launch(root, {}, engine)).browser.close(); } catch (e) { if (MISSING.test(e.message)) missing.push(engine); }
if (missing.length && !o.fetch) {
  console.error(`NOT ON THIS COMPUTER: ${missing.join(' and ')}. The download takes about 300 MB of disk for each, from Playwright (Microsoft). Tell the user the size. After a yes, add --fetch`);
  process.exit(4);
}
if (missing.length) {
  const { browser, home } = await launch(root);
  await browser.close();
  execFileSync('node', [path.join(path.dirname(home), 'cli.js'), 'install', ...missing], { stdio: 'inherit', timeout: 600000 });
}

/** What a user could notice in one frame: words, controls and their state, pictures that do not load. */
const look = () => {
  const seen = (e) => { const b = e.getBoundingClientRect(), s = getComputedStyle(e); return b.width > 0 && b.height > 0 && s.visibility !== 'hidden'; };
  const name = (e) => ((e.tagName === 'SELECT' ? '' : e.innerText) || e.getAttribute('aria-label') || e.name || e.placeholder || '').trim().replace(/\s+/g, ' ').slice(0, 60);
  const box = {};
  for (const e of [...document.querySelectorAll('button,a[href],input,select,textarea,[role=button]')].filter(seen)) {
    e.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
    const b = e.getBoundingClientRect(), top = document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2);
    let k = `${e.tagName.toLowerCase()} "${name(e)}"`; for (let n = 2; box[k]; n++) k = `${e.tagName.toLowerCase()} "${name(e)}" ${n}`;
    box[k] = { w: b.width, h: b.height, off: e.matches(':disabled') || e.getAttribute('aria-disabled') === 'true', under: !!top && !e.contains(top) && !top.contains(e) && ![...(e.labels || [])].some((l) => l.contains(top)),
      value: e.type === 'password' || !('value' in e) || e.tagName === 'BUTTON' ? '' : String(e.type === 'checkbox' || e.type === 'radio' ? e.checked : e.value).slice(0, 80) };
  }
  scrollTo(0, 0);
  return { text: (document.body?.innerText || '').replace(/\s+/g, ' ').trim(), sideways: document.documentElement.scrollWidth - innerWidth, box,
    lost: [...document.images].filter((i) => i.src && i.complete && !i.naturalWidth).map((i) => i.alt || i.src.split('/').pop().slice(0, 60)) };
};
async function lookAll(page) {
  const all = await Promise.all(page.frames().map((f) => f.evaluate(look).catch(() => null))), [main] = all;
  if (!main) return null;
  for (const f of all.slice(1).filter(Boolean)) { main.text += ' ' + f.text; main.lost.push(...f.lost); for (const [k, v] of Object.entries(f.box)) main.box['in a frame: ' + k] = v; }
  return main;
}

async function play(engine) {
  const r = { browser: engine, errors: [], ok: true, steps: [] };
  if (o.reset) execSync(o.reset, { cwd: root, stdio: 'ignore', timeout: 120000 });
  const { browser, devices } = await launch(root, {}, engine);
  r.version = browser.version();
  try {
    const small = { viewport: { width: 390, height: 844 }, hasTouch: true }; // Playwright cannot fake a whole phone in Firefox
    const ctx = await browser.newContext(o.phone ? devices[PHONE[engine]] || small : { viewport: { width, height } });
    const page = await ctx.newPage(), { act, settle } = driver(page, ctx, base, { touch: o.phone });
    page.on('dialog', (d) => d.dismiss().catch(() => {}));
    page.on('pageerror', (e) => r.errors.push(String(e).slice(0, 200)));
    let now = 'open the page';
    try {
      const answer = await page.goto(base);
      if (answer?.status() >= 400) throw new Error(`the page answered ${answer.status()}`);
      await settle();
      for (const [i, s] of (flow.steps || []).entries()) { now = s.name || `${i + 1}: ${Object.keys(s)[0]}`; await act(s); await settle(); r.steps.push(now); }
    } catch (e) { Object.assign(r, { ok: false, failed_step: now, error: String(e.message).split('\n')[0] }); }
    r.look = await lookAll(page);
    r.zoomed = o.phone && !await page.locator('meta[name=viewport]').count().catch(() => 1);
    await page.screenshot({ path: path.join(o.out, engine + '.png'), animations: 'disabled', caret: 'hide' }).catch(() => {});
  } finally { await browser.close(); }
  return r;
}

/** Compare one browser with two runs in Chromium. What differs between those two, such as a clock, is not compared. bad: a user is stopped. warn: look at the pictures. */
function judge(r, ref, twin) {
  const bad = [], warn = [], native = (e) => /^(Type|Reference|Syntax|Range|URI|Internal)Error\b/.test(e); // each browser words these in its own way
  if (!r.ok && r.zoomed && r.browser === 'webkit') return { browser: r.browser, version: r.version, status: 'none', what: [`the page has no <meta name="viewport">, so a phone shows it zoomed out, and the tap at "${r.failed_step}" could not be placed. Add the tag, then run this again`] };
  if (!r.ok) bad.push(`"${r.failed_step}" does not work here: ${r.error}`);
  const known = [...ref.errors, ...twin.errors], more = r.errors.filter(native).length > Math.max(ref.errors.filter(native).length, twin.errors.filter(native).length);
  for (const e of new Set(r.errors.filter((x) => !known.includes(x) && (more || !native(x))))) (r.ok ? warn : bad).push(`script error only here: ${e}`);
  if (r.ok && !(r.look && ref.look && twin.look)) return { browser: r.browser, version: r.version, status: 'none', what: ['the last screen could not be read'] };
  if (r.ok) {
    const digits = (s) => s.replace(/\d+/g, '#'), words = (x) => x.look.text.split(' ');
    const [mine, one, two] = [r, ref, twin].map(words);
    if (digits(r.look.text) !== digits(ref.look.text) && digits(ref.look.text) === digits(twin.look.text)) warn.push('the words on the last screen differ');
    else if (one.length === two.length && one.length === mine.length) { const at = one.findIndex((w, i) => w === two[i] && w !== mine[i]); if (at >= 0) warn.push(`it shows "${mine[at]}" where Chromium shows "${one[at]}"`); }
    if (r.look.sideways > 1 && ref.look.sideways <= 1) warn.push(`the page scrolls sideways by ${Math.round(r.look.sideways)} px`);
    for (const p of r.look.lost) if (!ref.look.lost.includes(p)) warn.push(`the picture "${p}" does not load`);
    for (const [k, c] of Object.entries(ref.look.box)) {
      const m = r.look.box[k], t = twin.look.box[k];
      if (!t) continue; // it changes from run to run
      if (!m) { warn.push(`${k} is missing`); continue; }
      if (m.off && !c.off && !t.off) bad.push(`${k} is switched off here`);
      if (m.under && !c.under && !t.under) bad.push(`something lies over ${k}, so nobody can press it`);
      if (m.value !== c.value && c.value === t.value) warn.push(`${k} holds "${m.value}" where Chromium holds "${c.value}"`);
      if (m.w < c.w * 0.6 || m.h < c.h * 0.6) warn.push(`${k} is much smaller: ${Math.round(m.w)}x${Math.round(m.h)} against ${Math.round(c.w)}x${Math.round(c.h)}`);
    }
  }
  return { browser: r.browser, version: r.version, status: bad.length ? 'bad' : warn.length ? 'warn' : 'good', what: [...bad, ...warn].slice(0, 8) };
}

fs.mkdirSync(o.out, { recursive: true });
const twin = await play('chromium'), ref = twin.ok ? await play('chromium') : twin, list = [];
if (ref.ok) for (const engine of engines) {
  try { list.push(judge(await play(engine), ref, twin)); } catch (e) { list.push({ browser: engine, status: 'none', what: ['could not start: ' + String(e.message).split('\n')[0]] }); }
} else for (const engine of engines) list.push({ browser: engine, status: 'none', what: [`the flow fails in Chromium too, at "${ref.failed_step}": ${ref.error}`] });
const res = { chromium: ref.version, browsers: list };
fs.writeFileSync(path.join(o.out, 'result.json'), JSON.stringify(res, null, 2));
const WORD = { good: 'SAME AS CHROMIUM', warn: 'DIFFERS, look at the pictures', bad: 'BROKEN HERE', none: 'CANNOT TELL' };
for (const b of list) console.log(`${b.browser} ${b.version || ''}: ${WORD[b.status]}${b.what.map((w) => '\n  ' + w).join('')}`);
console.log('pictures: ' + o.out);
process.exit(list.some((b) => b.status === 'bad') ? 1 : list.some((b) => b.status === 'none') ? 3 : 0);
