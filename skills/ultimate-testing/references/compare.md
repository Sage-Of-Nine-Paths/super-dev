# Compare old code with new code

Use this before you say "nothing got slower". It runs both versions on this computer, side by side.

```
ut neighbours src/price.js
ut compare --base main --start "npm start" --url /api/cart --url 'POST /api/quote {"id": 1}'
ut compare --base HEAD~1 --run "python3 job.py" --name job
```

The new side is your folder, with uncommitted work. `--head REF` picks a commit instead.

## How it works

1. It makes three copies: the old code, the new code, and the old code again. The gap between the two old copies is the noise.
2. Each round starts all three fresh, in a new order. It warms them up, then sends each request to all three in turn.
3. One start counts as one sample. Seven rounds of one URL take about two minutes.

Copies and apps are removed at the end, also when the run is stopped.

## Set it up

- Use a production build: `--build "npm run build"`.
- The app must listen on the port it is given. `{port}` is filled in, and `PORT` is set. `--ready /health` names a path that answers once the app is up.
- **All three run at once, so give each its own data.** `{side}` becomes old, new or same: `--start "DB_FILE=/tmp/shop-{side}.db npm start"`. Use test data only.
- Requests that write use up test data. `--prepare "COMMAND"` runs before every start and can reset it. Each round also sends up to 300 warm-up requests per URL.
- Files hidden from git, such as `.env.test`, are not copied. Add `--link .env.test`. Check first that it points at a local test database.
- When the lockfile differs, or installed packages lead back to your folder, the copy installs its own. Set the command with `--install`.
- `--margin 5` is the change, in percent, that would still be fine. Choose it before the run.

## Read the answer

| Verdict | Meaning |
|---|---|
| no worse than 5% | the whole range is below the margin |
| slower, larger, more | worse, and more than the noise |
| faster, smaller, less | better, and more than the noise |
| cannot tell | the run could not decide. This is not a pass |

- Exit code: 0 all fine, 1 something is worse, 3 something is undecided, 2 the run failed. Start-up may differ by 50 ms and memory by 5 MB before it counts. The verdict says so.
- Undecided? Close other programs and use `--rounds 15`. Do not repeat the same run until it passes. That finds luck.
- CPU instructions hardly move with noise, so they show small changes. They miss waiting on a database, the network or a lock.
- p95 needs 200 requests per start. Raise `--seconds` for slow routes.
- Requests go one at a time. For trouble that needs a crowd, add `--parallel 8`, then use `ut load`.
- Times include about 0.1 ms of our own client, so a very fast route shows a smaller change than it has.

Tell the user only what was decided, with the range: "usual time +0.6%, between -1.9% and +3.2%".

## Neighbours

`ut neighbours FILES` lists who imports the changed files, who uses the same tables, the flows and the routes. Compare up to five of those routes too, main flows first. JS and TS use dependency-cruiser. TypeScript needs the project's packages installed. Exit code 3 means some files could not be traced, so trace them yourself.

## Cost of our probe

`ut cost --probe node --start "npm start" --url /api/cart` shows what the probe adds to each request. It runs in your folder, three copies at once. Never compare a time taken with the probe to one without.

## Other languages

`ut compare` works for any language that has a start command or a run command. For one function, use the language's own tool:

- Go: `go test -bench . -count 10` on both versions, then `benchstat old.txt new.txt`
- Java, Kotlin: JMH. .NET: BenchmarkDotNet. C++: Google Benchmark
- Rust: `cargo bench`

Switch between old and new, ten runs each. Prove the setup first: add a loop that makes the new side 20% slower and check that it is found. Then compare the old code with itself and check that nothing is found. Save numbers with `ut metric NAME VALUE UNIT`.

## Not tested

Linux: the code reads `/proc` and `perf stat`, but has run only on macOS. Not tried: Windows, monorepos, Docker apps, and installs with pnpm, yarn, bun, uv or poetry.
