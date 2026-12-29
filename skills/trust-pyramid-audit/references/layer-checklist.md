# Layer checklist: detection commands and scoring

All commands are read-only. Run them from the repository root. They assume
`git`, `find` and `grep`; use `rg` instead of `grep -r` if it is available. Each
command is a probe: open the files it finds before scoring.

`fnd` is `find` with vendored and generated directories pruned. Define it once per shell:

```sh
fnd() { find . \( -path '*/node_modules' -o -path '*/.git' -o -path '*/dist' -o -path '*/build' \
  -o -path '*/vendor' -o -path '*/target' -o -path '*/.venv' \) -prune -o \( "$@" \) -print; }
```

## 0. Stack detection

```sh
ls package.json pnpm-workspace.yaml yarn.lock pnpm-lock.yaml bun.lockb nx.json turbo.json lerna.json \
   pyproject.toml setup.cfg requirements*.txt uv.lock poetry.lock go.mod Cargo.toml pom.xml build.gradle* *.csproj 2>/dev/null
git ls-files | sed -n 's/.*\.\([a-zA-Z0-9]*\)$/\1/p' | sort | uniq -c | sort -rn | head -15   # language mix
ls .github/workflows/ .gitlab-ci.yml .circleci/ buildkite* Jenkinsfile azure-pipelines.yml 2>/dev/null   # CI
```

## 1. Codebase (API design, architecture, refactoring)

```sh
# Boundary-named top-level dirs (main/renderer, client/server, internal, shared, framework)
find . -maxdepth 3 -type d \( -name "*main*" -o -name "*renderer*" -o -name shared -o -name internal \
  -o -name framework -o -name server -o -name client -o -name core -o -name domain \) -not -path "*/node_modules/*" | head -30
# Is a boundary enforced by a tool?
ls .dependency-cruiser.* 2>/dev/null; grep -l "boundaries\|no-restricted-imports\|import/no-restricted-paths" eslint.config.* .eslintrc* 2>/dev/null
grep -n "importlinter\|import-linter" pyproject.toml setup.cfg .importlinter 2>/dev/null
grep -rn "depguard\|archunit\|ArchUnit\|NetArchTest" --include=*.yml --include=*.yaml --include=*.xml --include=*.gradle* --include=*.java --include=*.cs . 2>/dev/null | head
grep -n '"tags"\|depConstraints' nx.json project.json 2>/dev/null | head      # Nx module boundaries
# Two ways to do one job (each count above 1 is a smell)
for p in axios node-fetch got ky superagent; do grep -l "\"$p\"" package.json 2>/dev/null; done
for p in redux zustand mobx jotai recoil valtio; do grep -l "\"$p\"" package.json 2>/dev/null; done
grep -rhoE "^(import|from) (requests|httpx|aiohttp|urllib3)" --include=*.py . 2>/dev/null | sort | uniq -c
# Deprecated or legacy paths still present
grep -rnE "@deprecated|legacy|_old\b|V1\b|compat" --include=*.{ts,tsx,js,py,go,rs} -l . 2>/dev/null | grep -v node_modules | head -20
# Nuanced APIs used directly in product code (her useEffect example; adapt per stack)
grep -rn "useEffect\|useLayoutEffect" --include=*.tsx --include=*.ts --include=*.jsx -l . 2>/dev/null | grep -v node_modules | wc -l
grep -rnE "setTimeout\([^,]+(, *0)?\)|requestAnimationFrame|requestIdleCallback" --include=*.{ts,tsx,js,jsx} . 2>/dev/null | grep -v node_modules | wc -l
```

## 2. Static analysis (lints, types, compilers, tests, CI)

```sh
ls eslint.config.* .eslintrc* biome.json* oxlintrc.json .oxlintrc.json tsconfig*.json 2>/dev/null
grep -n '"strict"\|noUncheckedIndexedAccess\|noImplicitAny\|exactOptionalPropertyTypes' tsconfig*.json 2>/dev/null
grep -nE "^\[tool\.(ruff|mypy|pyright|pylint|flake8|importlinter)" pyproject.toml 2>/dev/null; ls ruff.toml mypy.ini pyrightconfig.json .flake8 2>/dev/null
grep -n "strict" pyproject.toml mypy.ini pyrightconfig.json 2>/dev/null | head
ls .golangci.* clippy.toml .clippy.toml deny.toml rustfmt.toml sgconfig.yml .semgrep* .pre-commit-config.yaml lefthook.yml .husky 2>/dev/null
# Custom rule sources
find . -path "*/node_modules" -prune -o \( -path "*eslint*rules*" -o -path "*lint-rules*" -o -path "*/.sg/*" -o -path "*/rules/*.yml" \) -type f -print 2>/dev/null | head -30
# Tests: files and runners
fnd -type f \( -name "*.test.*" -o -name "*.spec.*" -o -name "test_*.py" -o -name "*_test.py" -o -name "*_test.go" \) | wc -l
grep -nE '"(test|lint|typecheck|check|ci)"\s*:' package.json 2>/dev/null
# Does CI block? Look for the commands, then for escape hatches.
grep -rnE "eslint|biome|oxlint|tsc|ruff|mypy|pyright|pytest|vitest|jest|go vet|golangci|clippy|cargo test|ast-grep|semgrep|lint-imports|depcruise" .github/workflows .gitlab-ci.yml 2>/dev/null | head -30
grep -rnE "continue-on-error: *true|\|\| *true|--exit-zero|allow_failure: *true|--max-warnings[= ]+-?[0-9]{3,}" .github/workflows .gitlab-ci.yml 2>/dev/null
# Suppression debt
grep -rnoE "eslint-disable|@ts-ignore|@ts-expect-error|# *noqa|# *type: *ignore|//nolint|#\[allow\(" --include=*.{ts,tsx,js,jsx,py,go,rs} . 2>/dev/null | grep -v node_modules | awk -F: '{print $NF}' | sort | uniq -c | sort -rn
```

Running each tool once and recording "passes / N errors" is better than reading
configs. Only do this if it is cheap and has no side effects, for example
`npx eslint . --max-warnings=0 -f json | head`, `npx tsc --noEmit`, `ruff check .`,
`mypy .`, `go vet ./...`, `cargo clippy`.

## 3. Verification (runtime, formal, property-based)

```sh
ls playwright.config.* cypress.config.* wdio.conf.* detox* 2>/dev/null
grep -rlnE "chrome-remote-interface|puppeteer|playwright|CDP|DevTools" --include=*.{ts,js,py} . 2>/dev/null | grep -v node_modules | head
# Feature map / verification skills / agent drivers
fnd -iname "*feature*map*" -o -iname "features.md" -o -iname "sitemap*" | head
find . -path "*/skills/*" -name SKILL.md -not -path "*/node_modules/*" 2>/dev/null | head -30   # .claude/.cursor/.agents skills
find . -path "*/skills/verify*" -type d 2>/dev/null
# Property-based, formal, fuzz, visual, perf
grep -lE '"fast-check"|"@fast-check' package.json 2>/dev/null; grep -rl "from hypothesis\|import hypothesis" --include=*.py . 2>/dev/null | head -3
grep -n "proptest\|quickcheck\|cargo-fuzz\|bolero" Cargo.toml 2>/dev/null; grep -rl "func Fuzz" --include=*_test.go . 2>/dev/null | head -3
fnd -name "*.tla" -o -name "*.lean" -o -name "lakefile*" -o -name "*.dfy" | head
grep -rlE "bombadil|toHaveScreenshot|percy|chromatic|backstopjs|reg-suit" --include=*.{ts,js,json,yml} . 2>/dev/null | grep -v node_modules | head
grep -rlnE "size-limit|bundlesize|lighthouse|benchmark|perf budget" package.json .github 2>/dev/null
```

Key question: **can an agent launch the real app, drive it like a user, and
collect evidence without a human?** Score 0 if it cannot.

## 4. Prose (rules, skills, AGENTS.md, comments)

```sh
for f in $(git ls-files | grep -iE "(^|/)(AGENTS|CLAUDE|GEMINI|CONVENTIONS|CONTRIBUTING)\.md$|\.cursor/rules/|\.cursorrules|copilot-instructions|/skills/.*\.md$"); do
  printf "%7d bytes %5d lines  %s\n" "$(wc -c <"$f")" "$(wc -l <"$f")" "$f"; done
# Imperative claims to classify (sample up to 30)
git ls-files | grep -iE "(AGENTS|CLAUDE)\.md$|\.cursor/rules/" | xargs grep -nE "\b(always|never|don't|do not|must|avoid|prefer|instead of)\b" 2>/dev/null | head -60
```

Comment numbers come from `scripts/pyramid_counts.py`. Read the 10
most-commented files and the constraint-like comments. Each one that says
"do not remove", "workaround" or "keep in sync" is a rule that nothing
enforces.

## 5. Human review

```sh
ls CODEOWNERS .github/CODEOWNERS docs/CODEOWNERS 2>/dev/null
N=$(git log --since=90.days --no-merges --oneline | wc -l)
R=$(git log --since=90.days --no-merges --oneline -i --grep='^revert' | wc -l)
echo "commits=$N reverts=$R rate=$(awk -v r="$R" -v n="$N" 'BEGIN{ if(n+0) printf "%.2f%%", 100*r/n; else print "n/a"}')"
git log --since=90.days --merges --oneline | wc -l          # merge volume proxy
# Recurring review comments (needs gh auth; read-only)
gh pr list --state merged --limit 50 --json number -q '.[].number' 2>/dev/null | head -50 | \
  xargs -I{} gh api repos/{owner}/{repo}/pulls/{}/comments -q '.[].body' 2>/dev/null | \
  tr 'A-Z' 'a-z' | grep -oE "(don't|do not|never|please use|instead of|we use|avoid) [a-z ]{3,40}" | sort | uniq -c | sort -rn | head -20
```

## Scoring rubric

Score enforcement, not intent.

| Score | 1 Codebase | 2 Static analysis | 3 Verification | 4 Prose | 5 Human review |
|---|---|---|---|---|---|
| 0 | No boundaries. Several ways to do core jobs. Workarounds widespread. | No linter or type checker in CI, or CI never blocks. | No way for an agent to run and observe the app. | No agent docs, or huge docs full of enforceable rules. | Review is the only safety net. No revert data. |
| 1 | Boundaries exist by convention only. | Stock lint and types block in CI. No custom rules. Loose types. | Unit and integration tests only. A human drives the app to check. | Docs exist. Over 30% of sampled claims are enforceable or restate code. | Every PR needs line-by-line human reading. |
| 2 | Boundaries are tool-enforced. One supported way for most jobs. Legacy paths are tracked. | Strict types. A handful of custom rules whose messages name the fix. Suppressions are rare. | An agent can run the app (e2e or a driver) and attach evidence. Some property or fuzz tests. | Docs are short. Mostly judgment calls. Skills are on-demand, not always-on. | Review focuses on evidence and design. Revert rate is tracked. |
| 3 | Nuanced APIs are hidden behind framework wrappers. Wrong imports fail. No dead code left to copy. | Dozens or more custom rules, added per correction. Ratchets in place. Same command locally and in CI. | A feature map plus a verification skill or CLI driver. Formal or statechart checks on critical flows. | Root files hold only rules that nothing can check. Prose was pruned by evidence (e.g. ablation). | Agents merge most of their own PRs. Revert rate is low and stable. |

Layers 4 and 5 score high when they are **small and doing the right job**, not
when they are large.
