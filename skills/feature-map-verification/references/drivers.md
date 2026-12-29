# Driver recipes by surface

Use the repo's existing harness first. These are fallbacks. Every recipe gives: launch, one action, one observed result, one evidence capture, cleanup. Wrap whichever you pick in the control CLI so the verify skill shows commands, not code.

## Web app

**Node (reference driver).** `scripts/app-web.mjs` launches Chrome with `--remote-debugging-port`, writes `.verify/session.json`, and every later subcommand reconnects with `chromium.connectOverCDP`. That lets an agent drive step by step across separate shell calls.

**Python (same idea).**

```python
# pip install playwright   (browsers: `playwright install chromium`, or use system Chrome via channel="chrome")
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    browser = p.chromium.connect_over_cdp("http://127.0.0.1:9333")   # or p.chromium.launch(channel="chrome")
    page = browser.contexts[0].pages[-1]
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("dialog", name="Settings dialog").wait_for()
    open("evidence/settings/open.aria.yaml", "w").write(page.locator("body").aria_snapshot())
    page.screenshot(path="evidence/settings/open.png")
```

**Video.** A CDP-attached session cannot record video after the fact. For a recording, run the journey in one process with a fresh context: Node `browser.newContext({ recordVideo: { dir: 'evidence/<feature>/' } })` (Python `record_video_dir=`); the file is written when the context closes. With Playwright Test, `use: { video: 'on', trace: 'on' }` gives a video plus a trace (`npx playwright show-trace`).

**Go / Rust.** `chromedp` (Go) and `chromiumoxide` (Rust) speak CDP directly; keep the same subcommand surface.

## Electron app

Two options:

1. **Attach over CDP.** Start the dev build with `electron . --remote-debugging-port=9223` (or `app.commandLine.appendSwitch('remote-debugging-port', '9223')` behind a dev flag). Then `node app-web.mjs attach --cdp http://127.0.0.1:9223`. Cleanup will not kill it, so the verify skill's Cleanup must stop the dev build by the PID it recorded.
2. **Launch from Playwright.**

```js
import { _electron as electron } from 'playwright';
const app = await electron.launch({ args: ['.'], env: { ...process.env, APP_DATA_DIR: tmp }, recordVideo: { dir: 'evidence/x/' } });
const win = await app.firstWindow();
await win.getByRole('button', { name: 'Settings', exact: true }).click();
await win.screenshot({ path: 'evidence/settings/open.png' });
await app.close();
```

Per-run isolation: derive the CDP port and user-data-dir from the checkout or run id, so parallel agents and the human's own session never share state. Her published (fictionalized) verification-skill example makes this a `--checkout` flag on every command.

## CLI / TUI

Drive through a pseudo-terminal so prompts, colors, and line editing behave as for a user.

```python
# pip install pexpect
import pexpect
child = pexpect.spawn("mytool init", encoding="utf-8", timeout=10, dimensions=(40, 120))
child.logfile_read = open("evidence/init/transcript.txt", "w")
child.expect("Project name:")
child.sendline("demo")
child.expect(pexpect.EOF)
child.close()
assert child.exitstatus == 0
```

```js
// npm i node-pty
import fs from 'node:fs';
import pty from 'node-pty';
const p = pty.spawn('mytool', ['init'], { cols: 120, rows: 40, env: process.env });
let out = ''; p.onData((d) => { out += d; if (out.includes('Project name:')) p.write('demo\r'); });
p.onExit(({ exitCode }) => { fs.writeFileSync('evidence/init/transcript.txt', out); process.exit(exitCode); });
```

Shell-only option for full-screen TUIs: `tmux new-session -d -s v1 -x 120 -y 40 'mytool'`, `tmux send-keys -t v1 'q' Enter`, `tmux capture-pane -p -t v1 > evidence/x/screen.txt`, `tmux kill-session -t v1`. Recording: `asciinema rec -c 'mytool init' evidence/init/run.cast`. Go: `github.com/Netflix/go-expect`. Rust: `rexpect`.

Prefer `--json` output for assertions. Evidence is always command + stdout + stderr + exit code.

## HTTP API

```bash
BASE=http://127.0.0.1:8080
curl -sS -o evidence/notes/create.json -w '%{http_code}\n' -X POST "$BASE/notes" \
  -H 'content-type: application/json' -d '{"title":"t"}'        # expect 201
ID=$(jq -r .id evidence/notes/create.json)
curl -sS "$BASE/notes/$ID" | tee evidence/notes/readback.json | jq -e '.title == "t"'
```

httpie: `http POST :8080/notes title=t`. For a checked-in suite, `hurl --test probes/*.hurl` (plain-text request + asserts). For property-style fuzzing of an OpenAPI schema, Schemathesis (`st run openapi.yaml --url $BASE`). Python: `httpx` in a pytest file. Verify side effects through a second read (GET, DB query), not the create response alone.

## Mobile

- iOS simulator: `xcrun simctl boot <device>`, `xcrun simctl install booted App.app`, `xcrun simctl launch booted <bundle-id>`, `xcrun simctl io booted screenshot evidence/x.png`, `xcrun simctl io booted recordVideo evidence/x.mp4` (Ctrl-C to stop). Tap by accessibility id with XCUITest or Maestro.
- Android emulator: `adb install app.apk`, `adb shell am start -n <pkg>/<activity>`, `adb exec-out screencap -p > evidence/x.png`, `adb shell screenrecord /sdcard/x.mp4` then `adb pull`. UI tree: `adb shell uiautomator dump`.
- Cross-platform flows: Maestro YAML (`tapOn: "Settings"`, `assertVisible: "Dark mode"`), `maestro test flows/settings.yaml`.

## Background jobs, workers, cron

1. Launch the worker against a disposable queue/DB.
2. Trigger through the real entry point: the CLI or management command the scheduler calls (`python manage.py send_digest`, `celery -A app call tasks.digest`, `node scripts/run-job.mjs digest`), or enqueue through the public API.
3. Wait on the side effect, not a sleep: poll the row, file, or outbound message (a local SMTP catcher such as Mailpit, a fake webhook receiver).
4. Evidence: trigger output, worker log slice for the job id, and the read-back of the side effect.

## Doctor checks that catch most wasted runs

- The process is the one this run started (PID file), and the port is owned by it.
- The build is current: version/commit endpoint, bundle hash, or binary mtime newer than the last source change.
- Seed data and test user are present.
- For attached sessions: the page URL or window title is the app you expect, not the user's other tab.
