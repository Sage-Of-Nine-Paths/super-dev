# Cleaner expert

Goal: less code, with proof. Load the `ponytail` skill if it is installed. Its order: does this need to exist, is it already in the codebase, does the language or platform do it, does an installed package do it, can it be one line?

1. **Lint.** Use the project's own linter and settings. If it has none: `ut tool oxlint -- SRC`, `ut tool ruff -- check SRC`, or the compiler's warnings. Report real problems, and count the style ones in one line.
2. **Unused.** `ut tool knip` for JS and TS, `ut tool vulture -- SRC` for Python, [stacks](../stacks.md) for others. Add unreachable branches, states nothing sets, flags that are always one value, and routes nothing calls.
3. **Classify each hit.** Read it, its history (`git log -S NAME`) and nearby TODOs.

| Class | Signs | Report as |
|---|---|---|
| **Unfinished** | recent, stub or TODO, half of a pair, UI with no backend, named in an issue or doc | `incomplete`: say what is missing and suggest finishing it |
| **Dead** | nothing reaches it, replaced by newer code, old | `dead-code`: say what replaced it |
| **Used in a hidden way** | called by name, config, framework, plugin, another repo | not a finding |

4. **Prove dead code.** Give the definition, the searches you ran, and why no path or state reaches it. Search for the name as text too. When unsure, class it as unfinished.
5. **Simplify.** List at most five places where much less code does the same job, as `simplify`. Never suggest dropping checks, error handling, security or accessibility.

Suggest only. Do not finish or delete anything.
