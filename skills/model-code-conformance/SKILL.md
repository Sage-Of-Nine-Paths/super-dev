---
name: model-code-conformance
description: "Prove the real code matches its state model (TLA+, Lean, XState, or a state table): map model actions to code entry points, replay every counterexample/bug path as a failing test, generate model-based property tests (fast-check fc.commands, Hypothesis RuleBasedStateMachine, proptest-state-machine) that run model and code side by side, mutation-check them, and record the commit the model last matched for drift detection. Use for \"does the code match the model\", \"replay this TLC trace\", \"conformance test\", \"model drift\", after a model check."
---

# Model-code conformance

A model check proves the **model** is right. It says nothing about whether the
code does what the model says. A passing TLA+ check over a model that no longer
matches the code is the dangerous case, because it looks like a proof (pstack's
maintain-formal-verification-skill makes the same point). This skill builds the
bridge: tests that execute the real code against the model, can fail, and say
when they have gone stale.

Where this comes from in Lauren Tan's method:
- pstack `/statechart`'s hand-off rule: **replay each bug path against the
  real code** as a test, one step per action. If the bug does not occur, treat
  the model as wrong until proven otherwise.
- pstack create/maintain-formal-verification-skill: **every property must be
  shown failing on a broken variant**, and **each check records the commit it
  last matched**, so the next agent can see drift.
- "Code is memory" / "every correction becomes a check". A model finding is
  only worth something once it is a deterministic test in the repo that runs
  again on its own.
- The poteto pyramid puts this in the static-analysis/verification layer. It
  runs in CI and is cheap, not a one-off review.

Use it after `state-model-first` or a model check finds something, when adding
a model to existing code, or when code covered by a model changes.

## Steps

### 1. Map model actions to code entry points
Write a coverage table: model action / variable → code entry point
(`file:function`). Mark environment actions (network response, timer, other
device) with the **test seam** that triggers them: a fake fetch that resolves
on demand, fake timers, an injected clock, or a second client instance.
One indivisible step in the model must be one indivisible step in the code. If
the code awaits in the middle of an action, split the model action or flag it.
Format: [references/mapping-and-records.md](references/mapping-and-records.md).
- Check: every action in `Next` (or every transition in the machine) has a
  row, and every row names a function that exists:
  `rg -n "function onLoaded|def on_loaded|fn on_loaded"`.

### 2. Replay every counterexample as a failing test
For each TLC trace or `/statechart` shortest bug path (or Lean failing case),
write one test that performs the steps in order on the real code and asserts
the rule. Name it after the rule: `test("TLC path NoPlayAfterStop: play, stop,
late load result")`.
- If it fails on current code: it is a real bug. Keep the test, and report it
  in the user's words. Don't fix product code unless asked.
- If it passes on current code and the model still says the path is
  reachable: the code is protected by something the model doesn't know about
  (fix the model), or the mapping is wrong (fix the mapping). Never delete
  the test to make the disagreement go away.
- Check: the test runs. Its result (fail = bug, or pass + explanation) is
  written in the hand-off.

### 3. Generate model-based property tests
Transcribe the model into the test language as a small reference
implementation: one command or rule per model action, its precondition equal
to the action's enabling condition. Random sequences then drive **model and
code side by side**. After every step, assert:
- the **abstraction relation**: the code's observable state maps to the
  model's state (`player.state === model.playback`, the same in-flight request
  set), and
- each **invariant on the real code**, not only on the model.

Recipes and working examples:
- TypeScript, fast-check `fc.commands` + `fc.modelRun`:
  [scripts/examples/ts/](scripts/examples/ts/)
- Python, Hypothesis `RuleBasedStateMachine` with `@precondition`, `@rule` and
  `@invariant`: [scripts/examples/py/](scripts/examples/py/)
- Rust `proptest-state-machine`, Go `rapid` (`t.Repeat`), and XState
  `xstate/graph` paths: [references/property-test-recipes.md](references/property-test-recipes.md)

Both examples model [scripts/examples/model/Player.tla](scripts/examples/model/Player.tla).
Use the same bounds as the model config (`MaxLoads = 3`).
- Check: the suite passes on current code (or fails only on the step 2
  findings). It runs at least a few hundred sequences. Every model action
  appears in the commands list.

### 4. Mutation check: break the code, the tests must fail
Make one small break per rule and per guard in the **code**: drop the
staleness check, ignore a failure callback, reorder two writes, remove an
`await`. Keep the mutants as env-gated branches or as patch files
(`mutants/*.patch`), applied one at a time.
- Check: each mutant makes the suite fail (`caught`), and the shrunk
  counterexample reads like the model's bug path. A mutant that survives
  (`MISSED`) means a command, a seam or an assertion is missing. Fix the
  tests, not the mutant. Then confirm the suite is green again with no
  mutant.
  ```sh
  for m in stale-load swallow-error; do MUTANT=$m npm test >/dev/null 2>&1 && echo "MISSED $m" || echo "caught $m"; done
  ```
  For broad coverage, add a mutation tool: StrykerJS (TS), mutmut or cosmic-ray
  (Python), cargo-mutants (Rust).

### 5. Record the sync commit and detect drift
Write a `conformance.txt` beside the model with the sync commit (the commit
where model, mapping and tests last agreed) and every mapped file, the model
files included. Then run [scripts/drift-check.sh](scripts/drift-check.sh):

```sh
sh scripts/drift-check.sh path/to/conformance.txt   # 0 in sync, 1 changed/missing, 2 bad record
```

It lists changed files and the commits that touched them, and flags mapped
files that were renamed or deleted. Run it in CI or a pre-push hook. A change
to a mapped file without a matching model/test update then fails loudly.
- Check: `drift-check.sh` exits 0 right after you record. Move `sync:` forward
  **only** after you have read the diff and confirmed the model still
  describes the code, the conformance suite passes, and the mutants are still
  caught. When drift is found, classify each change (no effect / the model no
  longer describes the code / the promise changed on purpose / the promise may
  be broken), as pstack `/maintain-formal-verification-skill` does. If pstack
  is installed, use it for the model side.

### 6. Hand off
Report:
- the coverage table,
- each replayed path and its verdict (bug or model fix),
- the property suite's command, run count and bounds,
- each mutant and whether it was caught,
- the sync commit,
- what is **not** covered: model actions without a seam, code paths no model
  action reaches, and timing the tests fake.

## Done when

- Every model action maps to a code entry point or a named test seam.
- Every counterexample is a test, and each one is classified as a bug or a
  model fix.
- The model-based property suite runs model and code side by side, asserts the
  abstraction relation and the invariants on the real code, and passes.
- Every mutant is caught.
- `conformance.txt` records the sync commit, and `drift-check.sh` exits 0.

## Anti-patterns

- Asserting only on the model's state. The point is to assert on the
  **code's** state after the same step.
- Writing the reference model by copying the implementation. Transcribe the
  TLA+/spec actions instead. Otherwise both share the bug.
- Picking command arguments the model can't reach (a request id that was never
  issued), or skipping environment events. Most real bugs are late responses.
- "Fixing" a failing replay by weakening the invariant or deleting the test.
- A suite never seen failing. With no caught mutant, it proves nothing.
- Moving the sync commit because the tests are green, without reading the
  diff.
- Faking time so aggressively that the race the model found can't happen in
  the test.

---
Builds on pstack (`statechart`, `create-formal-verification-skill`,
`maintain-formal-verification-skill`) by Lauren Tan (MIT),
github.com/cursor/plugins/tree/main/pstack. Short rules adapted from it are
credited inline.
