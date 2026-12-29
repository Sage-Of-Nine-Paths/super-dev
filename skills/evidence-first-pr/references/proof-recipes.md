# Proof recipes

Commands for each bundle item. Pick the ones the change needs. Paths assume `E=evidence/<task>`; create it with `mkdir -p "$E"` and add `evidence/` to `.gitignore` unless the trail must be committed.

## Failing then passing

Run the same command on the parent and on the fix.

```bash
# TS/JS (vitest | jest | node:test)
git stash -u && npx vitest run src/notes/store.test.ts 2>&1 | tee "$E/repro-before.txt"; git stash pop
npx vitest run src/notes/store.test.ts 2>&1 | tee "$E/repro-after.txt"

# Python
git stash -u && pytest tests/test_store.py::test_offline_save -x 2>&1 | tee "$E/repro-before.txt"; git stash pop
pytest tests/test_store.py::test_offline_save -x 2>&1 | tee "$E/repro-after.txt"

# Go / Rust
go test ./notes -run TestOfflineSave -count=1 2>&1 | tee "$E/repro-after.txt"
cargo test offline_save 2>&1 | tee "$E/repro-after.txt"
```

Better: commit the failing test alone first, then the fix, so `git log -p` shows red before green. When stashing is awkward, use `git worktree add ../parent HEAD~1` and run there.

A test is not enough for UI bugs: reproduce in the running app too (feature-map driver), and keep the before screenshot. If the bug does not reproduce on the parent, stop: you have not found it yet.

## Screenshots, snapshots, video

With the `feature-map-verification` reference driver:

```bash
node app-web.mjs launch --url http://127.0.0.1:3000/
node app-web.mjs screenshot "$E/settings-before.png"
node app-web.mjs aria-click --accessible-name "Settings"
node app-web.mjs expect --accessible-name "Settings dialog"
node app-web.mjs snapshot --path "$E/settings-open.aria.yaml"
node app-web.mjs screenshot "$E/settings-open.png"
node app-web.mjs cleanup
```

Video: run the journey in a Playwright context with `recordVideo: { dir: E }` (Node) or `record_video_dir=E` (Python), or Playwright Test with `video: 'on'`. Simulator: `xcrun simctl io booted recordVideo "$E/flow.mp4"`. Android: `adb shell screenrecord`. Terminal: `asciinema rec -c '<cmd>' "$E/run.cast"`. Show the trigger and the stable end state in the same recording.

Before/after on UI: capture the same step on the parent and on the fix with identical viewport and data. For visual parity work, diff instead of eyeballing (`npx playwright test --update-snapshots` on the parent, then compare on the fix; or ImageMagick `compare -metric AE a.png b.png diff.png`).

## Perf with a baseline

```bash
# Command-level: alternating runs, median and range, exported
git worktree add ../parent HEAD~1 && (cd ../parent && <build release>)
hyperfine --warmup 2 --runs 10 -n before '../parent/bin/export big.csv' -n after './bin/export big.csv' \
  --export-markdown "$E/perf-runs.md"

# Find the limiter in a run you do not report
node --cpu-prof --cpu-prof-dir="$E/prof" ./bin/export big.csv      # open .cpuprofile in Chrome DevTools
py-spy record -o "$E/profile.svg" -- python -m app.export big.csv
```

UI: record a Chrome performance trace (Playwright `browser.startTracing` / `stopTracing`, or DevTools), report the user-facing metric (interaction latency, frame time, cold start), not a helper's micro-benchmark. `perf.md` shape:

```markdown
Claim: export p50 is faster on the 60k-row file.
Verdict: faster. p50 41 ms -> 33 ms, median of 7 alternating runs per side, range after 32-35 ms.
Limiter: JSON.stringify on one core (prof/CPU.2026...cpuprofile, 62% self time).
Tuning: both sides release build, same Node, same file, warm FS cache.
Errors: 0 / 14 runs; output byte-identical (sha256 match).
End to end: export is 18% of the "Download CSV" click; click latency 230 -> 222 ms.
```

## Statechart

- With pstack: `/statechart <what the user sees when X>`; it model-checks a TLA+ spec with TLC and renders Mermaid, marking states where a rule breaks.
- Without: read the reducer / state machine / async flow, write `stateDiagram-v2`, label it "drawn from code, not model-checked". Use XState or the Stately tooling if the repo already models state there.
- Cross-check: every arrow you draw should be reachable in the app; drive it, or mark it unreached with the reason.

## Prototypes instead of plans

For a design question, she asks agents to "come back with a demo" rather than a plan. Build 2-3 throwaway variants behind a switcher (query param, flag), drive each with the verify driver, screenshot and measure each, and put the comparison table plus your recommendation in the PR or issue. Say plainly that the prototype is throwaway.

## Blast radius

```markdown
Safe because: `cache.evict()` only removes entries whose `expiresAt < now`.
Level: ran it (scripts/check-evict.mjs imports the shipped cache, seeds live + dead entries, asserts live ones survive; output below).
Risks:
- Serialized cache format read by the Go worker (`worker/cache.go:88`) still expects `ttl`; low likelihood, high cost; check: run worker integration test.
Cleared:
- No other caller of `evict` (`rg -n "evict\(" src/` finds only `src/cache.ts:41`).
```

## After merge

Rerun the decisive check on main and append the result to the decision log or the PR thread. Her loops treat "verified on main after merge" as the last stage.
