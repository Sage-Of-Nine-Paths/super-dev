// Reads a local test database with the driver the project already has. stdin {url, root, sql: [...]} or {url, root, mongo: limit}. Prints JSON. Only reads.
'use strict';
const { createHash } = require('crypto'), path = require('path');
let text = ''; process.stdin.on('data', (d) => { text += d; }).on('end', async () => {
  const o = JSON.parse(text), q = require('module').createRequire(path.join(o.root, 'x.js')), md5 = (s) => createHash('md5').update(s).digest('hex'), out = [];
  try {
    if (o.mongo) {
      let M; try { M = q('mongodb'); } catch { M = q('mongoose').mongo; }
      const c = await new M.MongoClient(o.url, { serverSelectionTimeoutMS: 3000 }).connect(), db = c.db(), res = {}, ejson = M.BSON?.EJSON || { stringify: JSON.stringify };
      for (const { name } of await db.listCollections({ type: 'collection' }).toArray()) { if (name.startsWith('system.')) continue;
        const n = await db.collection(name).countDocuments(); if (n > o.mongo) { res[name] = n; continue; }
        res[name] = (await db.collection(name).find().toArray()).map((d) => [md5(ejson.stringify(d._id)), md5(ejson.stringify(d))]); }
      console.log(JSON.stringify(res)); await c.close(); return;
    }
    let run, end;
    if (o.url.startsWith('mysql')) { const c = await q('mysql2/promise').createConnection({ uri: o.url, rowsAsArray: true }); run = async (s) => (await c.query(s))[0]; end = () => c.end(); }
    else { const c = new (q('pg').Client)({ connectionString: o.url }); await c.connect(); run = async (s) => (await c.query({ text: s, rowMode: 'array' })).rows; end = () => c.end(); }
    for (const s of o.sql) { out.push(await run(s).catch((e) => ({ error: String(e.message).slice(0, 120) }))); if (o.strict && out.at(-1)?.error) break; } // strict: no query runs after the read-only line before it failed
    console.log(JSON.stringify(out)); await end();
  } catch (e) { console.error(e.code || e.message); process.exit(3); }
});
