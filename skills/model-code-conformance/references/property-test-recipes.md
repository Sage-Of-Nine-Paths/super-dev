# Model-based property test recipes

All recipes use the same shape:

```
model state  M   = transcription of the spec's variables
real system  R   = the code + the harness's view of the environment
for each step: pick an action enabled in M (precondition = enabling condition)
               apply it to R through the real entry point / test seam
               apply it to M by the spec's rule
               assert abs(R) == M  and  every invariant holds on R
on failure:    the library shrinks to a minimal sequence = a bug path in code terms
```

## TypeScript: fast-check (verified)

Files: [../scripts/examples/ts/](../scripts/examples/ts/). It needs Node ≥ 23.6
to run `.ts` directly; otherwise use `npx tsx --test`.

```sh
cd scripts/examples/ts && npm install && npm test && npm run mutants
```

Verified results (fast-check 4.11.1, Node 26):
- Clean: 2/2 pass, 1000 random sequences of up to 40 commands.
- `MUTANT=stale-load`: fails. Shrunk to
  `[YouPressPlay, YouPressStop, LoadSucceeds(#0)]`, the same path TLC finds on
  `PlayerMutant.cfg`. The replayed TLC test also fails.
- `MUTANT=swallow-error`: fails. Shrunk to `[YouPressPlay, LoadFails(#0)]`.

Key API: each action is a class implementing `fc.Command<Model, Real>` with
`check(m)` (the precondition) and `run(m, r)` (apply to both, then assert).
Build the list with `fc.constant(new Cmd())` or `fc.nat(n).map(k => new
Cmd(k))`, then run
`fc.assert(fc.property(fc.commands(cmds, { maxCommands }), c => fc.modelRun(setup, c)))`.
For async code use `fc.asyncModelRun` with `AsyncCommand`. Use
`fc.scheduler()` to let fast-check reorder promise resolutions itself, which
is useful when the model's environment actions are "some promise settles".
Node's strip-types mode rejects TypeScript parameter properties
(`constructor(readonly k: number)`), so declare the field and assign it
explicitly.

## Python: Hypothesis (verified)

Files: [../scripts/examples/py/](../scripts/examples/py/).

```sh
python -m venv .venv && .venv/bin/pip install hypothesis pytest
.venv/bin/python -m pytest -q scripts/examples/py/test_player_conformance.py
MUTANT=stale-load .venv/bin/python -m pytest -q scripts/examples/py/test_player_conformance.py   # must fail
```

Verified results (Hypothesis 6.177.1, Python 3.12):
- Clean: 2 passed. 300 examples × up to 40 steps.
- `stale-load`: fails with steps `you_press_play, you_press_stop,
  load_succeeds(k=0)`.
- `swallow-error`: fails with `you_press_play, load_fails(k=0)`.

Key API: `RuleBasedStateMachine`, with `@rule(...)` per action,
`@precondition(lambda self: ...)` for the enabling condition, and
`@invariant()` for the abstraction relation and rules. Use `Bundle` +
`consumes()` when actions produce and use handles (request ids, sessions).
`TestX = Machine.TestCase` exposes it to pytest. Tune with
`settings(max_examples=..., stateful_step_count=...)`. You need a no-op `done`
rule for terminal states (see mapping-and-records.md).

## Rust: proptest-state-machine (not run here: no Rust toolchain)

```rust
use proptest::prelude::*;
use proptest_state_machine::{prop_state_machine, ReferenceStateMachine, StateMachineTest};

#[derive(Clone, Debug)]
enum Transition { Play, Stop, LoadSucceeds(usize), LoadFails(usize) }

#[derive(Clone, Debug, Default)]
struct Model { playback: Playback, intent_play: bool, pending: Vec<u32>, current: Option<u32>, next_id: u32 }

impl ReferenceStateMachine for Model {
    type State = Model;
    type Transition = Transition;
    fn init_state() -> BoxedStrategy<Model> { Just(Model::default()).boxed() }
    fn transitions(s: &Model) -> BoxedStrategy<Transition> {
        prop_oneof![Just(Transition::Play), Just(Transition::Stop),
                    (0..4usize).prop_map(Transition::LoadSucceeds),
                    (0..4usize).prop_map(Transition::LoadFails)].boxed()
    }
    fn preconditions(s: &Model, t: &Transition) -> bool { /* = TLA+ enabling conditions */ todo!() }
    fn apply(mut s: Model, t: &Transition) -> Model { /* = TLA+ action bodies */ todo!() }
}

struct PlayerTest;
impl StateMachineTest for PlayerTest {
    type SystemUnderTest = (Player, Vec<u32>);   // code + in-flight requests
    type Reference = Model;
    fn init_test(_: &Model) -> Self::SystemUnderTest { (Player::new(), vec![]) }
    fn apply(mut sut: Self::SystemUnderTest, _ref: &Model, t: Transition) -> Self::SystemUnderTest {
        /* drive the real entry point */ sut
    }
    fn check_invariants(sut: &Self::SystemUnderTest, m: &Model) {
        assert_eq!(sut.0.state(), m.playback);     // abstraction relation
        if sut.0.is_playing() { assert!(m.intent_play) } // NoPlayAfterStop on the code
    }
}

prop_state_machine! {
    #[test]
    fn player_conforms(sequential 1..40 => PlayerTest);
}
```

Check trait method names against the installed crate's docs (`cargo doc
--open`). The crate is young, and signatures have changed between minor
versions.

## Go: rapid (not run here)

```go
func TestPlayerConforms(t *testing.T) {
    rapid.Check(t, func(t *rapid.T) {
        p, m := NewPlayer(), newModel()
        t.Repeat(map[string]func(*rapid.T){
            "play": func(t *rapid.T) { if !m.canPlay() { t.Skip() }; p.Play(); m.play() },
            "stop": func(t *rapid.T) { if m.playback == Idle { t.Skip() }; p.Stop(); m.stop() },
            "loadSucceeds": func(t *rapid.T) {
                if len(m.pending) == 0 { t.Skip() }
                id := rapid.SampledFrom(m.sortedPending()).Draw(t, "id")
                p.OnLoaded(id); m.loadSucceeds(id)
            },
            "": func(t *rapid.T) { // runs after every action: abstraction relation + rules
                if p.State() != m.playback { t.Fatalf("code %v, model %v", p.State(), m.playback) }
            },
        })
    })
}
```

## XState / statelyai (TS)

If the model is an XState machine, generate paths with `xstate/graph`
(`getShortestPaths`/`getSimplePaths`) and run each path against the real UI,
asserting the state after each event. If the statelyai/skills plugin is
installed, its `model-based-testing` skill does this with coverage parity and
negative controls, and `verify-in-place` / `inspect-app` compare live runtime
traces with the model (runtime conformance). APIs differ between XState v5 and
v6, so read the installed docs.

## Lean models

Transcribe the Lean `step` function into the test language (or compile it with
Lean's C backend and call it) and run it against the real implementation on
the same random event lists. Compare the proved quantity, e.g.
`anchorOffset`, after every event.
