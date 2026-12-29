# Go, Rust, JVM and .NET recipes

These were not run in the authoring environment, which had no Go or Rust toolchain. Treat every config as a starting point and do step 5 of the skill (prove the rule fires) before you rely on it.

## Go

**The compiler is the first enforcer.** Code under `.../internal/...` can be imported only by code rooted at the parent of `internal`. Use this before any linter:

```
cmd/app/main.go            thin shell
internal/app/              wiring (the framework layer)
internal/feature/billing/  one package per feature
internal/feature/search/
internal/platform/         db, http, queue adapters
internal/shared/           types only
pkg/                       only what other repos may import (often nothing)
```

Feature-to-feature isolation needs one more level: `internal/feature/billing/internal/...` is visible only inside `billing`.

**golangci-lint depguard** (v2 config, `.golangci.yml`) for the edges `internal/` can't express:

```yaml
version: "2"
linters:
  enable: [depguard, forbidigo]
  settings:
    depguard:
      rules:
        domain-pure:
          files: ["**/internal/domain/**/*.go"]
          deny:
            - pkg: "example.com/app/internal/platform"
              desc: "domain must not import adapters; define an interface in domain and implement it in platform"
            - pkg: "net/http"
              desc: "HTTP belongs in internal/platform/httpx"
        features-isolated:
          files: ["**/internal/feature/billing/**/*.go"]
          deny:
            - pkg: "example.com/app/internal/feature/search"
              desc: "features talk through internal/app events, not direct imports"
    forbidigo:
      forbid:
        - pattern: '^time\.Sleep$'
          msg: "use clock.Wait from internal/shared/clock; sleeps hide races"
```

Run `golangci-lint run ./...`. Prove a rule fires by adding a bad import in a scratch file and confirming that depguard names the rule and the `desc`. Hot-path files (`*_hot.go`) can get a `forbidigo` or `ruleguard` rule scoped by path. Go escape analysis (`go build -gcflags=-m ./... 2>&1 | grep 'escapes to heap'`) is the real "no allocations" check, and `testing.AllocsPerRun` in a test makes it a hard assertion.

**Graph view:** `go list -f '{{.ImportPath}}: {{join .Imports " "}}' ./...`. Tools: `goda graph`, `go-arch-lint` (YAML component rules).

## Rust

**Crates are the boundary.** A crate can only use what its `Cargo.toml` lists, so a workspace split is a compiler-enforced import ban, types included:

```
Cargo.toml                 [workspace] members = ["crates/*"]
crates/app/                binary, wiring
crates/shared/             types only, no deps on other workspace crates
crates/feature-billing/    depends on shared only
crates/feature-search/
crates/platform/           adapters
```

- Within a crate, use `pub(crate)` / `pub(super)` and keep `mod` internals private. Re-export the public surface from `lib.rs` only.
- Ban nuanced APIs in `clippy.toml`:

  ```toml
  disallowed-methods = [
    { path = "std::thread::sleep", reason = "use shared::clock::wait; sleeps hide races" },
    { path = "std::process::exit", reason = "return an error to app::main" },
  ]
  disallowed-types = [{ path = "std::sync::Mutex", reason = "use parking_lot via shared::sync" }]
  ```

  Then run `cargo clippy --workspace -- -D clippy::disallowed_methods -D clippy::disallowed_types`.
- Check the dependency direction between workspace crates in CI with `cargo metadata --format-version 1` piped to a small `jq` check, or with `cargo-deny`'s `[bans]` (`deny = [{ name = "...", wrappers = [...] }]`) for external crates.
- Hot paths: mark them by module (`sim/hot/`), forbid `Vec::new`/`Box::new`/`format!` there with an ast-grep rule (`language: rust`), and assert zero allocations with a counting global allocator in a test (for example the `dhat` or `stats_alloc` crates).

## JVM (Java / Kotlin)

- **ArchUnit** (Java): `noClasses().that().resideInAPackage("..domain..").should().dependOnClassesThat().resideInAPackage("..infra..")` as a JUnit test, plus `layeredArchitecture()` and `slices().matching("..feature.(*)..").should().notDependOnEachOther()`.
- **Konsist** (Kotlin): the same rules in Kotlin test syntax.
- Gradle/Maven modules give compiler-enforced boundaries, like Rust crates.

## .NET

- Separate projects (csproj) give compiler-enforced boundaries. Add **NetArchTest** or **ArchUnitNET** tests for the rules within a project.
- `BannedApiAnalyzers` (`BannedSymbols.txt`) is the equivalent of a banned-API lint, with a message per symbol.

## Polyglot / anything else

- **ast-grep** works in about 20 languages and supports `files:` globs, so it can enforce file-name conventions anywhere. **Semgrep** does the same, adds taint mode, and has `paths.include`.
- Where no tool exists, a 30-line script that walks imports and exits non-zero is fine (see `scripts/import_graph.py --forbid`). The rule only has to be deterministic and run in CI.
