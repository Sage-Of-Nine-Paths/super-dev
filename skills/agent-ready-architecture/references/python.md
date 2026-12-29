# Python recipes

Tested on 2026-12-21 with import-linter 2.18, ruff 0.17.8 and ast-grep 0.51.4 on a `src/` layout package.

Example layout:

```
src/app/api/          HTTP / CLI shell (thin)
src/app/infra/        DB, HTTP clients, queues (adapters)
src/app/domain/       pure business logic, no frameworks
src/app/shared/       types, ids, pure helpers (a leaf)
src/app/features/*/   one package per feature, independent of each other
src/app/sim/*_hot.py  per-tick code: no allocations inside functions
```

Install: `pip install import-linter ruff ast-grep-cli`, or add them to the dev dependency group.

## 1. Graph rules: import-linter

In `pyproject.toml`:

```toml
[tool.importlinter]
root_package = "app"
include_external_packages = true   # required when a contract forbids third-party packages

[[tool.importlinter.contracts]]
name = "Layers: api -> infra -> domain -> shared"
type = "layers"
layers = ["app.api", "app.infra", "app.domain", "app.shared"]

[[tool.importlinter.contracts]]
name = "Domain is pure: no infra, no frameworks"
type = "forbidden"
source_modules = ["app.domain"]
forbidden_modules = ["app.infra", "sqlalchemy", "requests", "fastapi"]
broken_contract_guidance = "Move I/O behind a port in app.domain.ports and implement it in app.infra."

[[tool.importlinter.contracts]]
name = "Features are independent"
type = "independence"
modules = ["app.features.*"]
```

- Run `lint-imports` (for a `src/` layout with no installed package, use `PYTHONPATH=src lint-imports`). It exits 1 on any broken contract and prints the offending `module -> module (l.N)` chain.
- `layers`: a higher layer may import lower ones, never the reverse. For process-like boundaries where neither side may import the other, use `independence` or two `forbidden` contracts.
- Without `include_external_packages = true`, a contract that names `requests` and similar packages does not run at all: import-linter stops with a configuration error. That is still exit 1, but for the wrong reason, so read the output.
- `broken_contract_guidance` is printed after the violations. This is the fix-naming message, the Python version of a good lint diagnostic. Every contract type in 2.18 accepts it.
- Ratchet: `ignore_imports = ["app.domain.order -> app.infra.repo"]` on the contract lists known violations (tested; the docstrings call the option `ignored_imports`). Unmatched entries raise an error by default, so a stale baseline line fails loudly once the caller is migrated. Keep a dated reason next to each entry in the PR, and delete entries as callers migrate.
- Python has no "type-only" import that disappears at runtime, except imports under `if TYPE_CHECKING:`. import-linter counts those as imports, which matches the "not even types" rule. Leave the default as it is.

## 2. Editor-level rules: ruff flake8-tidy-imports

```toml
[tool.ruff.lint]
select = ["TID"]          # add to your existing select list

[tool.ruff.lint.flake8-tidy-imports]
ban-relative-imports = "all"   # TID252: absolute imports keep the layer visible in every import line

[tool.ruff.lint.flake8-tidy-imports.banned-api]
"time.sleep".msg = "Use app.shared.clock.wait(); sleeps in product code hide races."
"requests".msg = "Call external HTTP through app.infra.http so retries and timeouts live in one place."
```

- `banned-api` is the Python version of Dune's `useEffect` ban. Ban the nuanced API, and let the message name the framework function to use instead.
- To allow the raw API inside the framework package, use `[tool.ruff.lint.per-file-ignores]` with `"src/app/infra/http.py" = ["TID251"]`.
- Proof without fixture files: `printf 'import requests\n' | ruff check --stdin-filename src/app/domain/x.py -` exits 1 with the TID251 message.

## 3. File-name conventions: ast-grep

`sgconfig.yml`: `ruleDirs: [rules]`. Then `rules/no-alloc-in-hot.yml`:

```yaml
id: no-alloc-in-hot
language: python
files: ["**/*_hot.py"]
severity: error
message: "*_hot.py runs every tick: no allocations inside functions. Preallocate at module scope and mutate in place."
rule:
  any:
    - kind: dictionary
    - kind: list
    - kind: set
    - kind: list_comprehension
    - kind: dictionary_comprehension
    - kind: set_comprehension
    - kind: generator_expression
    - kind: lambda
    - kind: string
      has: { kind: interpolation, stopBy: end }
  inside:
    kind: function_definition
    stopBy: end
```

- Run `ast-grep scan`, which exits 1 on error-level findings. In the test it flagged the list, dict, lambda, f-string and comprehension inside `tick()` in `bad_hot.py`, and left alone module-level preallocation and the same code in a file without the `_hot` suffix.
- Keep rule tests next to the rule: `ast-grep test` with a `rule-tests/no-alloc-in-hot-test.yml` holding `valid:` and `invalid:` snippets. That is the permanent "proof it fires".
- The same rule shape works for TS (`language: typescript`, kinds `object`, `array`, `new_expression`, `arrow_function`, `template_string`) in repos that don't use ESLint.
- Python naming: a `.hot.py` double suffix breaks imports, so use a `_hot.py` suffix or a `hot/` package.

## 4. Other Python options

- **Feature internals**: name private modules with a leading underscore (`app/features/search/_index.py`) and add a `private_modules` contract (import-linter 2.18). Private modules may then be imported only from within their parent package. A `protected` contract ("only `app.framework` may import `app.framework._ipc`") and an `acyclic_siblings` contract are also available.
- **pytest-archon** and **pytestarch** express the same rules as pytest tests, if the team prefers tests to config.
- **mypy / pyright strict** on `domain/` alone is a cheap way to make "domain is pure and typed" a checked fact.
- **Cycles**: `lint-imports` reports them via `layers` / `independence`. For a quick map before contracts exist, use `scripts/import_graph.py src --depth 2`.
