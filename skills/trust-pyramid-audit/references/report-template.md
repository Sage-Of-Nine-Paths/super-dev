# Report template: trust pyramid audit

Fill in every section. Back every number with the command that produced it,
in a footnote or in the evidence column. Keep the report to about two screens.
Cut the prose, not the tables.

```markdown
# Trust pyramid audit: <repo> @ <short sha> (<date>)

**Verdict:** <one sentence: the weakest layer and the single highest-leverage next step>
**Automation readiness:** <ready | not yet: layers below 2 are …> ("don't automate a bad loop")

## Scores

| Layer | Score (0–3) | Evidence (path or command → result) |
|---|---|---|
| 1 Codebase (API design, architecture, refactoring) | | |
| 2 Static analysis (lints, types, compilers, tests, CI) | | |
| 3 Verification (runtime, formal, property-based) | | |
| 4 Prose (AGENTS.md, rules, skills, comments) | | |
| 5 Human review | | |

## Baseline numbers

| Metric | This repo | Lauren Tan's team, for reference only (Nov 2026) |
|---|---|---|
| Custom lint rules or eliminated classes | <n> (breakdown: …) | 7 → 167 in Jul–Nov |
| Comment lines, excluding directives | <n> (<per KLOC>) | 65,824 → 1,227 |
| Constraint-like comments | <n> | — |
| Lint/type suppressions | <n> | — |
| Always-on agent prose (bytes) | <n> | kept to judgment calls only |
| Revert rate (90 days) | <x%> (<reverts>/<commits>) | about 0.5% |
| Agent can run the app and capture evidence | yes/no (<command>) | yes (feature map + CLI driver) |

## Knowledge that sits too low on the pyramid

| # | Item (quote or path:line) | Now in | Should be in | Concrete check | Occurrences |
|---|---|---|---|---|---|
| 1 | "never import X from Y" (AGENTS.md:12) | prose | 1/2: boundary lint | no-restricted-imports pattern / import-linter contract | 7 |
| 2 | `// do not remove: flicker workaround` (src/a.ts:40) | comment | 1: fix root cause, then a lint rule against the pattern | ast-grep rule `no-zero-timeout` | 23 |

## Next investments (ranked, at most 10)

| Rank | Layer | Investment | Why now (frequency, evidence) | Effort | Done when |
|---|---|---|---|---|---|
| 1 | | | | S/M/L | <a check that fails on a real past mistake / a command that passes> |

Pair every new rule with "clean up existing occurrences" and "delete the
superseded prose". Use `correction-to-check` to implement each rule.

## Keep as prose (judgment calls nothing can check)

- <claim> (why it cannot be encoded)

## Not checked / limits

- <tools not run, heuristics used, private data unavailable>
```
