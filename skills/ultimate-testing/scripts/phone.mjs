#!/usr/bin/env node
// Runs a flow on an Android emulator or phone. Maestro does the taps; adb takes the screenshot and the video.
//   phone.mjs flow.json --device emulator-5554 --out DIR [--keep]     --keep leaves the running app and its data as they are
import fs from 'node:fs';
import path from 'node:path';
import { spawn, spawnSync } from 'node:child_process';
import { parseArgs } from 'node:util';
import { pathToFileURL } from 'node:url';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------- our steps, written the way Maestro wants them. Maestro reads YAML, and JSON is YAML.
const pickOf = (t) => typeof t === 'string' ? { text: t } : t;
export function toMaestro(flow, { keep = false, wipe = false } = {}) {
  const out = keep ? [] : [{ launchApp: { appId: flow.app, stopApp: true, clearState: wipe, label: 'Open the app' } }];
  for (const [i, s] of (flow.steps || []).entries()) {
    const label = s.name || `Step ${i + 1}`, on = (t) => ({ ...pickOf(t), label });
    if (s.tap) out.push({ tapOn: on(s.tap) }); else if (s.long_press) out.push({ longPressOn: on(s.long_press) });
    else if (s.type !== undefined) { if (s.into) out.push({ tapOn: on(s.into) }); out.push({ inputText: { text: String(s.type), label } }, { hideKeyboard: { label, optional: true } }); }
    else if (s.scroll_to) out.push({ scrollUntilVisible: { element: pickOf(s.scroll_to), label } });
    else if (s.swipe) out.push({ swipe: { direction: s.swipe.toUpperCase(), label } });
    else if (s.open) out.push({ openLink: { link: s.open, label } });
    else if (s.back) out.push({ back: { label } });
    else if (s.offline !== undefined) out.push({ setAirplaneMode: { value: s.offline ? 'enabled' : 'disabled', label } });
    else if (s.expect) out.push({ extendedWaitUntil: { [s.gone ? 'notVisible' : 'visible']: pickOf(s.expect), timeout: s.within || 10000, label } });
    else throw new Error('unknown step ' + JSON.stringify(s));
  }
  const b = flow.bug; if (b) out.push({ extendedWaitUntil: { [b.gone ? 'notVisible' : 'visible']: pickOf(b.see), timeout: 5000, label: 'Bug: ' + b.note } });
  return out;
}
export const maestroFile = (flow, o) => `${JSON.stringify({ appId: flow.app })}\n---\n${JSON.stringify(toMaestro(flow, o), null, 1)}\n`;

// ---------- what Maestro did: one line per named step, with the time it began
export function readSteps(entries, began) {
  const steps = []; let failed = null;
  for (const e of entries) { const name = Object.values(e.command || {}).find((c) => c?.label)?.label, m = e.metadata || {};
    if (!name) { if (m.status === 'FAILED') failed ??= steps.at(-1)?.name || 'start'; continue; }
    if (steps.at(-1)?.name !== name) steps.push({ name, at: Math.max(0, +((m.timestamp - began) / 1000).toFixed(1)) });
    if (m.status === 'FAILED') failed ??= name; }
  return { steps, failed };
}

// ---------- where the bug is on the screen, from Android's own list of what is shown
const plain = (s) => s.replace(/&(?:#(\d+)|#x([0-9a-f]+)|(\w+));/gi, (_, d, h, n) => d ? String.fromCodePoint(+d) : h ? String.fromCodePoint(parseInt(h, 16)) : { quot: '"', apos: "'", lt: '<', gt: '>', amp: '&' }[n] ?? _);
export function findBox(xml, target) {
  const t = pickOf(target), full = (re, s) => { try { return new RegExp(`^(?:${re})$`, 'is').test(s); } catch { return re === s; } }, hits = [];
  for (const [tag] of xml.matchAll(/<node\b[^>]*>/g)) { const at = (k) => plain(tag.match(new RegExp(` ${k}="([^"]*)"`))?.[1] ?? '');
    const same = (re, s) => s !== '' && (s === re || full(re, s));
    if (t.text !== undefined && !same(t.text, at('text')) && !same(t.text, at('content-desc'))) continue;
    if (t.id !== undefined && !same(t.id, at('resource-id')) && !same(t.id, at('resource-id').split('/').pop())) continue;
    const b = at('bounds').match(/^\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]$/)?.slice(1).map(Number);
    if (b && b[2] > b[0] && b[3] > b[1]) hits.push({ x: b[0], y: b[1], width: b[2] - b[0], height: b[3] - b[1] }); }
  return hits[+t.index || 0] || null;
}

export function phone(serial) {
  const adb = process.env.UT_ADB || 'adb', maestro = process.env.UT_MAESTRO || 'maestro', real = !serial.startsWith('emulator-');
  const raw = (...a) => { const p = spawnSync(adb, ['-s', serial, ...a], { maxBuffer: 1 << 28, timeout: 90000 }); if (p.error) throw p.error; return p; };
  const sh = (c, must = true) => { const p = raw('shell', c); if (must && p.status) throw new Error(`${c}: ${String(p.stderr || p.stdout).trim().slice(0, 300)}`); return String(p.stdout); };
  const m = [...sh('wm size').matchAll(/(\d+)x(\d+)/g)].at(-1); if (!m) throw new Error('cannot read the screen size of ' + serial);
  const [W, H] = [+m[1], +m[2]], scale = Math.min(1, 540 / Math.min(W, H)), even = (n) => Math.round(n * scale / 2) * 2, width = even(W), height = even(H);
  // A still screen: no animations, and a fixed clock, battery and signal, so two runs can look the same. Never changed on someone's own phone.
  const quiet = () => { if (real) return; for (const k of ['window_animation_scale', 'transition_animation_scale', 'animator_duration_scale']) sh(`settings put global ${k} 0`);
    sh('settings put global sysui_demo_allowed 1'); for (const x of ['enter', 'clock -e hhmm 1200', 'battery -e level 100 -e plugged false', 'network -e wifi show -e level 4', 'notifications -e visible false']) sh(`am broadcast -a com.android.systemui.demo -e command ${x}`, false); };
  const run = (flow, dir, options) => new Promise((ok, no) => {
    fs.rmSync(dir, { recursive: true, force: true }); fs.mkdirSync(dir, { recursive: true }); const file = path.join(dir, 'flow.yaml'), log = fs.openSync(path.join(dir, 'maestro.log'), 'w');
    fs.writeFileSync(file, maestroFile(flow, options));
    const p = spawn(maestro, ['--device', serial, 'test', '--debug-output', dir, '--flatten-debug-output', file], { stdio: ['ignore', log, log], timeout: 300000 });
    p.on('error', no).on('exit', (code, signal) => { fs.closeSync(log); code ??= signal; // killed: never a pass
      const f = fs.readdirSync(dir, { recursive: true }).map(String).find((n) => /(^|\/)commands.*\.json$/.test(n));
      if (!f) return no(new Error('Maestro did not run the flow: ' + fs.readFileSync(path.join(dir, 'maestro.log'), 'utf8').trim().slice(-600)));
      ok({ code, entries: JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8')) }); }); });
  const screen = () => { const p = raw('exec-out', 'screencap', '-p'), at = p.stdout.indexOf(Buffer.from([0x89, 0x50, 0x4e, 0x47])); if (at < 0) throw new Error('no screenshot from ' + serial); return p.stdout.subarray(at); };
  const layout = () => { for (let i = 0; i < 3; i++) { const f = '/sdcard/ut-screen.xml'; sh(`rm -f ${f}`, false); sh(`uiautomator dump ${f}`, false); const x = sh(`cat ${f}`, false); if (x.includes('<node')) return x; } return ''; };

  async function attempt(film, flow, out) {
    const dir = path.join(out, 'phone'), bug = flow.bug, r = { seen: false, failed_step: null, steps: [], url: flow.app };
    quiet(); let rec, began = Date.now(); const clip = '/sdcard/ut-replay.mp4';
    if (film) { sh(`rm -f ${clip}`, false); if (!real) sh('settings put system show_touches 1');
      rec = spawn(adb, ['-s', serial, 'shell', `screenrecord --size ${width}x${height} --bit-rate 4000000 --time-limit 180 ${clip}`], { stdio: 'ignore' }); rec.done = new Promise((k) => rec.on('exit', k).on('error', k));
      for (let i = 0; i < 50 && !/[1-9]/.test(sh(`stat -c %s ${clip} 2>/dev/null`, false)); i++) await sleep(100); began = Date.now(); }
    try {
      const { code, entries } = await run(flow, dir, { wipe: !real && !flow.keep_data }), got = readSteps(entries, began); r.steps = got.steps; r.failed_step = got.failed;
      const last = 'Bug: ' + bug.note; if (got.failed === last) { r.failed_step = null; r.error = 'the bug did not show'; } else if (got.failed || code) { r.failed_step ||= 'Maestro exit ' + code; r.error = `failed at: ${r.failed_step}`; } else r.seen = true;
      if (bug.hold) await sleep(bug.hold);
      const mark = bug.mark || (!bug.gone && bug.see), xml = r.seen && (mark || bug.hold) ? layout() : '';
      if (r.seen && bug.hold && xml && !!findBox(xml, bug.see) === !!bug.gone) { r.seen = false; r.error = `the bug was gone again after ${bug.hold} ms`; }
      const b = r.seen && mark && findBox(xml, mark); if (b) r.box = Object.fromEntries(Object.entries(b).map(([k, v]) => [k, v * (k === 'x' || k === 'width' ? width / W : height / H)]));
      if (!r.seen) r.steps = r.steps.filter((s) => s.name !== last);
    } catch (e) { r.error = String(e.message); r.broken = true; }
    if (film && !real) sh('settings put system show_touches 0', false);
    await sleep(film ? 1500 : 300); r.shot = screen();
    if (film) { sh('pkill -INT screenrecord', false); await Promise.race([rec.done, sleep(15000)]); rec.kill();
      const p = raw('pull', clip, path.join(out, 'replay.mp4')); sh(`rm -f ${clip}`, false); if (p.status) throw new Error('no video from the phone: ' + p.stderr); }
    if (r.broken) throw new Error(r.error);
    return r;
  }
  return { width, height, real, run, attempt, quiet };
}

if (import.meta.url === pathToFileURL(process.argv[1] || '').href) {
  const { values: o, positionals } = parseArgs({ allowPositionals: true, options: { device: { type: 'string' }, out: { type: 'string' }, keep: { type: 'boolean' } } });
  const flow = JSON.parse(fs.readFileSync(positionals[0], 'utf8')), p = phone(o.device), { code, entries } = await p.run(flow, o.out, { keep: o.keep }), { steps, failed } = readSteps(entries, 0);
  console.log(failed || code ? `failed at: ${failed || 'Maestro exit ' + code}` : `ok, ${steps.length} steps`); process.exit(failed || code ? 1 : 0);
}
