---
name: agent-ready-architecture
description: "Make a repo's architecture enforceable so agents copy the right shape by default: map layers and the real import graph, propose a feature-folder layout with explicit boundary rules, enforce them with dependency-cruiser, eslint-plugin-boundaries, import-linter, Go internal/ + depguard or Rust crates, prove each rule fires, then migrate callers and delete legacy. Use for 'enforce architecture', 'add import bans', 'agents keep importing X from Y', 'restructure for agents', 'feature folders', 'Dune-style framework', 'make boundaries lintable'. To design an API or pick a tool for one feature, use architect."
---

# Agent-ready architecture

Turn the architecture from something people describe into something the tooling enforces. The model is "Dune, a framework for agents", the internal Electron framework Lauren Tan's Grok Bot team built (not public, and not OCaml's Dune). Per her slide, it is an app framework (navigation, rendering, IPC) plus three rules: one folder per feature, strict import bans, and no comments in code. Its value is not novelty. The value is that each constraint encodes a lesson so agents can't relearn it the hard way.

The talk ideas this skill encodes (AI Engineer Code Summit 2026, "All Code Is Slop (Except Mine)"):

- **Code is memory.** The codebase is one of an agent's largest inputs, and "each copy makes the next copy more likely". So a bad boundary crossing that is left in place gets copied.
- **Directory structure is a form of context.** `electron-renderer/` and `electron-main/` are banned from importing each other, "not even types". `shared/` is the only crossing point, and it holds shared types. Her team used "a dependency graph analyzer plus lint rules".
- **File names carry constraints.** In her side project tibo.dog, `src/sim/tick.hot.ts` means the file runs every tick and must not allocate, and a lint rule bans allocations (object literals, closures, `new`) in `.hot.ts` files.
- **Nuance tends to lead to slop. Just design better APIs.** For example, `useEffect` is banned in product code and allowed only inside framework APIs, so that class of bug is "categorically eliminated".
- **The poteto pyramid.** Fix things at the codebase layer first, then with static analysis. Use prose last.

## When to use

- Agents keep importing across a boundary (UI into server, renderer into main, domain into infra, one feature into another feature's internals).
- A new framework or app layer is being set up and you want it agent-proof from day one.
- Review keeps catching the same structural mistake. This is the "whenever you correct your agent" case.

If pstack is installed, call **architect** for the shape decision (sketch two layouts, pick the one where state has one owner and callers need to know least) and **correct** for the general correction-to-check loop. This skill adds the boundary-specific recipes for several languages and the proof that each rule fires.

## Procedure

### 1. Map the layers that exist today

Read the top-level tree, build or bundler entry points, process boundaries (main/renderer/worker, client/server, CLI/library) and deploy units. List the candidate layers in a table: name, directory, runtime (process or thread), and who may depend on it.

Check: `scripts/import_graph.py <repo> --depth 2 --externals` (Python 3, standard library only) prints every layer→layer edge with counts, type-only counts, two-way pairs and external packages per layer. Use `--alias @/=src/` for path aliases. For a richer view, use `npx depcruise src --output-type dot` (TS/JS, after `npm i -D dependency-cruiser`), `lint-imports` (Python, once contracts exist), `go list -deps ./...` or `cargo tree`. Save the output in your notes. That output is the baseline.

### 2. Find the crossings that hurt

From the graph, mark each edge **intended**, **accidental** or **cycle**. Rank the accidental ones by (a) runtime harm, such as main-thread code in the renderer causing jank, which is the incident behind Dune's rule; (b) count, because code is memory and the most-copied crossing spreads fastest; and (c) whether they are type-only. Type-only crossings still count, because they make the next value import look normal.

Check: you can name, for each accidental edge, the files involved and the harm. Run `import_graph.py ... --forbid 'A->B'` to list them. It exits 1 while any remain.

### 3. Propose the target layout and the rules

Write the target as a tree plus a boundary matrix (from-layer × to-layer: allowed / type-only via shared / forbidden). Default shape, adapted from Dune:

```
<app-framework>/      navigation, rendering, IPC, persistence, the only home of nuanced APIs
features/<name>/      one folder per feature; public surface = features/<name>/index.*
shared/               types and pure helpers that both sides may import; imports nothing app-specific
<process-a>/ <process-b>/   e.g. electron-main/ vs electron-renderer/, server/ vs client/
```

The rules every layout gets:

1. Process or runtime boundaries are banned in both directions, type imports included. Shared types live in `shared/`.
2. Features import other features only through their public entry, or not at all. Features never import each other's internals.
3. Nuanced APIs (raw effects, timers, IPC, SQL, fetch, threads) are banned outside the framework layer. Product code calls the framework API instead.
4. File-name conventions carry constraints, and each convention gets a lint rule. See the table in [references/layouts.md](references/layouts.md).
5. Error messages name the fix: "Import from shared/ipc-types instead; renderer must not load main-process code (jank)". Lint messages are the just-in-time prompt that replaces a comment.

Layout templates for Electron, web full-stack, backend service, Python package, Go and Rust are in [references/layouts.md](references/layouts.md).

Check: each rule in the matrix maps to exactly one enforcing tool and config line. If a rule has no enforcer, it is prose, so either find an enforcer or drop the rule.

### 4. Encode the rules in tooling

Pick per language, and wire the rules into the same command locally and in CI:

| Language | Graph-level rule (dependency analyzer) | Editor-level rule (lint, seen at write time) | File-name / API bans |
|---|---|---|---|
| TS/JS | dependency-cruiser `forbidden` with `tsPreCompilationDeps: true`, so type imports count | eslint-plugin-boundaries `element-types` / `no-restricted-imports` with `allowTypeImports: false` | `no-restricted-syntax` overrides on `**/*.hot.ts`, `no-restricted-imports` for `useEffect` outside the framework |
| Python | import-linter `forbidden` / `layers` / `independence` contracts | ruff `TID251` banned-api, `TID252` relative imports | ast-grep or a small `ast` checker keyed on file suffix |
| Go | `internal/` packages (enforced by the compiler) | golangci-lint `depguard` rules per file glob | `forbidigo` for banned calls |
| Rust | workspace crates, where a missing `[dependencies]` entry is the ban | `pub(crate)` visibility; clippy `disallowed_methods` / `disallowed_types` in `clippy.toml` | per-module clippy config or ast-grep |
| JVM / .NET | ArchUnit / Konsist / NetArchTest as unit tests | same | same |

Full, copyable configs: [references/ts-js.md](references/ts-js.md), [references/python.md](references/python.md), [references/go-rust-other.md](references/go-rust-other.md).

Check: the boundary command (for example `npx depcruise src && npx eslint .`, `lint-imports`, `golangci-lint run`, `cargo check --workspace`) runs in CI. A file in `.github/workflows/` or the equivalent shows the exact command.

### 5. Prove every rule fires

A rule nobody has seen fail is decoration. For each rule:

1. Write a **known-bad fixture** that violates it. Put it in a temp file or a test fixture directory, or use a real past mistake from git history (pstack **correct**: "Prove each new check fails on a real past mistake").
2. Run the checker and confirm it fails **for that rule**, with the fix-naming message.
3. Write the **known-good** twin and confirm it passes.
4. Delete the temp fixture, or keep it as a rule test: ESLint `RuleTester`, a depcruise `--validate` run on a fixture folder, or a pytest that runs `lint-imports` on a fixture package.

Check: a table of rule → bad fixture → observed failure line → good fixture passes. Include a type-only import in the bad set for every process boundary ("not even types").

### 6. Ratchet instead of blocking on day one

If the graph from step 1 shows existing violations, don't add exceptions everywhere. Add a baseline the tool understands: dependency-cruiser `--ignore-known` with `.dependency-cruiser-known-violations.json`, ESLint suppressions or `--max-warnings` per path, import-linter `ignore_imports` with a dated reason, or depguard per-file exceptions. New code then fails while old code is migrated (pstack **correct**: "If the pattern is already common, fail only when a change adds more"). Each exception carries a reason and a removal date.

Check: adding one new violation in an untouched file fails CI, and the baseline file lists the remaining count.

### 7. Migrate callers, then delete the legacy path

Follow pstack's migrate-callers-then-delete-legacy-apis principle. Move each caller to the framework API or the `shared/` contract and delete the old export in the same wave, with no compatibility shims. Sequence the work as verifiable units (pstack sequence-verifiable-units): one boundary or one feature per commit, known-good → change → run the boundary command plus tests → next. Recipes for moving types into `shared/`, extracting a framework API around a nuanced call, and splitting a package into crates or modules are in [references/migration.md](references/migration.md).

Check: after each unit, the baseline count drops and tests pass. At the end, `import_graph.py ... --forbid` exits 0, the baseline file is empty or deleted, and a grep for the old API returns nothing.

### 8. Make the structure carry the rest of the context

Delete prose that restates what the rules now enforce: README sections, AGENTS.md lines and comments such as "don't import main from renderer". If pstack is installed, run **no-comments** on the touched files. If an architectural constraint still needs words, it goes in the lint message, not in a comment. Record each new rule in the repo's rule table, pairing the rule with its enforcer (pstack **correct** keeps this table).

Check: `grep -rn` for the removed guidance finds nothing, and every row of the rule table names a tool.

## Done when

- The import graph matches the target matrix: zero forbidden edges, including type-only ones, and zero unintended cycles.
- Every rule has an enforcer that runs in CI, a fix-naming message, and a recorded proof that it fails on a bad fixture.
- The baseline of exceptions is empty, or each remaining entry has an owner and a removal date.
- Legacy APIs and shims are deleted, not deprecated.
- No new prose was added to explain a boundary that a tool now enforces.

## Anti-patterns

- **Documenting the boundary instead of enforcing it.** An AGENTS.md line like "renderer must not import main" fails silently. Comments "are not enforceable".
- **Allowing type-only imports across a process boundary.** It looks harmless, but the next agent copies the path and adds a value import. Her slide's rule is "not even types".
- **A `shared/` that grows logic and app imports.** It turns into a back door. Restrict `shared/` to types, schemas and pure helpers, and ban it from importing any layer.
- **Lint messages that say only "forbidden".** The agent then works around the rule, for example by re-exporting through a barrel. Name the allowed path.
- **Wrapping a nuanced API in a thin pass-through** and banning the original. That keeps the nuance. Design the framework API so the obvious call is the correct one.
- **Big-bang restructures with no ratchet.** They stall. Prefer baseline, migrate, delete.
- **Keeping deprecated exports "for safety".** Each copy makes the next copy more likely, so delete them.
- **Barrel files that re-export across a boundary.** A `shared/index.ts` that re-exports `main/` code launders the forbidden edge. Keep a barrel only as a feature's public entry, and make `shared/` a leaf so it cannot re-export anything app-specific.
- **`npx depcruise` before installing.** Without a local install, npx fetches an unrelated placeholder package named `depcruise`. Run `npm i -D dependency-cruiser` first, then `npx depcruise`.

---
Builds on pstack (`architect`, `correct`, `no-comments`, `principle-boundary-discipline`, `principle-model-the-domain`, `principle-type-system-discipline`, `principle-migrate-callers-then-delete-legacy-apis`, `principle-sequence-verifiable-units`). Short phrases adapted from pstack by Lauren Tan (MIT), github.com/cursor/plugins/tree/main/pstack.
