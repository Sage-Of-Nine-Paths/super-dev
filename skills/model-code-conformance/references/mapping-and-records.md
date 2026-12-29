# Mapping and records

## Coverage table (put it in the project's verify skill or beside the model)

| Model part | Kind | Code entry point / test seam | Notes |
|---|---|---|---|
| `YouPressPlay` | user | `Player.play()` src/player.ts | returns the request id the model calls `nextId` |
| `YouPressStop` | user | `Player.stop()` | does **not** abort the fetch (model keeps `pending`) |
| `YouPressPause` / `YouPressResume` | user | `Player.pause()` / `resume()` | |
| `ALoadSucceeds` | environment | fake fetch: `resolve(id)` → `Player.onLoaded(id)` | any in-flight id, not only the latest |
| `ALoadFails` | environment | fake fetch: `reject(id)` → `Player.onFailed(id)` | |
| `playback` | variable | `Player.state` | abstraction: identity |
| `pending` | variable | the test harness's set of unresolved fake requests | environment state |
| `intent` | variable | harness records the last user command | not stored by the code |
| `current` | variable | `Player.current` (private) | not compared, only used for guards |

Rules:
- **Atomicity.** One model action is one run-to-completion step in the code.
  If the code `await`s inside a handler, other events can interleave there:
  split the model action in two, or justify why not.
- **Abstraction relation.** Write it as a function `abs(code) -> model view`
  and compare only what the user can observe or what the rules need.
  Comparing private fields couples the test to the implementation.
- **Environment seams.** Each environment action needs a way to trigger it on
  demand in tests: a deferred-promise fake fetch, fake timers
  (`vi.useFakeTimers`, `freezegun`/`time-machine`, `tokio::time::pause`), or a
  second in-process client for multi-device models. When no seam exists, list
  it as "not covered". Adding the seam is usually the most valuable product
  change this skill recommends.

## Choosing command arguments

The model's existential choices (`\E r \in pending`) become generated indexes
into the model's current set (`fc.nat()`, or `st.integers()` then `k %
len(pending)`, with sorted order for determinism), or Hypothesis `Bundle`s.
Never generate a raw id the model can't produce.

## Terminal states

TLC needs a `Done` action for valid end states, or it reports a deadlock.
Hypothesis similarly stops with "no available rule had a True precondition"
when no rule is enabled. Mirror `Done` as a no-op rule with the same enabling
condition. fast-check skips commands whose `check` is false, so it needs
nothing.

## `conformance.txt` (read by scripts/drift-check.sh)

```text
# Player conformance record
sync: 3ef83d3
files:
  src/player.ts
  src/net/fetch-audio.ts
  model/Player.tla
  model/Player.cfg
  test/player.conformance.test.ts
```

- `sync:` is the commit where model, mapping and conformance suite were last
  confirmed to agree. Use a full or short SHA.
- `files:` lists every mapped code file plus the model and the suite, one per
  line. `#` comments and blank lines are ignored. Paths are relative to the
  repo root (run the script from the root). Paths must not contain spaces.
- The script exits 0 if nothing listed has changed since `sync`. It exits 1 if
  something changed, or if a listed file is missing (renamed or deleted:
  follow the code to its new home and update the record). It exits 2 for a bad
  record or an unknown commit.
- Tested on a scratch repo for these cases: in sync; an unrelated file
  changed; a mapped file changed; a mapped file renamed.

CI snippet:

```yaml
- run: sh .agents/skills/<verify-skill>/drift-check.sh model/conformance.txt
```

A change that touches mapped files must either update `sync:` (after
re-checking) or fail this step. The project's own verify skill says who may
move it.
