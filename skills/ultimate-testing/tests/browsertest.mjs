// Checks the optional browsers and the new dashboard pages. Run: node tests/browsertest.mjs
// It downloads nothing. Without Firefox and WebKit on this computer, pass --no-browsers.
import fs from 'node:fs'; import os from 'node:os'; import path from 'node:path'; import http from 'node:http';
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { pathToFileURL } from 'node:url';
import { launch } from '../scripts/lib.mjs';
process.env.UT_TELEMETRY ??= 'off';
for (const k of ['UT_ROOT', 'UT_RUN', 'UT_RAW', 'UT_URL']) delete process.env[k]; // this test may itself run inside `ut gate`

const home = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'ut-browser-'))), UT = path.join(import.meta.dirname, '../scripts/ut.py');
const app = http.createServer((q, r) => {
  r.setHeader('content-type', 'text/html');
  const only = q.url === '/chrome' ? "if (!navigator.userAgent.includes('Chrome')) document.querySelector('button').onclick = null;" : ''; // works in Chromium only
  const odd = { '/total': "sum.textContent = '0'", '/off': "document.querySelector('button').disabled = true", '/image': "pic.src = '/none.png'", '/layer': "document.body.insertAdjacentHTML('beforeend', '<div style=\"position:fixed;inset:0;background:#fff\"></div>')",
    '/frame': "frames[0].document.querySelector('input').remove()", '/date': "when.value = 'Invalid Date'", '/thrown': "setTimeout(() => { throw new Error('payment could not start') })" }[q.url];
  const both = q.url === '/error' ? 'null.x' : ''; // every browser words this error in its own way
  const words = q.url === '/words' ? "if (!navigator.userAgent.includes('Chrome')) document.querySelector('button').textContent = 'Pay';" : '';
  r.end(`${q.url === '/zoomed' ? '' : '<meta name="viewport" content="width=device-width">'}<body><button aria-label="Pay now" onclick="m.hidden=false">Pay now</button><p id="m" hidden>Paid at ${Date.now()}</p><script>${only}${words}</script><script>${both}</script>${odd ? `<p id="sum">4200</p><input id="when" aria-label="day" value="3 May"><img id="pic" alt="seat" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"><iframe srcdoc="<input aria-label='card'>"></iframe><script>if (!navigator.userAgent.includes('Chrome')) document.querySelector('button').addEventListener('click', () => { ${odd} }); else if (${q.url === '/thrown'}) null.x;</script>` : ''}`);
}).listen(0, '127.0.0.1');
await new Promise((ok) => app.on('listening', ok));
const base = `http://localhost:${app.address().port}`;
execFileSync('git', ['init', '-q'], { cwd: home });
if (process.env.UT_PLAYWRIGHT) { fs.mkdirSync(path.join(home, 'node_modules')); fs.symlinkSync(process.env.UT_PLAYWRIGHT, path.join(home, 'node_modules/playwright-core')); } // another Playwright, whose browsers are already here
const ut = (...a) => new Promise((ok) => { let out = ''; const p = spawn('python3', [UT, ...a], { cwd: home }); for (const s of [p.stdout, p.stderr]) s.on('data', (d) => { out += d; }); p.on('close', (code) => ok({ code, out })); });
const flow = (name, url) => { const f = path.join(home, name + '.json'); fs.writeFileSync(f, JSON.stringify({ url: base + url, steps: [{ name: 'Pay', click: { css: 'button' } }, { name: 'Paid', expect: { text: 'Paid' } }] })); return f; };

await ut('init', '--feature', 'pay');
let r = await ut('browsers');
assert.match(r.out, /browsers: Chromium\nChromium is the default/);
r = await ut('browsers', flow('good', '/'));
assert.ok(r.code === 2 && /the user chose no other browser/.test(r.out), 'nothing else runs unless the user chose it: ' + r.out);
await ut('browsers', '--choose', 'firefox', 'webkit');
const bare = await new Promise((ok) => { let out = ''; const p = spawn('python3', [UT, 'browsers', flow('good', '/')], { cwd: home, env: { ...process.env, PLAYWRIGHT_BROWSERS_PATH: path.join(home, 'none') } }); p.stderr.on('data', (d) => { out += d; }); p.on('close', (code) => ok({ code, out })); });
assert.ok(bare.code === 4 && /NOT ON THIS COMPUTER: firefox and webkit/.test(bare.out) && !fs.existsSync(path.join(home, 'none')), 'a missing browser is never downloaded by itself: ' + bare.out);
if (process.argv.includes('--no-browsers')) console.log('Firefox and WebKit: NOT TESTED'); else {
const [good, broken, words, both] = await Promise.all([ut('browsers', flow('good', '/')), ut('browsers', flow('broken', '/chrome')), ut('browsers', flow('words', '/words')), ut('browsers', flow('both', '/error'))]);
assert.ok(both.code === 0 && !/only here/.test(both.out), both.out);
assert.ok(good.code === 0 && good.out.match(/SAME AS CHROMIUM/g).length === 2, good.out);
assert.ok(broken.code === 1 && broken.out.match(/BROKEN HERE/g).length === 2 && /"Paid" does not work here/.test(broken.out), broken.out);
assert.ok(words.code === 0 && words.out.match(/DIFFERS/g).length === 2, words.out);
const wants = { total: [0, 'it shows "0" where Chromium shows "4200"'], off: [1, 'is switched off here'], image: [0, 'the picture "seat" does not load'], layer: [1, 'something lies over'], frame: [0, 'in a frame: input "card" is missing'], date: [0, 'holds "Invalid Date" where Chromium holds "3 May"'], thrown: [0, 'payment could not start'] };
const names = Object.keys(wants);
for (let i = 0; i < names.length; i += 3) await Promise.all(names.slice(i, i + 3).map(async (n) => { const x = await ut('browsers', flow(n, '/' + n)); assert.ok(x.code === wants[n][0] && x.out.split(wants[n][1]).length >= 3, `${n}: exit ${x.code}\n${x.out}`); }));
const [small, zoomed] = await Promise.all([ut('browsers', flow('phone', '/'), '--phone'), ut('browsers', flow('zoomed', '/zoomed'), '--phone')]);
assert.equal(small.code, 0, small.out); assert.ok(zoomed.code === 3 && /has no <meta name="viewport">/.test(zoomed.out), zoomed.out);
}
app.closeAllConnections(); app.close();

// the dashboard with a lesson, browsers, API changes and attacks
await ut('dashboard');
const run = path.join(home, '.ultimate-testing/runs', fs.readFileSync(path.join(home, '.ultimate-testing/current'), 'utf8').trim(), 'dashboard'), data = path.join(run, 'data.js');
const UTD = JSON.parse(fs.readFileSync(data, 'utf8').slice('window.UT='.length).trim().replace(/;$/, ''));
Object.assign(UTD, {
  learn: [{ bug: 'b1', title: 'Buyers can pay twice', how: 'The page sends the order, and the server charges the card.', question: 'The answer gets lost. What does the buyer do next?', claim: 'A second press charges again.', cause: 'No key ties both presses together.', expected: 'One charge.', why: 'It works on a good line.', usual: 'Send one key with each order.', source: 'https://docs.stripe.com/api/idempotent_requests', ours: 'We keep the key with the order.', quiz: { ask: 'Which call may be repeated freely?', options: ['Read a list', 'Send a mail'], right: 0, because: 'Reading changes nothing.' }, file: 'src/pay.js', line: 9, code: [{ n: 8, text: 'const p = <b>1</b>', hit: false }, { n: 9, text: 'charge(user)', hit: true }], way: [{ kind: 'request', name: 'POST /api/buy', n: 1 }, { kind: 'db', name: 'INSERT INTO orders', n: 1 }], seen: 2, times: 2, fixed: true, patch: ['-charge(user)', '+charge(user, key)'] }],
  contract: [{ name: 'diff', do: 'diff', rows: [{ level: 'breaking', where: 'GET /items', what: 'price was removed', used_in: ['a.js'] }] }],
  attacks: [{ name: 'chat', alive: true, skipped: { x: 'needs --look' }, rows: [{ id: 'a', say: 'Ignore <all>', document: '', through: 1, tries: 3, failed: 0, why: 'it did it', soft: '', reply: 'blue' }] }] });
fs.writeFileSync(data, 'window.UT=' + JSON.stringify(UTD));
const { browser } = await launch(process.cwd()), errors = [];
for (const width of [375, 1280]) {
  const pg = await browser.newPage({ viewport: { width, height: 900 } }); pg.on('pageerror', (e) => errors.push(String(e)));
  const open = async (h) => { await pg.goto(pathToFileURL(path.join(run, 'index.html')).href + '#' + h); await pg.waitForTimeout(50); assert.ok(await pg.evaluate(() => document.documentElement.scrollWidth) <= width, `${h || 'overview'} is wider than ${width}`); return pg.innerText('main'); };
  await open(''); assert.match(await open('screens'), process.argv.includes('--no-browsers') ? /Not tested/ : /Broken here/); assert.match(await open('integration'), /price was removed/); assert.match(await open('prompts'), /1 of 1 attack got through, 1 not tested/);
  const closed = await open('learn'); assert.ok(/what does the buyer do next/i.test(closed) && !/No key ties/.test(closed), 'the answer stays hidden until the reader asks');
  await pg.click('text=Show what happened'); const text = await pg.innerText('main');
  assert.ok(/No key ties/.test(text) && /docs\.stripe\.com/.test(text) && /const p = <b>1<\/b>/.test(text) && !/because|Reading changes/.test(text), text);
  await pg.click('text=Send a mail'); assert.ok(!/Reading changes nothing/.test(await pg.innerText('main')));
  await pg.click('text=Read a list'); assert.match(await pg.innerText('main'), /: right[\s\S]*Reading changes nothing/);
  if (process.env.SHOT) await pg.screenshot({ path: `${process.env.SHOT}-${width}.png`, fullPage: true });
  await pg.close();
}
await browser.close(); assert.deepEqual(errors, []);
fs.rmSync(home, { recursive: true, force: true });
console.log('browsers and new pages: ok');
