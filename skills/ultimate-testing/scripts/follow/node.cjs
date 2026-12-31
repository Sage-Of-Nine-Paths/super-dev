// Preloaded into a Node app by `ut trace`. Turns OpenTelemetry on from the tool cache. The app's source stays untouched.
'use strict';
const path = require('path'), Module = require('module'), drivers = require('./drivers.cjs');
if (process.env.UT_OTEL && require('worker_threads').isMainThread && !/^(npm|npx|yarn|pnpm|corepack)/.test(path.basename(process.argv[1] || ''))) {
  const note = (o) => { try { require('fs').appendFileSync(process.env.UT_NOTES, JSON.stringify(o) + '\n'); } catch {} };
  const q = Module.createRequire(path.join(process.env.UT_OTEL, 'x.js'));
  try {
    q('@opentelemetry/auto-instrumentations-node/register');
    for (const m of ['http', 'https']) require(m); // they are patched when first required
    Module.syncBuiltinESMExports();
  } catch (e) { note({ failed: String(e.message).slice(0, 200) }); }
  const { trace } = q('@opentelemetry/api'), tracer = trace.getTracer('ut-sqlite');

  // OpenTelemetry has no SQLite package for Node. This one also sees SQL that fails before it runs.
  const span = (sql, args, run, onlyErrors) => {
    if (!trace.getActiveSpan()) return run(); // start-up work, not part of a click
    const open = () => tracer.startSpan('sqlite', { kind: 2, attributes: { 'db.system.name': 'sqlite', 'db.query.text': String(sql), 'ut.args': args.map(String).join('\u0001') } });
    let s = onlyErrors ? null : open();
    try { return run(); } catch (e) { s ??= open(); s.setStatus({ code: 2 }); s.setAttribute('error.type', String(e.code || e.name)); throw e; } finally { s?.end(); }
  };
  const wrap = (o, m, sqlOf, onlyErrors) => { const f = o[m]; if (typeof f !== 'function' || f.__ut) return;
    o[m] = function (...a) { const sql = sqlOf.call(this, a); return span(sql, sql === a[0] ? [] : a.map((x) => x && typeof x === 'object' && !ArrayBuffer.isView(x) ? Object.entries(x).join() : x), () => f.apply(this, a), onlyErrors); }; o[m].__ut = true; };
  const runs = ['run', 'get', 'all', 'iterate'], first = (a) => a[0];
  try {
    const s = process.getBuiltinModule('node:sqlite');
    wrap(s.DatabaseSync.prototype, 'exec', first); wrap(s.DatabaseSync.prototype, 'prepare', first, true);
    for (const m of runs) wrap(s.StatementSync.prototype, m, function () { return this.sourceSQL; });
  } catch {}
  const better = (m) => { wrap(m.prototype, 'exec', first); wrap(m.prototype, 'prepare', first, true);
    const p = m.prototype.prepare; if (p.__utAll) return;
    m.prototype.prepare = function (sql) { const st = p.call(this, sql); for (const k of runs) wrap(st, k, () => sql); return st; }; m.prototype.prepare.__ut = m.prototype.prepare.__utAll = true; };

  // OpenTelemetry's MongoDB package stops before driver 8. Every call of a newer driver goes through this one method.
  const mongo = (parent) => { const p = Module.createRequire(parent?.filename || process.cwd() + '/x')('mongodb/lib/cmap/connection.js').Connection.prototype, f = p.command;
    if (typeof f !== 'function' || f.__ut || f.__original) return;
    p.command = async function (ns, cmd, ...rest) {
      const op = Object.keys(cmd)[0], on = op === 'getMore' ? cmd.collection : cmd[op];
      if (!trace.getActiveSpan() || typeof on !== 'string') return f.call(this, ns, cmd, ...rest); // start-up, or talk about the connection itself
      const { lsid, $clusterTime, $db, txnNumber, ...asked } = cmd; // new in each call
      const s = tracer.startSpan('mongodb.' + op, { kind: 2, attributes: { 'db.system.name': 'mongodb', 'db.operation.name': op, 'db.collection.name': on, 'ut.args': JSON.stringify(asked, (k, v) => typeof v === 'bigint' ? String(v) : v) } });
      try { return await f.call(this, ns, cmd, ...rest); } catch (e) { s.setStatus({ code: 2 }); s.setAttribute('error.type', String(e.codeName || e.code || e.name)); throw e; } finally { s.end(); }
    }; p.command.__ut = true; };

  const stores = { pg: 'postgresql', mysql: 'mysql', mysql2: 'mysql', 'mysql2/promise': 'mysql', redis: 'redis', '@redis/client': 'redis', ioredis: 'redis', mongodb: 'mongodb', mongoose: 'mongodb', tedious: 'mssql', 'better-sqlite3': 'sqlite' };
  const all = drivers.onLoad([...Object.keys(stores), ...drivers.blind, 'express', 'koa', 'fastify', '@hapi/hapi', '@nestjs/core', 'undici', 'graphql', 'amqplib', 'kafkajs', 'socket.io', 'bullmq'], (name, m, parent, split) => {
    if (name === 'better-sqlite3' && m) better(m);
    if (name === 'mongodb' && m) try { mongo(parent); } catch { note({ unwatched: name }); }
    if (name === 'mysql2/promise') Module.createRequire(parent?.filename || process.cwd() + '/x')('mysql2');
    if (stores[name]) note({ loaded: name, store: stores[name] });
    if (name === 'bullmq' || !m || split || drivers.isBlind(name, m)) note({ unwatched: name });
  });
  if (!all && drivers.isModule()) note({ unwatched: 'packages loaded with import (needs Node 22.15 or newer)' });
}
