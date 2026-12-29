// Calls see(name, exports) when a package is loaded by require or by import.
// An import is loaded through require first. Both then share one copy, so a patch reaches both.
'use strict';
const Module = require('module');
// Database packages that neither the probe nor OpenTelemetry can count.
exports.blind = ['postgres', 'sqlite3', 'sqlite', 'mariadb', 'duckdb', '@duckdb/node-api', '@libsql/client', '@neondatabase/serverless', '@planetscale/database', '@prisma/client', 'neo4j-driver', 'bun:sqlite'];
// Prisma 7 sends its queries through a normal driver, which is counted. Older ones use their own engine.
exports.isBlind = (name, m) => exports.blind.includes(name) && !(name === '@prisma/client' && parseInt(m?.Prisma?.prismaVersion?.client) >= 7);
exports.onLoad = (names, see) => {
  const want = new Set(names), seen = new Set(), load = Module._load; let split = false;
  Module._load = function (name, parent) {
    const m = load.apply(this, arguments);
    if (want.has(name) && !seen.has(m)) { seen.add(m); try { see(name, m, parent, split); } catch { see(name, null); } }
    return m;
  };
  if (!Module.registerHooks) return false; // Node before 22.15: imports cannot be seen
  let busy = false;
  Module.registerHooks({ resolve(name, ctx, next) {
    const r = next(name, ctx);
    if (!busy && want.has(name) && ctx.parentURL?.startsWith('file:') && ctx.conditions?.includes('import')) {
      busy = true;
      try { const q = Module.createRequire(ctx.parentURL), own = require('url').pathToFileURL(q.resolve(name)).href;
        split = own !== r.url && name !== 'pg'; // two separate copies. pg's import file only passes the other one on
        q(name); } catch { see(name, null); }
      busy = split = false;
    }
    return r;
  } });
  return true;
};
// Is the program itself an ES module?
exports.isModule = () => { const fs = require('fs'), path = require('path'); let f = process.argv[1] || ''; if (!f) return false;
  try { f = require.resolve(path.resolve(f)); } catch {} if (/\.m[jt]s$/.test(f)) return true; if (/\.c[jt]s$/.test(f)) return false;
  for (let d = path.dirname(f); ; d = path.dirname(d)) { try { return JSON.parse(fs.readFileSync(path.join(d, 'package.json'), 'utf8')).type === 'module'; } catch {} if (d === path.dirname(d)) return false; } };
