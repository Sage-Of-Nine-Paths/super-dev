// Checks the bug replay on small pages: a steady bug, a screen that changes, a bug that comes and goes, no bug. Run: node tests/replaytest.mjs
import http from 'node:http'; import fs from 'node:fs'; import os from 'node:os'; import path from 'node:path'; import assert from 'node:assert/strict'; import { spawn } from 'node:child_process'; import { pathToFileURL } from 'node:url';
process.env.UT_TELEMETRY ??= 'off';
for (const k of ['UT_ROOT', 'UT_RUN', 'UT_RAW', 'UT_URL']) delete process.env[k]; // this test may itself run inside `ut gate`
let loads = 0; // each try loads the page twice: once to see if it is up, once for real
const other = '[::ffff:127.0.0.1]'; let typed = 0, formed = 0; // this computer under a name that the check does not know, so it stands for another host
const app = http.createServer((q, r) => { r.setHeader('content-type', 'text/html'); if (q.url === '/hang') return; if (q.url === '/late') return r.end(`<button>Open</button><script>setTimeout(()=>location='http://${other}:${app.address().port}/form',1200)</script>`); if (q.url === '/form') formed++; if (q.url === '/form') return r.end('<input id="pw" oninput="fetch(\'/typed\')">'); if (q.url === '/typed') typed++; if (q.url === '/some') loads++; if (q.url === '/down') { r.statusCode = 500; return r.end('<button>Open</button>oops'); }
  if (q.url === '/tab') return r.end(`<button onclick="window.open('/finance')">Open</button>`); if (q.url === '/frame') return r.end('<button>Open</button><iframe src="/finance"></iframe>'); if (q.url === '/twin') return r.end('<button>Open</button><p hidden>Total NaN</p><p>Total NaN</p>'); if (q.url === '/finance') return r.end('<button>Open</button><p>Finance</p>');
  r.end(`<style>body{font:18px sans-serif}</style><button onclick="document.getElementById('d').showModal();document.getElementById('m').hidden=${q.url === '/some' && loads % 4 === 0}">Open</button><dialog id="d"><p id="m" hidden>Total: ${q.url === '/moves' ? Math.floor(Math.random() * 9e8 + 1e8) : 'NaN'}</p></dialog>`); }).listen(0, '127.0.0.1');
await new Promise((ok) => app.on('listening', ok));
const run = (url, see = '#m', button = 'Open', viewport = '640x400', gone = false, steps) => new Promise((ok) => { const out = fs.mkdtempSync(path.join(os.tmpdir(), 'ut-replay-')), f = path.join(out, 'replay.json');
  fs.writeFileSync(f, JSON.stringify({ flow: { url: `http://127.0.0.1:${app.address().port}${url}`, viewport, steps: steps === null ? undefined : steps || [{ name: 'Open it', click: { role: 'button', name: 'Open' } }], bug: { see, gone, note: 'Total is wrong' } } }).replace('"Open"', JSON.stringify(button)));
  spawn('node', [path.join(import.meta.dirname, '../scripts/replay.mjs'), f, '--out', out], { stdio: ['ignore', 'ignore', 'inherit'] }).on('exit', (code) => ok({ code, ...JSON.parse(fs.readFileSync(path.join(out, 'result.json'))), files: fs.readdirSync(out), out })); });
const hung = new Promise((ok) => { const out = fs.mkdtempSync(path.join(os.tmpdir(), 'ut-replay-')), f = path.join(out, 'replay.json'), t = Date.now();
  fs.writeFileSync(f, JSON.stringify({ flow: { url: `http://127.0.0.1:${app.address().port}/hang`, steps: [], bug: { see: '#m', note: 'n' } } }));
  spawn('node', [path.join(import.meta.dirname, '../scripts/replay.mjs'), f, '--out', out], { stdio: 'ignore' }).on('exit', (code) => ok({ code, s: (Date.now() - t) / 1000, files: fs.readdirSync(out) })); });
const [steady, moves, some, none, stuck, down, twin, finance, odd, frame, frameGone, bare, tab] = await Promise.all([run('/'), run('/moves'), run('/some'), run('/', '#nope'), run('/', '#m', 'Gone'), run('/down'), run('/twin', { text: 'NaN' }), run('/finance', { text: 'NaN' }), run('/', '#m', 'Open', '375x667'), run('/frame', { text: 'Finance' }), run('/frame', { text: 'Finance' }, 'Open', '640x400', true), run('/twin', { text: 'NaN' }, 'Open', '640x400', false, null), run('/tab', { text: 'Finance' })]);
console.log(Object.entries({ steady, moves, some, none }).map(([k, r]) => `${k}: seen ${r.seen}/${r.times}, screen ${r.same_screen_pct}%, video ${r.video_ends_on_screenshot_pct}%`).join('\n'), '\n' + steady.out);
assert.equal(steady.code, 0); assert.ok(steady.video_matches && steady.same_screen_pct === 100); assert.ok(steady.files.includes('marked.png') && steady.files.includes('replay.webm'));
for (const f of [frame, frameGone]) assert.ok(f.seen === 0 && /an iframe/.test(f.tries[0].failed_step), 'text inside a frame is neither missing nor seen');
assert.ok(odd.video_matches, 'a phone size with odd numbers must still match its own video');
assert.ok(moves.seen === 2 && !moves.video_matches, 'a different number on screen must not count as a match');
assert.ok(some.seen === 1 && some.code === 1 && none.seen === 0 && none.tries.every((t) => !t.failed_step)); assert.equal(stuck.tries[0].failed_step, 'Open it'); 
assert.match(down.tries[0].failed_step, /answered 500/, 'an app that is down must not look like a fixed bug');
assert.ok(twin.seen === 2 && finance.seen === 0, 'a hidden twin or a longer word must not answer for the visible text'); const away = await run('/', '#m', 'Open', '640x400', false, [{ name: 'Leave', goto: 'http://example.com/' }]); assert.match(away.tries[0].error, /not this computer/, 'a step must not leave for another host');
const late = await run('/late', '#m', 'Open', '640x400', false, [{ name: 'Log in', fill: '#pw', value: 'x' }]); assert.ok(typed === 0 && /not this computer/.test(late.tries[0].error), 'a page that leaves while a step waits must get nothing typed: ' + late.tries[0].error); assert.ok(formed, 'the page did leave');
assert.equal(bare.seen, 2, 'a flow with no steps is a bug that shows when the page opens'); assert.ok(tab.seen === 0 && /new tab/.test(tab.tries[0].failed_step), 'proof in a new tab must not read as "not reproduced"');
const h = await hung; assert.ok(h.code === 2 && h.s < 60 && !h.files.includes('result.json'), 'an app that accepts and never answers must end the replay: ' + JSON.stringify(h)); console.log(`hung app: gave up after ${h.s.toFixed(0)} s`);
app.closeAllConnections(); app.close();
// The dashboard on a phone with 100 tests, all done, and one bug low on the screen.
const { launch } = await import('../scripts/lib.mjs'), dash = fs.mkdtempSync(path.join(os.tmpdir(), 'ut-dash-')), { browser } = await launch(process.cwd());
const UT = { feature: 'x', looked: [], hurt: {}, status: 'running', started: 0, updated: 0, sum: { total: 100, done: 100, fail: 12 }, areas: [], flows: [], metrics: [], pace: [], cores: 1, covered: { rows: [], columns: [], blank: 0 }, targets: [], versus: [], network: [], actions: [], updates: [],
  tests: Array.from({ length: 100 }, (_, i) => ({ id: 't' + i, name: 'Test ' + i, area: 'flows', layer: 'e2e', priority: 'P' + i % 3, status: i % 9 ? 'pass' : 'fail', seconds: i % 7 })),
  bugs: [{ id: 'b', title: 'Low on the screen', severity: 'high', state: 'proven', area: 'flows', claim: '', affects: [], replay: { seen: 2, times: 2, view: [375, 667], box: { x: 20, y: 640, width: 100, height: 18 }, media: { shot: 's.png' } } }],
  trace: [{ name: 'f', side: 'now', problems: [{ check: 'x', text: 'one query ran thirty times '.repeat(4) }], steps: [], not_checked: [] }] };
fs.copyFileSync(path.join(import.meta.dirname, '../scripts/dashboard.html'), path.join(dash, 'index.html')); fs.writeFileSync(path.join(dash, 'data.js'), 'window.UT=' + JSON.stringify(UT));
const pg = await browser.newPage({ viewport: { width: 375, height: 812 } }), wide = () => pg.evaluate(() => document.documentElement.scrollWidth);
await pg.goto(pathToFileURL(path.join(dash, 'index.html')).href);
assert.equal(await wide(), 375, 'the test bars must stay on a phone screen');
assert.match(await pg.innerText('main'), /All tests ran/); assert.equal(await pg.locator('.figs .st').first().getAttribute('class'), 'st idle', '0 of 0 main flows is not a good result');
const th = await pg.locator('.th').first().evaluate((e) => [e.style.backgroundRepeat, -parseFloat(e.style.backgroundPositionY)]);
assert.ok(th[0] === 'no-repeat' && th[1] <= 667 * 104 / 230 - 64 + 1, 'the thumbnail must stay inside the screenshot');
assert.equal(await pg.locator('.bars button[tabindex="0"]').count(), 12, 'only bars that did not pass are tab stops');
await pg.evaluate(() => { location.hash = 'trace'; }); await pg.waitForSelector('.probs');
assert.equal(await wide(), 375, 'a long problem line must wrap on a phone'); await browser.close(); console.log('ok');
