---
name: feature-map-verification
description: "Make the agent verify its own work in the REAL running app: build a user-POV feature map (what exists, how users reach it, what proves it works), generate a project-local verify-<app> skill with a small control CLI (Launch, Doctor, Drive, Evidence, Cleanup), pick the features a diff touches, drive them, capture evidence. Web, Electron, CLI, HTTP API, mobile, jobs. Use for 'verify it in the app', 'make a verification skill', 'feature map', 'prove this works', 'drive the app', or before claiming a UI/CLI/API change is done."
---

# Feature-map verification

Lauren Tan's runtime-verification layer, generalized. In her "poteto pyramid" (codebase, static analysis, **verification**, prose, human review), this is the layer that moves you from the low-trust loop (agent writes, human checks) to the high-trust loop (agent writes **and verifies itself**). Two parts, from her 2026 AI Engineer talk:

- **Feature map**: a site map of every feature from the user's point of view: what features exist, how users reach each one, what proves it works. It is also shared vocabulary, so "the thingy in the left sidebar" resolves to a named feature. She calls it materialized memory.
- **Control CLI inside the skill**: e.g. `app aria-click --accessible-name "Settings"`, `app snapshot`, `app screenshot proof.png`. The agent stops rediscovering how to drive the app, spends fewer tokens, and the driver itself is testable.

Reviewers then check evidence (screenshots, snapshots, video, transcripts) instead of reading code. Pair with `evidence-first-pr` to package that evidence.

**If pstack is installed:** use `/create-verification-skill` for step 3 and `/maintain-verification-skill` for step 7. This skill adds what they leave implicit: per-surface driver recipes for non-browser apps, a working reference driver, Python/Go/Rust variants, and diff-to-feature selection.

## When to use

- A change touches user-visible behavior and "tests pass" is the only proof so far.
- The repo has no scripted way to launch and drive the app.
- The user says "verify in the app", "show me it works", "feature map", "control skill", "repro this".
- Before opening a PR for UI, CLI, API, or job behavior.

## Files this skill produces in the target repo

```text
<skills-dir>/verify-<app>/          # .claude/skills, .cursor/skills, .agents/skills: match the repo
  SKILL.md                          # Launch, Doctor, Drive, Evidence, Cleanup, Helpers
  scripts/<app>-ctl.*               # the control CLI (start from scripts/app-web.mjs here)
  features/README.md                # index, baseline preconditions, conventions
  features/<feature>.md             # one per feature, four fixed H2s
  features/touchmap.tsv             # optional: source glob -> feature id, for diff selection
```

Templates: [references/feature-map-template.md](references/feature-map-template.md), [references/verify-skill-template.md](references/verify-skill-template.md). Per-surface driver recipes: [references/drivers.md](references/drivers.md).

## Procedure

### 1. Find the surface and how it runs

Read the repo, not the user. Answer: what does a user touch (web UI, Electron, CLI/TUI, HTTP API, mobile, background job; pick the primary, note the rest)? What is the documented dev command (package.json scripts, Makefile, pyproject, README)? What ports, env vars, seed data, test users? Which harness already exists (Playwright/Cypress specs, pytest fixtures, expect scripts, Postman collections)? Can two instances run side by side?

Check: you can start the app from a clean checkout with one command and see a ready signal (log line, HTTP 200 on a health route, prompt). If not, fix or report that first; a verify skill written on a broken base teaches wrong steps.

### 2. Pick the driver for that surface

| Surface | Driver | Handles to prefer |
|---|---|---|
| Web | Playwright over CDP (`scripts/app-web.mjs`), or Python `playwright` | ARIA role + accessible name, `data-testid` |
| Electron | Launch with `--remote-debugging-port`, then `app-web.mjs attach --cdp`; or Playwright `_electron.launch` | same as web |
| CLI / TUI | expect-style PTY harness (`pexpect`, `node-pty`, `tmux send-keys` + `capture-pane`) | prompt strings, exit codes, `--json` output |
| HTTP API | scripted `curl`/`httpie`/`hurl` probes, assertions with `jq` | routes, status codes, response fields |
| Mobile | `xcrun simctl` / Maestro / `adb` + UIAutomator | accessibility identifiers |
| Background job | trigger the real entry point, then read the side effect (row, file, message) | job id, queue name, DB query |

Recipes for each, in TS/JS and Python: [references/drivers.md](references/drivers.md). Check: one manual drive of the primary surface works with the chosen driver (one click or one command, one observed result).

### 3. Build the control CLI

Wrap the driver in a small CLI the verify skill calls. Her traits for an agent-friendly CLI (pstack guide ch.06): a few composable commands that do real work, `--dry-run` on anything destructive, subcommands for progressive disclosure, error messages that say what to do instead, rich `--help`, JSON output.

For web or Electron, copy [scripts/app-web.mjs](scripts/app-web.mjs) into the verify skill and extend it. Commands: `launch`, `attach`, `doctor`, `goto`, `aria-click`, `fill`, `press`, `expect`, `snapshot`, `screenshot`, `cleanup`. It needs `playwright` installed in the project (`npm i -D playwright`) and uses Playwright's Chromium, system Chrome, or `APP_CHROME`.

```bash
node app-web.mjs launch --url http://127.0.0.1:3000/
node app-web.mjs doctor --expect-url 127.0.0.1:3000
node app-web.mjs aria-click --accessible-name "Settings"
node app-web.mjs expect --accessible-name "Settings dialog"
node app-web.mjs snapshot --path evidence/settings/open.aria.yaml
node app-web.mjs screenshot evidence/settings/open.png
node app-web.mjs cleanup        # stops only what launch started; evidence stays
```

Check: `<ctl> --help` prints every command, and an unknown name produces an error that says what to run next (the reference driver says "Run `snapshot` and copy the exact name").

### 4. Seed the feature map

Write `features/README.md` and one file per user-facing feature, starting with the top 3-5 (from routes, commands, menus, docs). Use the four H2s in order: `Sub-features`, `How to get to it (user POV)`, `Driving it with <ctl>`, `Gotchas`. Each drive step pairs a user action, the exact command, and the observable result. Keep implementation details out; name only user paths, stable handles, required state, commands, and proof.

If you want diff selection (step 6), add `features/touchmap.tsv` (one `glob<TAB>feature-id` per line). It is the only place source paths appear.

Check: every feature file has exactly the four H2s (`grep -c '^## ' features/*.md` reports 4 per file), and every feature is linked from the README.

### 5. Write the verify-<app> skill and prove it once

Fill [references/verify-skill-template.md](references/verify-skill-template.md): **Launch** (exact command, ready signal, reaches a usable state from an empty data dir), **Doctor** (one read-only "is this instance worth driving?" check), **Drive** (real handles from this repo), **Evidence** (what to capture, where it lands), **Cleanup** (kill only what you started; never delete evidence), **Helpers** (every script executable, invocation shown).

Then run it end to end: launch, doctor, drive ONE mapped feature, capture evidence, cleanup.

Check: after cleanup, the evidence files still exist at the named path, no process the run started is alive (`pgrep -f <profile-or-port>` is empty), and the port is free. A skill that was never executed is a draft.

### 6. Verify a change: select the touched features and drive them

1. Run `node scripts/select-features.mjs --map <verify-skill>/features/touchmap.tsv --base origin/main`. It prints the features hit and the changed files that map to nothing (exit 1 if any). For each unmapped file, either add a touchmap line or write one line saying why it has no user-facing effect. No touchmap? Read the diff and pick features by name from the README index.
2. Run Doctor. Drive **every** entry point the selected feature files list, plus the success, cancel, error, empty, and persistence paths the change can affect. A proof through one convenient entry point is incomplete when the map lists others.
3. Capture the action and the resulting state, and a side effect where there is one (row written, file saved, request sent, reload round-trip).
4. If a path cannot be reached, report it as unreachable with the command tried and the unmet precondition (auth, OS, entitlement). Never report it as verified through a different path.

Check: every selected feature has an evidence file named `evidence/<feature-id>/<step>.<ext>`, and the run's report lists each feature as verified, failed, or unreachable.

### 7. Keep the map honest

The map rots as soon as the app changes. She runs maintenance at least daily, ideally from a scheduled automation. Each pass: fix index drift (missing, dead, duplicate entries), read each feature's source in parallel for drift, then one live pass driving every feature. Triage each finding: wrong description means doc drift (fix the map), working behavior the CLI cannot drive means a harness gap (fix the CLI), broken behavior means a product bug (report it; never edit the map to hide it). Only edit the verify skill's own directory during maintenance.

Check: the pass ends in exactly one outcome: `clean`, `changed` (one PR of proven map/harness fixes), or `blocked` (with the blocker named).

## Done when

- `verify-<app>/SKILL.md` exists with Launch, Doctor, Drive, Evidence, Cleanup, Helpers, and frontmatter, and it was executed once end to end.
- The feature map indexes at least the top features, each with the four H2s and an observable proof.
- For the current change: every touched feature was driven through every listed entry point, the evidence survived cleanup, and unreachable paths are named with their reasons.

## Anti-patterns

- "Look, it opens" screenshots. Proof shows the trigger and the stable end state.
- Calling internal setters, test-only endpoints, or `eval` of app internals as the primary proof. Use `eval` only to read state after the user path ran.
- Coordinates and CSS classes as handles when an ARIA name, test id, or prompt string exists.
- Fixed sleeps. Wait for an observable end state (`expect`).
- Driving the user's own running instance, or killing processes by name. Kill what you started.
- Weakening a journey so it passes. A missing precondition becomes a failure plus a `Gotchas` line.
- Writing a wiki for humans instead of a map an agent can open one file at a time.
- Building outer-loop automation on top before this loop is trusted ("don't automate a bad loop").

---
Adapted from pstack by Lauren Tan (MIT), github.com/cursor/plugins/tree/main/pstack (create-verification-skill, maintain-verification-skill, guide ch.06).
