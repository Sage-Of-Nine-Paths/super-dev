---
name: trust-pyramid-audit
description: Audit a repository against Lauren Tan's "poteto pyramid" (codebase design → static analysis → verification → prose → human review). Inventories each layer with real commands, scores it, finds rules stuck in AGENTS.md or comments that could be lints or types, and writes a prioritized "next investments" report. Use when asked "how agent-ready is this repo?", "audit our guardrails", "why do agents keep making the same mistakes here?", "what should we invest in so agents can merge their own PRs?", or before setting up agent automation.
---

# Trust pyramid audit

Answer one question for a repository: **where should the next hour of
guardrail work go so agents can be trusted more?**

Lauren Tan's answer (AI Engineer 2026, "All Code Is Slop (Except Mine)") is to
invest by layer, cheapest and most deterministic first. She calls this the
**poteto pyramid**. It is drawn inverted, widest and cheapest on top, with cost
rising toward the tip:

| # | Layer | Contents | Deterministic? |
|---|---|---|---|
| 1 | Codebase | API design, architecture, refactoring, directory boundaries | yes |
| 2 | Static analysis | lints, types, compilers, tests, CI | yes |
| 3 | Verification | runtime (drive the real app, collect evidence), formal (TLA+, Lean), property-based | mostly |
| 4 | Prose | rules, skills, AGENTS.md, comments | no |
| 5 | Human review | reading diffs | no, and the most expensive |

Two ideas drive the audit:

- **"Code is memory."** The codebase is the agent's biggest input, and agents
  copy whatever they find, workarounds included. Knowledge that lives in layer
  1 or 2 teaches every future run. Knowledge in layer 4 is a request that
  nothing enforces.
- **"Don't automate a bad loop."** Recommend outer-loop automation (bots,
  automerge, triggers) only after layers 1 to 3 hold.

If pstack is installed, `/no-prose` (prose ablation), `/no-comments` (comment
removal) and `/correct` (mining repeated mistakes) do deeper single-layer
work. This skill is the cross-layer survey that tells you which of them to run
first, and it works without them.

## Inputs

- Repo root (default `.`). An optional focus such as a subdirectory or "frontend only".
- Read-only. The audit changes nothing. Its output is the report.

## Steps

### 1. Detect the stack
List languages, package managers, monorepo tooling, and CI system. Use the
detection commands in [references/layer-checklist.md](references/layer-checklist.md#0-stack-detection).
**Check:** you can name each language's linter, type checker and test runner, or record "none".

### 2. Take baseline numbers
Run `python3 <skill-dir>/scripts/pyramid_counts.py <root> --json` (stdlib only;
add `--top 20` for more files). It reports comment lines per language (excluding tool directives),
"constraint-like" comments (`do not remove`, `workaround`, `hack`, `never`, TODO),
the most-commented files, and a heuristic count of custom lint rules (ESLint
local rules and restriction messages, ast-grep, Semgrep, ruff banned-api,
import-linter, dependency-cruiser, golangci forbidigo, clippy disallowed, Python
AST checkers, Go analyzers).
**Check:** the JSON prints and `code_files_by_ext` matches the languages from step 1. If a rule count looks wrong, open the configs and correct it by hand in the report.

### 3. Inventory layer 1: codebase
Use the checklist's layer 1 commands to look for:
- Named boundary directories (e.g. `electron-main/`, `electron-renderer/`, `shared/`, `server/`, `client/`, `internal/`) and whether a tool enforces them.
- Two or more ways to do one job (two HTTP clients, two state libraries, old and new API side by side). Agents copy the nearest example.
- Nuanced APIs used directly in product code instead of behind a wrapper. Her example is React `useEffect`, banned outside framework code.
- Workaround density, taken from step 2's constraint-like comments.
**Check:** each finding cites a path or a command output.

### 4. Inventory layer 2: static analysis
Find linter configs and how strict they are, type-checker strictness
(`strict`, `noUncheckedIndexedAccess`, mypy/pyright strict), the custom rule
count, test suites and their size, pre-commit hooks, and whether CI **blocks**
on lint, type check and tests. A job with `continue-on-error`, `|| true`, or
warnings-only does not block.
**Check:** for each check, record "exists / runs in CI / blocks merge" as three separate facts.

### 5. Inventory layer 3: verification
Look for e2e or runtime harnesses (Playwright, Cypress, CDP scripts, app
drivers or CLIs), a **feature map** (a list of user-facing features, how to
reach each one, and what proves it works), verification skills (`verify-*`,
`.claude/skills`, `.cursor/skills`, `.agents/skills`), property-based tests
(fast-check, Hypothesis, proptest, Bombadil), formal specs (`*.tla`, `*.lean`),
statecharts, fuzzing, visual regression, and perf budgets.
**Check:** say whether an agent could run the real app and capture evidence (a screenshot, video or log) without help. Answer yes or no and give the command.

### 6. Inventory layer 4: prose
List every agent-facing text file (`AGENTS.md`, `CLAUDE.md`, `.cursor/rules/**`,
skills, `CONTRIBUTING.md`) with byte and line counts. Sample up to 30 imperative
claims ("always", "never", "don't", "must", "prefer") and sort each into one of
three classes. **Restates code** means delete it. **Mechanically enforceable**
means move it down to layer 1 or 2. **Judgment call** means keep it.
**Check:** every sampled claim has exactly one class, and every enforceable claim has a proposed check type.

### 7. Inventory layer 5: human review
Collect CODEOWNERS, required approvals, the PR volume and **revert rate** over
the last 90 days (see the git commands in the checklist), and recurring review
comments if `gh` is available.
**Check:** the revert rate is a number with its window, or "unavailable" with the reason.

### 8. Score each layer
Score each layer from 0 to 3 with the rubric in
[references/layer-checklist.md](references/layer-checklist.md#scoring-rubric).
Score what is enforced, not what is configured.
**Check:** each score has at least one piece of evidence next to it.

### 9. Find knowledge that sits too low on the pyramid
For each enforceable prose claim (step 6), each constraint-like comment
(step 2), and each recurring review comment (step 7), name the **highest** layer
it could move to:
architecture or API (make it impossible) > type > lint rule whose message names
the fix > test > runtime verification > prose. Group the items into classes.
A class counts once it has occurred twice.
**Check:** a table of `item → current layer → target layer → concrete check`, with no target left as "prose" unless you give the reason.

### 10. Prioritize the next investments
Rank the candidates by (a) how often the mistake happens, (b) the pyramid
position (higher and cheaper first), and (c) effort. Put "delete the old way"
and "clean up existing occurrences" items next to each new rule, because a new
rule without cleanup leaves bad examples for agents to copy. If layers 1 to 3
are each below 2, say that automation should wait ("don't automate a bad loop").
**Check:** at most 10 items. Each has a layer, an owner command or tool, and a done-signal (for example, "lint fails on commit abc123's diff").

### 11. Write the report
Fill in [references/report-template.md](references/report-template.md). Print
it in chat, or write it to a path only if the user asked for a file.
**Check:** every section of the template is present, and every number traces back to a command from steps 2 to 7.

## Reference targets (her team's numbers, not universal targets)

These are the numbers Lauren Tan reported for the Grok Bot desktop app (Nov
2026). Use them to show what direction change can take, not as pass/fail bars.

- Custom lint rules or eliminated problem classes: **7 → 167** (Jul to Nov 2026).
- Code comments: **65,824 → 1,227** (Jul 31 to the talk), after banning about 99% of comments.
- Revert rate: about **0.5%** of commits, held steady while PR volume rose to about 11k a month.
- Token spend: "most of my token usage goes to verification". She cited Cindy Sridharan's split of about 70% verifying and 20 to 30% creating.

Report the repo's own trend if git history allows (for example, comment count
or rule count at two dates). The direction matters more than the level.

## Done when

- All five layers have an inventory, a 0–3 score and evidence.
- The misplaced-knowledge table exists and every row has a concrete target check.
- The report has a ranked list of 10 or fewer next investments, each with a done-signal.
- No files in the audited repo were modified.

## Anti-patterns

- Scoring configs instead of enforcement. A lint config that CI does not block on is worth 0.
- Recommending "add a line to AGENTS.md" as a fix. That moves knowledge further down the pyramid, which is the wrong direction.
- Recommending automation (bots, automerge) while the inner loop leaks.
- Treating her numbers as targets ("you need 167 rules").
- Counting comments as a style issue. Count them as unenforced rules, and look hardest at the constraint-like ones.
- Writing a report file nobody asked for. Print the report in chat unless told otherwise.

---
Builds on ideas and wording in pstack's `correct`, `no-prose`, `no-comments`
and `principle-encode-lessons-in-structure`. Adapted from pstack by Lauren Tan
(MIT), github.com/cursor/plugins/tree/main/pstack.
