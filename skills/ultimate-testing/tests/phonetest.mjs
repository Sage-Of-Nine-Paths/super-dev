// Checks the Android logic with a stand-in phone: fake `adb` and `maestro` that answer in the formats of the real ones.
// It proves our side only. It does not prove that a real emulator behaves this way. Run: node tests/phonetest.mjs
import fs from 'node:fs'; import os from 'node:os'; import path from 'node:path'; import assert from 'node:assert/strict'; import { spawnSync, execFileSync } from 'node:child_process';
import { launch } from '../scripts/lib.mjs'; import { toMaestro, maestroFile, readSteps, findBox } from '../scripts/phone.mjs';
process.env.UT_TELEMETRY ??= 'off';
const T = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'ut-phone-'))), UT = path.join(import.meta.dirname, '../scripts/ut.py'), at = (...p) => path.join(T, ...p);

// 1. pure logic
const flow = { app: 'com.example.shop', steps: [{ name: 'Open cart', tap: 'Cart' }, { name: 'Coupon', into: { id: 'coupon' }, type: 'SAVE' }, { name: 'Down', swipe: 'up' }, { name: 'Lose network', offline: true }, { name: 'Total', expect: { text: 'Total.*' } }], bug: { see: { text: 'Total: NaN' }, note: 'Total shows NaN' } };
const m = toMaestro(flow, { wipe: true });
assert.equal(m[0].launchApp.clearState, true); assert.equal(toMaestro(flow)[0].launchApp.clearState, false); assert.ok(!toMaestro(flow, { keep: true }).some((c) => c.launchApp));
assert.deepEqual(m.map((c) => Object.keys(c)[0]), ['launchApp', 'tapOn', 'tapOn', 'inputText', 'hideKeyboard', 'swipe', 'setAirplaneMode', 'extendedWaitUntil', 'extendedWaitUntil']);
assert.throws(() => toMaestro({ app: 'a', steps: [{ click: 'x' }] }), /unknown step/); assert.equal(maestroFile(flow).split('\n---\n').length, 2);
const node = (text, id, b, desc = '') => `<node index="0" text="${text}" resource-id="${id}" class="android.widget.TextView" content-desc="${desc}" bounds="${b}" />`;
const xml = `<?xml version='1.0'?><hierarchy rotation="0">${node('', '', '[0,0][1080,2400]')}${node('Cart', 'com.example.shop:id/cart', '[40,200][240,300]')}${node('Tom &amp; Co', '', '[0,0][0,0]')}${node('Tom &amp; Co', '', '[10,20][110,60]')}${node('', '', '[900,100][1000,200]', 'Menu')}${node('Total: NaN', 'com.example.shop:id/total', '[40,1200][640,1300]')}</hierarchy>`;
assert.deepEqual(findBox(xml, { id: 'total' }), { x: 40, y: 1200, width: 600, height: 100 }); assert.deepEqual(findBox(xml, 'Tom & Co'), { x: 10, y: 20, width: 100, height: 40 }, 'skips parts with no size');
assert.ok(findBox(xml, 'total: .*') && findBox(xml, 'Menu') && !findBox(xml, 'Total') && !findBox(xml, { text: 'Cart', id: 'total' }) && !findBox(xml, '(')); assert.equal(findBox(xml, ''), null, 'empty text must not match every empty part');
const e = (label, timestamp, status = 'COMPLETED') => ({ command: { tapOnElement: { label } }, metadata: { timestamp, status } });
assert.deepEqual(readSteps([{ command: { applyConfigurationCommand: {} }, metadata: { status: 'COMPLETED' } }, e('A', 1500), e('B', 3000), e('B', 3200), e('C', 9000, 'FAILED')], 1000), { steps: [{ name: 'A', at: 0.5 }, { name: 'B', at: 2 }, { name: 'C', at: 8 }], failed: 'C' });

// 2. the stand-in phone
const { browser } = await launch('/', { channel: 'chrome' }).catch(() => launch('/')); const draw = async (file, text) => { const p = await browser.newPage({ viewport: { width: 540, height: 1200 }, deviceScaleFactor: 2 });
  await p.setContent(`<body style="margin:0;font:32px sans-serif;background:#fff"><div style="position:absolute;left:20px;top:100px">Cart</div><div style="position:absolute;left:20px;top:600px">${text}</div>`); await p.screenshot({ path: at(file) }); await p.close(); };
await draw('bug.png', 'Total: NaN'); await draw('good.png', 'Total: 12.00');
for (const n of ['bug', 'good']) execFileSync('ffmpeg', ['-v', 'error', '-y', '-loop', '1', '-i', at(n + '.png'), '-t', '2', '-vf', 'scale=540:1200', '-pix_fmt', 'yuv420p', at(n + '.mp4')]);
await browser.close(); fs.writeFileSync(at('screen.xml'), xml); fs.writeFileSync(at('good.xml'), xml.replace('Total: NaN', 'Total: 12.00'));
const script = (name, body) => { fs.writeFileSync(at(name), `#!${process.execPath}\nconst fs=require('fs'),path=require('path'),T=${JSON.stringify(T)},at=(...p)=>path.join(T,...p),read=(f)=>fs.existsSync(at(f))?fs.readFileSync(at(f),'utf8'):'',mode=read('mode'),a=process.argv.slice(2);\n${body}`); fs.chmodSync(at(name), 0o755); };
script('adb', `
fs.appendFileSync(at('calls'), a.join(' ') + '\\n');
const say = (s) => { process.stdout.write(s); }, bad = mode === 'none' || (mode === 'fades' && Date.now() - +read('done') > 1000) ? 'good' : 'bug';
if (a[0] === 'devices') { say('List of devices attached\\n' + read('devices') + '\\n'); process.exit(); }
const c = a.slice(2), s = c[1] || '';
if (c[0] === 'exec-out') say(fs.readFileSync(at(bad + '.png')));
else if (c[0] === 'pull') fs.copyFileSync(at(bad + '.mp4'), c[2]);
else if (c[0] === 'shell') {
  if (s === 'wm size') say('Physical size: 1080x2400\\n');
  else if (s.startsWith('screenrecord')) { fs.rmSync(at('stop'), { force: true }); setInterval(() => { if (fs.existsSync(at('stop'))) process.exit(); }, 50); }
  else if (s.startsWith('pkill')) fs.writeFileSync(at('stop'), '');
  else if (s.includes('base.apk')) say('5242880\\n');
  else if (s.startsWith('stat')) say('4096\\n');
  else if (s.startsWith('cat /sdcard')) say(read(bad === 'bug' ? 'screen.xml' : 'good.xml'));
  else if (s.startsWith('pm path')) say(s.endsWith('com.example.shop') ? 'package:/data/app/base.apk\\n' : '');
  else if (s.startsWith('cmd package')) say('priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true\\ncom.example.shop/.MainActivity\\n');
  else if (s.startsWith('am start')) { if (mode === 'noopen') { say('Starting: Intent\\nError type 3\\nError: Activity class {com.example.shop/.MainActivity} does not exist.\\n'); process.exit(); } const n = +read('starts'); if (read('home')) { fs.rmSync(at('home')); const warm = s.includes('0x10008000'); say('Status: ok\\nLaunchState: ' + (mode === 'cold' ? 'COLD' : warm ? 'WARM' : 'HOT') + '\\nTotalTime: ' + (warm ? 300 : 80) + '\\n'); process.exit(); } fs.writeFileSync(at('starts'), String(n + 1)); say('Starting: Intent\\nStatus: ok\\nLaunchState: COLD\\nTotalTime: ' + [900, 500, 700][n % 3] + '\\nWaitTime: 950\\n'); }
  else if (s === 'input keyevent HOME') fs.writeFileSync(at('home'), '1');
  else if (s.startsWith('dumpsys package')) say('Packages:\\n  Package [com.example.shop] (1a2b):\\n    versionName=1.0\\n    flags=[ ' + (mode === 'debug' ? 'DEBUGGABLE ' : '') + 'HAS_CODE ALLOW_BACKUP ]\\n');
  else if (s.startsWith('date')) say('1000\\n');
  else if (s.startsWith('logcat')) { if (mode !== 'nolog') say('--------- beginning of events\\n   999.500  500  600 I am_crash: [1,0,com.example.shop,0,Old,before we began]\\n  1001.250  500  600 I am_proc_start: [0,4242,10100,com.example.shop,top-activity,x]\\n  1002.000  500  600 I am_crash: [9,0,com.other.app,0,NotOurs,x]\\n' + (mode === 'crash' ? '  1003.500  500  600 I am_crash: [4242,0,com.example.shop,948485700,java.lang.NullPointerException,boom,Cart.kt,12]\\n  1004.500  500  600 I am_anr  : [0,4242,com.example.shop,948485700,Input dispatching timed out]\\n' : '')); }
  else if (s === 'id -u') say(mode === 'noroot' ? '2000\\n' : '0\\n');
  else if (s.startsWith('pidof')) say(mode === 'restart' && read('traces') ? '4243\\n' : '4242\\n');
  else if (s.startsWith('kill -3')) fs.writeFileSync(at('traces'), String(+read('traces') + 1));
  else if (s.startsWith('ls -t /data/anr')) { const n = +read('traces'); for (let i = n; i; i--) say('trace_0' + i + '\\n'); }
  else if (s.startsWith('cat /data/anr')) { const n = +s.at(-1), pid = mode === 'restart' && n > 1 ? 4243 : 4242; say('----- pid ' + pid + ' at 2026-12-29 01:00:00 -----\\nCmd line: com.example.shop\\nyoung concurrent copying paused:\\tSum: 1.500ms 99% C.I. 10us-900us Avg: 150us Max: ' + (n > 1 ? '6.250ms' : '900us') + '\\nTotal mutator paused time: ' + (n > 1 ? '20.500ms' : '1.500ms') + '\\nTotal GC count: ' + (n > 1 ? 37 : 7) + '\\nTotal GC time: 88.1ms\\nTotal blocking GC count: 0\\n'); }
  else if (s.startsWith('dumpsys gfxinfo') && !s.endsWith('reset')) say('Stats since: 1ns\\nTotal frames rendered: 200\\nJanky frames: 13 (6.50%)\\nJanky frames (legacy): 40 (20.00%)\\n50th percentile: 8ms\\n90th percentile: 17ms\\n95th percentile: 24ms\\n99th percentile: 48ms\\n');
  else if (s.startsWith('dumpsys meminfo')) say('           TOTAL    99999    1  1\\n App Summary\\n           TOTAL PSS:   102400            TOTAL RSS:   204800\\n');
}`);
script('maestro', `
const dir = a[a.indexOf('--debug-output') + 1], cmds = JSON.parse(fs.readFileSync(a.at(-1), 'utf8').split('\\n---\\n')[1]);
if (mode === 'dead') { console.log('No connected devices'); process.exit(1); }
if (mode === 'killed') { fs.writeFileSync(path.join(dir, 'commands-(flow).json'), JSON.stringify(cmds.slice(0, 2).map((c) => ({ command: { anyCommand: { label: Object.values(c)[0].label } }, metadata: { status: 'COMPLETED', timestamp: Date.now() } })))); process.kill(process.pid, 'SIGKILL'); }
let failed = false; const out = [{ command: { applyConfigurationCommand: {} }, metadata: { status: 'COMPLETED', timestamp: Date.now() } }];
for (const c of cmds) { const label = Object.values(c)[0].label; Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 60);
  failed = (mode === 'none' && label.startsWith('Bug')) || (mode === 'broken' && label === 'Open cart'); out.push({ command: { anyCommand: { label } }, metadata: { status: failed ? 'FAILED' : 'COMPLETED', timestamp: Date.now(), duration: 60 } }); if (failed) break; }
fs.writeFileSync(at('done'), String(Date.now())); fs.writeFileSync(path.join(dir, 'commands-(flow).json'), JSON.stringify(out)); process.exit(failed ? 1 : 0);`);

// 3. the real commands against it
fs.mkdirSync(at('repo')); const env = { ...process.env, UT_ADB: at('adb'), UT_MAESTRO: at('maestro') }; delete env.UT_ROOT; delete env.UT_RUN;
const git = (...x) => execFileSync('git', ['-c', 'user.name=t', '-c', 'user.email=t@example.test', ...x], { cwd: at('repo') }); git('init', '-q'); fs.writeFileSync(at('repo/a.kt'), 'val x = 1\n'); git('add', '-A'); git('commit', '-qm', 'one');
const ut = (args, { mode = 'bug', devices = 'emulator-5554\tdevice', input } = {}) => { for (const [f, v] of Object.entries({ mode, devices })) fs.writeFileSync(at(f), v); for (const f of ['traces', 'starts', 'calls', 'home']) fs.rmSync(at(f), { force: true });
  const p = spawnSync('python3', ['-B', UT, ...args], { cwd: at('repo'), env, input, encoding: 'utf8' }); return { code: p.status, out: p.stdout + p.stderr, calls: fs.existsSync(at('calls')) ? fs.readFileSync(at('calls'), 'utf8') : '' }; };
ut(['init', '--feature', 'cart']); const id = ut(['finding'], { input: JSON.stringify({ expert: 'ui', title: 'Total shows NaN', kind: 'bug', severity: 'high', claim: 'c', evidence: 'read the code', file: 'a.kt', line: 1, quote: 'val x = 1' }) }).out.slice(0, 8);
const f = at('flow.json'); fs.writeFileSync(f, JSON.stringify(flow)); const run = path.join(at('repo/.ultimate-testing/runs'), fs.readFileSync(at('repo/.ultimate-testing/current'), 'utf8').trim()), result = () => JSON.parse(fs.readFileSync(path.join(run, 'dashboard/bugs', id, 'result.json'), 'utf8'));
let r = ut(['replay', id, '--flow', f]); assert.equal(r.code, 0, r.out); let x = result();
assert.ok(x.seen === 2 && x.video_matches && x.same_screen_pct === 100, r.out); assert.deepEqual(x.box, { x: 20, y: 600, width: 300, height: 50 }); assert.deepEqual(x.view, [540, 1200]);
assert.deepEqual(x.steps.map((s) => s.name), ['Open the app', 'Open cart', 'Coupon', 'Down', 'Lose network', 'Total', 'Bug: Total shows NaN']); assert.ok(x.steps.every((s, i) => i === 0 || s.at >= x.steps[i - 1].at));
assert.ok(/show_touches 1[\s\S]*show_touches 0/.test(r.calls), 'touch dots go away before the last picture'); console.log('real bug: seen 2/2, video matches');
r = ut(['replay', id], { mode: 'none' }); assert.ok(r.code === 1 && result().seen === 0 && /Not reproduced/.test(r.out) && !result().steps.some((s) => s.name.startsWith('Bug')), r.out); console.log('no bug: not reproduced');
r = ut(['replay', id], { mode: 'broken' }); assert.ok(r.code === 2 && /COULD NOT RUN.*Open cart/.test(r.out) && result().seen === 0, r.out); console.log('broken step: named');
r = ut(['replay', id], { mode: 'dead' }); assert.ok(r.code === 2 && /No connected devices/.test(r.out) && !/bug seen/.test(r.out), 'a dead Maestro is an error, never "not reproduced": ' + r.out); console.log('Maestro fails: reported');
r = ut(['replay', id], { mode: 'killed' }); assert.ok(r.code === 2 && /COULD NOT RUN.*SIGKILL/.test(r.out) && result().seen === 0, 'a killed Maestro is never a pass: ' + r.out); console.log('Maestro killed: reported');
fs.writeFileSync(f, JSON.stringify({ ...flow, bug: { ...flow.bug, hold: 1300 } })); r = ut(['replay', id, '--flow', f], { mode: 'fades' }); assert.ok(result().seen === 0 && /gone again/.test(result().tries[0].error), r.out); console.log('bug that fades: not counted');
r = ut(['replay', id], { devices: 'R58M12ABCDE\tdevice' }); assert.ok(r.code !== 0 && /real phone/.test(r.out) && !/shell/.test(r.calls), r.out);
r = ut(['replay', id, '--device', 'R58M12ABCDE'], { devices: 'R58M12ABCDE\tdevice' }); assert.ok(/refused/.test(r.out) && !/shell/.test(r.calls), r.out);
r = ut(['replay', id, '--device', 'R58M12ABCDE', '--allow-device', 'R58M12ABCDE'], { devices: 'R58M12ABCDE\tdevice' }); assert.ok(/bug seen 2 of 2/.test(r.out) && !/settings put/.test(r.calls), r.out); console.log('real phone: only with a yes, settings untouched');
const metrics = () => Object.fromEntries(fs.readFileSync(path.join(run, 'metrics.jsonl'), 'utf8').trim().split('\n').map(JSON.parse).map((k) => [k.name, k.value]));
fs.writeFileSync(f, JSON.stringify({ ...flow, bug: undefined })); r = ut(['android', 'measure', 'com.example.shop', '--flow', f, '--starts', '3', '--repeat', '2']); assert.equal(r.code, 0, r.out); let k = metrics();
assert.ok(k['shop.cold_start'] === 700 && k['shop.slow_frames'] === 6.5 && k['shop.frame_p95'] === 24 && k['shop.memory'] === 100 && k['shop.gc_count'] === 30 && k['shop.gc_pause_total'] === 19 && k['shop.gc_pause_max'] === 6.25 && k['shop.gc_per_min'] > 0, JSON.stringify(k)); assert.ok(k['shop.warm_start'] === 300 && k['shop.hot_start'] === 80 && k['shop.rss'] === 200 && k['shop.app_size'] === 5 && k['shop.crashes'] === 0 && k['shop.freezes'] === 0, JSON.stringify(k)); console.log('numbers: right');
const quick = ['android', 'measure', 'com.example.shop', '--seconds', '0', '--starts', '1'], fresh = () => fs.rmSync(path.join(run, 'metrics.jsonl'), { force: true });
fresh(); r = ut(quick, { mode: 'debug' }); assert.ok(r.code !== 0 && /debug build/.test(r.out) && !fs.existsSync(path.join(run, 'metrics.jsonl')), r.out);
r = ut([...quick, '--debug-ok'], { mode: 'debug' }); assert.ok(/do not count/.test(r.out) && Object.keys(metrics()).every((n) => n.startsWith('shop-debug.')), r.out); console.log('debug build: refused, or kept apart');
fresh(); r = ut(quick, { mode: 'noopen' }); assert.ok(r.code !== 0 && /did not open.*does not exist/.test(r.out) && !fs.existsSync(path.join(run, 'metrics.jsonl')), 'an app that never opened must not end with numbers and exit 0: ' + r.out);
fresh(); r = ut(quick, { mode: 'crash' }); assert.ok(/CRASHED OR FROZE 2 TIMES/.test(r.out) && metrics()['shop.crashes'] === 1 && metrics()['shop.freezes'] === 1, r.out);
fresh(); r = ut(quick, { mode: 'nolog' }); assert.ok(/not checked/.test(r.out) && !('shop.crashes' in metrics()), r.out);
fresh(); r = ut(quick, { mode: 'cold' }); assert.ok(/"hot_ms": "not measured"/.test(r.out) && !('shop.hot_start' in metrics()), r.out); console.log('crash and freeze: counted. No log, wrong kind of start: said so');
fs.rmSync(path.join(run, 'metrics.jsonl')); r = ut(['android', 'measure', 'com.example.shop', '--seconds', '0', '--starts', '1'], { mode: 'restart' }); assert.ok(/restarted or crashed/.test(r.out) && !('shop.gc_count' in metrics()), r.out);
r = ut(['android', 'measure', 'com.example.shop', '--seconds', '0', '--starts', '1'], { mode: 'noroot' }); assert.ok(/does not allow it/.test(r.out) && !('shop.gc_count' in metrics()), r.out); console.log('GC numbers: left out when they cannot be trusted');
assert.ok(/not installed/.test(ut(['android', 'measure', 'com.other.app']).out) && /not a package name/.test(ut(['android', 'measure', 'a;reboot']).out));
const up = JSON.parse(ut(['dashboard']).out.split('upload: ')[1]); assert.ok(up.files.some((n) => n.as === `bugs/${id}/replay.mp4`));
fs.rmSync(T, { recursive: true }); console.log('ok');
