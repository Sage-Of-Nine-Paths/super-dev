# Level 3: TLA+ with TLC (and Apalache)

Use TLA+ when the question is "can these events happen in a bad order?":
async results racing user input, several devices or tabs, retries, leases,
distributed sync. Her example is notifications across devices and platforms,
where the model checks "that all states are correctly handled".

## The template

[tla/Player.tla](tla/Player.tla) is a small working spec: a player whose loads
finish asynchronously and can be stale after the user presses stop. Files:

| File | Purpose |
|---|---|
| `tla/Player.tla` | variables, one action per code entry point, two rules (`NoPlayAfterStop`, `NoOrphanSpinner`) with promise/harm comments |
| `tla/Player.cfg` | the real config: `Buggy = FALSE`, every rule as `INVARIANT` |
| `tla/PlayerMutant.cfg` | the same with `Buggy = TRUE`: proves `NoPlayAfterStop` can fail |

Verified with TLC 2.19 (tla2tools v1.7.4) on Java 21:
- `Player.cfg`: exit 0, 43 distinct states, depth 8, no deadlock.
- `PlayerMutant.cfg`: exit 12. `Invariant NoPlayAfterStop is violated`, after
  `YouPressPlay -> YouPressStop -> ALoadSucceeds`.

How to adapt it:
1. One `VARIABLE` per piece of state that changes behavior, including
   environment state (in-flight requests, timers, peer devices).
2. One named action per code entry point, with a `\* code: Foo.bar()` comment.
   Wrap `\E r \in pending : Act(r)` in a named operator. Otherwise TLC labels
   the step `Next`.
3. `Next` is a disjunction of named actions.
4. One `INVARIANT` per promise, with promise and harm comments above it. Never
   weaken one to make it pass.
5. Valid end states need a no-op action (`Done`). Otherwise TLC reports a
   deadlock. Don't turn off deadlock checking unless you mean it.
6. Keep constants tiny (2–3 actors, 2–3 requests). Small scopes find most
   ordering bugs. Add a `CONSTRAINT` if the state space is unbounded.
7. Add a mutant switch (a `Buggy` constant, or a copy of the spec with one
   guard removed) for **each** rule, and confirm each one fails.

## Running TLC

Needs Java 11+. Get the jar from the official release
(https://github.com/tlaplus/tlaplus/releases, file `tla2tools.jar`). Pin the
version you use in the project's verify skill.

```sh
TLA=/path/to/tla2tools.jar
java -XX:+UseParallelGC -cp "$TLA" tlc2.TLC -config Player.cfg       -workers 1 -metadir /tmp/tlc-meta-1 Player.tla; echo "exit=$?"
java -XX:+UseParallelGC -cp "$TLA" tlc2.TLC -config PlayerMutant.cfg -workers 1 -metadir /tmp/tlc-meta-2 Player.tla; echo "exit=$?"
```

- Exit `0` means every rule holds within the bounds. A non-zero exit is a
  violation or error: `12` is an invariant violation, `11` is a deadlock, and
  `150`+ are parse or config errors. Read the message, not only the code.
- `-metadir` avoids the "directory already exists" clash when you run twice in
  the same second, and keeps `states/` out of the repo.
- `-workers 1` keeps traces deterministic. Use `-workers auto` for large models.
- Add `-dump dot,actionlabels,colorize states.dot` to get the state graph.
- With `mise`: `mise use -g java@temurin-21` gives you Java. Some teams also pin
  the jar through mise or a `Makefile` download step.
- The TLA+ VS Code extension ships SANY/TLC, plus an MCP server that exposes
  them to agents.

Reading results:
- A violation prints `State 1 ... State N`, each with the action name. Turn it
  into numbered user-facing steps: "1. you press play 2. you press stop 3. the
  old load finishes → audio plays".
- **If pstack is installed**, run `/statechart Player.tla --config Player.cfg`
  (or have the user run it). It reruns TLC, draws the Mermaid statechart in
  plain words, marks the states that break rules, and gives each shortest bug
  path. Its options change between releases, so take them from its SKILL.md.
- TLC checks only the bounds you gave. Say what the bounds are.

## Apalache (symbolic, bounded)

Apalache checks the same specs with SMT. It suits larger integer or set domains
where TLC's explicit enumeration blows up. It needs type annotations:

```tla
CONSTANTS
    \* @type: Int;
    MaxLoads,
    \* @type: Bool;
    Buggy
VARIABLES
    \* @type: Str;
    playback,
    \* @type: Str;
    intent,
    \* @type: Set(Int);
    pending,
    \* @type: Int;
    current,
    \* @type: Int;
    nextId

\* Apalache: fix constants with an init predicate instead of a cfg
ConstInit == MaxLoads = 3 /\ Buggy = FALSE
```

```sh
apalache-mc check --cinit=ConstInit --inv=NoPlayAfterStop --length=10 Player.tla
```

`--length` bounds the number of steps. A pass means no violation within that
many steps. Install from https://github.com/apalache-mc/apalache/releases
(Java 17+). *Not run while writing this skill; check flags against
`apalache-mc check --help`.*

## Alternatives

- **Quint**: TypeScript-like syntax over the same logic, with a REPL and a
  simulator. It may be easier for teams that don't read TLA+.
- **PlusCal**: algorithm-style code that compiles to TLA+. Good when the
  design is "process A does X then Y".
- **Stately's native checker** (statelyai/skills `stately`): checks safety,
  liveness and deadlock on an XState machine with no TLA+. It is enough for
  single-machine UI flows.
