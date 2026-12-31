#!/usr/bin/env node
// Runs Playwright tests of the project once, through a small proxy that notes each call to a local server and can make one of them fail.
// Used by keep.py. Reads a job as JSON from stdin, prints the result as JSON. Exits with 4 when Playwright or its browser is missing.
import fs from 'node:fs';
import net from 'node:net';
import http from 'node:http';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { createRequire } from 'node:module';
import { local } from './lib.mjs';
const job = JSON.parse(fs.readFileSync(0, 'utf8')), seen = {}; let broke = 0;
let cli; try { cli = path.join(path.dirname(createRequire(path.join(job.cwd, 'x.js')).resolve('@playwright/test/package.json')), 'cli.js'); } catch { console.error('@playwright/test is not installed in ' + job.cwd); process.exit(4); }

/** One name for the same call in each run: numbers and ids in the path differ each time. GraphQL sends all to one path, so its operation counts too. */
function name(q, url, body) { // {unique} is the time in letters, so it is found by its value
  const p = url.pathname.split('/').map((s) => (/^\d+$|^(?=.*\d)[\w-]{16,}$/.test(s) ? '*' : s.replace(/\d{10,}/g, '*').replace(/[0-9a-z]{8}/g, (x) => (Math.abs(parseInt(x, 36) - Date.now()) < 864e5 ? '*' : x)))).join('/'); let op = '', reads = false;
  if (q.method === 'POST' && /json/.test(q.headers['content-type'] || '')) try { let g = JSON.parse(body); if (Array.isArray(g)) g = g[0]; if (typeof g?.query === 'string' && /^\s*(query|mutation|subscription|fragment|\{|#)/.test(g.query)) { op = ' ' + (g.operationName || g.query.match(/\w+\s*\{\s*(\w+)/)?.[1] || g.query.match(/\{\s*(\w+)/)?.[1] || 'query'); reads = !/^\s*mutation\b/m.test(g.query); } } catch {}
  const dest = q.headers['sec-fetch-dest'], asks = /application\/json|^\*\/\*$/.test(q.headers.accept || '');
  const kind = !/Mozilla/.test(q.headers['user-agent'] || '') ? 'setup' : dest === 'empty' && q.headers['sec-fetch-mode'] === 'no-cors' ? 'beacon' : !/^(GET|HEAD|OPTIONS)$/.test(q.method) && !reads ? 'write'
    : q.method === 'OPTIONS' ? 'preflight' : reads || dest === 'empty' || (!dest && asks) ? 'read' : dest === 'document' || (!dest && /text\/html/.test(q.headers.accept || '')) ? (q.headers.referer ? 'page' : 'open') : 'file'; // open: the test typed the address. Without that page any test fails, also a blind one
  return { key: `${q.method} ${p}${op}`, kind };
}
const proxy = http.createServer(async (q, r) => {
  let url; try { url = new URL(q.url); } catch { r.writeHead(400).end(); return; }
  const parts = []; try { for await (const c of q) parts.push(c); } catch { return; } const body = Buffer.concat(parts), here = local(url.href);
  const { key, kind } = name(q, url, body), note = here && kind !== 'preflight' ? (seen[key] ||= { kind, n: 0, status: {} }) : null, done = (s) => { if (note) { note.n++; note.status[s] = (note.status[s] || 0) + 1; } };
  if (here && job.break === key && kind !== 'preflight' && kind !== 'open') { broke++; done(500);
    const back = q.headers.referer, html = q.headers['sec-fetch-dest'] === 'document' || /^text\/html/.test(q.headers.accept || '');
    if (html && back && `GET ${new URL(back).pathname}` !== `GET ${url.pathname}`) { r.writeHead(303, { location: back }).end(); return; } // back to the page before, as if nothing was saved. An error page would fail any test, also a blind one
    r.writeHead(500, { 'content-type': 'application/json', 'access-control-allow-origin': q.headers.origin || '*', 'access-control-allow-credentials': 'true' }).end('{"error":"made to fail by ut keep"}'); return; }
  const headers = { ...q.headers }; delete headers['proxy-connection']; delete headers['transfer-encoding']; if (body.length) headers['content-length'] = body.length;
  const x = http.request({ host: /\.localhost$/.test(url.hostname) ? 'localhost' : url.hostname.replace(/^\[|\]$/g, ''), port: url.port || 80, path: url.pathname + url.search, method: q.method, headers }, (y) => { done(y.statusCode); r.writeHead(y.statusCode, y.statusMessage, y.rawHeaders); y.pipe(r); y.on('error', () => r.destroy()); });
  x.on('error', () => { if (r.headersSent) return r.destroy(); if (r.destroyed) return; done(0); r.writeHead(502).end('no answer'); }); r.on('close', () => x.destroy()); x.end(body);
});
proxy.on('connect', (q, s, head) => { const i = q.url.lastIndexOf(':'), h = q.url.slice(0, i), t = net.connect(+q.url.slice(i + 1), /\.localhost$/.test(h) ? 'localhost' : h.replace(/^\[|\]$/g, ''), () => { s.write('HTTP/1.1 200 OK\r\n\r\n'); if (head.length) t.write(head); t.pipe(s); s.pipe(t); }); t.on('error', () => s.destroy()); s.on('error', () => t.destroy()); s.on('close', () => t.destroy()); });
await new Promise((ok) => proxy.listen(0, '127.0.0.1', ok));

fs.mkdirSync(job.out, { recursive: true });
const escaped = (f) => f.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '$', report = path.join(job.out, 'report.json');
async function run(channel) {
  fs.rmSync(report, { force: true });
  const env = { ...process.env, UT_KEEP: JSON.stringify(job), UT_KEEP_PROXY: `http://127.0.0.1:${proxy.address().port}`, UT_KEEP_CHANNEL: channel || '', PLAYWRIGHT_JSON_OUTPUT_NAME: report, PLAYWRIGHT_HTML_OPEN: 'never', NO_COLOR: '1', ...(job.url && { UT_URL: job.url }) }; delete env.FORCE_COLOR;
  const p = spawn(process.execPath, [cli, 'test', ...(job.files || []).map(escaped), '-c', path.join(import.meta.dirname, 'keep.config.mjs'), '--reporter=json', '--output=' + path.join(job.out, 'files'), ...(job.list ? ['--list'] : [])], { cwd: job.cwd, env }); let text = '';
  for (const s of [p.stdout, p.stderr]) s.on('data', (d) => { text = (text + d).slice(-4000); });
  const code = await new Promise((ok) => p.on('close', ok)); let r = null; try { r = fs.readFileSync(report, 'utf8'); } catch {} return { code, text, r };
}
const gone = (x) => /Executable doesn't exist|is not found at|playwright install/.test((x.r || '') + x.text);
let channel = job.channel, x = await run(channel); if (!channel && gone(x)) { channel = 'chrome'; for (const k of Object.keys(seen)) delete seen[k]; broke = 0; x = await run(channel); }
proxy.closeAllConnections(); proxy.close();
if (gone(x)) { console.error('the browser of this Playwright version is not on this computer'); process.exit(4); }
let left = []; try { left = JSON.parse(fs.readFileSync(path.join(job.out, 'left.json'), 'utf8')); } catch {}
console.log(JSON.stringify({ left, code: x.code, seen, broke, channel, text: x.r ? '' : x.text })); process.exit(0);
