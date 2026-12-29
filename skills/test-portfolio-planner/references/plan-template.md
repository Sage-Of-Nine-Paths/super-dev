# Verification plan template

Copy this into the PR description, the task notes, or `verification-plan.md` in a scratch folder (not the repo, unless asked). Keep it short. One row per risk worth checking.

```markdown
## Verification plan: <change name>

**Claims** (what is true after this change, in user-observable terms)
1. <claim>
2. <claim>

**Blast radius checked**: <callers, consumers, wire formats, other processes touched beyond the diff; the one fact the change is safe because of, and how it was proven>

**Existing verification** (from verification_inventory.py, confirmed): <what already runs in CI and covers this area>

| # | Risk (how a claim could be false) | Sev | Technique (chart column) | Exact command | Must fail on (bad variant) | Evidence artifact | Cost |
|---|---|---|---|---|---|---|---|
| R1 | empty cart returns NaN total | H | property-based (pre-prod) | `npx vitest run src/cart/total.prop.test.ts` | revert of `?? 0` guard | test output, failing seed before fix | L |
| R2 | new tests assert implementation | M | mutation (pre-prod) | `npx stryker run --mutate "src/cart/**/*.ts"` | surviving mutants = gap | Stryker HTML report, score | M |
| R3 | checkout button misplaced on mobile | M | UI/UX screenshot diff (pre-prod) | `npx playwright test tests/checkout.spec.ts --project=mobile` | CSS change reverted | diff PNGs | M |
| R4 | payment errors spike after deploy | H | exception tracking + canary (release) | config: `rollout.yaml` analysis on `checkout_error_rate` | — (prod guard; human enables) | config diff, dashboard link | L |

**Deliberately not checked** (and why): <technique: reason; e.g. "formal verification: no concurrency or ordering in this change">

**Token budget**: creation ≈ <x>%, verification ≈ <y>% (aim: verification is the larger share)

**Order of execution**: static analysis → R1 (fail first, then fix) → R2 → R3 → smoke → write prod guards

**Results** (filled after running)
| # | Ran | Failed on bad variant? | Passed on final? | Artifact |
|---|---|---|---|---|
```

## Rules for filling it in

- **Claims come first.** A plan without claims checks whatever is easy, not whatever matters.
- **Every row names its bad variant.** If you can't say what the check would fail on, drop the row or pick another technique.
- **Commands are exact and runnable from the repo root.** No "add some tests".
- **Prod-column rows are marked "human enables".** The agent writes the config, the alert or the flag, plus a pre-prod validation command (`promtool check rules`, `kubectl argo rollouts lint`, a flag-matrix test).
- **"Deliberately not checked" is required.** Naming the techniques you skipped, with a reason, is what makes the plan auditable. It is also how a reviewer spots a missed risk.
- **Results are pasted output, not summaries.** Show the failing-then-passing output, the mutation score, the screenshot paths (pstack prove-it-works: verify against the real artifact, not a proxy).
