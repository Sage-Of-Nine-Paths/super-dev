# ast-grep and Semgrep recipes (any language)

Both match on syntax trees, cover many languages, and need no plugin code. Use
them when the repo has no linter for the language, or when the rule is easier
to express as a pattern than as an ESLint or ruff rule. Don't regex-scan
source code when an AST pattern will do.

## ast-grep

Verified on 2026-12-21 with `@ast-grep/cli` 0.51.4 (`npx ast-grep`). Runnable
copy: [../examples/ast-grep](../examples/ast-grep). There, `npx -y @ast-grep/cli test --skip-snapshot-tests`
passes 2 of 2, and `npx -y @ast-grep/cli scan` exits 1 on `src/features/`
while skipping `src/framework/`.

Layout:

```
sgconfig.yml
rules/no-use-effect.yml
rule-tests/no-use-effect-test.yml
```

`sgconfig.yml`:

```yaml
ruleDirs: [rules]
testConfigs:
  - testDir: rule-tests
languageGlobs:
  tsx: ["*.ts", "*.tsx"]   # without this, a `language: tsx` rule never scans .ts files (tested)
```

`rules/no-use-effect.yml`:

```yaml
id: no-use-effect
language: tsx
severity: error
message: useEffect is banned in product code. Derive the value during render, or use the framework hook in src/framework/ (useSubscription).
note: Effects need nuance agents get wrong. Only framework code may wrap them.
rule:
  any:
    - pattern: useEffect($$$ARGS)
    - pattern: React.useEffect($$$ARGS)
ignores:
  - "src/framework/**"
```

`rule-tests/no-use-effect-test.yml`. Put the real bad snippet from the
correction under `invalid`:

```yaml
id: no-use-effect
valid:
  - "const v = useSubscription(store);"
invalid:
  - "useEffect(() => { setOpen(true); }, []);"
  - "React.useEffect(() => subscribe(), [store]);"
```

Commands: `ast-grep test --skip-snapshot-tests` (unit-test the rules), then
`ast-grep scan` (exits 1 on any `error` finding, so CI can use it directly),
and `ast-grep scan --json` for tooling. Useful rule features: `inside`/`has`
with `stopBy: end` for context ("setTimeout inside a React component"), `not`,
`constraints` on metavariables, `files`/`ignores` for path scope, and `fix:` for
autofix. If a pattern matches nothing, check how it parsed with `ast-grep run -p 'PATTERN' -l tsx --debug-query=pattern`.
A pattern that matches nothing passes silently, which is one more reason the
`invalid` test cases are mandatory.

### Comment ban

```yaml
id: no-comments
language: tsx
severity: error
message: Comments are banned. Put the intent in a name, a type, or a lint rule whose message explains the fix.
rule:
  kind: comment
  not:
    regex: "^(//|/\\*)\\s*(eslint-disable|@ts-expect-error|@ts-ignore|SPDX-License-Identifier|biome-ignore)"
```

Tested: it flags `// increment the counter` and `/* workaround …, do not remove */`,
and allows `// eslint-disable-next-line … -- reason` and `// @ts-expect-error …`.
For Python, use `language: python` with `kind: comment` and a directive regex
of `^#\s*(noqa|type:|pragma)`.

### Other languages (same rule shape, each tested with `ast-grep run`/`scan`)

- Go: a bare `pattern: time.Sleep($D)` silently matches nothing, because it
  parses as a type conversion (tested). Give the pattern context:
  ```yaml
  rule:
    pattern:
      context: "func t() { time.Sleep($D) }"
      selector: call_expression
  ```
- Rust: `language: rust`, `pattern: $X.unwrap()`, with `ignores: ["**/tests/**"]`.
- Python: `language: python`, `pattern: time.sleep($D)`.

## Semgrep

Verified on 2026-12-21 with Semgrep 1.190.0 (run as `uvx semgrep`). Runnable
copy: [../examples/semgrep](../examples/semgrep). There, `semgrep --test --metrics=off .`
reports "All tests passed", and `semgrep --metrics=off --config no-zero-timeout.yaml --error no-zero-timeout.ts`
finds 3 issues and exits 1.

```yaml
rules:
  - id: no-zero-timeout
    languages: [typescript, javascript]
    severity: ERROR
    message: >-
      setTimeout(..., 0) hides an ordering bug. Find the state owner and derive the
      value, or use the framework scheduler. Do not add a comment to justify it.
    pattern-either:
      - pattern: setTimeout($F, 0)
      - pattern: setTimeout($F)
      - pattern: window.setTimeout($F, 0)
    paths:
      exclude: ["src/framework/**"]
```

The test file sits next to the rule with the same basename
(`no-zero-timeout.ts`). Annotate the line *above* each case:

```ts
// ruleid: no-zero-timeout
setTimeout(() => setOpen(true), 0);
// ok: no-zero-timeout
setTimeout(retry, 5000);
```

Semgrep is the best fit when you need **taint/dataflow** (`mode: taint`),
cross-language consistency, or a **ratchet**: `semgrep ci --baseline-commit
origin/main` (or `semgrep scan --baseline-commit <sha>`) reports only new
findings. Always pass `--metrics=off` in local or agent runs. Some Semgrep
features need a login. The rules above do not.

Licensing note: the Trail of Bits `semgrep-rule-creator` skill (share-alike)
covers rule-writing technique in depth. Use its ideas, don't copy its text.
