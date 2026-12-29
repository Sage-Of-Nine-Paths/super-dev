# verify-<app> skill template

Fill every section from what you found in the repo. No placeholder may survive. Put it where the repo's harness reads skills (`.claude/skills/`, `.cursor/skills/`, `.agents/skills/`); if several harnesses are used, put it in one and symlink.

```markdown
---
name: verify-<app>
description: "Launch and drive <App> (<surface: web UI at :3000 | Electron | CLI | API>) the way a user does and capture proof. Use to verify a change in the real app, reproduce a bug, or take screenshots/snapshots as evidence."
---

# Verify <App>

`<ctl> --help` lists every command. Feature recipes live in `features/` (start at `features/README.md`).

## Launch

    <exact command, e.g. APP_DATA_DIR=$(mktemp -d) npm run dev -- --port 4173 &>.verify/server.log &>
    <ctl> launch --url http://127.0.0.1:4173/

Ready when: <log line "ready in" | `curl -fsS :4173/healthz` returns 200 AND seed data is loaded>. Ready means usable, not just a process that answers.
Short-lived CLI: build once (`<cmd>`), then start each drive in its own PTY/tmux session.
Parallel runs: <how ports/data dirs are derived per run, or "one instance only; refuse to double-drive">.

## Doctor

    <ctl> doctor --expect-url 127.0.0.1:4173

Healthy when: process is the one this run started, port owned by us, build matches HEAD (<how to check: version endpoint, bundle hash, `git rev-parse HEAD` in /version>), test user signed in. Run first, after any failed drive, and whenever something looks off.

## Drive

- Handles: <ARIA names | data-testid | prompt strings | routes> found in <where>.
- Waiting: `<ctl> expect ...` on an end state; no sleeps.
- Keyboard paths: `<ctl> press "<chord>"`.
- Manual only: <native file dialogs, OS menus, system-browser OAuth> unless the CLI supports them.

## Evidence

- Location: `evidence/<feature-id>/<step>.<ext>` (gitignored; attach to the PR, do not commit unless asked).
- UI: `<ctl> snapshot --path ...` + `<ctl> screenshot ...`. CLI: transcript with command, stdout, stderr, exit code. API: request + status + body. Mutation: read the value back through a second view.
- Proof standard: real user path; action and resulting state; side effects checked; mocks only where production already has a boundary. If a dry-run mode is used, observe what it really skips.

## Cleanup

    <ctl> cleanup
    <kill the dev server by the PID file this run wrote, e.g. kill $(cat .verify/server.pid)>

Never kill by process name. Remove scratch data dirs. Never remove `evidence/`.

## Helpers

- `scripts/<app>-ctl.mjs` (executable): `node <skill-dir>/scripts/<app>-ctl.mjs <command> [...]`.
- `features/touchmap.tsv`: `node <path>/select-features.mjs --map features/touchmap.tsv --base origin/main`.
```

## Proving the generated skill

Run Launch, Doctor, one feature's Drive, Evidence, Cleanup, then:

```bash
ls evidence/<feature-id>/              # files still there
pgrep -fl "<profile dir or port>" || echo clean
lsof -i :<port> || echo port free
```

If you proved it in a stand-in (local stack instead of a cloud VM, container instead of a fresh machine), list every setup step the stand-in did that the real target will not. Those stay unverified.
