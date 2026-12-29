---
name: correction-to-check
description: Turn a correction into an enforced check instead of another line of prose. Use whenever a human or reviewer corrects the agent ("don't do X", "we never use Y", "use Z instead", "again?"), a review comment repeats, a commit is reverted, or you notice you are restating an instruction. Picks the highest rung (redesign so the mistake is impossible → type → lint rule whose message names the fix → test → prose last), then writes the check, proves it fires on the bad code and passes on good code, and cleans up existing copies.
---

# Correction to check

Lauren Tan: "whenever you correct your agent", do not add a line to
AGENTS.md. Ask whether the mistake can be **categorically eliminated** by API
design or architecture. If it cannot, encode it as a **deterministic check**
whose message tells the agent how to fix the root cause. Her reason is that
**code is memory**. Agents copy what is in the repo, and prose is the only
layer nothing enforces. Her team's count of encoded corrections went from 7 to
167 in four months. Each one is a mistake no reviewer has to catch again.

If pstack is installed, `/correct` mines a repo for repeated mistake classes,
and `principle-encode-lessons-in-structure` states the rule. This skill is the
per-correction version with concrete, tested recipes for many languages.

## Inputs

- **The correction:** what was done, what should be done instead, and where (a chat message, PR comment, revert or diff).
- **The repo's tooling.** Detect it, don't assume it.

## Steps

### 1. Fix the instance
Make the change the human asked for, in the code at hand.
**Check:** the original complaint no longer applies to the diff.

### 2. Restate it as an invariant with two snippets
Write one sentence ("product code never calls `useEffect`; only `src/framework/`
may"). Write a minimal **bad** snippet, taken from the real mistake (the diff,
commit or reverted change), and a **good** snippet showing the replacement.
If you can't write a yes/no invariant, it is a judgment call. Go to step 9.
**Check:** both snippets exist, and the bad one is real, not invented.

### 3. Check whether it is already enforced
`grep` the lint, type and CI configs and the agent rule table for the
invariant. If a check exists but did not fire, the gap is in its scope or in
CI wiring. Fix that instead of adding a duplicate. If the rule was in prose
and nothing enforced it, this is a **repeat**. Encode it in this change.
**Check:** you can state "not enforced", "enforced but bypassed via …" or "prose-only".

### 4. Pick the highest rung that works
Stop at the first rung that fits, and write down why each higher rung did not.

| Rung | Use when | Typical move |
|---|---|---|
| 1. Architecture / API | The wrong thing can be made impossible to express | Hide internals behind one wrapper. Give each job one supported way. Delete the old path. Move code into named boundary dirs (`electron-main/` vs `electron-renderer/` + `shared/`). Use a name that carries a contract (`tick.hot.ts`). |
| 2. Type | The bad state can be made unrepresentable | Branded or `NewType` IDs, discriminated unions, `Literal`/enums, required fields, `readonly`, exhaustive `never` checks. |
| 3. Lint / static rule | A syntactic or import pattern is detectable | A restriction rule (quick win), a custom rule, ast-grep or Semgrep, a boundary analyzer. |
| 4. Test | It is about behavior, not shape | A test that fails on the old behavior: unit, property, e2e. |
| 5. Hook / CI script | It is about what the agent *does* (files it writes, commands it runs) | A CI script or pre-commit check. A harness hook if one exists. |
| 6. Prose | It needs judgment, so nothing can fail | One line in a skill or rule, with the failure example. |

Rungs 1 and 2 usually still need a rung 3 rule to stop the old way coming back.
Ship both.
**Check:** a one-line rationale names the chosen rung and why the rungs above it failed.

### 5. Pick the tool
Prefer what the repo already runs, and add a new tool only if none fits. AST
matching beats regex for source code.

| Need | TS/JS | Python | Go | Rust | Any language |
|---|---|---|---|---|---|
| Ban an import or API | `no-restricted-imports`, `no-restricted-syntax`, `no-restricted-globals/properties` | ruff `TID251` banned-api | golangci `forbidigo`, `depguard` | clippy `disallowed_methods`/`types` | Semgrep, ast-grep |
| Ban a code shape | custom ESLint rule | small `ast` checker, flake8 plugin | `go/analysis` analyzer | clippy config or dylint | ast-grep, Semgrep |
| Module boundaries | `no-restricted-imports` patterns, dependency-cruiser, eslint-plugin-boundaries | import-linter | `internal/` dirs, depguard | crate visibility, workspace split | — |

Recipes, all with tests:
- [references/eslint.md](references/eslint.md): flat-config local plugin, RuleTester, quick wins, ratchets.
- [references/ast-grep-semgrep.md](references/ast-grep-semgrep.md): YAML rules plus their test files.
- [references/python.md](references/python.md): ruff banned-api, import-linter, AST checker, flake8 plugin.
- [references/go-rust-other.md](references/go-rust-other.md): go vet analyzer, forbidigo, clippy, Java/C#, CI scripts and hooks.
- [references/worked-examples.md](references/worked-examples.md): four examples (useEffect ban, main/renderer boundary, comment ban, timer-as-fix), worked through end to end.
- [examples/](examples/): runnable ESLint, ast-grep, Semgrep and Python examples, each with bad and good fixtures.

**Check:** the tool already runs in this repo's CI, or you will wire it in during step 8.

### 6. Write the check with a message that names the fix
The message is the agent's just-in-time instruction. Her point is that a
lint diagnostic beats a comment because the agent sees it exactly when it
breaks the rule. Use this template:
`<what is wrong> <why, root cause> <what to use instead: exact file/function/type>.`
Never suggest "add a comment" or "disable this rule" as the fix.
Scope the rule. Exempt the one place allowed to do the thing (for example
`src/framework/**`) with a config override, not with inline disables.
**Check:** the message names a concrete replacement that exists in the repo.

### 7. Prove it fires on bad code and passes on good code
Add a rule-level test with the real bad snippet as an invalid case and the good
snippet as a valid case: ESLint `RuleTester`, `ast-grep test`, `semgrep --test`,
pytest over the checker, `analysistest`, or a `ui` test. Then run the real
linter on a bad fixture (expect a non-zero exit) and on the good code (expect
zero). For types, use `// @ts-expect-error` / `assert_type` / a compile-fail test.
**Check:** paste both runs: the failing exit code with the message, and the passing exit code.

### 8. Clean up existing copies, then wire it in
Count the existing violations. If there are few, fix them all now, because
leftovers are examples the next agent copies. If there are many, **ratchet**:
fail only on new violations (ESLint bulk suppressions, `semgrep
--baseline-commit`, `ruff --add-noqa`, a stored count that may only go down)
and open the cleanup as follow-up work. Run the same command locally and in
CI, as a blocking job. Allow exceptions only on the offending line, with a reason
and an expiry date.
**Check:** the full repo lint passes in CI mode, and the count of remaining suppressions is reported.

### 9. Delete the prose it replaces and record the rule
Remove the AGENTS.md line, comment or rule that the check now enforces. Never
leave duplicate prose beside a check. Add one row to the repo's rule table
(`rule → enforcing check`) if it has one. That row is how her team counted
7 → 167. Prose survives only for real judgment calls. For those, write one
line with the failure example and the reason, in an on-demand skill or rule
rather than an always-on root file.
**Check:** `grep` finds no prose restating the new check.

### 10. Report
Give the invariant, the rung and why higher rungs failed, the files changed,
the proof output (bad fails, good passes), the cleanup or ratchet status, and
the prose deleted.

## Done when

- A check exists at the highest workable rung and runs in the same command locally and in CI.
- A test proves it fires on the real bad snippet and stays silent on the good one.
- Existing violations are fixed or ratcheted, with a count.
- The superseded prose is deleted. Any new prose is a single judgment-call line.

## Anti-patterns

- Answering a correction with "Noted, I'll remember", or with a new AGENTS.md line, as the only change.
- A lint message like "Don't do this." with no replacement named.
- Fixing the symptom with `setTimeout`, a retry or a comment justifying it. The comment hides the hack and agents copy it.
- Over-rotating: turning a one-off judgment into a repo-wide hard ban. Wait for the second occurrence unless the class is obvious.
- Shipping a rule without its test, or without checking that it fires on the original mistake.
- Exempting by inline disables everywhere instead of scoping the rule to the paths that may use the pattern.
- Adding a rule while leaving 200 old violations visible and unratcheted.

---
Builds on pstack's `correct` (rung order, "prove each check fails on a real
past mistake", exceptions with reason and expiry, rule table) and
`principle-encode-lessons-in-structure`. Adapted from pstack by Lauren Tan
(MIT), github.com/cursor/plugins/tree/main/pstack.
