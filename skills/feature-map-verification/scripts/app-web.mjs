#!/usr/bin/env node
// Reference control CLI for a web or Electron app over the Chrome DevTools Protocol.
// One browser per verification run; every subcommand reconnects over CDP, so the
// agent can call it step by step. Needs `playwright` resolvable from the cwd.
// Run `node app-web.mjs help` for the command list.
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(path.join(process.cwd(), 'noop.js'));
let chromium;
try {
  ({ chromium } = require('playwright'));
} catch {
  fail('playwright not found from this directory. Run `npm i -D playwright` in the project, then retry.');
}

const STATE_DIR = process.env.APP_STATE_DIR || '.verify';
const STATE = path.join(STATE_DIR, 'session.json');
const TIMEOUT = Number(process.env.APP_TIMEOUT_MS || 10000);
const CLICK_ROLES = ['button', 'link', 'menuitem', 'tab', 'checkbox', 'radio', 'switch', 'option', 'combobox', 'textbox', 'treeitem'];
const ALL_ROLES = [...CLICK_ROLES, 'dialog', 'alertdialog', 'heading', 'status', 'alert', 'region', 'navigation', 'list', 'listitem', 'menu', 'img'];

const HELP = `app-web: drive a real browser/Electron app over CDP.

  launch --url <url> [--port 9333] [--headed]   start a fresh browser this run owns
  attach --cdp <http://127.0.0.1:9222>          use an app someone else started (never killed by cleanup)
  doctor [--expect-url <substring>]             read-only health check; run first and after any surprise
  goto <url>
  aria-click --accessible-name <name> [--role <role>]
  fill --accessible-name <name> --value <text> [--role textbox]
  press <key>                                   e.g. Enter, Meta+KeyK, /
  expect --text <text> | --accessible-name <name> [--role <role>]   wait for an end state, exit 1 if absent
  snapshot [--path <file>]                      ARIA snapshot of the page (YAML)
  screenshot <file> [--full]
  cleanup                                       stop only what launch started; evidence is never touched

Output: one JSON object per command on stdout. Exit 0 ok, 1 check failed, 2 usage/env error.
Env: APP_STATE_DIR (default .verify), APP_TIMEOUT_MS (default 10000), APP_CHROME (browser binary).`;

function out(obj) { process.stdout.write(JSON.stringify(obj) + '\n'); }
function fail(msg, code = 2, extra = {}) { out({ ok: false, error: msg, ...extra }); process.exit(code); }

function parse(argv) {
  const pos = []; const flags = {};
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a.startsWith('--')) {
      const k = a.slice(2);
      const v = argv[i + 1] && !argv[i + 1].startsWith('--') ? argv[++i] : true;
      flags[k] = v;
    } else pos.push(a);
  }
  return { pos, flags };
}

function readState() {
  if (!fs.existsSync(STATE)) fail(`no session at ${STATE}. Run \`launch --url ...\` or \`attach --cdp ...\` first.`);
  return JSON.parse(fs.readFileSync(STATE, 'utf8'));
}

function alive(pid) { try { process.kill(pid, 0); return true; } catch { return false; } }

async function cdpVersion(endpoint) {
  try {
    const r = await fetch(`${endpoint}/json/version`);
    return r.ok ? await r.json() : null;
  } catch { return null; }
}

function browserBinary() {
  const candidates = [
    process.env.APP_CHROME,
    chromium.executablePath(),
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser',
  ].filter(Boolean);
  const found = candidates.find((p) => fs.existsSync(p));
  if (!found) fail('no Chromium found. Set APP_CHROME, or run `npx playwright install chromium`.');
  return found;
}

async function withPage(fn) {
  const st = readState();
  const browser = await chromium.connectOverCDP(st.cdp, { timeout: TIMEOUT });
  try {
    const pages = browser.contexts().flatMap((c) => c.pages()).filter((p) => !p.url().startsWith('devtools://'));
    if (!pages.length) fail('connected, but the app has no open page.');
    const page = pages[pages.length - 1];
    page.setDefaultTimeout(TIMEOUT);
    return await fn(page, st);
  } finally {
    await browser.close().catch(() => {});
  }
}

async function locate(page, name, role, roles = CLICK_ROLES) {
  if (role) return { loc: page.getByRole(role, { name, exact: true }), role };
  const hits = [];
  for (const r of roles) {
    const loc = page.getByRole(r, { name, exact: true });
    const n = await loc.count();
    if (n) hits.push({ loc, role: r, n });
  }
  if (hits.length === 1 && hits[0].n === 1) return hits[0];
  if (!hits.length) fail(`no element with accessible name "${name}". Run \`snapshot\` and copy the exact name.`, 1);
  fail(`accessible name "${name}" is ambiguous. Add --role (candidates: ${hits.map((h) => `${h.role}x${h.n}`).join(', ')}).`, 1);
}

const { pos, flags } = parse(process.argv.slice(2));
const cmd = pos.shift();

switch (cmd) {
  case 'launch': {
    if (!flags.url) fail('launch needs --url');
    if (fs.existsSync(STATE)) {
      const st = JSON.parse(fs.readFileSync(STATE, 'utf8'));
      if (st.owned && alive(st.pid)) fail(`a session this run owns is already up (pid ${st.pid}). Run \`cleanup\` first.`);
    }
    const port = Number(flags.port || 9333);
    if (await cdpVersion(`http://127.0.0.1:${port}`)) fail(`port ${port} already serves CDP and is not ours. Pick another --port.`);
    const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'app-web-profile-'));
    const args = [`--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, '--no-first-run',
      '--no-default-browser-check', '--window-size=1280,800'];
    if (!flags.headed) args.push('--headless=new');
    args.push(flags.url);
    const child = spawn(browserBinary(), args, { detached: true, stdio: 'ignore' });
    child.unref();
    const cdp = `http://127.0.0.1:${port}`;
    let ver = null;
    for (let i = 0; i < 50 && !ver; i++) { await new Promise((r) => setTimeout(r, 200)); ver = await cdpVersion(cdp); }
    if (!ver) { try { process.kill(child.pid); } catch {} fail(`browser did not expose CDP on ${cdp} within 10s.`); }
    fs.mkdirSync(STATE_DIR, { recursive: true });
    fs.writeFileSync(STATE, JSON.stringify({ cdp, pid: child.pid, profile, owned: true, url: flags.url, startedAt: new Date().toISOString() }, null, 2));
    out({ ok: true, cmd, cdp, pid: child.pid, browser: ver.Browser });
    break;
  }
  case 'attach': {
    if (!flags.cdp) fail('attach needs --cdp http://127.0.0.1:<port>');
    const ver = await cdpVersion(flags.cdp);
    if (!ver) fail(`nothing answers CDP at ${flags.cdp}. Start the app with --remote-debugging-port first.`);
    fs.mkdirSync(STATE_DIR, { recursive: true });
    fs.writeFileSync(STATE, JSON.stringify({ cdp: flags.cdp, owned: false, startedAt: new Date().toISOString() }, null, 2));
    out({ ok: true, cmd, cdp: flags.cdp, browser: ver.Browser, owned: false });
    break;
  }
  case 'doctor': {
    const st = readState();
    const ver = await cdpVersion(st.cdp);
    const problems = [];
    if (st.owned && !alive(st.pid)) problems.push(`owned browser pid ${st.pid} is gone`);
    if (!ver) problems.push(`no CDP at ${st.cdp}`);
    let url = null; let title = null;
    if (ver) await withPage(async (page) => { url = page.url(); title = await page.title(); });
    if (flags['expect-url'] && url && !url.includes(flags['expect-url'])) problems.push(`page is ${url}, expected it to contain ${flags['expect-url']}`);
    out({ ok: !problems.length, cmd, cdp: st.cdp, owned: st.owned, pid: st.pid ?? null, browser: ver?.Browser ?? null, url, title, problems });
    process.exit(problems.length ? 1 : 0);
  }
  case 'goto': {
    if (!pos[0]) fail('goto needs a url');
    await withPage(async (page) => { await page.goto(pos[0]); out({ ok: true, cmd, url: page.url() }); });
    break;
  }
  case 'aria-click': {
    const name = flags['accessible-name'];
    if (!name) fail('aria-click needs --accessible-name');
    await withPage(async (page) => {
      const { loc, role } = await locate(page, name, flags.role);
      await loc.click();
      out({ ok: true, cmd, role, name, url: page.url() });
    });
    break;
  }
  case 'fill': {
    const name = flags['accessible-name'];
    if (!name || flags.value === undefined) fail('fill needs --accessible-name and --value');
    await withPage(async (page) => {
      const role = flags.role || 'textbox';
      await page.getByRole(role, { name, exact: true }).fill(String(flags.value));
      out({ ok: true, cmd, role, name });
    });
    break;
  }
  case 'press': {
    if (!pos[0]) fail('press needs a key, e.g. Enter');
    await withPage(async (page) => { await page.keyboard.press(pos[0]); out({ ok: true, cmd, key: pos[0] }); });
    break;
  }
  case 'expect': {
    await withPage(async (page) => {
      let loc; let what;
      if (flags.text) { loc = page.getByText(flags.text, { exact: false }).first(); what = `text "${flags.text}"`; }
      else if (flags['accessible-name']) { loc = (await locate(page, flags['accessible-name'], flags.role, ALL_ROLES)).loc.first(); what = `element "${flags['accessible-name']}"`; }
      else fail('expect needs --text or --accessible-name');
      try { await loc.waitFor({ state: 'visible', timeout: TIMEOUT }); out({ ok: true, cmd, found: what }); }
      catch { out({ ok: false, cmd, error: `${what} not visible after ${TIMEOUT}ms` }); process.exitCode = 1; }
    });
    break;
  }
  case 'snapshot': {
    await withPage(async (page) => {
      const yaml = await page.locator('body').ariaSnapshot();
      if (flags.path) { fs.mkdirSync(path.dirname(flags.path), { recursive: true }); fs.writeFileSync(flags.path, yaml + '\n'); out({ ok: true, cmd, path: flags.path, url: page.url() }); }
      else { out({ ok: true, cmd, url: page.url() }); process.stdout.write(yaml + '\n'); }
    });
    break;
  }
  case 'screenshot': {
    if (!pos[0]) fail('screenshot needs a file path');
    await withPage(async (page) => {
      fs.mkdirSync(path.dirname(pos[0]), { recursive: true });
      await page.screenshot({ path: pos[0], fullPage: Boolean(flags.full) });
      out({ ok: true, cmd, path: pos[0], url: page.url(), title: await page.title() });
    });
    break;
  }
  case 'cleanup': {
    if (!fs.existsSync(STATE)) { out({ ok: true, cmd, note: 'no session' }); break; }
    const st = JSON.parse(fs.readFileSync(STATE, 'utf8'));
    if (st.owned) {
      if (alive(st.pid)) { try { process.kill(-st.pid); } catch { try { process.kill(st.pid); } catch {} } }
      for (let i = 0; i < 25 && alive(st.pid); i++) await new Promise((r) => setTimeout(r, 200));
      if (st.profile?.startsWith(os.tmpdir())) fs.rmSync(st.profile, { recursive: true, force: true });
    }
    fs.rmSync(STATE, { force: true });
    out({ ok: true, cmd, stopped: st.owned ? st.pid : null, left_running: st.owned ? null : st.cdp });
    break;
  }
  case 'help': case undefined: case '--help':
    process.stdout.write(HELP + '\n');
    break;
  default:
    fail(`unknown command "${cmd}". Run \`help\`.`);
}
