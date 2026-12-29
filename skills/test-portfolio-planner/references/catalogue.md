# Verification technique catalogue

The 42 techniques here follow the chart Lauren Tan showed at 12:37 in "All Code Is Slop (Except Mine)" (AI Engineer Code Summit 2026). The chart is **Cindy Sridharan's (@copyconstruct)**, which Tan redrew from Sridharan's Nov 5, 2026 tweet. Sridharan's caption says a mix of these techniques is what she needs in order to trust agent-generated code. Tan's comment while it was on screen: none of these are new; they used to be too expensive to understand, write and maintain, and agents cut that cost, so this is "a golden age of software testing and verification".

The chart lists only the names. Everything below them (what each catches, cost, agent guidance, tools) is this skill's own synthesis, not something from the chart or the talk.

**Cost key.** S = setup effort the first time. R = run time per check. Tokens = rough agent spend to write and maintain it. Each of the three is rated L (low), M (medium) or H (high).
**Run** = a command an agent can execute. Production-column techniques usually can't be run by the agent against prod. For those, the agent writes the config, the alert or the flag, plus a pre-prod check that the config is valid.

---

## PRE-PRODUCTION

### Unit tests
- **Catches:** wrong results from a single function or module for chosen inputs. Regressions in pure logic.
- **Cost:** S L · R L (ms) · Tokens L.
- **Agents use when:** almost always, for new logic with a clear input→output contract. Assert behaviour, not internals (pstack test-behavior-not-implementation). Skip it for glue code that only wires things together, where integration tests catch more.
- **Tools:** TS: Vitest, Jest, `node:test`. Py: pytest. Go: `go test`. Rust: `cargo test`.
- **Run:** `npx vitest run src/x.test.ts` · `pytest tests/test_x.py -q` · `go test ./pkg/x` · `cargo test x`.

### Functional tests
- **Catches:** a feature not meeting its spec through its public interface (an API endpoint, a CLI command, a service method), across several units.
- **Cost:** S M · R L–M · Tokens M.
- **Agents use when:** the change touches a user-visible capability. Drive the capability the way its caller does.
- **Tools:** the same runners as unit tests, plus an HTTP client (supertest, httpx/`TestClient`, `net/http/httptest`) or a CLI harness (pexpect, execa).
- **Run:** `pytest tests/functional -q` · `npx vitest run tests/functional`.

### Component tests
- **Catches:** UI component rendering and interaction bugs in isolation: props → DOM, events → callbacks, state transitions.
- **Cost:** S M · R L–M · Tokens M.
- **Agents use when:** a UI component's behaviour changes. Query by role and accessible name, not CSS classes.
- **Tools:** Testing Library (React/Vue/Svelte), Playwright component testing, Storybook interaction tests, Vitest browser mode.
- **Run:** `npx vitest run --browser` · `npx playwright test -c playwright-ct.config.ts`.

### Fuzz tests
- **Catches:** crashes, hangs, panics, memory errors and assertion failures on malformed or unexpected input. Parsers, decoders and protocol handlers are the classic targets.
- **Cost:** S M · R M–H (minutes to hours, time-boxed) · Tokens M.
- **Agents use when:** code parses untrusted bytes or strings, or is `unsafe`/native. Keep the corpus and every crashing input as a regression case.
- **Tools:** Go: native `go test -fuzz`. Rust: cargo-fuzz (libFuzzer), afl.rs. Py: Atheris. JS: Jazzer.js. C/C++: libFuzzer, AFL++. Whole app: release fuzzing by driving the UI (see Dynamic exploration).
- **Run:** `go test -fuzz=FuzzParse -fuzztime=60s ./parser` · `cargo fuzz run parse -- -max_total_time=60`.

### Property-based tests
- **Catches:** edge cases nobody wrote by hand. The generator searches the input space for a counterexample to a stated rule and shrinks it to a minimal case. Common property shapes: roundtrip (decode∘encode = id), oracle or differential (new = old), invariant, idempotence, metamorphic. Model-based or stateful PBT checks sequences of operations against a simple model.
- **Cost:** S L–M · R L–M · Tokens M (the effort is choosing good properties).
- **Agents use when:** the logic has a law that is easy to state: serialisers, data structures, reducers, permissions, money and time arithmetic, refactors (old vs new as an oracle). Tan has suggested going as far as property-testing every past bug (her "delusional prompts" post). Never weaken a property to get a pass. Show it failing on a mutant (see Mutation tests).
- **Tools:** TS: fast-check (`fc.assert`, `fc.commands` for stateful). Py: Hypothesis (`@given`, `RuleBasedStateMachine`). Rust: proptest, quickcheck. Go: `pgregory.net/rapid`. JVM: jqwik. UI: Bombadil (see UI/UX tests).
- **Run:** `npx vitest run src/codec.prop.test.ts` · `pytest tests/test_props.py --hypothesis-show-statistics`.

### Formal verification
- **Catches:** design bugs over **every** state in a stated scope: bad interleavings, lost updates, deadlocks, unhandled states (TLA+ model checking), or a property of an algorithm for all inputs (proofs). Tan's examples: TLA+ for notifications across devices and platforms, Lean for a virtualization library's no-flicker, no-jitter property. Her slide says TLA+ checks "that all states are correctly handled".
- **Cost:** S H · R M (TLC runs from seconds to minutes) · Tokens H. Tan called it "very promising" and also "not a silver bullet", another layer. Her later post adds that it proves conformance to the spec, not that the spec is right, and that she always confirms with an empirical run.
- **Agents use when:** concurrency, retries, distributed or multi-device state, lifecycle state machines, or a core algorithm whose bugs surface as rare glitches. That is, where a bug costs most and tests reach least. Every invariant must be shown to fail on a broken variant of the model.
- **Tools:** TLA+/TLC, Apalache, Quint (state machines). Lean 4, Dafny, Verus, Kani (code and algorithms). If pstack is installed: **create-formal-verification-skill** (picks the target and the tool, and leaves a project-local skill) and **statechart** (runs TLC or Lean and draws the result as Mermaid, with the shortest bug paths, for review next to screenshots). XState + `xstate/graph` for model-based tests from a statechart.
- **Run:** `java -cp tla2tools.jar tlc2.TLC -config Spec.cfg Spec.tla` · `<pstack>/skills/statechart/scripts/statechart Spec.tla --out /tmp/sc` · `lake build`.

### Static analysis
- **Catches:** type errors, null and undefined misuse, unreachable code, taint flows (injection), known-bad API use, without running the code.
- **Cost:** S L–M · R L · Tokens L. This is the second layer of the poteto pyramid and one of its two deterministic layers.
- **Agents use when:** always, as the first gate. Tighten it (strict mode, `noUncheckedIndexedAccess`, mypy `--strict` on core packages) rather than adding tests for things the type system can reject.
- **Tools:** TS: `tsc --noEmit`. Py: mypy, pyright. Go: `go vet`, staticcheck. Rust: the compiler plus clippy. Multi-language: Semgrep, CodeQL.
- **Run:** `npx tsc --noEmit` · `mypy src` · `staticcheck ./...` · `cargo clippy -- -D warnings` · `semgrep --config auto --error`.

### Mutation tests
- **Catches:** **weak tests**. The tool changes the code (flips a condition, drops a call) and checks whether any test fails. Surviving mutants are behaviour that no test pins down.
- **Cost:** S L · R H (many test runs, so scope it to changed files) · Tokens L–M.
- **Agents use when:** to prove that a new or changed test suite can fail, after an agent wrote the tests (agent-written tests often assert what the code does rather than what it should do), and on critical modules. Run it on the diff only.
- **Tools:** TS/JS: StrykerJS (`--mutate` for a file glob). Py: mutmut, cosmic-ray. Rust: cargo-mutants (`--in-diff`). Go: gremlins. JVM: PIT.
- **Run:** `npx stryker run --mutate "src/billing/**/*.ts"` · `mutmut run --paths-to-mutate src/billing/` · `cargo mutants --in-diff <(git diff main)`.

### Coverage tests
- **Catches:** code that no test executes. It does not show that the executed code was checked (mutation testing does that).
- **Cost:** S L · R L · Tokens L.
- **Agents use when:** to find untested branches in the changed lines (diff coverage), not to chase a global percentage.
- **Tools:** TS: `vitest --coverage` (v8), c8, nyc. Py: coverage.py / pytest-cov plus diff-cover. Go: `-coverprofile`. Rust: cargo-llvm-cov.
- **Run:** `pytest --cov=src --cov-report=xml && diff-cover coverage.xml --compare-branch=origin/main --fail-under=90`.

### Benchmark tests
- **Catches:** performance regressions in hot code paths (ns/op, allocations/op) relative to a baseline.
- **Cost:** S M · R M · Tokens M. Results are noisy, so compare against a baseline on the same machine with several runs.
- **Agents use when:** the change touches a hot path, a data structure, or something users feel (Tan's team tracks startup, typing latency and chat switching against a May baseline). Pair with allocation asserts on `*.hot.*` files.
- **Tools:** TS: Vitest bench, tinybench, mitata. Py: pytest-benchmark, asv. Go: `go test -bench -benchmem` plus benchstat. Rust: criterion, divan.
- **Run:** `go test -bench=. -benchmem -count=10 ./sim > new.txt && benchstat old.txt new.txt`.

### Contract tests
- **Catches:** breaking changes between a consumer and a provider (an API, an event schema, IPC) before deploy. Field renames, type changes, removed endpoints.
- **Cost:** S M–H · R L–M · Tokens M.
- **Agents use when:** two deployables evolve separately (services, mobile vs backend, plugin APIs, Electron main↔renderer IPC). For one deployable, a shared typed schema plus static analysis is cheaper.
- **Tools:** Pact (JS, Python, Go, Rust, JVM) with a broker or pactflow. OpenAPI-driven: Schemathesis (also does property-based API fuzzing), Dredd. Schema diffing: oasdiff, buf breaking (protobuf).
- **Run:** `npx vitest run tests/pact` · `schemathesis run openapi.yaml --url http://localhost:8000` · `buf breaking --against .git#branch=main`.

### Lint tests
- **Catches:** banned patterns, style drift, known agent mistakes encoded as rules (Tan's team: 7 → 167 encoded corrections from Jul to Nov), architecture boundary breaks.
- **Cost:** S L per rule · R L · Tokens L.
- **Agents use when:** every time an agent is corrected for a mechanical mistake ("lint against it or categorically eliminate the problem"). Messages should name the fix. Prove each rule fails on a bad fixture.
- **Tools:** ESLint (`no-restricted-syntax`, custom rules), oxlint, Biome. Ruff, pylint. golangci-lint. clippy. ast-grep and Semgrep for any language. dependency-cruiser and import-linter for boundaries (see the `agent-ready-architecture` skill).
- **Run:** `npx eslint . --max-warnings 0` · `ruff check .` · `ast-grep scan`.

### Acceptance tests
- **Catches:** a gap between what was asked for and what was built, judged against the requester's acceptance criteria through the real UI or API.
- **Cost:** S M–H · R M · Tokens M.
- **Agents use when:** a feature has explicit acceptance criteria (a ticket, a spec). Write one check per criterion, in the requester's words. This is where pstack's feature map ("what features exist → how users reach it → what proves it works") pays off.
- **Tools:** Playwright or Cypress against the real app. Cucumber, pytest-bdd or behave if the team writes Gherkin. pstack **create-verification-skill** for an app-driving CLI and a feature map.
- **Run:** `npx playwright test tests/acceptance/<feature>.spec.ts`.

### Regression tests
- **Catches:** the return of a specific bug that was already fixed.
- **Cost:** S L · R L · Tokens L.
- **Agents use when:** for every bug fix with a cheap test path. Write the failing test first, then the fix, and land them in that order (pstack **tdd**). Skip it when the only possible test would be brittle or expensive, and use the closest executable check instead.
- **Tools:** the unit or functional runner. Store minimised fuzz and PBT counterexamples as fixed cases (Hypothesis `@example`, fast-check `examples`, a Go fuzz corpus in `testdata/fuzz`).
- **Run:** `pytest tests/test_issue_1234.py` (it fails on the parent commit and passes on the fix).

### Smoke tests
- **Catches:** "is it on fire?". The build doesn't start, the main screen doesn't render, health checks fail.
- **Cost:** S L · R L (seconds) · Tokens L.
- **Agents use when:** after every build and every deploy, before slower suites. A launch-the-app, open-the-main-view, screenshot step from a verification skill is a smoke test.
- **Tools:** Playwright (one spec, tagged `@smoke`), a curl health check, a CLI `--version` / `--help` run, Electron launch via Playwright `_electron`.
- **Run:** `npx playwright test --grep @smoke` · `curl -fsS localhost:8080/healthz`.

### Usability tests
- **Catches:** a flow that works but confuses people: unclear labels, too many steps, dead ends.
- **Cost:** S M · R H (needs people) · Tokens L–M.
- **Agents use when:** agents can prepare the protocol, run heuristic reviews, and check accessible names and step counts against the feature map. Real usability findings still come from humans. Don't claim this technique was covered by automation alone.
- **Tools:** an accessibility-tree walk via Playwright or CDP, axe-core for accessibility, session replays (PostHog, FullStory) after release.
- **Run:** `npx playwright test tests/a11y` (with `@axe-core/playwright`).

### UI/UX tests
- **Catches:** visual regressions (layout, theme, z-index), broken interactions, UI states that no scripted test reached.
- **Cost:** S M · R M · Tokens M. Screenshot baselines flake on fonts and animation, so pin both.
- **Agents use when:** any visible change. Three layers: (1) drive the real app and capture screenshots or video as evidence (Tan: review now means reviewing verification artifacts); (2) screenshot diffs against approved baselines; (3) **UI property-based testing** with Bombadil, which Tan's team uses and which caught real UI bugs: random action sequences checked against properties like "a spinner never stays after the result arrives".
- **Tools:** Playwright `expect(page).toHaveScreenshot()`, Storybook + Chromatic, Argos. Bombadil (github.com/antithesishq/bombadil, web and terminal UIs; run `bombadil skill show writing-specifications` for version-matched guidance). pstack visual-parity playbook for pixel-exact ports.
- **Run:** `npx playwright test --update-snapshots=none` · `bombadil --help` (check the installed version's subcommands before scripting).

### Penetration tests
- **Catches:** exploitable vulnerabilities from an attacker's point of view: auth bypass, injection, SSRF, IDOR.
- **Cost:** S M–H · R M–H · Tokens M–H.
- **Agents use when:** for auth, payments, multi-tenant data access, or new public endpoints. Agents can run DAST scanners against a local or staging build and write exploit-shaped regression tests for each finding. Only test systems the user owns and has authorised.
- **Tools:** OWASP ZAP (baseline scan), nuclei, Burp (manual). Language SAST as a complement: Semgrep, Bandit, gosec. Dependency CVEs: `npm audit`, pip-audit, govulncheck, cargo-audit.
- **Run:** `docker run -t ghcr.io/zaproxy/zaproxy:stable zap-baseline.py -t http://localhost:3000` · `govulncheck ./...` · `pip-audit`.

### Threat modeling
- **Catches:** design-level security gaps before code exists: unprotected trust boundaries, missing authz checks, data exposure paths.
- **Cost:** S M · R — (a document plus review) · Tokens M.
- **Agents use when:** a change adds a trust boundary (a new external input, a new permission, new data storage). Produce a short STRIDE table per boundary, and turn each "mitigated by X" into a test or lint that proves X.
- **Tools:** STRIDE worksheet, OWASP Threat Dragon, pytm (threat model as code).
- **Run:** `python tm.py --report` (pytm). Otherwise the deliverable is a table whose mitigations link to checks.

### Performance tests
- **Catches:** user-facing latency, throughput, memory or bundle-size regressions at the feature level, not per function.
- **Cost:** S M · R M · Tokens M.
- **Agents use when:** whenever the change could affect what users feel. Tan's team shows "velocity without compromise" with a table of startup, typing, open, switch and resource metrics compared against a baseline. In tibo.dog, the build fails if the first download exceeds its budget.
- **Tools:** Lighthouse CI, size-limit / bundlesize, Playwright plus CDP Performance metrics, `hyperfine` for CLIs, pyinstrument / py-spy.
- **Run:** `npx size-limit` · `npx lhci autorun` · `hyperfine 'app --version'`.

---

## TESTING IN PRODUCTION: DEPLOY

### Integration tests
- **Catches:** wrong assumptions at real boundaries: DB queries against the real engine, queues, caches, third-party sandboxes, network timeouts.
- **Cost:** S M · R M · Tokens M.
- **Agents use when:** the change crosses a process or network boundary. Use real dependencies in containers rather than mocks. Use mocks only where a production boundary already isolates the external system.
- **Tools:** Testcontainers (JS, Python, Go, Rust, JVM), docker compose test profiles, LocalStack, ephemeral preview environments.
- **Run:** `pytest tests/integration -q` (with a testcontainers fixture) · `go test -tags=integration ./...`.

### Tap compare
- **Catches:** behavioural differences between the old and new implementation on real traffic. Captured requests are replayed to both, and the responses diffed.
- **Cost:** S H · R M · Tokens M.
- **Agents use when:** rewrites and migrations where "same output as before" is the spec (a new query engine, a language port, Tan's aside about a possible Rust rewrite). Offline, a differential property test with old = oracle is the cheap version.
- **Tools:** Diffy (Twitter/OpenDiffy), GitHub Scientist (Ruby) and its ports (`scientist` for Python and Node), GoReplay for capture and replay.
- **Run (pre-prod version):** a property test asserting `new(x) == old(x)` over generated `x`.

### Load tests
- **Catches:** throughput limits, latency under concurrency, connection-pool exhaustion, lock contention.
- **Cost:** S M · R M · Tokens M.
- **Agents use when:** new endpoints with expected traffic, changes to hot queries, capacity planning. Encode SLOs as thresholds so the run fails by itself.
- **Tools:** k6 (JS scripts, thresholds), Locust (Python), Artillery, Gatling, vegeta, autocannon.
- **Run:** `k6 run --vus 50 --duration 2m load.js` (with `thresholds: { http_req_duration: ['p(95)<300'] }`) · `locust -f locustfile.py --headless -u 50 -r 5 -t 2m`.

### Shadowing
- **Catches:** failures of a new version under real production traffic without user impact. Traffic is mirrored, and the responses are discarded.
- **Cost:** S H · R continuous · Tokens L–M.
- **Agents use when:** high-risk backend changes where synthetic load misses real request shapes. The agent writes the mirror config and the comparison dashboards, and humans turn it on.
- **Tools:** Istio/Envoy request mirroring, NGINX `mirror`, GoReplay, AWS VPC traffic mirroring.
- **Run (pre-prod):** validate the mirror config (`istioctl analyze`), and replay a captured sample against staging.

### Config tests
- **Catches:** invalid or dangerous configuration (Kubernetes manifests, Terraform, feature-flag defaults, env vars) before it ships. Config changes are a common cause of outages.
- **Cost:** S L · R L · Tokens L.
- **Agents use when:** any infrastructure or config diff. Parse config at the boundary into typed models (pstack boundary-discipline) and test the parser.
- **Tools:** kubeconform, `helm lint`, `terraform validate` plus tflint, checkov, Conftest (OPA/Rego policies), JSON Schema validation, a typed settings loader (pydantic-settings, zod, envconfig).
- **Run:** `kubeconform -strict k8s/` · `terraform validate && tflint` · `conftest test deploy/`.

### Soak tests
- **Catches:** problems that only appear over time: memory leaks, file-descriptor and connection leaks, cache growth, timer accumulation (Tan's Cursor example: 183 timers causing major GC and jank).
- **Cost:** S M · R H (hours) · Tokens L.
- **Agents use when:** long-running processes (desktop apps, daemons, servers) with lifecycle or caching changes. Check heap snapshots or RSS at intervals and assert that the slope is flat.
- **Tools:** k6 or Locust run for hours, Playwright loops plus CDP heap snapshots for Electron and web, `/proc` RSS sampling, Go `pprof` heap diffs.
- **Run:** `k6 run --duration 4h soak.js` · a Playwright script that repeats a user flow N times and records `performance.memory` or CDP `HeapProfiler` samples.

---

## TESTING IN PRODUCTION: RELEASE

### Canarying
- **Catches:** regressions that appear only with real users and real data, detected on a small slice before full rollout.
- **Cost:** S H (platform) · R continuous · Tokens L.
- **Agents use when:** the platform exists. Then every risky deploy should name its canary metrics and its rollback threshold. A desktop-app equivalent is a staged rollout percentage or an early-access channel.
- **Tools:** Argo Rollouts, Flagger, Spinnaker/Kayenta, cloud-provider deployment strategies, app-store or updater staged rollouts.
- **Run (pre-prod):** `kubectl argo rollouts lint rollout.yaml`, plus a written analysis template naming the metrics.

### Monitoring
- **Catches:** errors, latency and saturation moving off baseline right after release.
- **Cost:** S M · R continuous · Tokens L.
- **Agents use when:** each new feature or endpoint should emit the metrics that would show it broken (RED: rate, errors, duration), and each risky release should name the dashboard to watch. Agents can assert in tests that the metric is emitted.
- **Tools:** Prometheus + Grafana, Datadog, OpenTelemetry metrics, CloudWatch.
- **Run (pre-prod):** a test that scrapes `/metrics` after exercising the feature and asserts the counter increased.

### Traffic shaping
- **Catches:** blast radius. It limits exposure (by percentage, region or tenant) so a bad release hurts fewer users, and enables gradual shifts.
- **Cost:** S H · R continuous · Tokens L.
- **Agents use when:** for migrations between backends and for rollouts by region or tenant. The agent writes the weights and the shift schedule.
- **Tools:** Istio/Envoy weighted routing, Linkerd SMI TrafficSplit, cloud load balancers, Cloudflare/Fastly rules.
- **Run (pre-prod):** `istioctl analyze`, and validate the weights in config tests.

### Feature flagging
- **Catches:** nothing by itself. It decouples deploy from release, so a bad feature can be turned off without a redeploy. It also lets you test both paths.
- **Cost:** S L–M · R L · Tokens L. Stale flags are tech debt (each copy makes the next copy more likely), so delete flags after rollout.
- **Agents use when:** for risky user-facing changes and for gradual exposure. Test both the flag-on and flag-off paths. Add a removal task with a date.
- **Tools:** OpenFeature SDKs with any provider, LaunchDarkly, Unleash, Flagsmith, GrowthBook, Statsig.
- **Run:** a test matrix over the flag values (`test.each([true, false])`, `@pytest.mark.parametrize("flag", [True, False])`).

### Exception tracking
- **Catches:** new or spiking crashes and unhandled errors in real use, grouped by release.
- **Cost:** S L · R continuous · Tokens L.
- **Agents use when:** always, for shipped apps. Tag events with the release version so a regression is attributable to a release. Tan's outer loop starts agents from Datadog/Sentry alerts, so these events can feed a fix loop, but only once the inner loop is trustworthy ("don't automate a bad loop").
- **Tools:** Sentry, Bugsnag, Rollbar, Datadog Error Tracking, Crashpad/Breakpad for native crashes.
- **Run (pre-prod):** a test that throws in a sandboxed build and asserts that the SDK captured the event (most SDKs support a test transport).

---

## TESTING IN PRODUCTION: POST RELEASE

### Teeing
- **Catches:** differences between systems by duplicating production writes or events to a second system (for example, a new datastore) and comparing them over time.
- **Cost:** S H · R continuous · Tokens M.
- **Agents use when:** for data-store migrations and for building a new pipeline in parallel. The agent writes the dual-write, the comparison job and the reconciliation report.
- **Tools:** dual-write wrappers, Kafka topic fan-out, CDC (Debezium) into the new system, scheduled diff jobs.
- **Run (pre-prod):** an integration test asserting that both sinks receive identical records for a fixture stream.

### Profiling
- **Catches:** where time and memory actually go in production. It finds hot spots that benchmarks didn't model.
- **Cost:** S L–M · R continuous (low overhead) · Tokens L.
- **Agents use when:** performance complaints or regressions. Capture a profile, reduce it to the smoking gun, and map it to source (pstack's runtime-forensics playbook does this with CDP).
- **Tools:** Pyroscope / Grafana continuous profiling, Datadog Profiler, Go `pprof`, py-spy, Chrome DevTools / CDP CPU profiles and heap snapshots for Electron and web.
- **Run:** `py-spy record -o profile.svg --pid <pid>` · `go tool pprof http://localhost:6060/debug/pprof/profile?seconds=30`.

### Logs/events
- **Catches:** what happened, after the fact. Structured events make failures searchable and countable.
- **Cost:** S L · R continuous · Tokens L.
- **Agents use when:** each new code path that can fail should emit a structured event with stable keys. Agents can assert in tests that the event is logged with the right fields. Logs are behaviour that operators observe.
- **Tools:** pino, winston, structlog, loguru, zap, zerolog, slog, `tracing` (Rust). Aggregators: Loki, Elasticsearch, Datadog Logs.
- **Run:** a test with a captured logger (pytest `caplog`, a pino destination stream) asserting the event's shape.

### Chaos testing
- **Catches:** missing resilience: no retry or timeout, cascading failure, bad failover, data loss when a dependency dies.
- **Cost:** S H · R M · Tokens M.
- **Agents use when:** for systems that claim resilience (retries, failover, queues). Start in staging with one fault at a time and a stated hypothesis ("p95 stays under X when the DB is 200 ms slower"). Deterministic simulation testing (FoundationDB, TigerBeetle, Antithesis style) is the pre-prod, reproducible form.
- **Tools:** Toxiproxy (in tests), Chaos Mesh and LitmusChaos (Kubernetes), AWS FIS, Gremlin. Deterministic simulation: madsim (Rust), Antithesis (paid).
- **Run:** a Toxiproxy-backed integration test that adds latency or a reset and asserts on the observable outcome.

### Monitoring (post release)
- **Catches:** slow drift after release: SLO burn, gradual latency creep, resource growth (Tan's table honestly shows idle memory +12% and startup JS+CSS +285% since May).
- **Cost:** S M · R continuous · Tokens L.
- **Agents use when:** to define SLOs and burn-rate alerts for new user-facing capabilities, and to compare release-over-release dashboards.
- **Tools:** Sloth / OpenSLO, Grafana, Datadog SLOs, Prometheus alerting rules.
- **Run (pre-prod):** `promtool check rules alerts.yml` and `promtool test rules alerts_test.yml`.

### A/B tests
- **Catches:** whether a change actually improves the outcome it was meant to improve, by statistical comparison against control.
- **Cost:** S M · R days to weeks · Tokens L.
- **Agents use when:** product changes with a measurable goal. The agent writes the experiment config, the exposure event and the guardrail metrics. It doesn't call a result before the planned sample size is reached.
- **Tools:** GrowthBook, Statsig, PostHog experiments, Optimizely, Eppo.
- **Run (pre-prod):** a test that exposure events fire once per user per experiment.

### Tracing
- **Catches:** where a request spends time and fails across services and threads. It finds hidden fan-out, N+1 calls and retry storms.
- **Cost:** S M · R continuous · Tokens L.
- **Agents use when:** cross-service or cross-process flows (including Electron main↔renderer IPC). Add spans at the boundaries, and assert in an integration test that the expected spans exist.
- **Tools:** OpenTelemetry SDKs plus Jaeger, Tempo, Honeycomb or Datadog APM.
- **Run:** an integration test with an in-memory span exporter asserting the span names and parent links.

### Dynamic exploration
- **Catches:** bugs no one scripted. An automated agent or fuzzer explores the running product like a user. Tan's outer loop: on every release cut, a project fuzzes the whole build by using it like a real user, opens fix PRs and automerges them. The fuzz report on her slide separates NEW from PRE-EXISTING bugs by severity, against the previous release.
- **Cost:** S M–H · R H · Tokens H.
- **Agents use when:** **only after** the inner loop is trustworthy (codebase constraints, lint, a verification skill). "Improve your loop before automating!" Otherwise it automates slop.
- **Tools:** Bombadil (UI property fuzzing), Playwright- or CDP-driven agent sessions using a pstack **create-verification-skill** app driver, Antithesis.
- **Run:** a scheduled job that launches the build, explores via the driver, dedupes findings against the previous release, and files one issue per bug.

### Real user monitoring
- **Catches:** what real users experience on real devices and networks: Core Web Vitals, long tasks, slow interactions, client errors.
- **Cost:** S L · R continuous · Tokens L.
- **Agents use when:** client apps. Instrument the interactions the feature map lists, and tag them by release.
- **Tools:** `web-vitals`, Sentry Performance, Datadog RUM, New Relic Browser, Electron `performance` APIs reported to your backend.
- **Run (pre-prod):** a Playwright test asserting that the RUM beacon fires with the expected interaction name.

### Auditing
- **Catches:** who did what and when, for security, compliance and incident forensics. It also catches unauthorised actions after the fact.
- **Cost:** S M · R continuous · Tokens L.
- **Agents use when:** for any privileged or data-changing action (admin tools, permission changes, exports). Assert in tests that each such action writes an audit record that can't be skipped.
- **Tools:** an append-only audit table or stream, cloud audit logs (CloudTrail, GCP Audit Logs), pgAudit.
- **Run:** an integration test performing the action and asserting that the audit row exists with actor, action, target and timestamp.

### Oncall experience
- **Catches:** whether a human (or agent) can diagnose and fix a failure quickly: missing runbooks, noisy alerts, alerts without context.
- **Cost:** S M · R per incident · Tokens L–M.
- **Agents use when:** to link every new alert to a runbook, to dry-run the runbook in staging, and to review alert noise after incidents. Tan's team posts automated fuzz findings into a team thread, one reply per bug, which is a form of oncall ergonomics for agent output.
- **Tools:** PagerDuty / Opsgenie / incident.io, runbooks in the repo, alert linting (`promtool`), game days.
- **Run (pre-prod):** a script asserting that every alert rule has a `runbook_url` annotation that resolves to a file in the repo.
