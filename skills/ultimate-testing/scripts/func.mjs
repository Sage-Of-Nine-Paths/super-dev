// Runs one JavaScript or TypeScript function for func.py: time, memory, lines, leaks, branches, and old against new.
// Each mode gets a fresh process.
import fs from 'node:fs';
import path from 'node:path';
import v8 from 'node:v8';
import { spawn } from 'node:child_process';
import { createInterface } from 'node:readline';
import { Session } from 'node:inspector';
import * as nodeModule from 'node:module';
import { pathToFileURL } from 'node:url';

const mode = process.argv[2], o = JSON.parse(process.argv[3]);
const say = (x) => { let b = Buffer.from(JSON.stringify(x) + '\n'); while (b.length) try { b = b.subarray(fs.writeSync(1, b)); } catch (e) { if (e.code !== 'EAGAIN') throw e; } };
if (mode !== 'drive') process.stdout.write = process.stderr.write.bind(process.stderr); // the app may print
if (o.items && !Array.isArray(o.items)) o.items = fs.readFileSync(o.items.file, 'utf8').split('\n').filter((l) => l.trim());

// ---------- values as JSON text, the same in func_run.py
function enc(v, deep = 0) {
  const tag = ($, x) => ({ $, v: x });
  if (v === null || typeof v === 'boolean' || typeof v === 'string') return v;
  if (v === undefined) return { $: 'undefined' };
  if (deep > 20) return { $: 'too deep' };
  if (typeof v === 'number') return Number.isFinite(v) && !Object.is(v, -0) ? v : tag('num', Object.is(v, -0) ? '-0.0' : String(v).replace('Infinity', 'inf').toLowerCase());
  if (typeof v === 'bigint') return tag('bigint', String(v));
  if (typeof v !== 'object') return tag(typeof v, String(v).slice(0, 200));
  const go = (x) => enc(x, deep + 1), list = (x) => Array.from(x, go);
  if (Array.isArray(v)) return list(v);
  if (v instanceof Date) return tag('date', Number.isNaN(+v) ? 'invalid' : v.toISOString());
  if (v instanceof Map) return tag('map', [...v].map(([k, x]) => [go(k), go(x)]));
  if (v instanceof Set) return tag('set', list(v));
  if (v instanceof Error) return tag('error', `${v.name}: ${v.message}`);
  if (ArrayBuffer.isView(v)) return tag('bytes', Buffer.from(v.buffer, v.byteOffset, v.byteLength).toString('hex'));
  if (v instanceof RegExp) return tag('regexp', String(v));
  if (typeof v.toJSON === 'function') return tag(v.constructor?.name || 'Object', go(v.toJSON()));
  const names = new Set(Object.keys(v)); // getters show what private fields hold
  for (let p = Object.getPrototypeOf(v); p && p !== Object.prototype; p = Object.getPrototypeOf(p)) for (const [k, d] of Object.entries(Object.getOwnPropertyDescriptors(p))) if (d.get) names.add(k);
  const fields = Object.fromEntries([...names].sort().map((k) => { try { return [k, go(v[k])]; } catch (e) { return [k, tag('error', String(e))]; } }));
  const name = Object.getPrototypeOf(v)?.constructor?.name;
  return '$' in v || (name && name !== 'Object') ? tag(name || 'Object', fields) : fields;
}
function dec(v) {
  if (Array.isArray(v)) return v.map(dec);
  if (!v || typeof v !== 'object') return v;
  if (!('$' in v)) return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, dec(x)]));
  const make = { undefined: () => undefined, num: (x) => Number(x.replace('inf', 'Infinity')), bigint: BigInt, date: (x) => new Date(x), bytes: (x) => new Uint8Array(Buffer.from(x, 'hex')),
    set: (x) => new Set(x.map(dec)), map: (x) => new Map(x.map(([k, y]) => [dec(k), dec(y)])), tuple: (x) => x.map(dec) }[v.$];
  if (!make) throw new Error(`cannot rebuild a ${v.$} from JSON. Give plain data and build it in prepare(args, module)`);
  return make(v.v);
}

// ---------- load the code under test
// Bundlers accept `./x` for `./x.ts`, and `export` in a package that does not say it is ESM. Node alone does not.
nodeModule.registerHooks?.({
  resolve(name, ctx, next) {
    try { return next(name, ctx); } catch (e) {
      if (/^\.{0,2}\//.test(name)) for (const x of [name.replace(/\.js$/, '.ts'), ...['.ts', '.js', '.mjs', '/index.ts', '/index.js'].map((s) => name + s)]) try { return next(x, ctx); } catch {}
      throw e;
    }
  },
  load(at, ctx, next) {
    const ts = /\.ts$/.test(at) && !at.includes('/node_modules/') && /^\s*(import|export)\s/m.test(fs.readFileSync(new URL(at), 'utf8'));
    return next(at, ts ? { ...ctx, format: 'module-typescript' } : ctx);
  },
});
const full = o.file && fs.realpathSync(o.file), url = full && pathToFileURL(full).href;
let mod, fn, self = null, gen = {};
if (mode !== 'drive') {
  if (o.gen) gen = await import(pathToFileURL(o.gen).href);
  const all = await import(url), parts = o.name.split('.');
  mod = parts[0] in all ? all : all.default ?? all;
  if (parts[0] === 'default') mod = all;
  fn = mod[parts[0]];
  if (parts.length > 1 && fn) { const own = fn[parts[1]]; self = own ? fn : 'first'; fn = own ?? fn.prototype?.[parts[1]]; }
  if (typeof fn !== 'function') { console.error(`${o.name} is not an exported function of ${o.file}. Exported: ${Object.keys(all).join(', ') || 'nothing'}. Export it in a copy made with \`ut worktree\`.`); process.exit(1); }
}
const row = (line) => { const p = dec(JSON.parse(line)); if (!Array.isArray(p)) throw new Error('each line must be one JSON list of arguments, and this one is not: ' + line.slice(0, 80)); return p; };
const plain = (item, i = 0) => typeof item === 'string' ? row(item) : [...gen.make(item, i)];
const args = (item, i) => { const a = plain(item, i); return gen.prepare ? [...gen.prepare(a, mod)] : a; };
const call = (a) => self === 'first' ? fn.apply(a[0], a.slice(1)) : fn.apply(self, a);
const word = (e) => { // a thrown value can be anything, and `status` or `code` on an error is part of the answer
  if (typeof e?.message !== 'string') return `thrown: ${JSON.stringify(enc(e))}`;
  const more = Object.keys(e).filter((k) => k !== 'message' && k !== 'name'); return `${e.name ?? typeof e}: ${e.message.slice(0, 200)}${more.length ? ' ' + JSON.stringify(enc(Object.fromEntries(more.map((k) => [k, e[k]])))) : ''}`; };
const quiet = async (a) => { try { const r = call(a); if (typeof r?.then === 'function') await r; } catch (e) { return word(e); } };
const mid = (x) => x.sort((a, b) => a - b)[x.length >> 1];
const cpuMs = () => { const c = process.cpuUsage(); return (c.user + c.system) / 1e3; };
const gc = globalThis.gc, heap = () => { const h = v8.getHeapStatistics(); return h.used_heap_size + (h.external_memory || 0); };

const passes = {
  // No recording is on here. Arguments are made before the clock starts.
  async time() {
    for (const item of o.items) {
      const error = await quiet(args(item));
      let one = 1e9, make = 1e-4; const warm = performance.now();
      for (let i = 0; i < 2000 && (i < 1 || performance.now() - warm < 60); i++) { const m = performance.now(), a = args(item, i + 1), t = performance.now(); make = t - m; await quiet(a); one = Math.min(one, Math.max(performance.now() - t, 1e-4)); }
      const reps = Math.max(1, Math.min(1000, Math.floor(4 / one), Math.floor(50 / Math.max(make, 1e-3)))), rounds = one < 200 ? 5 : one < 1000 ? 3 : 1, wall = [], cpu = [];
      for (let r = 0; r < rounds; r++) {
        const todo = Array.from({ length: reps }, (_, i) => args(item, 3000 + r * reps + i)), c = cpuMs(), t = performance.now();
        for (const a of todo) { try { const x = call(a); if (typeof x?.then === 'function') await x; } catch {} }
        wall.push((performance.now() - t) / reps); cpu.push((cpuMs() - c) / reps);
      }
      const ms = mid(wall); say({ item, ms, low: Math.min(...wall), cpu: mid(cpu), error });
      if (o.auto && ms > 60) return;
    }
  },
  // V8 counts new bytes in blocks of 256 KB, so many calls share one count. The peak is what is alive right after each collection
  // during the call. With no collection, the bytes made are the most it can be.
  async memory() {
    const count = () => v8.getHeapStatistics().total_allocated_bytes;
    for (const item of o.items) {
      let s, t; for (let i = 0; i < 5; i++) { s = performance.now(); const a = args(item, i); t = performance.now(); await quiet(a); }
      const peaks = [], m = Math.max(1, Math.min(1000, Math.floor(40 / Math.max(performance.now() - s, 0.01))));
      let made = 0; for (let r = 0; r < 5; r++) { const todo = Array.from({ length: m }, (_, i) => args(item, 10 + r * m + i)), was = count(); for (const a of todo) await quiet(a); made += count() - was; }
      for (let i = 0; i < 5; i++) {
        const a = args(item, 9000 + i); gc();
        const p = new v8.GCProfiler(); p.start(); const base = heap();
        await quiet(a);
        const s = p.stop()?.statistics ?? [];
        if (s.length) peaks.push(Math.max(...s.map((x) => x.afterGC.heapStatistics.usedHeapSize + (x.afterGC.heapStatistics.externalMemory || 0))) - base);
      }
      say({ item, made: Number.isFinite(made) ? Math.max(0, made / 5 / m) : null, rough: 262144 / m, peak: peaks.length ? Math.max(0, mid(peaks)) : null });
    }
  },
  async lines() {
    new Function('f', '%NeverOptimizeFunction(f)')(call); // or V8 folds the function into ours and its lines vanish
    const item = o.items.at(-1), s = new Session(); s.connect();
    const post = (m, p) => { let out, err; s.post(m, p, (e, r) => { err = e; out = r; }); if (err) throw new Error(err.message); return out; };
    const repeat = async () => { let n = 0, busy = 0; // counts the time in the calls, since making the arguments can take longer
      for (const end = performance.now() + 2500; n < 3 || (busy < 500 && performance.now() < end); n++) { const a = args(item, n), t = performance.now(); await quiet(a); busy += performance.now() - t; } return n; };
    for (let i = 0; i < 20; i++) await quiet(args(item, i));
    post('Profiler.enable'); post('Profiler.setSamplingInterval', { interval: 500 }); post('Profiler.start');
    await repeat();
    const share = {}; let total = 0;
    for (const n of post('Profiler.stop').profile.nodes) if (n.callFrame.url === url) for (const t of n.positionTicks ?? []) { share[t.line] = (share[t.line] || 0) + t.ticks; total += t.ticks; }
    say({ share, total });
    post('HeapProfiler.enable'); post('HeapProfiler.startSampling', { samplingInterval: 16384, includeObjectsCollectedByMajorGC: true, includeObjectsCollectedByMinorGC: true });
    const calls = await repeat(), made = {};
    const walk = (n, line) => { if (n.callFrame.url === url) line = `${n.callFrame.functionName || '(anonymous)'}:${n.callFrame.lineNumber + 1}`; if (line && n.selfSize) made[line] = (made[line] || 0) + n.selfSize / calls; n.children.forEach((c) => walk(c, line)); };
    walk(post('HeapProfiler.stopSampling').profile.head, null);
    say({ made });
  },
  async leak() {
    const run = (i) => quiet(args(o.items[i % o.items.length], i));
    let done = 0; const t = performance.now(); while (done < 50 || (done < 3000 && performance.now() - t < 200)) await run(done++);
    const n = Math.max(50, Math.min(3000, Math.floor(150 / ((performance.now() - t) / done)))), held = [];
    for (let k = 0; k < 4; k++) { for (let i = 0; i < n; i++) await run(done++); gc(); gc(); held.push(heap()); }
    say({ calls: n, held });
  },
  async branches() {
    for (const i of o.items) if (typeof i !== 'string') say({ input: enc(plain(i)) });
    const ready = o.items.map((i) => args(i)), s = new Session(); s.connect();
    const post = (m, p) => { let out; s.post(m, p, (e, r) => { out = r; }); return out; };
    post('Profiler.enable'); post('Profiler.startPreciseCoverage', { callCount: true, detailed: true });
    for (const a of ready) await quiet(a);
    const sc = post('Profiler.takePreciseCoverage').result.find((x) => x.url === url), src = fs.readFileSync(full, 'utf8'), body = fn.toString();
    const mine = sc?.functions.find((f) => f.ranges[0].count && src.slice(f.ranges[0].startOffset, f.ranges[0].endOffset) === body)
      ?? sc?.functions.find((f) => f.ranges[0].count && f.functionName === fn.name);
    if (!mine) return say({ why: 'V8 gave no coverage for this function' });
    const [from, to] = [mine.ranges[0].startOffset, mine.ranges[0].endOffset], gaps = [];
    const inside = sc.functions.flatMap((f) => f.ranges).filter((r) => r.startOffset >= from && r.endOffset <= to).sort((a, b) => (b.endOffset - b.startOffset) - (a.endOffset - a.startOffset));
    const ran = new Uint8Array(src.length); for (const r of inside) ran.fill(r.count ? 1 : 0, r.startOffset, r.endOffset);
    for (let i = from; i < to; i++) if (!ran[i]) { let j = i; while (j < to && !ran[j]) j++; const t = src.slice(i, j).replace(/^[\s?:&|{]+|[\s}]+$/g, '').replace(/\s+/g, ' ');
      if (t) gaps.push([src.slice(0, i + src.slice(i).search(/[^\s?:&|{]/)).split('\n').length, `\`${t.slice(0, 80)}\` never ran`]); i = j; }
    say({ gaps, dead: [] });
  },
  // One JSON list of arguments per line in, one answer per line out.
  async serve() {
    say({ ready: 1 });
    for await (const line of createInterface({ input: process.stdin })) {
      let a; const out = {};
      try { const p = row(line); a = gen.prepare ? [...gen.prepare(p, mod)] : p; } catch (e) { say({ setup: word(e) }); continue; }
      const was = JSON.stringify(enc(a));
      try { let r = call(a); if (typeof r?.then === 'function') r = await r; if (r?.[Symbol.asyncIterator] && r.next) { const all = []; for await (const x of r) if (all.push(x) === 1000) break; r = all; } out.ok = enc(typeof r?.next === 'function' && r[Symbol.iterator] ? { iterator: [...r.take(1000)] } : r); }
      catch (e) { out.error = word(e).replaceAll(fs.realpathSync(o.top), ''); }
      const now = enc(a); if (JSON.stringify(now) !== was) out.arguments_after = now;
      say(out);
    }
  },
  // fast-check makes the inputs and shrinks the one that differs.
  async drive() {
    const fc = await import(pathToFileURL(path.join(o.lib, 'lib/fast-check.js')).href), { inputs } = await import(pathToFileURL(o.gen).href);
    const log = fs.openSync(o.log, 'a'), pair = [new Worker(o.old), new Worker(o.new)];
    const r = { n: 0, errors: 0, silent: 0 };
    await Promise.all(pair.map((w) => w.start()));
    const same = async (a) => {
      const line = JSON.stringify(enc([...a])); fs.writeSync(log, line + '\n');
      const [x, y] = await Promise.all(pair.map((w) => w.ask(line)));
      r.n++; r.errors += x.startsWith('{"error"'); r.silent += x.startsWith('{"no_answer"') && y.startsWith('{"no_answer"');
      if (x !== y) r.diff = [line, x, y];
      return x === y;
    };
    try { await fc.assert(fc.asyncProperty(inputs(fc), same), { numRuns: o.count }); } catch (e) { if (!r.diff) throw e; }
    if (r.diff) r.steady = await pair[0].ask(r.diff[0]) === r.diff[1] && await pair[0].ask(r.diff[0]) === r.diff[1];
    pair.forEach((w) => w.stop()); say(r);
  },
};

class Worker { // one version of the code, kept running. A hang or crash is an answer too
  constructor(side) { this.side = side; }
  async start() {
    const { cmd, cwd } = this.side; let err = '';
    const p = this.p = spawn(cmd[0], cmd.slice(1), { cwd, detached: true });
    p.stderr.on('data', (d) => { err = (err + d).slice(-1500); }); p.stdin.on('error', () => {});
    createInterface({ input: p.stdout }).on('line', (l) => { if (p === this.p) this.got?.(l); });
    p.on('exit', () => { if (p === this.p) this.got?.(null); });
    if (!await this.next(60)) { this.stop(); throw new Error('the code did not load:\n' + err); }
  }
  next(seconds) { return new Promise((ok) => { const t = setTimeout(() => ok(''), seconds * 1000); this.got = (l) => { clearTimeout(t); this.got = null; ok(l); }; }); }
  async ask(line) {
    const wait = this.next(o.timeout); this.p.stdin.write(line + '\n'); const r = await wait;
    if (!r) { this.stop(); await this.start(); return JSON.stringify({ no_answer: r === null ? 'the process died' : `still running after ${o.timeout} s` }); }
    if (r.startsWith('{"setup"')) throw new Error('could not build the arguments: ' + r);
    return r;
  }
  stop() { const p = this.p; this.p = null; try { process.kill(-p.pid, 'SIGKILL'); } catch {} }
}

await passes[mode]();
process.exit(0);
