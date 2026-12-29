// Preloaded with NODE_OPTIONS. The app's source stays untouched.
// Records memory, GC, event-loop delay, requests in, HTTP out and DB calls per request.
'use strict';
const fs = require('fs'), path = require('path'), dc = require('diagnostics_channel');
const { AsyncLocalStorage } = require('async_hooks');
const { PerformanceObserver, monitorEventLoopDelay, constants } = require('perf_hooks');
const out = process.env.UT_OUT;
if (out && require('worker_threads').isMainThread) {
  const file = path.join(out, process.pid + '.ndjson');
  let buf = [];
  const now = () => Date.now() / 1000;
  const log = (k, o) => { buf.push(JSON.stringify({ k, t: now(), ...o })); if (buf.length > 500) flush(); };
  const flush = () => { if (buf.length) { const b = buf; buf = []; try { fs.appendFileSync(file, b.join('\n') + '\n'); } catch {} } };
  log('start', { argv: process.argv.slice(1, 4).map((a) => path.basename(a)).join(' ') || 'node', node: process.version });

  const als = new AsyncLocalStorage();
  const loop = monitorEventLoopDelay({ resolution: 10 }); loop.enable();
  let gc = null;
  if (process.env.UT_FORCE_GC) { // leak mode: measure what survives a full collection
    require('v8').setFlagsFromString('--expose-gc');
    gc = require('vm').runInNewContext('gc');
  }
  const mb = (n) => Math.round(n / 1048576 * 1000) / 1000;
  // V8's own list of collections. It is complete at any moment, also when the program never lets the event loop turn
  const v8 = require('v8'), kinds = { Scavenge: 'minor', MinorMarkSweep: 'minor', MinorMarkCompact: 'minor', MarkSweepCompact: 'major', MarkCompact: 'major', IncrementalMarking: 'incremental', ProcessWeakCallbacks: 'weakcb' };
  let prof = null; try { prof = new v8.GCProfiler(); prof.start(); } catch { prof = null; } // Node 18.15 or newer
  const takeGc = (ours) => {
    if (!prof) return;
    let got; try { got = prof.stop(); prof.start(); } catch { return; }
    const by = {};
    for (const e of ours ? [] : got?.statistics || []) { const x = by[kinds[e.gcType] || 'other'] ??= { n: 0, ms: 0, max: 0 }, ms = e.cost / 1000; x.n++; x.ms += ms; x.max = Math.max(x.max, ms); }
    for (const kind in by) log('gc', { kind, ...by[kind] });
  };
  const sample = () => {
    const m = process.memoryUsage();
    log('mem', { rss: mb(m.rss), heap: mb(m.heapUsed), ext: mb(m.external), lag: Math.round(loop.percentile(99) / 1e4) / 100 });
    loop.reset();
    takeGc();
    if (gc) { gc(); log('fgc', { heap: mb(process.memoryUsage().heapUsed) }); takeGc(true); } // the forced one is ours, not the app's
    flush();
  };
  setInterval(sample, Number(process.env.UT_EVERY_MS) || 250).unref();
  const names = { [constants.NODE_PERFORMANCE_GC_MAJOR]: 'major', [constants.NODE_PERFORMANCE_GC_MINOR]: 'minor',
    [constants.NODE_PERFORMANCE_GC_INCREMENTAL]: 'incremental', [constants.NODE_PERFORMANCE_GC_WEAKCB]: 'weakcb' };
  if (!prof) new PerformanceObserver((l) => {
    const by = {};
    for (const e of l.getEntries()) {
      if (gc && e.detail.flags & constants.NODE_PERFORMANCE_GC_FLAGS_FORCED) continue; // ours, not the app's
      const x = by[names[e.detail.kind] || 'other'] ??= { n: 0, ms: 0, max: 0 };
      x.n++; x.ms += e.duration; x.max = Math.max(x.max, e.duration);
    }
    for (const kind in by) log('gc', { kind, ...by[kind] });
  }).observe({ entryTypes: ['gc'] });

  // requests in
  const http = require('http');
  let id = 0;
  const route = (m, u) => m + ' ' + (u || '/').split('?')[0].replace(/\/(\d+|[0-9a-f]{8,}|[0-9a-f-]{36})(?=\/|$)/gi, '/:id');
  const emit = http.Server.prototype.emit;
  const wrapServer = (Server, base) => {
    Server.prototype.emit = function (ev, req, res) {
      if (ev !== 'request' || !res || als.getStore()) return base.apply(this, arguments);
      const rid = ++id, t = performance.now();
      res.once('close', () => log('req', { id: rid, route: route(req.method, req.url), status: res.statusCode, ms: performance.now() - t }));
      return als.run(rid, () => base.apply(this, arguments));
    };
  };
  wrapServer(http.Server, emit);
  try { const h = require('https'); wrapServer(h.Server, h.Server.prototype.emit); } catch {}

  // HTTP out: http/https clients and fetch
  dc.subscribe('http.client.request.start', ({ request: r }) => log('http', { req: als.getStore(), to: r.method + ' ' + r.host + route('', r.path).trim() }));
  dc.subscribe('undici:request:create', ({ request: r }) => log('http', { req: als.getStore(), to: r.method + ' ' + r.origin + route('', r.path).trim() }));

  // DB calls
  const db = (raw) => {
    const sql = String(raw).replace(/\s+/g, ' ').trim();
    const w = (/^(?:\/\*.*?\*\/\s*)?(\w+)/.exec(sql) || [])[1]?.toLowerCase();
    const op = /^(select|show|explain|get|mget|hget|hgetall|find|aggregate|count|distinct|exists|ttl|keys|scan|lrange|llen|smembers|sismember|zrange|zscore|xrange|xread)$/.test(w) ? 'read'
      : w === 'with' ? (/\b(insert|update|delete|merge)\b/i.test(sql) ? 'write' : 'read')
      : /^(insert|update|delete|merge|replace|upsert|set|del|hset|incr|expire|findandmodify|bulkwrite|setex|psetex|setnx|getset|mset|hmset|hincrby|hdel|decr|incrby|decrby|pexpire|lpush|rpush|lpop|rpop|lrem|ltrim|sadd|srem|zadd|zrem|xadd|xdel|create|drop|alter)$/.test(w) ? 'write' : 'other';
    log('db', { req: als.getStore(), op, sql: sql.replace(/'[^']*'/g, '?').replace(/\b\d+\b/g, '?').slice(0, 160) });
  };
  let inside = false; // some methods call another watched one, which would count twice
  const wrap = (o, m, text) => {
    const f = o && o[m];
    if (typeof f !== 'function') return false;
    if (f.__ut) return true;
    o[m] = function () {
      if (inside) return f.apply(this, arguments);
      try { for (const s of [text.apply(this, arguments)].flat()) if (s) db(s); } catch {}
      inside = true; try { return f.apply(this, arguments); } finally { inside = false; }
    };
    return o[m].__ut = true;
  };
  const textOf = (q) => typeof q === 'string' ? q : q && (q.text || q.sql);
  try {
    const s = process.getBuiltinModule('node:sqlite');
    wrap(s.DatabaseSync.prototype, 'exec', textOf);
    for (const m of ['run', 'get', 'all', 'iterate']) wrap(s.StatementSync.prototype, m, function () { return this.sourceSQL; });
  } catch {}
  const hello = /^(hello|client|info|auth|select|readonly|ping|quit)$/i, sent = new WeakSet(); // the driver's own greeting, and commands it sends again after a reconnect
  const mysql = (m) => ['query', 'execute'].every((k) => wrap(m.Connection.prototype, k, textOf));
  const redis = (m) => { let p = m.createClient(); while (p && !Object.hasOwn(p, 'sendCommand')) p = Object.getPrototypeOf(p); // makes no connection
    const name = (a) => hello.test(a && a[0]) ? '' : a && String(a[0]), many = (list) => list.map((c) => name(c.args));
    return wrap(p, 'sendCommand', name) && ['_executeMulti', '_executePipeline'].every((k) => wrap(p, k, many)); };
  const patch = { // each answers true when it worked
    pg: (m) => wrap(m.Client.prototype, 'query', textOf),
    'better-sqlite3': (m) => { wrap(m.prototype, 'exec', textOf);
      const p = m.prototype.prepare; if (p.__ut) return true;
      m.prototype.prepare = function (q) { const st = p.call(this, q); for (const k of ['run', 'get', 'all', 'iterate']) wrap(st, k, () => q); return st; };
      return m.prototype.prepare.__ut = true; },
    mysql2: mysql, 'mysql2/promise': (m, parent) => mysql(Module.createRequire(parent?.filename || process.cwd() + '/x')('mysql2')),
    ioredis: (m) => wrap((m.default || m).prototype, 'sendCommand', (c) => { if (!c || sent.has(c) || hello.test(c.name)) return ''; sent.add(c); return c.name; }),
    redis, '@redis/client': redis,
    mongodb: (m) => Object.entries({ find: 'find', findOne: 'find', aggregate: 'aggregate', countDocuments: 'count', estimatedDocumentCount: 'count', distinct: 'distinct', insertOne: 'insert', insertMany: 'insert', updateOne: 'update', updateMany: 'update',
      replaceOne: 'update', deleteOne: 'delete', deleteMany: 'delete', bulkWrite: 'bulkwrite', findOneAndUpdate: 'findandmodify', findOneAndReplace: 'findandmodify', findOneAndDelete: 'findandmodify' })
      .every(([k, op]) => wrap(m.Collection.prototype, k, function () { return op + ' ' + this.collectionName; })),
  };
  const Module = require('module'), drivers = require('../follow/drivers.cjs');
  const all = drivers.onLoad([...Object.keys(patch), ...drivers.blind], (name, m, parent, split) => { // a library nobody counts must never look like "0 calls"
    let ok = false; try { ok = m && !split && patch[name]?.(m, parent); } catch {}
    if (ok) log('watched', { name }); else if (!m || patch[name] || drivers.isBlind(name, m)) log('unwatched', { name });
  });
  if (!all && drivers.isModule()) log('unwatched', { name: 'packages loaded with import (needs Node 22.15 or newer)' });
  // slow lines and coverage, from V8's own profiler, for files inside the app only
  const extra = [], app = process.env.UT_APP + path.sep, seen = new Map();
  const rel = (u) => { if (seen.has(u)) return seen.get(u); let r = null;
    try { const f = fs.realpathSync(u.startsWith('file:') ? require('url').fileURLToPath(u) : u); if (f.startsWith(app) && !f.includes('node_modules')) r = f.slice(app.length); } catch {}
    seen.set(u, r); return r; };
  if (process.env.UT_CPU || process.env.UT_COVER) {
    const { Session } = require('inspector'), s = new Session(); s.connect();
    const post = (m, p) => { let out; s.post(m, p, (e, r) => { out = r; }); return out; };
    post('Profiler.enable');
    if (process.env.UT_CPU) {
      post('Profiler.setSamplingInterval', { interval: 1000 }); post('Profiler.start');
      extra.push((last) => {
        const p = post('Profiler.stop')?.profile; if (!last) post('Profiler.start'); if (!p) return;
        const by = new Map(p.nodes.map((n) => [n.id, n])), fns = {}, lines = {}; let busy = 0;
        for (const n of p.nodes) for (const c of n.children || []) by.get(c).up = n;
        for (const n of p.nodes) { const h = n.hitCount, f = n.callFrame; if (!h || f.functionName === '(idle)' || f.functionName === '(program)' || f.functionName === '(root)') continue;
          busy += h; let owner = null; const done = new Set();
          for (let x = n; x; x = x.up) { const file = x.callFrame.url && rel(x.callFrame.url); if (!file) continue;
            const key = `${x.callFrame.functionName || '(anonymous)'} ${file}:${x.callFrame.lineNumber + 1}`; const v = fns[key] ??= { self: 0, total: 0, via: {} };
            if (!owner) { owner = x; v.self += h; if (x !== n) v.via[f.functionName || '(anonymous)'] = (v.via[f.functionName || '(anonymous)'] || 0) + h; }
            if (!done.has(key)) { done.add(key); v.total += h; } }
          if (owner === n) for (const t of n.positionTicks || []) { const k = rel(f.url) + ':' + t.line; lines[k] = (lines[k] || 0) + t.ticks; } }
        log('cpu', { busy, fns, lines });
      });
    }
    if (process.env.UT_COVER) {
      post('Profiler.startPreciseCoverage', { callCount: true, detailed: true });
      const ever = new Map(); // V8 starts counting again after each look, so add them up
      extra.push(() => { for (const sc of post('Profiler.takePreciseCoverage')?.result || []) {
        const file = sc.url && rel(sc.url); if (!file) continue;
        let src; try { src = fs.readFileSync(app + file, 'utf8'); } catch { continue; }
        const ran = new Uint8Array(src.length), ranges = sc.functions.flatMap((f) => f.ranges).sort((a, b) => (b.endOffset - b.startOffset) - (a.endOffset - a.startOffset));
        for (const r of ranges) ran.fill(r.count ? 1 : 0, r.startOffset, r.endOffset);
        const all = ever.get(file); if (all?.length === ran.length) for (let i = 0; i < ran.length; i++) ran[i] |= all[i]; ever.set(file, ran);
        const hit = [], half = [], code = [], at = [0]; let o = 0;
        src.split('\n').forEach((l, i) => { const t = l.trim(); if (t && !/^(\/\/|\/\*|\*|[{}()\[\];,]+$)/.test(t)) { code.push(i + 1); const b = o + l.indexOf(t); if (ran.subarray(b, b + t.length).some((x) => x)) { hit.push(i + 1);
          for (let j = b; j < b + t.length; j++) if (!ran[j]) { let k = j; while (k < b + t.length && !ran[k]) k++; const dead = src.slice(j, k).replace(/^[\s?:&|{]+|[\s};]+$/g, ''); if (/\w/.test(dead)) half.push([i + 1, `\`${dead.slice(0, 80)}\` never ran`]); j = k; } } } o += l.length + 1; at.push(o); });
        const lineOf = (c) => { let a = 0, b = at.length; while (b - a > 1) { const m = (a + b) >> 1; if (at[m] <= c) a = m; else b = m; } return a + 1; };
        log('cover', { file, hit, half, code, fns: sc.functions.filter((f) => f.functionName).map((f) => [f.functionName, lineOf(f.ranges[0].startOffset), f.ranges[0].count > 0]) });
      } });
    }
    setInterval(() => { for (const f of extra) try { f(false); } catch {} flush(); }, 2000).unref();
  }
  const finish = () => { for (const f of extra) try { f(true); } catch {} try { sample(); } catch {} flush(); };
  process.on('exit', finish);
  for (const s of ['SIGTERM', 'SIGINT']) { // the default end skips 'exit'. An app with its own handler ends itself
    const h = () => { if (process.listenerCount(s) > 1) return; finish(); process.removeListener(s, h); process.kill(process.pid, s); };
    process.on(s, h); }
}
