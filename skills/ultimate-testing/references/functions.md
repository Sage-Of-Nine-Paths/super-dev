# One function in depth

Goal: know what a function costs, how the cost grows, which inputs were tried, and whether a change altered its answers.

## Pick 5 to 10 functions

Take every changed function that has logic, and its direct callers. Give one point for each:

- it handles money, access or stored data
- it reads input from outside: a request, a file, a message
- it has many branches or callers, or is in the top lines of `ut hot`
- its file changed often, or had a bug before: `git log --oneline -- FILE`

Give the top 5 to 10 all the steps below. Give other changed functions `ut same` only.

## 1. Write the inputs file

Put it in `.ultimate-testing/inputs/NAME.py`, or `.mjs` for JavaScript and TypeScript.

```python
def make(n, i=0):             # arguments for size n. i is the call number, so a cache cannot hide a leak
    return [list(range(n)), "user%d" % i]
def inputs(st):               # for `ut same`. st is hypothesis.strategies. In .mjs it is `inputs(fc)` for fast-check
    return st.tuples(st.lists(st.integers()), st.text())
def prepare(args, module):    # only when plain data is not enough. For a method, the object comes first
    return [module.Cart(args[0]), args[1]]
```

In `.mjs`, write `export const make = (n, i) => [...]`, and the same for the others. Do not import the app at the top of a Python file. Use `module`. Recorded calls work too: `--inputs FILE`, one JSON list of arguments per line. A line that is not a list is refused. Remove names, emails and secrets from them first.

The function runs for real, many times. Give it a test database or a fake for anything that sends, pays or deletes.

## 2. Measure

`ut function FILE:NAME --gen FILE [--base REF]` prints time, CPU, memory, growth, leaks, slow lines and branches that never ran. `Cart.total` names a method. JavaScript functions must be exported.

- `--base` runs the old version too, in turns with the new one, and prints `old -> new`. A time is called slower or faster only when every round agrees and the gap is over 5%.
- The size is chosen once and kept in `.ultimate-testing/inputs.json`, so later runs compare. `--size` and `--sizes` change it.
- "4 times slower" when the input doubles means a loop inside a loop. `STOPPED` means one size never finished. Both matter only if users can reach that size, so check the limits.
- Time is measured with no recording on. Slow lines come from a separate, slower run. Trust their order, not their exact share.
- Exit 1 means slower, leaking or stopped.
- `ut same` cannot see a private `#field` that has no getter. Compare such an object through a method that returns its value.
- It says "not measured" for: total bytes made in Python, stack use in JavaScript, memory by line in JavaScript (it gives the function), and branches before Python 3.12.

## 3. Compare old and new

`ut same FILE:NAME --base REF --gen FILE` tries 500 made inputs on both versions. It compares the result, the error and any changed argument, then prints the smallest input that differs. `--count` changes the number.

- A difference you meant is fine. Say so in the report. Any other is a bug.
- `NOT COMPARABLE`: the function uses a clock, random numbers or stored state. Fix those in `prepare`.
- `WEAK`: most inputs were refused. Make valid ones. The order of keys in an object is not compared.

## 4. Check what was never tried

`ut function FILE:NAME --inputs-report`. For each parameter, find where its limits come from: the type, the schema, a validator, the callers. Then record it, try what is missing, or say why not:

```
ut function src/a.py:unique --limits "items=api.py:40 cuts it to 1000" --skip "items=null=the type forbids it"
```

## Any other language

**Time and memory:** write a small program that calls the function at a few sizes and prints `parse-1000 41.2 ms` lines. `ut compare --base REF --numbers --run "CMD" --name FILE` runs old and new code in turns and judges each number. When time doubles more than the size does, look for a loop inside a loop.

**Answers:**

1. Write a small program for each version. It reads one JSON list of arguments per line and prints one line: `{"ok": RESULT}` or `{"error": "TYPE: TEXT"}`. Flush after each line.
2. `ut same --old "CMD" --new "CMD" --gen FILE.py`, or `--inputs FILE`. Build the old one from `git worktree add`, and remove it after.
3. Break the new version on purpose once. It must print `DIFFERENT`, which proves the setup works.
4. Cost: Go `go test -bench . -benchmem -count 6`, Java JMH, Rust `cargo bench`, others a loop of at least 1 second. Run three sizes, each double the last. Go shows what moves to the heap with `go build -gcflags=-m`. Fuzz parsers with `go test -fuzz`, five minutes at most.
5. Save numbers with `ut metric NAME.call_time VALUE ms`, `.call_memory` in KB, `.call_growth` in % added when the input doubles.

TypeScript needs Node 22.18 or newer. For JSX, enums or path aliases, build the file to `.mjs` first and point `ut` at that.
Tested on macOS with Python 3.12 and Node 26. Not tested on Linux, or with Go, Java and Rust programs.
