#!/usr/bin/env python3
"""Inventory which verification techniques (Sridharan's chart, as shown by Lauren Tan) a repo already has.

Usage: verification_inventory.py ROOT [--json]

Reads dependency manifests, CI files, file names and a few source patterns.
Prints each chart column with present/absent techniques and one piece of evidence each.
Signals are heuristics: "absent" means "no signal found", so confirm before you claim a gap.
Standard library only.
"""
import fnmatch
import json
import os
import re
import sys

SKIP = {"node_modules", ".git", "dist", "build", "out", ".next", ".venv", "venv", "__pycache__",
        "target", "vendor", "coverage", ".tox", ".mypy_cache", ".turbo"}
MANIFESTS = ("package.json", "pyproject.toml", "setup.cfg", "Pipfile", "go.mod", "Cargo.toml",
             "Gemfile", "pom.xml", "build.gradle", "build.gradle.kts", "composer.json")
CI_GLOBS = (".github/workflows/*.y*ml", ".gitlab-ci.yml", ".circleci/config.yml", "Jenkinsfile",
            "azure-pipelines.yml", ".buildkite/*.y*ml")
SRC_EXT = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".py", ".go", ".rs", ".java", ".kt", ".rb")

D, F, C = "dep", "file", "code"
SIGNALS = {
    "PRE-PRODUCTION": {
        "unit tests": [(D, "vitest|jest|mocha|ava|pytest|junit|rspec"), (F, "*_test.go"), (C, r"#\[test\]|node:test")],
        "functional tests": [(F, "*functional*/*"), (F, "tests/functional/*")],
        "component tests": [(D, "@testing-library/[\\w-]+|@playwright/experimental-ct-[\\w-]+|@storybook/test")],
        "fuzz tests": [(D, "atheris|@jazzer.js/core|jazzer|cargo-fuzz|libfuzzer-sys"), (C, r"func Fuzz\w+\(f \*testing\.F\)"), (F, "fuzz/Cargo.toml")],
        "property based tests": [(D, "fast-check|hypothesis|proptest|quickcheck|jqwik|pgregory.net/rapid"), (C, r"testing/quick")],
        "formal verification": [(F, "*.tla"), (F, "*.lean"), (F, "lakefile.*"), (F, "*.dfy"), (F, "*.qnt"), (D, "kani-verifier|creusot|prusti")],
        "static analysis": [(D, "typescript|mypy|pyright|golangci-lint|semgrep|bandit|gosec|staticcheck"), (F, ".golangci.y*ml"), (C, r"codeql-action|\[tool\.(mypy|pyright|importlinter)\]")],
        "mutation tests": [(D, "@stryker-mutator/core|mutmut|cosmic-ray|cargo-mutants|gremlins|pitest"), (F, "stryker.conf*")],
        "coverage tests": [(D, "c8|nyc|@vitest/coverage-v8|pytest-cov|coverage|cargo-tarpaulin|cargo-llvm-cov|jacoco"), (C, r"-coverprofile")],
        "benchmark tests": [(D, "tinybench|benchmark|pytest-benchmark|asv|criterion|divan|mitata"), (C, r"func Benchmark\w+\(b \*testing\.B\)|\bbench\(")],
        "contract tests": [(D, "@pact-foundation/pact|pact-python|pact-go|schemathesis|dredd"), (F, "*.pact.json"), (F, "pacts/*")],
        "lint tests": [(D, "eslint|@biomejs/biome|oxlint|ruff|flake8|pylint|clippy|rubocop"), (F, ".eslintrc*"), (F, "eslint.config.*"), (F, "biome.json*"), (C, r"\[tool\.(ruff|pylint)[\].]")],
        "acceptance tests": [(D, "@cucumber/cucumber|behave|pytest-bdd|godog"), (F, "*.feature")],
        "regression tests": [(F, "*regression*"), (C, r"describe\(['\"]regression|def test_regression|regression_test")],
        "smoke tests": [(F, "*smoke*")],
        "usability tests": [(F, "*usability*")],
        "UI/UX tests": [(D, "@playwright/test|cypress|puppeteer|webdriverio|selenium|@antithesishq/bombadil|chromatic|@argos-ci/[\\w-]+"), (C, r"toHaveScreenshot|toMatchSnapshot")],
        "penetration tests": [(D, "zaproxy|owasp-zap"), (C, r"zaproxy|nuclei")],
        "threat modeling": [(F, "*threat*model*"), (F, "THREAT_MODEL*")],
        "performance tests": [(D, "lighthouse|@lhci/cli|clinic|pyinstrument"), (C, r"performance\.now\(\).*expect|lhci")],
    },
    "DEPLOY": {
        "integration tests": [(D, "testcontainers|@testcontainers/[\\w-]+|supertest"), (F, "tests/integration/*"), (F, "docker-compose.test*")],
        "tap compare": [(D, "diffy|scientist|github-scientist|laboratory")],
        "load tests": [(D, "locust|artillery|autocannon|gatling"), (C, r"from ['\"]k6(/[\w]+)?['\"]|vegeta attack")],
        "shadowing": [(C, r"goreplay|gor --input|traffic-mirror|mirror:")],
        "config tests": [(D, "kubeconform|conftest|checkov|tflint"), (C, r"terraform validate|kubeconform|conftest test|helm lint")],
        "soak tests": [(F, "*soak*")],
    },
    "RELEASE": {
        "canarying": [(C, r"kind:\s*Rollout|flagger|canaryAnalysis|canary:\s*$")],
        "monitoring": [(D, "prom-client|prometheus[_-]client|dd-trace|ddtrace|newrelic|@opentelemetry/sdk-metrics")],
        "traffic shaping": [(C, r"kind:\s*VirtualService|trafficPolicy:|trafficSplit")],
        "feature flagging": [(D, "launchdarkly[\\w-]*|@launchdarkly/[\\w-]+|unleash[\\w-]*|flagsmith|growthbook|@growthbook/[\\w-]+|@openfeature/[\\w-]+|openfeature-sdk|statsig[\\w-]*")],
        "exception tracking": [(D, "@sentry/[\\w-]+|sentry-sdk|bugsnag|rollbar|honeybadger")],
    },
    "POST RELEASE": {
        "teeing": [(C, r"\btee(ing)?\b.*traffic")],
        "profiling": [(D, "pyroscope|@pyroscope/nodejs|py-spy|pprof|@datadog/pprof"), (C, r"net/http/pprof")],
        "logs/events": [(D, "pino|winston|structlog|loguru|zap|zerolog|tracing-subscriber|slog")],
        "chaos testing": [(D, "toxiproxy|chaos-toolkit|chaostoolkit"), (C, r"chaos-mesh|litmuschaos|kind:\s*(PodChaos|NetworkChaos)")],
        "monitoring (SLOs, dashboards)": [(F, "*slo*.y*ml"), (F, "dashboards/*"), (C, r"sloth|openslo")],
        "A/B tests": [(D, "posthog[\\w-]*|posthog-js|@amplitude/experiment[\\w-]*|optimizely[\\w-]*|statsig[\\w-]*|growthbook")],
        "tracing": [(D, "@opentelemetry/[\\w-]+|opentelemetry-[\\w-]+|go.opentelemetry.io/otel|jaeger-client")],
        "dynamic exploration": [(D, "@antithesishq/bombadil|bombadil")],
        "real user monitoring": [(D, "web-vitals|@datadog/browser-rum|@sentry/browser|@newrelic/browser-agent")],
        "auditing": [(C, r"audit_log|auditLog|AuditEvent")],
        "oncall experience": [(F, "runbooks/*"), (F, "*runbook*"), (F, "*oncall*")],
    },
}


def walk(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP and (not d.startswith(".") or d in (".github", ".circleci", ".buildkite"))]
        for n in filenames:
            yield os.path.relpath(os.path.join(dirpath, n), root).replace(os.sep, "/")


def read(root, rel, cap=300_000):
    try:
        with open(os.path.join(root, rel), encoding="utf-8", errors="replace") as fh:
            return fh.read(cap)
    except OSError:
        return ""


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    root = os.path.abspath(sys.argv[1])
    files = list(walk(root))
    manifests = {f: read(root, f) for f in files if os.path.basename(f) in MANIFESTS or fnmatch.fnmatch(os.path.basename(f), "requirements*.txt")}
    ci = {f: read(root, f) for f in files if any(fnmatch.fnmatch(f, g) for g in CI_GLOBS)}
    src = {}
    for f in files:
        if f.endswith(SRC_EXT) or f in ci or f.endswith((".yml", ".yaml", ".toml", ".json")):
            src[f] = read(root, f, 100_000)

    report = {}
    for column, techniques in SIGNALS.items():
        report[column] = {}
        for tech, sigs in techniques.items():
            hit = None
            for kind, pat in sigs:
                if kind == D:
                    rx = re.compile(r"(?<![\w./-])(?:%s)(?![\w-])" % pat, re.I)
                    for f, text in {**manifests, **ci}.items():
                        m = rx.search(text)
                        if m:
                            hit = f"{f}: {m.group(0)}"
                            break
                elif kind == F:
                    for f in files:
                        if fnmatch.fnmatch(f.lower(), pat.lower()) or fnmatch.fnmatch(os.path.basename(f).lower(), pat.lower()):
                            hit = f
                            break
                else:
                    rx = re.compile(pat)
                    for f, text in src.items():
                        m = rx.search(text)
                        if m:
                            hit = f"{f}: {m.group(0)[:60]}"
                            break
                if hit:
                    break
            report[column][tech] = hit

    if "--json" in sys.argv:
        print(json.dumps(report, indent=2))
        return
    for column, techniques in report.items():
        present = sum(1 for v in techniques.values() if v)
        print(f"\n## {column} ({present}/{len(techniques)} with a signal)")
        for tech, hit in techniques.items():
            print(f"  [{'x' if hit else ' '}] {tech}" + (f"  <- {hit}" if hit else ""))
    print("\nSignals are heuristics. Confirm each [x] runs in CI, and each [ ] is truly absent, before planning.")


if __name__ == "__main__":
    main()
