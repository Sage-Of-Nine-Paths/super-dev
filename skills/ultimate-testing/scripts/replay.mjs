#!/usr/bin/env node
// Reproduces a screen bug by script. Try 1 takes the screenshot. The last try starts fresh and records a video.
// Then it checks that the bug showed every time, and that the video ends on the same screen as the screenshot.
// A flow with "url" runs in a browser. A flow with "app" runs on Android, through phone.mjs.
//   replay.mjs replay.json --out DIR [--times 2] [--allow-host HOST]
import fs from 'node:fs';
import path from 'node:path';
import { execSync, execFileSync } from 'node:child_process';
import { parseArgs } from 'node:util';
import { launch, driver, local } from './lib.mjs';
const { values: o, positionals } = parseArgs({ allowPositionals: true, options: { out: { type: 'string' }, times: { type: 'string', default: '2' }, cwd: { type: 'string' }, 'allow-host': { type: 'string' } } });
const spec = JSON.parse(fs.readFileSync(positionals[0], 'utf8')), flow = spec.flow, bug = flow.bug, times = Math.max(2, +o.times); flow.steps ||= []; // a bug that shows when the page opens needs no steps
if (!flow.app && !local(flow.url) && o['allow-host'] !== new URL(flow.url).hostname) { console.error('refused: not a local target. Get the user\'s OK, then pass --allow-host'); process.exit(2); }
const phone = flow.app && (await import('./phone.mjs')).phone(process.env.UT_DEVICE), clip = phone ? 'replay.mp4' : 'replay.webm';
const [width, height] = phone ? [phone.width, phone.height] : (flow.viewport || '1280x800').split('x').map(Number), size = { width, height }, sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const root = process.env.UT_ROOT || process.cwd(); // only Chrome plays the phone's video format, so try it first there
let { browser, home } = await (phone ? launch(root, { channel: 'chrome' }).catch(() => launch(root)) : launch(root, {}, flow.browser));

const overlay = () => { // drawn on top of the page, takes no clicks, removed before the last picture
  const make = () => { const h = document.createElement('div'); h.popover = 'manual'; h.style.cssText = 'position:fixed;inset:0;width:100%;height:100%;margin:0;padding:0;border:0;background:none;overflow:hidden;pointer-events:none'; const r = h.attachShadow({ mode: 'closed' });
    r.innerHTML = `<style>#c{position:absolute;left:0;top:0;width:22px;height:22px;margin:-11px;border-radius:50%;background:#1240e0cc;border:2px solid #fff;box-shadow:0 1px 6px #0006;transition:transform .35s ease;transform:translate(-50px,-50px)}#c.d{box-shadow:0 0 0 12px #1240e044}#t{position:absolute;left:50%;bottom:16px;transform:translateX(-50%);max-width:80%;background:#0b0b10e6;color:#fff;font:600 16px/1.4 system-ui,sans-serif;padding:8px 14px;border-radius:6px}#t:empty{display:none}#b{position:absolute;border:3px solid #e01e1e;border-radius:6px;display:none}</style><div id=b></div><div id=c></div><div id=t></div>`;
    document.documentElement.append(h); const top = () => { if (h.matches(':popover-open')) h.hidePopover(); h.showPopover(); }; top(); // above the page's own dialogs
    const g = (i) => r.getElementById(i);
    window.__utShow = { say: (t) => { top(); g('t').textContent = t; }, move: (x, y) => { g('c').style.transform = `translate(${x}px,${y}px)`; }, press: (on) => g('c').classList.toggle('d', on), box: (b) => { top(); Object.assign(g('b').style, { display: 'block', left: b.x - 6 + 'px', top: b.y - 6 + 'px', width: b.width + 12 + 'px', height: b.height + 12 + 'px' }); }, off: () => h.remove() }; };
  document.documentElement ? make() : addEventListener('DOMContentLoaded', make); };

async function attempt(film) {
  if (spec.reset) execSync(spec.reset, { cwd: o.cwd || process.env.UT_ROOT, stdio: 'ignore', timeout: 120000 });
  if (phone) return phone.attempt(film, flow, o.out);
  for (const end = Date.now() + 20000; ;) { try { await fetch(flow.url, { signal: AbortSignal.timeout(8000) }); break; } catch { if (Date.now() > end) { console.error(`${flow.url} does not answer. Start the app, or pass its address with --url.`); process.exit(2); } await sleep(200); } } // an app that hangs must end the replay too
  const ctx = await browser.newContext({ viewport: size, reducedMotion: 'reduce', ...(film && { recordVideo: { dir: o.out, size: { width: width + width % 2, height: height + height % 2 } } }) });
  if (film) await ctx.addInitScript(overlay);
  const page = await ctx.newPage(), { find, act, settle } = driver(page, ctx, flow.url, { allow: o['allow-host'] }), show = (f, ...a) => film && page.evaluate(([f, a]) => window.__utShow?.[f](...a), [f, a]).catch(() => {});
  page.on('dialog', (d) => d.dismiss().catch(() => {}));
  let status = 200; page.on('response', (x) => { if (x.request().isNavigationRequest() && x.frame() === page.mainFrame()) status = x.status(); });
  const t0 = Date.now(), r = { seen: false, failed_step: 'open the page', steps: [] }, stamp = (name) => r.steps.push({ name, at: +((Date.now() - t0) / 1000).toFixed(1) });
  try {
    await page.goto(flow.url); await settle(); if (film) await sleep(500);
    for (const [i, s] of flow.steps.entries()) {
      const name = s.name || Object.keys(s)[0]; r.failed_step = name; stamp(name);
      await show('say', `${i + 1}. ${name}`);
      const target = s.click || s.fill || s.hover || s.select;
      if (film && target) { const el = find(target); await el.scrollIntoViewIfNeeded(); const b = await el.boundingBox(); if (b) { await show('move', b.x + b.width / 2, b.y + b.height / 2); await sleep(450); await show('press', true); } }
      await act(s); await settle(); await show('press', false); if (film) await sleep(600);
    }
    r.failed_step = null;
    if (bug.gone && status >= 400) throw new Error(`the page answered ${status}`);
    if (bug.see) { const miss = await find(bug.see, true).waitFor({ state: bug.gone ? 'hidden' : 'visible', timeout: 5000 }).then(() => null, (e) => e); if (miss) throw miss; }
    if (bug.test && !await page.evaluate(bug.test).catch((e) => { r.failed_step = 'bug.test'; throw e; })) throw new Error('bug.test is false');
    r.seen = true;
  } catch (e) { r.error = String(e.message).split('\n')[0]; if (status >= 400) r.failed_step ??= `open the page, it answered ${status}`; }
  // The check looks at the first page only. If the proof shows in another tab or in an iframe, the answer would be wrong both ways.
  if (bug.see && !r.failed_step && r.seen === !!bug.gone) for (const p of ctx.pages()) for (const f of p.frames()) if (f !== page.mainFrame() && await find(bug.see, true, f).count().catch(() => 0)) { r.seen = false; r.failed_step = `bug.see: it shows in ${p === page ? 'an iframe' : 'a new tab'}, and the replay looks at the first page only`; }
  const mark = bug.mark || (!bug.gone && bug.see);
  if (r.seen && mark) { await find(mark, true).scrollIntoViewIfNeeded().catch(() => {}); r.box = await find(mark, true).evaluate((e) => { const t = document.createRange(); t.selectNodeContents(e); const a = e.getBoundingClientRect(), b = t.getBoundingClientRect(), c = b.width && b.width < a.width && !e.querySelector('*') ? b : a; return { x: c.x, y: c.y, width: c.width, height: c.height }; }).catch(() => null); }
  if (r.seen) stamp('Bug: ' + bug.note);
  if (film) { await show('say', r.seen ? 'Bug: ' + bug.note : 'The bug did not show'); if (r.box) await show('box', r.box); await sleep(2000); await show('off'); await sleep(1000); }
  r.url = page.url();
  r.shot = await page.screenshot({ mask: (bug.mask || []).map(find), maskColor: '#888', animations: 'disabled', caret: 'hide' });
  await ctx.close();
  if (film) { const p = await page.video().path(); fs.renameSync(p, path.join(o.out, 'replay.webm')); }
  return r;
}

if (phone) process.on('uncaughtException', (e) => { console.error(e.message); process.exit(2); });
const runs = [];
for (let i = 1; i <= times; i++) {
  try { runs.push(await attempt(i === times)); } catch (e) {
    if (!/ffmpeg/i.test(e.message)) throw e; // Playwright fetches its own small video encoder once, from Microsoft
    execFileSync('node', [path.join(path.dirname(home), 'cli.js'), 'install', 'ffmpeg'], { stdio: 'ignore' });
    await browser.close().catch(() => {}); ({ browser } = await launch(root, {}, flow.browser)); runs.push(await attempt(true)); }
}
const first = runs.find((r) => r.seen) || runs[0], last = runs.at(-1);
const uri = (type, b) => `data:${type};base64,${b.toString('base64')}`;
const desk = flow.browser ? (await launch(root)).browser : browser; // pictures and videos are compared in Chromium, which plays every video format
const tool = await desk.newPage({ viewport: { width, height } });
// Percent of the picture that matches, and of the marked area alone, whichever is lower. Video gets more slack for its compression.
const same = (a, b, video) => tool.evaluate(async ([a, b, w, h, video, box]) => {
  // An odd size is filmed one pixel larger, since video needs even numbers. Only the even part that both pictures share is compared.
  const paint = (src) => { const c = document.createElement('canvas'); c.width = w / 2; c.height = h / 2; const x = c.getContext('2d', { willReadFrequently: true }), k = src.videoWidth ? src.videoWidth / (w + w % 2) : src.naturalWidth / w; x.imageSmoothingQuality = 'high';
    x.drawImage(src, 0, 0, (w - w % 2) * k, (h - h % 2) * k, 0, 0, c.width, c.height); return x.getImageData(0, 0, c.width, c.height).data; };
  const img = async (u) => { const i = new Image(); i.src = u; await i.decode(); return i; };
  const end = async (u) => { const v = document.createElement('video'); v.muted = true; v.src = u; await new Promise((ok, no) => { v.onloadeddata = ok; v.onerror = () => no(new Error('video does not play')); }); await new Promise((ok) => { v.onseeked = ok; v.currentTime = Number.isFinite(v.duration) ? v.duration : 1e6; }); return v; };
  const p = paint(await img(a)), q = paint(video ? await end(b) : await img(b));
  const W = w / 2 | 0, H = h / 2 | 0, part = (x0, y0, x1, y1) => { let ok = 0, n = 0; for (let y = Math.max(0, y0 | 0); y < Math.min(H, y1); y++) for (let x = Math.max(0, x0 | 0); x < Math.min(W, x1); x++) { const i = (y * W + x) * 4; n++;
    ok += Math.max(Math.abs(p[i] - q[i]), Math.abs(p[i + 1] - q[i + 1]), Math.abs(p[i + 2] - q[i + 2])) <= (video ? 48 : 12); } return n ? ok / n * 100 : 100; };
  return +Math.min(part(0, 0, W, H), box ? part(box.x / 2, box.y / 2, (box.x + box.width) / 2, (box.y + box.height) / 2) : 100).toFixed(1); }, [a, b, width, height, video, first.box]).catch((e) => String(e.message).split('\n')[0]);
const shot = uri('image/png', first.shot), res = { seen: runs.filter((r) => r.seen).length, times, note: bug.note, url: first.url, steps: last.steps,
  same_screen_pct: await same(shot, uri('image/png', last.shot)), video_ends_on_screenshot_pct: await same(shot, uri(phone ? 'video/mp4' : 'video/webm', fs.readFileSync(path.join(o.out, clip))), true),
  box: first.box && Object.fromEntries(['x', 'y', 'width', 'height'].map((k) => [k, Math.round(first.box[k])])), view: [width, height], tries: runs.map(({ shot, box, steps, ...r }) => r) };
res.video_matches = res.seen === times && res.video_ends_on_screenshot_pct >= 97;
fs.writeFileSync(path.join(o.out, 'shot.png'), first.shot);
// The marked copy: a red box on the bug and the note below. The clean screenshot stays as it was.
const esc = (s) => String(s).replace(/[<&]/g, (c) => ({ '<': '&lt;', '&': '&amp;' })[c]), b = first.box;
await tool.setContent(`<body style="margin:0;background:#fff;font:600 20px/1.4 system-ui,sans-serif"><div style="position:relative;width:${width}px;height:${height}px;overflow:hidden"><img src="${shot}" style="display:block;width:${width}px">${b ? `<div style="position:absolute;left:${b.x - 8}px;top:${b.y - 8}px;width:${b.width + 16}px;height:${b.height + 16}px;box-sizing:border-box;border:4px solid #e01e1e;border-radius:8px;box-shadow:0 0 0 9999px #0b0b1033"></div>` : ''}</div><div style="background:#e01e1e;color:#fff;padding:14px 20px">${esc(bug.note)}<div style="font-weight:400;font-size:15px">${esc(first.url)}</div></div>`);
await tool.screenshot({ path: path.join(o.out, 'marked.png'), fullPage: true });
await browser.close(); if (desk !== browser) await desk.close(); if (flow.browser) res.browser = flow.browser;
fs.writeFileSync(path.join(o.out, 'result.json'), JSON.stringify(res, null, 2)); console.log(JSON.stringify(res, null, 2)); process.exit(res.seen === times ? 0 : 1);
