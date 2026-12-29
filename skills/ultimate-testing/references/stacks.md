# Any language

Three layers work for every stack, and none touches the source: from outside (`ut load`, `ut watch`, `ut limits`, the browser recorder), from the runtime (its own GC log and profiler, turned on by a setting), and from the database (its own query log).

| Stack | GC pauses | Threads or tasks | Races | Dead code |
|---|---|---|---|---|
| Node | `ut serve --probe node` | probe shows event-loop delay | fast-check `scheduler()` | `knip` |
| Python | `ut serve --probe python` | probe logs thread count | `hypothesis` state machine | `vulture` |
| Go | `GODEBUG=gctrace=1`, then `ut gclog FILE --format go` | `/debug/pprof/goroutine`; from Go 1.27 also `/debug/pprof/goroutineleak` | `go test -race` | `deadcode` (Go team), `staticcheck` |
| Java, Kotlin | start with `-Xlog:gc:file=gc-%p.log`, then `ut gclog --format java` | `jcmd PID Thread.print` | overlap requests from outside | the IDE or build linter |
| .NET | `dotnet-counters collect -p PID --format json` | same tool | overlap requests | compiler warnings, IDE0051 |
| Ruby | `GC.stat` from a preload file | `Thread.list.size` | overlap requests | RuboCop |
| PHP | none worth measuring under FPM, which frees memory after each request | worker count | overlap requests | PHPStan |
| Rust, C, C++, Swift | no GC | `ut watch` | sanitizers: thread, address | compiler warnings |

- Go: `go run` also prints GC lines of its own. Build first, then start the program. `/debug/pprof` works only if the app already has it.
- Java: put the flag in the start command. With `JAVA_TOOL_OPTIONS`, a later `jcmd` in the same shell takes over the log. `ut gclog` cannot read ZGC logs. Ignore its `live_heap_mb` for Java, since a small collection leaves old garbage behind.
- PHP-FPM: `access.format = "%s %f %{milliseconds}d %{kilo}M %C"` logs time, peak memory and CPU for each request.

## Leaks in any language
`ut leak URL --name N --live COMMAND` runs COMMAND during the load. It must do a full clean-up, then print the live bytes as its last word.

| Stack | How |
|---|---|
| Java, Kotlin | `--java PID`. Needs `jcmd` from the JDK |
| Go with pprof | `--live "curl -s 'localhost:6060/debug/pprof/heap?gc=1&debug=1' \| awk '/# HeapAlloc/{print \$NF}'"` |
| .NET | `--live "dotnet-gcdump report -p PID \| ..."`. Cut out the total bytes. It does a full clean-up each time |
| Ruby | start with `RUBYOPT=-r/full/path/live.rb`, see below, and `--live "tail -1 live.txt"` |
| Elixir | release `rpc` that runs `:erlang.garbage_collect` on every process, then prints `:erlang.memory(:total)` |
| Rust, C, C++, Swift | `leaks PID` on macOS, a LeakSanitizer build on Linux |
| PHP | `ut watch` on the FPM master, with `pm.max_requests = 0` |

```ruby
require "objspace"
Thread.new { loop { sleep 1; GC.start; File.write("live.txt", ObjectSpace.memsize_of_all.to_s) } }
```

Numbers from another tool: write `requests live_bytes` on each line, at least 20 lines, and run `ut leak --name N --series FILE`. Prove that it works first: add a line that keeps 1 KB per request in a copy of the app, and see `leak` with about 1,000 bytes. Without that line it must say `no leak`. Save other numbers with `ut metric api.threads 41 count`.

Tested here: Node, Python, Java and Ruby. Go, .NET, PHP, Elixir and Rust come from their own guides and have not been run.

The Node probe counts queries for `node:sqlite`, `better-sqlite3`, `pg`, `mysql2`, `ioredis` and `mongodb`. The Python probe covers `sqlite3`, `psycopg` and `pymysql`.

## Debugger, slow lines and coverage elsewhere

| Stack | Debugger | Slow lines | Coverage |
|---|---|---|---|
| Go | `dlv` | `go test -cpuprofile`, `go tool pprof -list` | `go test -cover` |
| Java, Kotlin | `jdb` | Flight Recorder: `jcmd PID JFR.start settings=profile duration=20s filename=/full/path/x.jfr`, then `jfr view hot-methods x.jfr` | the build's own plugin |
| .NET | `dotnet-dump` | `dotnet-trace collect -p PID --duration 00:00:00:20`, then `dotnet-trace report FILE topN` | `dotnet test --collect "Code Coverage"` |
| Rust, C, C++, Swift | `lldb` | `sample PID` on macOS, `perf` on Linux | `llvm-cov` |

## Counting queries for any other driver

As a look for `ut effect` this needs no counting by hand, see [any part](parts.md). By hand:

Turn on the test database's own log, send N requests, count new lines, divide by N.
- Postgres: `ALTER SYSTEM SET log_statement='all'` on a test database, or `pg_stat_statements`
- MySQL: `SET GLOBAL general_log = 'ON'` on a test database
- MongoDB: `db.setProfilingLevel(2)` on a test database
- Redis: `INFO commandstats` before and after

Undo the setting afterwards. Never do this on a live database.

## Phones and desktop

- iOS: Xcode Instruments (Leaks, Allocations) and `xcrun simctl io booted screenshot`.
- Android: [android](android.md) for taps, videos and numbers. Perfetto (Google) for a closer look.
- Electron: the main process takes the Node probe. Windows open in the browser recorder.
