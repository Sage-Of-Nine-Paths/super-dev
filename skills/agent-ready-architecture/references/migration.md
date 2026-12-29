# Migration recipes: migrate callers, then delete legacy

Lauren Tan: "each copy makes the next copy more likely". An old path left in place is an example the next agent will copy. pstack's principle is to migrate callers and delete the old API in the same wave, with no compatibility layer, when no external users depend on it.

## Sequencing (pstack sequence-verifiable-units)

Every unit is a bracket: start from a known-good state, make one change, run the check, and only then go on.

1. **Baseline**: record the violation count (depcruise baseline, import-linter `ignore_imports`, `import_graph.py --json`). Commit the rules and the baseline together, so CI fails only on new violations.
2. **One boundary or one feature per commit.** Each commit: move the callers, delete the old export, shrink the baseline, run the boundary command plus the test suite. The baseline must strictly shrink in every commit.
3. **Behavior pin before structure change.** Refactors change structure, not behavior (pstack refactoring playbook). If tests are thin around the moved code, add a characterization test or snapshot first. Type check and lint do not pin behavior.
4. **Final commit deletes the baseline file**, together with any `ignore_imports` lines and per-file exceptions.

Check after each unit: the baseline count is lower than before, tests pass, and `git grep` for the old symbol shows only the new definition.

## Recipe A: a type crosses a process boundary

Symptom: `renderer/x.ts` has `import type { Payload } from '../main/ipc'`.

1. Move `Payload` (and the channel name constants) to `shared/ipc.ts`.
2. Point both `main/` and `renderer/` at `shared/ipc.ts`.
3. Delete the export from `main/ipc.ts`. Do not re-export it from there "for compatibility".
4. Run the boundary rule on a stdin fixture to confirm the old import shape now fails.

## Recipe B: a nuanced API is used everywhere (the Dune `useEffect` pattern)

Symptom: many raw `useEffect` / `setTimeout(…, 0)` / raw IPC calls in product code. In Tan's Cursor story, one zero-delay timer from Sep 9 had grown to 183 timers by Oct 17.

1. Group the call sites by **intent** (run on mount, subscribe to a store, debounce input, wait for layout). Each intent becomes one framework API with a name that states it (`useMountTask`, `useStoreSubscription`, `afterNextPaint`).
2. Design each API so the obvious call is correct: cleanup is built in, the dependencies are explicit, and there is no escape hatch parameter. "Nuance tends to lead to slop. Just design better APIs."
3. Put the APIs in `framework/`, ban the raw API everywhere else (`no-restricted-imports` / `banned-api` / `disallowed-methods`), and baseline the existing uses.
4. Migrate one intent group per commit, then delete the baseline entries.
5. If a call site fits no intent, treat it as a design problem. Run pstack **architect** on it. Do not add an escape-hatch API.

## Recipe C: a feature imports another feature's internals

1. Decide whether the need is real. If both features need it, it belongs in `shared/` (if it is a pure type or helper) or in the framework (if it is behavior).
2. If it really is the other feature's capability, export it from that feature's `index.*` and import it only from there.
3. If two features call each other in both directions, they are one feature or they need an event or a contract in the framework. Fix the shape. Do not suppress the cycle.

## Recipe D: split a package into enforced units (crates, modules, workspaces)

1. Draw the target from `import_graph.py` output: which current files go to which new unit.
2. Create the new unit with no dependencies. Move the leaf (`shared`) first, because it has no internal imports.
3. Move units in dependency order (leaves first) so every intermediate state compiles.
4. Each move is one commit: the move, the import path updates (a codemod: `jscodeshift`, `ruff --fix` with TID252, `gofmt -r`, `cargo fix`), the build, and the tests.
5. Delete the old directory as soon as it is empty. An empty `legacy/` folder invites new files.

## Recipe E: delete prose the rules made redundant

After the rules land, search the README, AGENTS.md, rules files and code comments for the guidance the rules now enforce ("don't import", "must not", "only from"). Delete it. If pstack is installed, run **no-comments** on the touched files and **no-prose** on agent-facing docs. A boundary explained in two places drifts. A boundary enforced in one place doesn't.
