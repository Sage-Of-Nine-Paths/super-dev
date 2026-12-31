// The project's own Playwright settings, with the few that a check needs on top. Used by keep.mjs only. The project's file is not changed.
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
const job = JSON.parse(process.env.UT_KEEP), home = job.config ? path.dirname(job.config) : job.cwd;
let own = job.config ? await import(pathToFileURL(job.config).href) : {}; while (own.default) own = own.default;
const at = (p) => (Array.isArray(p) ? p.map(at) : typeof p === 'string' && (p.startsWith('.') || fs.existsSync(path.resolve(home, p))) ? path.resolve(home, p) : p), fix = (o) => { const r = { ...o }; for (const k of ['globalSetup', 'globalTeardown', 'snapshotDir', 'tsconfig']) if (r[k]) r[k] = at(r[k]); return r; };
// Without pictures: with many of them, Playwright 1.61 on Node 26 sometimes never ends while it packs the trace.
const force = { trace: { mode: 'retain-on-failure', screenshots: false, snapshots: false, sources: false }, video: 'off', screenshot: 'off', proxy: { server: process.env.UT_KEEP_PROXY }, ...(job.url && { baseURL: job.url }), ...(process.env.UT_KEEP_CHANNEL && { channel: process.env.UT_KEEP_CHANNEL }), ...(job.quick && !own.use?.actionTimeout && { actionTimeout: 8000 }), ...(job.wait && { actionTimeout: job.wait, navigationTimeout: 15000 }) };
const all = own.projects?.length ? own.projects : [{ name: 'default' }], helper = new Set(all.flatMap((p) => [...(p.dependencies || []), p.teardown]));
const engine = (p) => p.use?.browserName || own.use?.browserName || p.use?.defaultBrowserType || own.use?.defaultBrowserType || 'chromium';
const mains = all.filter((p) => (job.project ? p.name === job.project : engine(p) === 'chromium' && !helper.has(p.name)));
if (!mains.length) throw new Error(job.project ? `no project "${job.project}" in the Playwright settings` : 'no project with Chromium in the Playwright settings. Name one with --project');
const need = new Set(), add = (n) => { const p = all.find((x) => x.name === n); if (p && !need.has(p)) { need.add(p); (p.dependencies || []).forEach(add); if (p.teardown) add(p.teardown); } }; mains.forEach((p) => add(p.name));
if (!process.env.TEST_WORKER_INDEX) fs.writeFileSync(path.join(job.out, 'left.json'), JSON.stringify(all.filter((p) => !need.has(p)).map((p) => p.name)));
const servers = own.webServer && [own.webServer].flat().map((s) => ({ ...s, cwd: path.resolve(home, s.cwd || '.') })); // Playwright takes the folder of the settings file, which is now this one
const testDir = path.resolve(home, own.testDir || job.testDir || '.');
const again = (p) => (mains.includes(p) && !job.list ? { repeatEach: job.repeat || 1 } : {});
export default { ...fix(own), testDir, webServer: job.url ? undefined : servers || undefined, retries: 0, workers: 1, fullyParallel: false, forbidOnly: true, maxFailures: 0, updateSnapshots: 'none', repeatEach: 1,
  ...(job.wait && { timeout: job.limit, expect: { ...own.expect, timeout: job.wait } }), use: { ...own.use, ...force },
  projects: [...need].map((p) => ({ ...fix(p), retries: 0, ...(p.testDir && { testDir: path.resolve(home, p.testDir) }), ...(job.wait && { timeout: job.limit, expect: { ...own.expect, ...p.expect, timeout: job.wait } }), use: { ...p.use, ...force }, ...again(p) })) };
