---
name: test-portfolio-planner
description: "Plan how to verify a change or project: list its claims and risks, inventory existing checks, pick the cheapest technique that would actually fail on the bad version (unit, property, mutation, fuzz, contract, screenshot, Bombadil, TLA+/Lean, load, canary, flags...), and output a runnable verification plan with exact commands and evidence. Use for 'how should we test this', 'verification plan', 'is this tested enough', 'what tests do we need', 'test strategy', 'can we trust agent PRs here', before merging risky agent work."
---

# Test portfolio planner

Decide which verification is worth the tokens for a given change or project, then produce a plan an agent can execute and a reviewer can audit.

The method comes from Lauren Tan's 2026 AI Engineer talk "All Code Is Slop (Except Mine)":

- **"Verification is the most important step."** Review shifts from reading diffs to reading verification artifacts: videos, screenshots, diagrams and formal results.
- **Spend tokens on verification.** Her slide quotes Cindy Sridharan's Nov 5, 2026 tweet: about 70% of daily tokens go to verifying patches and only about 20–30% to creating them. That figure is Sridharan's claim as shown on Tan's slide. Tan's own words: most of her token usage goes to verification. In a later post she argues that adversarial reviews are mostly a waste of tokens, and that the tokens are better spent on empirical and formal verification.
- **The chart at 12:37** is Sridharan's testing spectrum, redrawn by Tan. It has 42 techniques in four columns: PRE-PRODUCTION, then TESTING IN PRODUCTION split into DEPLOY, RELEASE and POST RELEASE. Tan's point: none of these are new; agents make them cheap enough to write and maintain, so this is "a golden age of software testing and verification". The full catalogue, with what each technique catches, its cost, agent guidance and tools per language, is in [references/catalogue.md](references/catalogue.md).
- **The poteto pyramid.** Prefer the cheap, deterministic layers (codebase design, static analysis) before runtime and formal verification, and use prose and human review last.
- **Formal methods are another layer, "not a silver bullet".** They check the spec, not whether the spec is right, so pair them with an empirical run.

If pstack is installed, these skills slot into the plan: **blast-radius** (step 1), **tdd** (regression rows), **create-verification-skill** (app driver plus feature map for runtime and acceptance rows), **create-formal-verification-skill** and **statechart** (formal rows), and the principles prove-it-works and test-behavior-not-implementation. This skill adds the portfolio decision across all 42 techniques, the risk→technique mapping, and concrete tools for each language.

## Procedure

### 1. State the claims

Write 1–5 claims that must be true after the change, in terms a user or caller can observe ("an empty cart totals 0", "renderer stays under one frame while typing", "a notification is shown on exactly one device"). Then find what the change could break **outside** the diff: callers, wire formats, other processes, persisted data. Use pstack **blast-radius** if it is available. Identify the one fact the change is safe because of.

Check: every claim is falsifiable, so you can describe an observation that would show it false. Every blast-radius item names a file or a contract.

### 2. Turn claims into risks

For each claim, list how it could be false. Use the risk rows in [references/risk-map.md](references/risk-map.md): edge-case values, invalid states, ordering and concurrency, malformed input, contract breaks, real-dependency behaviour, visual and UI-state bugs, intent mismatch, performance and leaks, security, config, migration parity. Rate each risk H/M/L by (user harm × likelihood given this diff). Drop the L×L risks explicitly.

Check: a risk table exists, and every H risk traces to a claim.

### 3. Inventory what already exists

Run `python3 scripts/verification_inventory.py <repo>` (standard library only). It reports, for each chart column, which techniques have a signal in manifests, CI files, file names or source. Confirm the relevant hits: open the CI config and check that the suite actually runs, then run the existing suite for the touched area once to get a baseline.

Check: you know the exact command that runs the existing tests for this area, and its current pass/fail state.

### 4. Pick the cheapest technique that would actually catch each risk

For each H/M risk, walk its row in the risk map from left to right and stop at the first option that passes all four tests:

1. **Would it fail on the bad version?** Name the bad variant: the reverted fix, a mutant, a reordered step, a malformed payload. If it would pass on the bad variant, it is not verification.
2. **Can it run now?** It should run locally or in CI in minutes. Production-column techniques become written config plus a pre-prod validation, marked "human enables".
3. **Does it stay?** Prefer a check that lives in CI or a project-local skill over a one-off look. In Tan's method, every correction becomes a deterministic check.
4. **Is it easier to review than the diff?** A failing-then-passing test, a mutation score, screenshots or a statechart. Tan's bar for artifacts is that they show the work is correct, matches intent, and is easier to review than the code.

Default picks by situation (details and tools per language in the catalogue):

| Situation | Usually worth it | Usually not worth it |
|---|---|---|
| Pure logic change | unit + property-based; mutation on the diff to prove the tests can fail | load, chaos, formal |
| Bug fix | regression test written first and seen failing (pstack **tdd**) | broad new suites |
| Agent wrote the tests | mutation testing on changed files | coverage percentage targets |
| State machine, retries, cross-device or concurrent flow | stateful PBT; TLA+ model plus **statechart** review if a bug would be costly | screenshot diffs alone |
| Parser or decoder of untrusted input | fuzz (time-boxed) plus regression corpus | formal proof |
| UI change | drive the real app and capture screenshots or video; screenshot diff; Bombadil properties for interaction invariants | unit tests of component internals |
| Service boundary or API change | contract test or schema diff; integration with Testcontainers | mocks of the other side |
| Perf-sensitive path | benchmark vs baseline; allocation asserts; perf test on user flows | — |
| Rewrite or migration | differential PBT (old as oracle); tap compare or shadowing if prod traffic matters | rewriting tests to match new internals |
| Risky deploy | feature flag (test both paths), canary metrics, exception tracking tagged by release | — |
| New trust boundary | threat-model table whose mitigations link to tests; Semgrep / dependency audit; ZAP baseline | — |

Check: every H risk has exactly one primary technique and a named bad variant. M risks have one, or a written reason to skip.

### 5. Set the budget

Spend most of the effort on verification rather than generation. Sridharan's 70/30 split on Tan's slide is a reference point, not a quota. Cut work by **removing** low-value rows (an L risk, a duplicate technique, adversarial re-reviews that check nothing executable), not by thinning the checks on H risks. Stop adding techniques when the next one would not catch a risk that no current row catches.

Check: the plan records a rough creation-vs-verification split and the list of techniques deliberately skipped, with reasons.

### 6. Write the plan

Use [references/plan-template.md](references/plan-template.md): claims, blast radius, existing checks, then one row per risk with the technique (and its chart column), the exact command, the bad variant it must fail on, the evidence artifact and the cost. Add "deliberately not checked" and the order of execution (static analysis first, then failing-first tests, then slower suites, then the prod guards).

Check: someone else (or a fresh agent) could execute every row from the plan alone. No row says "add tests".

### 7. Prove each check can fail, then run it

For each row, show the check failing on the bad variant: run the new test before the fix (pstack **tdd**), run mutation testing, revert the fix locally, or feed the known-bad input. Then run it on the final code. For formal rows, show each invariant failing on a broken model before trusting a pass (pstack **create-formal-verification-skill** requires this). Never weaken a property, an invariant or an assertion to get a pass.

Check: the Results table has, for every row, a pasted failing output and a pasted passing output (or, for prod guards, the passing validation command).

### 8. Hand over the evidence

Map each claim to its artifacts: test output, mutation score, screenshots or video, TLC result or statechart, benchmark diff. Attach them to the PR or report. If pstack is installed, use **show-me-your-work** / prove-it-works conventions. Turn any one-off check that would be useful again into a permanent one (a CI job, a lint rule, or a row in the project's verification skill).

Check: a reviewer can accept or reject each claim from the artifacts without reading the code.

## Done when

- Every claim has at least one check that was **seen failing** on a bad variant and passing on the final code.
- Every H risk is covered by the cheapest technique that would catch it, and skipped techniques are listed with reasons.
- Production-side guards (flags, canaries, alerts, runbooks) are written and validated where the change warrants them, and marked for a human to enable.
- The plan, the commands and the artifacts are in the PR or report, and reusable checks run in CI.

## Anti-patterns

- **Coverage as the goal.** Coverage shows what ran, not what was checked. Use mutation testing on the diff to judge test strength.
- **Tests that mirror the implementation.** Agent-written tests often assert what the code does, not what it should do. Judge each one against two edits: break the behaviour (the test must fail) and change the internals (the test must pass).
- **Picking the fashionable technique.** TLA+ for a CSS change or a load test for a pure function wastes tokens. Walk the risk map and stop at the cheapest technique that catches the risk.
- **A check that has never failed.** A check never seen failing hasn't been shown to catch anything. Formal checks especially need a broken variant.
- **Weakening the property to get green.** That is a bug report, not a fix.
- **Planning only the pre-production column.** For deploys, say which flags, canaries and alerts guard the release, even if a human turns them on.
- **Automating a bad loop.** Don't schedule release fuzzing or auto-fix bots until the inner loop (constraints, lint, a verification skill) makes agent PRs good by default. "Improve your loop before automating!"
- **Prose instead of checks.** "Be careful with empty carts" in AGENTS.md is not verification. Write the property.

---
Chart: Cindy Sridharan (@copyconstruct), as redrawn by Lauren Tan at 12:37 of "All Code Is Slop (Except Mine)". Builds on pstack (`blast-radius`, `tdd`, `statechart`, `create-verification-skill`, `create-formal-verification-skill`, `show-me-your-work`, `principle-prove-it-works`, `principle-test-behavior-not-implementation`). Short phrases adapted from pstack by Lauren Tan (MIT), github.com/cursor/plugins/tree/main/pstack.
