# Find the exact line

Pick by what you know.

| You know | Use |
|---|---|
| It crashes | `ut debug --throws uncaught -- COMMAND`: the line, the variables and the call stack |
| A value is wrong, and reading does not explain it | `ut debug --at FILE:LINE --when "total < 0" --show "items.length" -- COMMAND` |
| An error is caught and hidden | `ut debug --throws all -- COMMAND` |
| A value goes wrong somewhere in a function | `ut track --lines FILE:FIRST-LAST --show total -- COMMAND`: each new value and the line that set it |
| It worked before | `ut bisect --good COMMIT --check "COMMAND"`: the commit that broke it |
| It is slow | `ut serve` or `ut exec` with `--probe node --measure cpu`, then `ut hot NAME` |
| One function is slow or heavy | `ut function FILE:NAME`, see [functions](functions.md) |
| Nobody knows if it runs | the same with `--measure cover`, then stop the app and run `ut cover NAME` |

## Debugger

- It stops, prints, and carries on by itself. `--max` limits the stops.
- For a server, send the request with `--trigger "curl -s localhost:PORT/path"`. It fires one second after the start. `--after` changes that.
- The command must start with `node` or `python`. For `npm test`, use the command behind it, such as `node --test --test-isolation=none FILE`. Python's own flags, such as `-u`, may come before the script or `-m`. `python -c` is refused.
- A `--when` that fails counts as false. With no stop, the first error is printed. Read it before you decide that the value was never wrong.
- In Node, an error inside a promise that other code awaits is not uncaught. `--throws uncaught` then shows the error text and no stop. Use `--throws all`.
- `ut track` never pauses the program. Give the first and last line of the function. `--show` can repeat, and takes expressions. `--when` limits it. It prints up to 60 changes, or `--max`. If two calls of the function overlap, their values mix in Node.
- On Python 3.12 and newer, a breakpoint does not slow the rest of the program. On older versions the file with the breakpoint runs many times slower. In Node, tracking costs about 0.1 ms each time a line runs.
- Values with names like password, token or cookie are hidden. Still, use test data only.
- Read the code first. Use the debugger when two explanations are left, and pick a line where they would show different values.
- To show a race, stop on the line after the wait and compare the value with the one read before it.

Go has `dlv` (Delve), Rust, C++ and Swift have `lldb`, Java has `jdb`. All three run from a script file.

## Slow lines

1. Repeat the slow work until `ut hot` has at least 100 busy samples.
2. `own%` high: that function is slow itself. `all%` high with low `own%`: something it calls is slow.
   In Node, a line that only calls another function can show a large share. V8 folds a small or hot function into its caller, and its time lands on the call line. When that happens, start the app with `node --no-turbo-inlining` and read `ut hot` again, or check the called function with `ut function`.
3. Node figures are CPU time. If the CPU is idle while users wait, the time is spent on the database, the network or a lock, so use `ut probe`. Python figures include waiting.
4. Ask how it grows. `ut function` runs one function at rising sizes and says it in words. For a whole route, run it with 2 times the data. If it takes 4 times as long, there is a loop inside a loop.
5. A finding needs the share of time, the data size, and the time after a trial fix in a worktree.

A slow line that runs once at start is rarely worth a finding.

## Breaking lines

Trace back from where it fails to where the bad value was made. Report the second one. Write a test that fails because of it.

With code built by a bundler, line numbers refer to the built file. Run the source directly when you can.
