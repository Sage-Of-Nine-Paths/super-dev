---
name: state-model-first
description: "Before building or changing a stateful feature (UI flows, sync, notifications, lifecycles, retries, uploads, media players, auth sessions, wizards), write or extract an explicit state model (states, events, guards, invariants), render it as a Mermaid statechart for review, list every unhandled (state, event) pair, then pick the cheapest check that covers the risk: exhaustive types, XState model-based tests, TLA+, or Lean. Use for \"model this flow\", \"what states can this be in\", \"is every state handled\", \"race condition\", \"stuck spinner\", \"statechart\"."
---

# State model first

Stateful bugs hide in the (state, event) pairs nobody thought about: a load
that finishes after the user pressed stop, a timer that fires while the user
looks away, a second device that marks a notification read mid-sync. Lauren
Tan's talk lists eleven bugs that TLA+ caught in tibo.dog story mode. Most are
this kind: something "ran on behind the loading screen", the auto-pick "picked
while you looked away", a half-typed line "stayed on the splash" after a reset.

This skill makes the state machine explicit before code is written or changed.
The human reviews a picture, not the diff. The agent then chooses how hard to
check it.

Where this comes from in her method:
- **Poteto pyramid.** Rigor goes into the cheap, deterministic layers first
  (codebase, types, static analysis) and only then into verification and
  prose. So the escalation ladder below starts with types, not TLA+.
- **Verification checks intent, not only correctness.** She uses formal models
  and statecharts to confirm that the agent understood what she meant. She
  reviews the statechart *alongside* the screenshots and video from runtime
  verification, because a wrong guess about "what happens next" becomes an
  arrow you can point at.
- **Formal verification is "another layer", "not a silver bullet".** Use TLA+
  for flows that span devices and platforms (her example: notifications), and
  Lean for algorithm properties (her example: a virtualization library proved
  free of flicker and jitter).

## When to use

Use it when a change touches anything with a lifecycle: status fields,
boolean-flag soups (`isLoading && !hasError && wasCancelled`), `useEffect` or
async chains, retries, timeouts, websockets, multi-tab or multi-device sync,
optimistic updates, auth/session refresh, upload/download, players, wizards,
game modes.

Skip it for pure functions with no state, and for one-shot scripts.

## Steps

### 1. Find the machine
Locate where the state lives and every entry point that changes it: handlers,
callbacks, timers, network responses, subscriptions, other devices or tabs.
Model the environment too. In-flight requests, timers and peers are events
that arrive on their own schedule, not only user actions.
- Check: you have a list of `entry point -> file:line`. Every write to the
  state variables you found (`rg -n "state\s*=|setState|status ="` or the
  language equivalent) appears in it.

### 2. Write the state model
Use [references/model-template.md](references/model-template.md). Record:
- **States**, named the way the user sees them ("Loading", "Playing", "Read on
  phone, unread on laptop"), plus any hidden variables that change behavior
  (pending request ids, retry count, which device holds the lease).
- **Events**: user actions *and* environment events (response arrives, timer
  fires, other device writes, connection drops).
- **Guards**: when each event is allowed to change things.
- **Invariants**: each one a promise in one plain sentence, plus the harm if it
  breaks. Example: "Audio plays only if the user's last command was play.
  Harm: sound starts after the user pressed stop."

Extract from code when the code exists. Write from the spec or ticket when it
does not. Mark every guess with `(assumed)`.
- Check: every entry point from step 1 maps to at least one event, and every
  invariant has a promise sentence and a harm sentence.

### 3. Render the statechart for review
Draw a Mermaid `stateDiagram-v2` in the user's words, not variable names. Use
parallel regions (`--`) for independent dimensions, such as playback and
volume. Mark states that break a rule. Keep it to about 20 arrows: merge states
that behave alike, but never merge states that break different rules.
- Check: the Mermaid parses. Paste it into a ```mermaid block, or run
  `npx -y @mermaid-js/mermaid-cli -i chart.mmd -o chart.svg`. Show it to the
  human next to any screenshots or video of the real flow. A human must
  confirm the transitions, or you list the ones still `(assumed)`.

### 4. List unhandled (state, event) pairs
Build the states × events matrix. Mark each cell with one of:
`handled -> Target`, `ignored (by design)`, `impossible (why)`, or
**`UNDECIDED`**. UNDECIDED cells are the questions to ask the human. They are
where the bugs are.
- Check: the matrix has no empty cells. Every UNDECIDED cell is either answered
  by the human or listed in your hand-off as an open question.

### 5. Choose the escalation level
Pick the **lowest** level that covers the risk. Go higher only when a trigger
applies.

| Level | Use when | Tool |
|---|---|---|
| 1. Exhaustive types | Always, as the floor. One actor, no concurrency. | TS discriminated union + `never` check or a `satisfies Record<State, Record<Event, …>>` table. Python `Enum` + `match` + `assert_never`. Rust `enum` + `match` with no `_` arm. Go: `exhaustive` linter. |
| 2. Model-based tests | Many paths. UI flows. You want tests generated from the model. | XState + `xstate/graph` paths, or the statelyai `model-based-testing` skill. fast-check `fc.commands`, Hypothesis `RuleBasedStateMachine`. |
| 3. TLA+ model check | Concurrency: async results racing user input, several actors, devices, tabs or services, retries, leases, distributed state. | TLC (default). Apalache for bigger or symbolic state spaces. |
| 4. Lean proof | An algorithm invariant must hold at every size, where a bound is not enough (no jitter, ordering, no overlap). | Lean 4 (+ lean-lsp-mcp). |

Recipes: [references/exhaustive-types.md](references/exhaustive-types.md)
(levels 1–2), [references/tla.md](references/tla.md) (level 3, with a working
template in [references/tla/](references/tla/)), and
[references/lean.md](references/lean.md) (level 4).
- Check: write one line in the hand-off: "Level N because <trigger>". If the
  machine has async events that can arrive after a user action makes them
  stale, the level is at least 3, or you write down why not.

### 6. Run the chosen check
- **Level 1:** add the union/enum and the exhaustive table. Then delete one
  case and confirm the compiler or type checker fails (`tsc --noEmit`, `mypy`
  or `pyright`, `cargo check`). Restore it.
- **Level 2:** generate or write the model-based tests and run them.
- **Level 3:** write the spec and cfg from the template, then run TLC
  ([references/tla.md](references/tla.md)). **If pstack is installed**, read
  the result with pstack `/statechart`. It renders the Mermaid chart with
  rule-breaking states and the shortest bug paths in plain words. pstack marks
  it user-invoked, so ask the user to run `/statechart`, or follow its
  SKILL.md if your harness lets you. For a repeatable, project-local check,
  use pstack `/create-formal-verification-skill`.
- **Level 4:** write the Lean model and theorem
  ([references/lean.md](references/lean.md)). Audit it for `sorry`, custom
  axioms and `native_decide`.
- Check, for levels 3–4: show every rule failing on a broken variant first (a
  `Buggy`/mutant constant, a dropped guard). A check you have never seen fail
  proves nothing (pstack's create-formal-verification-skill rule). In the
  template, `PlayerMutant.cfg` must make TLC exit non-zero, and `Player.cfg`
  must exit 0.

### 7. Hand off and connect to code
Give the human:
1. the statechart,
2. the matrix with its UNDECIDED cells,
3. the level and why,
4. the check's result, with each counterexample as numbered steps in the
   user's words,
5. what the model leaves out (bounds, events not modeled).

Every model bug path must then be **replayed against the real code** as a
failing test, one step per action (pstack `/statechart` hand-off rule). If the
bug does not reproduce, treat the model as wrong until proven otherwise. Use
the `model-code-conformance` skill for that replay and for keeping the model
and the code in step.
- Check: each bug path has a matching test file name, or a note that says why
  it can't be reproduced yet.

## Done when

- The state model doc, the Mermaid chart and a matrix with no empty cells exist
  in the repo (or the PR description). The human has seen them.
- The escalation level is chosen with a one-line reason, and its check ran:
  green, plus at least one demonstrated failure on a mutant.
- Every invariant is enforced somewhere that runs again on its own: a type, a
  test or a model check. This is her "every correction becomes a check".

## Anti-patterns

- Jumping straight to TLA+ for a single-actor form. Exhaustive types are
  cheaper and live in the codebase (poteto pyramid).
- Naming states after variables (`isLoading=true,err=null`) instead of what the
  user sees. Reviewers can't check intent against that.
- Modeling only user clicks and forgetting late responses, timers, other
  devices and reconnects.
- Weakening an invariant or adding a guard *to the model* so the check passes.
  Findings stay findings.
- A big chart nobody reads. Coarsen it to about 20 arrows. Keep every
  bug-path state.
- Treating a passing model as proof that the code is right. It proves the model
  is right. Conformance is a separate step.
- Leaving UNDECIDED cells to the agent's taste instead of asking.

---
Builds on pstack (`statechart`, `create-formal-verification-skill`) by Lauren
Tan (MIT), github.com/cursor/plugins/tree/main/pstack. Short rules adapted
from it are credited inline.
