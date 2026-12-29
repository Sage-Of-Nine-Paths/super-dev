# Python recipes

All four checks below were verified on 2026-12-21 (Python 3.12, ruff 0.x,
import-linter, flake8 via `uvx`). Each one exits non-zero on the bad fixture
and zero on the good one. Runnable copies are in [../examples/python](../examples/python).

## 1. Ban an API or module: ruff `TID251` (quick win)

```toml
# pyproject.toml
[tool.ruff.lint]
extend-select = ["TID251"]

[tool.ruff.lint.flake8-tidy-imports.banned-api]
"time.sleep".msg = "time.sleep() as a fix hides a race. Await the event or poll with app.core.wait_until(predicate, timeout)."
"requests".msg = "Use app.core.http.client (retries, timeouts, tracing) instead of requests."
```

`ruff check app/api/bad.py` prints `TID251 `time.sleep` is banned: …` and exits 1.
To exempt the one allowed module, add
`[tool.ruff.lint.per-file-ignores] "app/core/clock.py" = ["TID251"]`. Related:
`banned-module-level-imports` (lazy-import heavy modules), `TID252` (no relative
imports). To ratchet, run `ruff check --add-noqa="legacy, remove by 2027-03"`
once, then fail CI on any new violation.

## 2. Module boundaries: import-linter (the "not even types" rule)

```toml
[tool.importlinter]
root_package = "app"

[[tool.importlinter.contracts]]
name = "api must not import db (go through app.core services)"
type = "forbidden"
source_modules = ["app.api"]
forbidden_modules = ["app.db"]
```

Run `lint-imports` (with the package importable, e.g. `PYTHONPATH=.`). It
prints `app.api.bad -> app.db.models (l.3)` under "Broken contracts" and exits
non-zero. Other contract types: `layers` (ordered architecture, e.g.
`app.api | app.core | app.db`) and `independence` (sibling features may not
import each other). Imports inside `if TYPE_CHECKING:` count by default, which
keeps type-only imports from crossing the boundary. Keep that default for a
hard boundary.

## 3. A code shape: a small stdlib `ast` checker

Use this when no rule exists. It is about 30 lines, has no dependencies, and is
easy to test. The example [../examples/python/check_hot_paths.py](../examples/python/check_hot_paths.py)
is a Python version of her tibo.dog `.hot.ts` rule: in `*_hot.py` modules,
code inside functions may not allocate (no list, dict or set literals, no
comprehensions, no lambdas).

```sh
python3 check_hot_paths.py fixtures/bad   # 2 findings, exit 1
python3 check_hot_paths.py fixtures/good  # exit 0
```

Pattern: `ast.parse` → `ast.walk` → collect `path:line: message` → `sys.exit(1 if errors else 0)`.
Wire it into CI and pre-commit as a plain command. To test it, use pytest with
two `tmp_path` files, asserting `main([bad]) == 1` and `main([good]) == 0`.

## 4. Inside an existing flake8 setup: a local plugin

```ini
# setup.cfg (or .flake8)
[flake8]
extend-select = LOC

[flake8:local-plugins]
extension =
    LOC = no_sleep_fix:NoSleepFix
paths = ./lint
```

```python
# lint/no_sleep_fix.py
import ast

class NoSleepFix:
    name = "no-sleep-fix"
    version = "0.1"

    def __init__(self, tree):
        self.tree = tree

    def run(self):
        for node in ast.walk(self.tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "sleep" and isinstance(node.func.value, ast.Name)
                    and node.func.value.id in {"time", "asyncio"}):
                yield (node.lineno, node.col_offset,
                       "LOC100 sleep() as a fix hides a race. Await the event or use app.core.wait_until(predicate, timeout).",
                       type(self))
```

Tested: `flake8 app/bad.py` prints `LOC100 …` and exits 1, and the good file
exits 0. Pylint users can write a `BaseChecker` instead (`pylint --load-plugins`).

## 5. Make it unrepresentable: types (rung 2)

- IDs that get mixed up: `UserId = NewType("UserId", int)`.
- Stringly-typed states: `Literal["idle", "loading", "done"]` or `enum.Enum`,
  plus `typing.assert_never(x)` in the final `else`, so a new state fails type
  checking wherever it is unhandled.
- Mutation bugs: `@dataclass(frozen=True)`, `Final`, `Sequence` instead of `list` in signatures.
- Prove a type rule in a test: a file that must fail type checking (`# type: ignore` is forbidden),
  e.g. `assert_type(...)`, or run `mypy --strict tests/typecheck_bad.py` and assert a non-zero exit.
- CI must run `mypy --strict` or `pyright --level error` as a blocking job, or the type does nothing.

## 6. Architecture tests in pytest (when no tool fits)

```python
import ast, pathlib

def test_api_never_imports_db():
    for f in pathlib.Path("app/api").rglob("*.py"):
        for n in ast.walk(ast.parse(f.read_text())):
            mod = getattr(n, "module", None) or ""
            names = [a.name for a in getattr(n, "names", [])] if isinstance(n, ast.Import) else [mod]
            assert not any(m.startswith("app.db") for m in names), f"{f}: api must call app.core services, not app.db"
```

Prefer import-linter when the project allows the dependency. This test is the
zero-dependency fallback.
