# Trusted tools

`ut doctor` lists what is ready. `ut tool NAME -- ARGS` fetches a pinned tool once and runs it. Everything sits in `~/.cache/ultimate-testing`, outside the project.

| Job | Use |
|---|---|
| Load and latency | `ut load`, which runs `k6` with [load.k6.js](../scripts/load.k6.js) |
| Follow a click to the database | `ut trace`, on OpenTelemetry, a project of the Cloud Native Computing Foundation |
| Old code against new code | `ut compare`, on the counters of macOS and Linux |
| Files that rely on a changed file | `ut neighbours`, with `dependency-cruiser` for JS and TS |
| Page speed | `ut page`, on Google's `lighthouse` |
| Browser | [browser.mjs](../scripts/browser.mjs), built on Playwright and axe-core |
| Generated inputs and action orders | `fast-check` (JS, TS), `hypothesis` (Python) |
| Code security | `semgrep` |
| GitHub workflow files | `zizmor` |
| Secrets | `gitleaks` |
| Dependencies with known holes | `osv-scanner` |
| Browser tests the user keeps | `ut keep`, on the project's own `@playwright/test` |
| Bug video | `ut replay`, on Playwright's own recorder |
| Android | `ut android`, on Google's emulator and `maestro` |
| Slow line, coverage, debugger | `ut hot`, `ut cover`, `ut debug`, built on what Node and Python ship with |
| Lint | the project's own, else `oxlint`, `ruff` |
| Dead code | `knip`, `vulture` |
| Which code holds memory | `memlab`, `memray` |

`ut skill NAME` fetches an expert skill at a fixed commit: `security-audit` (Cloudflare), `security-review` (Anthropic), `web-interface-guidelines` (Vercel), `impeccable` (Paul Bakaus), `postgres` (Supabase, from OpenAI's plugins). Read them as advice. Do not run their scripts.

## Why pins matter

Stars show use, not safety. Trivy has 41k stars, and in March 2026 attackers used stolen credentials to ship a malicious release. So each tool has an exact version, a checksum or a cutoff date for all its packages, and npm install scripts are off.

If `ut` reports a checksum mismatch, stop and tell the user.

Stryker, mutmut and coverage.py are well known but under 5,000 stars. `ut mutate` and `ut cover` do the small part we need.

## Adding a tool

All must be true:

1. 5,000+ GitHub stars, or backed by a large tech company.
2. The repo link comes from the tool's own site or registry page. Names one letter off are a known trick.
3. No open security advisory for the version you pin.
4. That version is at least 7 days old.
5. Nothing already here, in the project or in the standard library does the job.

Then add it to `scripts/tools.json` with its version and hash, and tell the user. Never pipe a web script into a shell.

## What leaves the machine

- `osv-scanner` sends package names and versions to osv.dev. Ask first if the project has private packages.
- `semgrep --config p/default` downloads rules. Code stays local and metrics are off.
- The first use of a tool downloads it. OpenTelemetry takes 64 MB for Node and 27 MB for Java. Its recordings go to a small receiver on this machine and nowhere else.
- `maestro` runs with its usage reports off.
