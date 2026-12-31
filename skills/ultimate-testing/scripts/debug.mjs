#!/usr/bin/env node
// Scripted debugger for Node. Called by `ut.py debug`. Pauses, records variables and the call stack, continues.
import { spawn } from 'node:child_process';
import path from 'node:path';
import fs from 'node:fs';
const o = JSON.parse(process.argv[2]), cmd = process.argv.slice(3);
if (path.basename(cmd[0]) !== 'node') { console.error('the command must start with `node`. For a package script, use the node command behind it.'); process.exit(2); }
const spot = o.at ? /^(.*):(\d+)$/.exec(o.at).slice(1) : o.track ? o.track.slice(0, 2) : null;
if (spot) { let n; try { n = fs.readFileSync(spot[0], 'utf8').split('\n').length; } catch (e) { console.error(`cannot read ${spot[0]}: ${e.code}`); process.exit(2); }
  if (+spot[1] > n) { console.error(`no code runs on line ${spot[1]} of ${spot[0]}. It has ${n} lines.`); process.exit(2); } }
const child = spawn(cmd[0], ['--inspect-brk=127.0.0.1:0', ...cmd.slice(1)], { stdio: ['ignore', 'pipe', 'pipe'], detached: true });
const kill = () => { try { process.kill(-child.pid, 'SIGKILL'); } catch {} };
let text = '', hits = 0, sent = 0, exited = null, whenErr = '', whenN = 0; const wait = new Map(), scripts = new Map();
child.stdout.on('data', (d) => { text += d; }); child.on('exit', (c) => { exited = c; });
const url = await new Promise((ok) => child.stderr.on('data', (d) => { text += d; const m = /ws:\/\/\S+/.exec(text); if (m) ok(m[0]); }));
const ws = new WebSocket(url); await new Promise((ok) => { ws.onopen = ok; });
const send = (method, params = {}) => new Promise((ok) => { const id = ++sent; wait.set(id, ok); ws.send(JSON.stringify({ id, method, params })); });
const finish = (why) => { console.log(`${hits} ${o.track ? 'change' : 'stop'}${hits === 1 ? '' : 's'}. ${why}`);
  if (!hits && exited && o.throws === 'uncaught') console.log('The program failed with no stop. An error inside a promise that other code awaits does not count as uncaught. Use --throws all.');
  if (!hits && whenErr) console.log(`--when failed ${whenN} time${whenN === 1 ? '' : 's'}, and that counts as false. First: ${whenErr}`);
  if (!hits) console.log(text.replace(/^(Debugger|For help|Waiting).*\n/gm, '').slice(-1200)); kill(); process.exit(hits ? 0 : 1); };
const hide = /pass(word|wd|phrase)?$|(^|_)pwd?$|session.?id|jwt|private.?key|passcode|(^|_)(otp|pin)$|secret|token|api.?key|authorization|cookie|credential/i;
const show = (v) => { let s = v.type === 'string' ? JSON.stringify(v.value) : v.value !== undefined ? String(v.value) : v.preview ? (v.preview.subtype === 'array' ? '[' : '{') + v.preview.properties.map((p) => (v.preview.subtype === 'array' ? '' : p.name + ': ') + (hide.test(p.name) ? '(hidden)' : p.value)).join(', ') + (v.preview.overflow ? ', …' : '') + (v.preview.subtype === 'array' ? ']' : '}') : v.description || v.type; return s.length > 200 ? s.slice(0, 200) + '…' : s; };
// A condition that throws counts as false, as in every debugger. It is counted, so `0 stops` after a typo does not read as `never true`.
const guard = (w) => `(()=>{try{return !!(${w})}catch(e){__utWhen(String(e));return false}})()`;
// Follows values without pausing: the condition of a breakpoint runs in the function's own scope, reports, and says no.
async function track() {
  const [file, from, to] = o.track, full = fs.realpathSync(file).replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), src = fs.readFileSync(file, 'utf8').split('\n');
  await send('Runtime.addBinding', { name: '__utValue' });
  const read = o.show.map((e, i) => `try{__utV[${i}]=${hide.test(e) ? '"(hidden)"' : `((x)=>typeof x==='string'?JSON.stringify(x):typeof x==='function'?'function':typeof x==='object'&&x?(()=>{try{return JSON.stringify(x,(k,y)=>/${hide.source}/i.test(k)?'(hidden)':typeof y==='bigint'?String(y):y)}catch{return String(x)}})():String(x))(${e})`}}catch{}`).join(';');
  for (let l = from; l <= to; l++) if (/[^\s{}();]/.test(src[l - 1] ?? '')) await send('Debugger.setBreakpointByUrl', { lineNumber: l - 1, urlRegex: '(^|file://)' + full.replace(/ /g, '(?: |%20)') + '$',
    condition: `(()=>{${o.when ? `if(!${guard(o.when)})return false;` : ''}const __utV=[];${read};const __utS=JSON.stringify(__utV);if(globalThis.__utLast!==__utS){globalThis.__utLast=__utS;__utValue(JSON.stringify([${l},globalThis.__utLine??0,__utV]))}globalThis.__utLine=${l};return false})()` });
}
let known = [];
function changed([line, came, v]) { // the value is read before a line runs, so a change belongs to the line that ran before it
  o.show.forEach((e, i) => { if (v[i] == null || v[i] === known[i]) return; known[i] = v[i]; if (hits >= o.max) return;
    hits++; console.log(`${came ? `after line ${came}:` : `at the start, line ${line}:`} ${e} = ${v[i].length > 200 ? v[i].slice(0, 200) + '…' : v[i]}`); });
  if (hits >= o.max) finish('Reached --max.');
}
let first = true;
async function paused(p) {
  if (first) { first = false; let here = false;
    if (o.when) { await send('Runtime.addBinding', { name: '__utWhen' }); const c = await send('Runtime.compileScript', { expression: `(${o.when})`, sourceURL: '', persistScript: false });
      if (c.exceptionDetails) { console.log(`--when is not valid JavaScript: ${c.exceptionDetails.exception?.description?.split('\n')[0] || c.exceptionDetails.text}`); kill(); process.exit(2); } }
    if (o.at) { const [, file, line] = /^(.*):(\d+)$/.exec(o.at), full = fs.realpathSync(file).replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), top = p.callFrames[0];
      await send('Debugger.setBreakpointByUrl', { lineNumber: line - 1, urlRegex: '(^|file://)' + full.replace(/ /g, '(?: |%20)') + '$', condition: o.when ? guard(o.when) : '' });
      // the program waits on its first statement, and a breakpoint there would not fire again
      here = top.location.lineNumber === line - 1 && new RegExp('(^|file://)' + full.replace(/ /g, '(?: |%20)') + '$').test(top.url || scripts.get(top.location.scriptId) || '')
        && (!o.when || await send('Debugger.evaluateOnCallFrame', { callFrameId: top.callFrameId, expression: `!!(${o.when})`, throwOnSideEffect: true }).then((r) => {
          if (r.exceptionDetails) { whenErr ||= (r.exceptionDetails.exception?.description || '').split('\n')[0]; whenN++; } return r.result?.value === true; })); }
    if (o.track) await track();
    if (o.throws) await send('Debugger.setPauseOnExceptions', { state: o.throws });
    if (o.trigger) setTimeout(() => spawn('sh', ['-c', o.trigger], { stdio: 'ignore' }), o.after * 1000);
    if (!here) { await send('Debugger.resume'); return; } }
  for (const f of p.callFrames) f.url ||= scripts.get(f.location.scriptId) || '';
  const mine = p.callFrames.filter((f) => f.url && !f.url.startsWith('node:'));
  if (!mine.length) { await send('Debugger.resume'); return; }
  hits++; console.log(`\n#${hits} ${p.reason === 'exception' || p.reason === 'promiseRejection' ? 'THROWN ' + (p.data?.description || '').split('\n')[0] : 'stopped'}`);
  for (const [i, f] of mine.slice(0, 6).entries()) {
    console.log(`  ${f.functionName || '(top level)'} ${path.relative(process.cwd(), decodeURIComponent(f.url.replace('file://', '')))}:${f.location.lineNumber + 1}`);
    if (i > 1) continue;
    for (const sc of f.scopeChain.filter((x) => ['local', 'block', 'catch'].includes(x.type))) {
      const { result } = await send('Runtime.getProperties', { objectId: sc.object.objectId, ownProperties: true, generatePreview: true });
      for (const v of (result || []).slice(0, 25)) if (v.value && v.value.type !== 'function') console.log(`      ${v.name} = ${hide.test(v.name) ? '(hidden)' : show(v.value)}`); }
    if (!i) for (const e of o.show) { const r = await send('Debugger.evaluateOnCallFrame', { callFrameId: f.callFrameId, expression: e, generatePreview: true, throwOnSideEffect: true });
      console.log(`      ${e} => ${r.exceptionDetails ? 'error: ' + (r.exceptionDetails.exception?.description || '').split('\n')[0] : hide.test(e) ? '(hidden)' : show(r.result)}`); }
  }
  if (hits >= o.max) finish('Reached --max.'); await send('Debugger.resume');
}
ws.onmessage = ({ data }) => { const m = JSON.parse(data); if (m.id) { wait.get(m.id)?.(m.result ?? { result: { type: 'error', description: m.error?.message } }); wait.delete(m.id); } else if (m.method === 'Debugger.scriptParsed') scripts.set(m.params.scriptId, m.params.url);
  else if (m.method === 'Debugger.paused') paused(m.params);
  else if (m.method === 'Runtime.bindingCalled' && m.params.name === '__utValue') changed(JSON.parse(m.params.payload));
  else if (m.method === 'Runtime.bindingCalled' && m.params.name === '__utWhen') { whenErr ||= m.params.payload; whenN++; }
  else if (m.method === 'Runtime.executionContextDestroyed') ended(); };
// Node prints a crash and sets the exit code only after the debugger lets go, so let go and wait for the output to close.
function ended() { const go = () => finish(`Program ended${exited === null ? '' : `, exit ${exited}`}.`); child.stdout.once('close', () => setTimeout(go, 50)); setTimeout(go, 2000); try { ws.close(); } catch {} }
ws.onclose = ended;
setTimeout(() => finish('Time is up.'), o.timeout * 1000);
await send('Runtime.enable'); await send('Debugger.enable'); await send('Debugger.setAsyncCallStackDepth', { maxDepth: 4 }); await send('Runtime.runIfWaitingForDebugger');
