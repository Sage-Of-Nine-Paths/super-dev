# Risk → cheapest technique that would catch it

Read each row left to right and stop at the first technique that would **fail on the bad version** of this change. Cheaper techniques sit to the left, following the poteto pyramid order (codebase → static analysis → verification). "Eliminate" means changing the code so the bug can't be written, which beats any test.

| Risk in this change | Eliminate first | 1st check | 2nd check (if 1st can't see it) | Heavy option (high stakes only) | Prod-side guard |
|---|---|---|---|---|---|
| Wrong value for some inputs (edge cases, off-by-one, empty, unicode, overflow) | branded or narrowed types, parse at the boundary | unit test with the edge values | property-based test (roundtrip, oracle, invariant) | Lean/Dafny/Kani proof of the invariant | exception tracking |
| Logic correct today, tests too weak to notice tomorrow | — | mutation test on the diff | add or strengthen assertions until mutants die | — | — |
| Invalid state reachable (two booleans out of sync, status-string soup) | model the domain: discriminated union, state machine (pstack model-the-domain) | exhaustive switch plus type check | stateful PBT (`fc.commands`, `RuleBasedStateMachine`) or XState model-based tests | TLA+ model with invariants, drawn with pstack **statechart** | logs/events on transitions |
| Ordering, race, retry or lost-update bug; multi-device or multi-process flow | single owner for the state, idempotent operations | deterministic test with a fake clock and scheduler | stateful PBT with interleavings; Toxiproxy faults | TLA+ / Quint model check (Tan: notifications across devices) | tracing, chaos test in staging |
| Crash on malformed input (parser, decoder, file import, IPC payload) | parse into typed model at the boundary | unit tests with known-bad samples | fuzz test (time-boxed), with crashes kept as regression cases | — | exception tracking |
| Breaking an API, event or IPC contract | shared typed schema in one place | static analysis across both sides (same repo) | contract test (Pact) or schema diff (oasdiff, buf breaking) | — | canary + monitoring |
| Wrong behaviour against real DB, queue or third party | — | integration test with Testcontainers | — | — | monitoring, exception tracking |
| UI regression (layout, theme, visual) | design tokens and component primitives (one way to do it) | screenshot diff (Playwright `toHaveScreenshot`) | agent drives the real app and captures screenshots or video as evidence | pixel-parity loop (pstack visual-parity) | RUM, session replay |
| UI state bug nobody scripted (stuck spinner, lost focus, double submit) | framework API that owns the effect (Dune-style) | component test for the known path | UI property test with Bombadil | TLA+ model of the flow plus **statechart** review | RUM, dynamic exploration on release |
| Feature doesn't do what was asked (intent mismatch) | restate the request in your own words before coding | acceptance check per criterion via the feature map | statechart of the user flow for the human to review next to screenshots (Tan: checks the agent understood your intent) | — | A/B test for outcome claims |
| Performance regression (latency, jank, allocations, bundle size) | `*.hot.*` naming plus allocation lint; budget in build | benchmark vs baseline; size-limit | performance test on user flows (startup, typing, switching) | soak test for leaks | profiling, RUM, monitoring |
| Leak over time (memory, timers, listeners) | lifecycle owned by the framework, with no raw timers | unit test that teardown releases resources | soak test with heap snapshots | — | monitoring (post release) |
| Security: injection, authz bypass, data exposure | parameterised APIs only; authz in one middleware | static analysis / Semgrep rules; dependency audit | penetration scan (ZAP) on a local or staging build; threat model for new boundaries | — | auditing, exception tracking |
| Bad config or infra change | typed config loader | config tests (kubeconform, terraform validate, conftest) | integration test with the real config | — | canary, traffic shaping |
| Rewrite or migration must preserve behaviour | — | differential PBT: new(x) == old(x) | characterization or snapshot tests on real fixtures | tap compare / shadowing on real traffic | teeing, canary |
| Release-level unknown unknowns | — | smoke test of the built artifact | dynamic exploration of the release build against the previous release | — | exception tracking, oncall runbooks |
| Repeated agent mistake class | architecture or API change | lint rule whose message names the fix, proven on a past mistake | — | — | — |

## How to choose inside a row

1. **Would it fail on the bad version?** Name the bad version concretely: the mutant, the reverted fix, the reordered step. If the technique would pass on it, it is not verification.
2. **Can the agent run it now?** Prefer checks that run locally in under a few minutes. Prod-side guards get written as config plus a pre-prod validation, and the plan says that a human enables them.
3. **Does it leave something behind?** Prefer a check that stays in CI or a project-local skill over a one-off look. Tan's rule: every correction becomes a deterministic check you can run again.
4. **Does it make review easier than reading the diff?** Tan's bar for verification artifacts: they prove the work is correct, they show it matches intent, and they are easier to review than the code.
