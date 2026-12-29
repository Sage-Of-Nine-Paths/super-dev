# Go, Rust, other languages, and agent-behavior checks

**Verification status:** Go and Rust toolchains were not available on the
authoring machine, so the Go and Rust snippets below are **untested**. They
follow the tools' documented formats. The CI script in section 4 was tested.
Before relying on any untested recipe, prove it in the target repo (step 7 of
the skill): it must fail on the bad fixture and pass on the good one.

## Go

### Quick win: golangci-lint `forbidigo` and `depguard`

```yaml
# .golangci.yml (golangci-lint v2 format; v1 used `linters-settings:` and `p:` instead of `pattern:`)
version: "2"
linters:
  enable: [forbidigo, depguard]
  settings:
    forbidigo:
      analyze-types: true
      forbid:
        - pattern: ^time\.Sleep$
          msg: "time.Sleep as a fix hides a race. Wait on the channel/condition or use internal/clock.WaitUntil."
        - pattern: ^fmt\.Print.*$
          msg: "Use the structured logger from internal/log."
    depguard:
      rules:
        renderer-boundary:
          files: ["**/internal/renderer/**"]
          deny:
            - pkg: "example.com/app/internal/mainproc"
              desc: "renderer must not import mainproc (not even types). Move shared types to internal/shared."
```

Boundaries for free: code under `internal/` cannot be imported from outside
its parent tree. The compiler enforces this, so it is rung 1. Prefer moving
code before adding depguard rules.

### Custom rule: a `go/analysis` analyzer (go vet compatible)

```go
// nosleep/nosleep.go
package nosleep

import (
	"go/ast"
	"go/types"

	"golang.org/x/tools/go/analysis"
	"golang.org/x/tools/go/analysis/passes/inspect"
	"golang.org/x/tools/go/ast/inspector"
	"golang.org/x/tools/go/types/typeutil"
)

var Analyzer = &analysis.Analyzer{
	Name:     "nosleep",
	Doc:      "forbid time.Sleep in production packages",
	Requires: []*analysis.Analyzer{inspect.Analyzer},
	Run: func(pass *analysis.Pass) (any, error) {
		ins := pass.ResultOf[inspect.Analyzer].(*inspector.Inspector)
		ins.Preorder([]ast.Node{(*ast.CallExpr)(nil)}, func(n ast.Node) {
			call := n.(*ast.CallExpr)
			if fn, ok := typeutil.Callee(pass.TypesInfo, call).(*types.Func); ok && fn.FullName() == "time.Sleep" {
				pass.Reportf(call.Pos(), "time.Sleep as a fix hides a race; use internal/clock.WaitUntil")
			}
		})
		return nil, nil
	},
}
```

Test it with `analysistest`. In `nosleep/testdata/src/a/a.go`, mark expected
findings with `// want "time.Sleep as a fix"` on the offending line, then:

```go
func TestNoSleep(t *testing.T) { analysistest.Run(t, analysistest.TestData(), nosleep.Analyzer, "a") }
```

Run it with `cmd/nosleep/main.go` → `singlechecker.Main(nosleep.Analyzer)`, then
`go vet -vettool=$(go env GOPATH)/bin/nosleep ./...`. golangci-lint can also
load it as a module plugin.

## Rust

### Quick win: clippy `disallowed_methods` / `disallowed_types`

```toml
# clippy.toml
disallowed-methods = [
  { path = "std::thread::sleep", reason = "sleep as a fix hides a race; await the event or use crate::clock::wait_until" },
  { path = "std::option::Option::unwrap", reason = "return a typed error (crate::Error) instead" },
]
disallowed-types = [
  { path = "std::collections::HashMap", reason = "use rustc_hash::FxHashMap in hot paths" },
]
```

```toml
# Cargo.toml (workspace root; members need `[lints] workspace = true`)
[workspace.lints.clippy]
disallowed_methods = "deny"
disallowed_types = "deny"
```

Prove it by adding a bad call in an `examples/` or test fixture and checking
that `cargo clippy --all-targets -- -D warnings` fails with the reason text.
Then remove the fixture or keep it behind `#[cfg(any())]` with a ui-test.

Rung 1 in Rust: split crates along the boundary (a `renderer` crate that does
not depend on `mainproc`), and use `pub(crate)` to hide internals. Use newtypes
and enums for rung 2. For dependency bans, use `cargo-deny` (`[bans] deny = [...]`).
Use `dylint` or an ast-grep rule when you need a code shape clippy cannot express.

## Other languages (pointers)

| Language | Ban an API | Boundaries | Custom shape |
|---|---|---|---|
| Java/Kotlin | Error Prone, detekt `ForbiddenMethodCall`, Checkstyle `IllegalImport` | ArchUnit test (`noClasses().that().resideInAPackage("..renderer..").should().dependOnClassesThat().resideInAPackage("..main..")`) | Error Prone BugChecker, detekt rule |
| C# | `Microsoft.CodeAnalysis.BannedApiAnalyzers` + `BannedSymbols.txt` (`M:System.Threading.Thread.Sleep(System.Int32);use WaitUntil`) | NetArchTest | Roslyn analyzer |
| Swift | SwiftLint `custom_rules` (regex) | SPM targets | SwiftSyntax plugin |
| Any | Semgrep or ast-grep ([ast-grep-semgrep.md](ast-grep-semgrep.md)) | dependency graph tool + CI | Semgrep or ast-grep |

## 4. Corrections about what the agent *does*

Some corrections are about the agent's actions, not the code's shape. Examples:
"stop writing Markdown reports", "don't touch generated files", "don't run the
deploy script". Lauren Tan's version is to stop agents writing unsolicited
docs, comments, rules and skills, which they use to justify shortcuts or to
over-generalize a one-off correction. Enforce it in this order:

1. **A CI or pre-commit check** that works with every harness. Tested example:
   [../examples/ci-scripts/check-new-markdown.sh](../examples/ci-scripts/check-new-markdown.sh)
   fails when a branch adds `*.md` outside an allowlist, and the error says
   where the knowledge belongs instead. Run it as `check-new-markdown.sh origin/main`.
2. **A harness hook**, if your harness supports pre-tool hooks (for example, a
   Claude Code `PreToolUse` hook that exits with code 2 to block the call and
   return stderr to the agent). Treat a hook as an accelerator only. The CI
   check stays the source of truth, because hooks differ between harnesses
   and can be skipped.
3. **Permissions or deny rules** for actions that must never happen (pushing to
   main, reading `.env`).
4. Prose last, as one line, only for the judgment part ("ask before writing a design doc").
