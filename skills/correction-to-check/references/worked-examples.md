# Worked examples

The cases come from Lauren Tan's talk "All Code Is Slop (Except Mine)". Each one shows the
ladder decision, then the check. The ESLint and ast-grep versions were run (see [../examples](../examples)).

## 1. Ban `useEffect` in product code

**Correction:** agents keep misusing `useEffect` ("you need a PhD" to use it well).
**Rung 1 (API):** her team built Dune, a framework for Electron apps, and
exposed narrow APIs (subscriptions, derived state) that wrap effects. Only
framework authors write effects. In her words, the bug class is
"categorically eliminated".
**Rung 3 (lint), to keep the old way out:** ban `useEffect` and `useLayoutEffect`
everywhere except `src/framework/**`.
- ESLint: `no-restricted-imports` with `importNames` plus a `no-restricted-syntax` call selector, both scoped by `files`. See [eslint.md](eslint.md#1-quick-wins-no-custom-code).
- ast-grep: `rules/no-use-effect.yml` with `ignores: ["src/framework/**"]`. See [ast-grep-semgrep.md](ast-grep-semgrep.md#ast-grep).
**Message names the fix:** "Derive the value during render, or use the hook in src/framework/ (useSubscription)."
**Proof (tested):** `src/features/bad.js` produces 2 errors (the import and the
call). `src/framework/hooks.js`, which really calls `useEffect`, stays clean.

## 2. No imports between `electron-renderer/` and `electron-main/`, not even types

**Correction:** agents imported main-process code into the renderer, which
caused long tasks and jank at Cursor.
**Rung 1:** named top-level directories carry the boundary: `electron-main/`,
`electron-renderer/`, and `shared/`, the only crossing point, for shared types.
The directory name is context an agent sees without reading a doc.
**Rung 3:** a dependency-graph analyzer plus lint rules.
- ESLint: a `files: ["src/electron-renderer/**"]` block with a `no-restricted-imports` pattern `**/electron-main/**`, and the mirror rule for main. With `@typescript-eslint/parser`, `import type` is caught too (tested).
- Graph-level: dependency-cruiser `forbidden: [{ name: "renderer-not-main", from: { path: "^src/electron-renderer" }, to: { path: "^src/electron-main" } }]`. Set `options.tsPreCompilationDeps: true` so it sees type-only imports too (untested here).
- Python analogue: an import-linter `forbidden` contract ([python.md](python.md#2-module-boundaries-import-linter-the-not-even-types-rule)). Go analogue: `internal/` plus depguard.
**Message:** "electron-renderer must not import electron-main (not even types). Move the shared type to src/shared/."

## 3. Ban comments, about 99% of them

**Correction:** agents write comments to justify hacks. The comments go stale,
humans don't read them, and nothing enforces them. Her team's count went from
65,824 to 1,227.
**Rung:** a lint rule, plus moving each comment's intent into a name, a type or
a lint message. Guidance belongs in lint diagnostics, which the agent sees
exactly when it breaks the rule.
- ast-grep `no-comments` rule (`kind: comment` minus tool directives). Tested in [ast-grep-semgrep.md](ast-grep-semgrep.md#comment-ban).
- One-time cleanup: pstack `/no-comments` if installed. Otherwise, for each comment, delete it if it restates code, encode it if it states a constraint (a type, test or lint), and keep it with an exemption only if it is about something you cannot change (a vendor bug, a spec quirk).
- Ratchet: run `trust-pyramid-audit/scripts/pyramid_counts.py` and fail CI if `comment_lines_total` goes above the stored baseline.
**Message:** "Comments are banned. Put the intent in a name, a type, or a lint rule whose message explains the fix."

## 4. Ban timers as fixes

**Story:** on Sep 9, a zero-delay `setTimeout` fixed a flicker, with the note
that the real fix "would be a larger change". On Oct 3 it was copied into a
shared module. By Oct 17 there were 183 timers, causing major GC, lag and jank.
Comments justifying each one made the hack look intentional. Code is memory:
one workaround became the pattern.
**Rung 1 first:** fix the real ordering problem (the clash between an
imperative host and declarative React) at its owner. If scheduling is really
needed, expose one framework scheduling API.
**Rung 3:** ban `setTimeout(fn)`, `setTimeout(fn, 0)`, `requestAnimationFrame`,
`requestIdleCallback` and `queueMicrotask` in product code. Allow them in
`src/framework/**`.
- ESLint custom rule `local/no-timer-as-fix` with RuleTester (6 invalid and 4 valid cases, tested): [../examples/eslint-flat-local-plugin](../examples/eslint-flat-local-plugin).
- Semgrep `no-zero-timeout` (tested): [../examples/semgrep](../examples/semgrep).
- Python analogue: ruff `TID251` banning `time.sleep`. Go: forbidigo `^time\.Sleep$`. Rust: clippy `disallowed-methods` for `std::thread::sleep`.
**Cleanup:** count the existing timers. Fix them, or ratchet with ESLint bulk
suppressions so the count can only fall.
**Message:** "setTimeout(..., 0) hides an ordering bug instead of fixing it. Find the state owner and derive the value, or use the framework's scheduler. Do not add a comment to justify it."

## Bonus: file names that carry contracts (tibo.dog `*.hot.ts`)

`src/sim/tick.hot.ts` means "runs every tick, no allocations". She describes a
lint rule that bans object literals, closures and `new` in those files. A
Python version is in [../examples/python/check_hot_paths.py](../examples/python/check_hot_paths.py)
(tested). For TS, use an ast-grep rule with `language: typescript`, `files: ["**/*.hot.ts"]` and
`any: [{kind: object}, {kind: arrow_function}, {kind: new_expression}]`, or a
`no-restricted-syntax` block scoped to `**/*.hot.*` with the selector
`ObjectExpression, ArrowFunctionExpression, NewExpression`. Both were tested:
each flagged all 3 allocations in a sample `tick.hot` file and left non-hot files alone.
