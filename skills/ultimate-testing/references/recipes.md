# Recipes

For a language or tool the scripts do not cover, such as Go, Rust or PHP, you write the test. For a store, queue or device, start with [any part](parts.md). A recipe keeps what worked, so the next run does not start over.

## Before you write

```
ut recipe list go
ut recipe show go-benchmark
```

Read the command before you run it. If it fits, use it and prove it again here.

## Write one

1. Use the language's own tool first. See [stacks](stacks.md). Then the project's tool. Add a new one only under the rules in [tools](tools.md).
2. `ut worktree recipe`, and work there.
3. Write the smallest test or harness. It must end with 0 on a pass and another code on a failure. For a speed or memory check, set a limit in the harness and fail above it.
4. Take values from flags or environment variables, not from this project's names.
5. Save it. This runs the proof:

```
ut recipe save --cwd WORKTREE <<'JSON'
{"name": "go-race", "language": "Go", "tool": "go test", "job": "find data races",
 "command": "go test -race -count=1 ./...", "version": "go version",
 "read": "exit 0 is a pass. 'DATA RACE' names both lines.",
 "build": "go build ./...", "files": ["race_test.go"],
 "break": {"file": "store.go", "old": "s.mu.Lock()\n\tdefer s.mu.Unlock()", "new": "", "why": "no lock"}}
JSON
```

`ut` runs the command twice. Both runs must pass. Then it makes the break and runs again. That run must fail. The file is put back. If any part goes wrong, nothing is saved.

- `build` proves that the broken code still builds. It is needed for each language except Python, JavaScript, Ruby, PHP and shell. Without it, a build error would look like a caught bug. For a language with nothing to compile, write `"build": "none"`.
- `old` must appear exactly once in the file.
- `files` are the harness files to keep, each under 20 KB.

## Save the numbers

Print them, then `ut metric checkout.p95 41.2 ms`. Start the name with the flow id, so the table in [queue](queue.md) finds it. Use the same units as the other tools: ms, s, MB, MB/min, count, %, KB, bytes. Never save a time taken with a profiler or tracer on.

## Share it with other repos

`ut recipe share NAME` prints the exact text and saves nothing. Show it to the user. After a yes, add `--yes`. It then goes to `~/.ultimate-testing/`, on this computer only.

It refuses passwords, emails, home folders, inside addresses, and names of this project, its files and its people. The check knows names, not meaning. Read the harness yourself, and do not share business rules.

When a shared recipe has worked in two repos, suggest it to the user as part of the skill: `ut remember --lesson worked --text ... --edit "references/stacks.md: ..."`.

## Tested so far

The save was run with a small shell check, and the proof step (`ut mutate`) also with Ruby. The Go example above has not been run.
