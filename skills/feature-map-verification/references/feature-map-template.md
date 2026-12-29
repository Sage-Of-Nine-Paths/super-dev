# Feature map template

The map lives in `<verify-skill>/features/`. One README index, one file per feature, optional `touchmap.tsv`. Write it for an agent that opens one file cold, mid-task. Keep it behavior-level: user paths, stable handles, preconditions, commands, observable proof. Split a file when a section starts needing its own preconditions.

## features/README.md

```markdown
# <App> feature map

The maintained source for verifying what <App> does for a user. Read this index, then open the feature file for the change under test.

## Baseline preconditions

- Launch with `<ctl> launch ...` against a disposable data dir: `<APP>_DATA_DIR=/tmp/<app>-verify-$RUN_ID`.
- Seed: <named fixtures, test users>. Auth: <how a test user signs in, or "none">.
- `<ctl> doctor` reports <expected URL / version / data dir> before the first drive.
- Never drive an instance this run did not start or attach to on purpose.

## Driving conventions

- Prefer <ARIA role + accessible name | data-testid | prompt string | route> over CSS or coordinates.
- Wait for observable end states with `<ctl> expect`, never fixed sleeps.
- Restore seeded data after a mutation. Never delete evidence.

## Proof and skip reporting

- UI proof: ARIA snapshot + screenshot with the app identity visible. CLI proof: command, stdout, stderr, exit code. API proof: request, status, body. Mutation proof: a second, read-only view of the stored value.
- Name every artifact `evidence/<feature-id>/<step>.<ext>` and record the entry point used.
- An unreachable path is reported with the command tried and the unmet precondition, never as verified through another path.

## Full sweep

Walk this index top to bottom for a broad regression, then `journeys.md` (flows that cross features).

## Features

- [<feature>](<feature>.md): <one line: what the user can do>.
- ...

## Entry contract

Each feature file: H1 title, one paragraph of user-visible behavior, then exactly these H2s in order:
`Sub-features`, `How to get to it (user POV)`, `Driving it with <ctl>`, `Gotchas`.
```

## features/<feature>.md

```markdown
# <Feature name>

<One paragraph: what the user can do and see, in their words.>

## Sub-features

- `<feature>-<behavior>`: <one line>.
- `<feature>-empty`: <empty state>.
- `<feature>-error`: <error state>.

## How to get to it (user POV)

- <Toolbar button "X" | keyboard chord | menu path | CLI command | API route>.
- <every other entry point>

## Driving it with <ctl>

Preconditions:

- <state the journey needs that the baseline does not give>.

- **<Action label>.** <What the user does>. Run `<ctl> aria-click --accessible-name "X"`. <Observable result>.
- **<Persistence>.** Reload or reopen. Run `<ctl> goto <url>` then `<ctl> expect --text "<saved value>"`. The value survived.
- **Proof.** Run `<ctl> snapshot --path evidence/<feature>/<step>.aria.yaml` and `<ctl> screenshot evidence/<feature>/<step>.png`.

## Gotchas

- <Traps that waste or invalidate a run: debounce, focus stealing keys, auto-dismissing toasts, default output not machine-readable, state left behind by a previous step.>
```

### Non-UI variants of the Drive section

CLI:

```markdown
- **JSON output.** Run `<ctl> cli -- mytool export --format json sample/`. Exit code 0; stdout parses with `jq .`; `.rows | length` is 42.
```

HTTP API:

```markdown
- **Create.** Run `curl -sS -X POST $BASE/notes -H 'content-type: application/json' -d '{"title":"t"}' -w '\n%{http_code}'`. Last line is 201; body has `.id`.
- **Read back.** Run `curl -sS $BASE/notes/$ID | jq -r .title`. Prints `t`.
```

Background job:

```markdown
- **Trigger.** Run `<ctl> job run nightly-digest --user test@example.test`. Exit 0, prints job id.
- **Side effect.** Run `<ctl> db "select status from digests where user_id = 'test'"`. Prints `sent`.
```

## features/touchmap.tsv (optional, for diff selection)

One `glob<TAB>feature-id` per line; `#` starts a comment. A file may map to several features. Shared code (design system, router, API client) maps to every feature that renders it, or to `sweep` when it should trigger a full sweep.

```text
# glob	feature-id
src/settings/**	settings
src/notes/editor/**	create-note
src/notes/search/**	search
src/ui/**	sweep
server/routes/notes.*	create-note
```

`scripts/select-features.mjs` reads it. A changed file that matches nothing is either a map gap (add a line) or has no user-facing effect (say so in one line in the report).
