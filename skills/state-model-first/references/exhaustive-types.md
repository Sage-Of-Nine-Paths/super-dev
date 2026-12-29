# Levels 1–2: exhaustive types and model-based tests

The TypeScript and Python snippets below were type-checked (`tsc --strict`,
`mypy --strict`) and pytest-run. Each one failed as expected when one case was
deleted.

## Level 1: make every (state, event) pair a compile-time decision

### TypeScript: discriminated union + decision table

```ts
type State =
  | { tag: "idle" }
  | { tag: "loading"; requestId: number }
  | { tag: "playing" }
  | { tag: "error"; message: string };
type Event =
  | { type: "PLAY" } | { type: "STOP" }
  | { type: "LOADED"; requestId: number }
  | { type: "FAILED"; requestId: number; message: string };

type Decision = "ignore" | "impossible" | ((s: any, e: any) => State);
// Deleting any cell is a type error: "Property 'FAILED' is missing ..."
const table = {
  idle:    { PLAY: () => ({ tag: "loading", requestId: Date.now() }), STOP: "ignore", LOADED: "ignore", FAILED: "ignore" },
  loading: { PLAY: "ignore", STOP: () => ({ tag: "idle" }),
             LOADED: (s, e) => (e.requestId === s.requestId ? { tag: "playing" } : s), // stale: drop
             FAILED: (s, e) => (e.requestId === s.requestId ? { tag: "error", message: e.message } : s) },
  playing: { PLAY: "ignore", STOP: () => ({ tag: "idle" }), LOADED: "ignore", FAILED: "ignore" },
  error:   { PLAY: () => ({ tag: "loading", requestId: Date.now() }), STOP: () => ({ tag: "idle" }), LOADED: "ignore", FAILED: "ignore" },
} satisfies Record<State["tag"], Record<Event["type"], Decision>>;

export function transition(s: State, e: Event): State {
  const d = table[s.tag][e.type] as Decision;
  if (d === "ignore") return s;
  if (d === "impossible") throw new Error(`impossible: ${s.tag} + ${e.type}`);
  return d(s, e);
}
```

Switch style, for rendering and similar code:
`default: { const unreachable: never = s; return unreachable; }`. Add the
`@typescript-eslint/switch-exhaustiveness-check` lint so a missing case fails
CI. Following her "every correction becomes a check", a missed case found in
review becomes a lint rule, not a comment.

Replace boolean soups (`isLoading`, `hasError`, `isCancelled`) with one `tag`.
Impossible combinations then can't be written at all.

### Python: Enum + table + completeness test + `assert_never`

```python
from enum import Enum, auto
from itertools import product
from typing import Literal, assert_never   # typing_extensions on Python < 3.11

class S(Enum):
    IDLE = auto(); LOADING = auto(); PLAYING = auto(); ERROR = auto()
class E(Enum):
    PLAY = auto(); STOP = auto(); LOADED = auto(); FAILED = auto()

Decision = S | Literal["ignore", "impossible"]
TABLE: dict[tuple[S, E], Decision] = {
    (S.IDLE, E.PLAY): S.LOADING, (S.IDLE, E.STOP): "ignore", ...  # all 16 pairs
}

def test_every_pair_is_decided() -> None:
    missing = [p for p in product(S, E) if p not in TABLE]
    assert not missing, f"UNDECIDED (state, event) pairs: {missing}"

def label(s: S) -> str:
    match s:
        case S.IDLE: return "Stopped"
        case S.LOADING: return "Loading"
        case S.PLAYING: return "Playing"
        case S.ERROR: return "Couldn't play"
        case _: assert_never(s)   # mypy/pyright error if a case is missing
```

Libraries such as `python-statemachine` or `transitions` work too. Keep the
completeness test either way.

### Rust

Match on the pair: `match (state, event) { (State::Idle, Event::Play) => ..., ... }`.
Use **no `_` arm**, so a new variant breaks the build. Enforce that with
`#![deny(clippy::wildcard_enum_match_arm)]`. For lifecycles where a wrong call
should not compile, use typestate (`Player<Idle>` → `Player<Loading>`).

### Go

Go has no exhaustive switch. Use a typed `const` enum plus the
`github.com/nishanths/exhaustive` analyzer (`golangci-lint` linter `exhaustive`)
in CI. A completeness test over a `map[[2]int]Decision` works as in Python.

### Kotlin / Swift
Use `sealed class` / `enum` with a `when` / `switch` and no `else` / `default`.

## Level 2: model-based tests from the model

Use this when there are many paths and you want tests generated from the
model, not written by hand.

- **XState (TS/JS):** write the machine and generate paths with `xstate/graph`
  (`getShortestPaths`, `getSimplePaths`). Each path drives the real UI
  (Playwright/Vitest) and asserts the state after each step. APIs move between
  XState v5 and v6 (`@xstate/graph` merged into `xstate/graph`, `@xstate/test`
  2.x targets v6 beta), so read the installed package docs first. If the
  statelyai/skills plugin is installed, use its `stately` (find implicit
  machines, check them) and `model-based-testing` (parity with negative
  controls) skills instead of hand-rolling this.
- **Any language:** stateful property-based testing drives a small reference
  model and the real code with random event sequences and compares them after
  each step. fast-check `fc.commands` (TS), Hypothesis `RuleBasedStateMachine`
  (Python), `proptest-state-machine` (Rust), `pgregory.net/rapid` with `t.Repeat` (Go).
  Working examples and the full recipe are in the `model-code-conformance`
  skill.

Escalate to level 3 when the tests keep finding ordering bugs, or when the
events come from more than one actor (devices, tabs, services).
