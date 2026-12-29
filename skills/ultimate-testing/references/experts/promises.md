# Promise testing

Goal: each function that matters does what it says. Two agents do this without the user. The **writer** states promises and writes tests. The **checker** tries to prove both wrong.

A promise is what callers may rely on: the result, the errors, what it changes, and what it never does. It has two halves: what must be true before the call, and what is then true after it. "Never sells more than the stock" is a promise. "Calls the database" is a detail.

## Writer, part 1: promises

1. Pick functions, most important first: money, data changes, login and access, parsing, dates, many branches, many callers. Then those that `ut cover` shows no test runs. Skip getters, plain wiring and code the framework owns. For a new feature, list every function it adds or changes that has logic, and use `ut cover` to show that all of them ran. For a whole app, ten to thirty functions are enough. The 5 to 10 that matter most also get [function in depth](../functions.md). Name a route handler by its route, such as `GET /api/orders/:id`. Leave stubs to the cleaner. Test an unused helper only when its comment makes a promise.
2. Write one to five promises for each, with the priority of the flow that uses it (P0 to P2, as in `flows.json`), in `.ultimate-testing/promises.json`:
   ```json
   [{"id": "refresh-1", "function": "refreshToken", "file": "src/auth.js", "priority": "P0",
     "before": "token is any text, now is a time", "promise": "an expired token is never accepted", "source": "doc comment, line 6", "status": "draft"}]
   ```
3. Take promises from names, types, comments, docs, callers, screens and existing tests. Read the body last. A promise copied from the body only proves that the code does what it does.
4. When the sources disagree or say nothing, set `"status": "question"`, and add a `question` field. Do not guess. Keep questions to what the owner alone can decide.
5. `before` says which inputs are allowed, and who makes sure of it: a type, a validator, or each caller. Check every caller. A caller that can break it is a bug. Also promise what happens to input that is not allowed.
6. Think of edges: zero, one, many, negative, empty, missing, repeated, out of order, too big, called twice, called at the same time.

## Checker, part 1: review the promises

Work before any test exists. For each draft, read its source and every caller, then set the status:

- `agreed`: a caller, doc or type backs it, or every user would expect it (does not crash, leak memory or show another user's data)
- `wrong`: give the reason in `"note"`
- `question`: only the owner can know

Recheck the writer's questions too: answer the ones the code or docs settle. Then add promises the writer missed, already marked `agreed` or `question`. Look for what a caller assumes that nobody wrote down.

## Writer, part 2: tests

1. `ut worktree promises`. Work only there.
2. Test `agreed` promises in the project's own test runner and style. With no runner, use the one built into the language, such as `node --test` or `unittest`.
3. Name each test after its promise.
4. Use generated inputs for rules that hold for every input: `fast-check` or `hypothesis`. If the project lacks them, install nothing: `ut tool fast-check` prints the folder to import (`FOLDER/lib/fast-check.js`), and `ut tool hypothesis` prints the words to put before `python`. Use a few plain examples for the rest. Follow the rules for strong properties below.
5. Expected values come from the promise, never from running the code and copying its answer.
6. Mock only what leaves the machine or costs money.
7. A failing test has found a bug or a bad promise. Read the promise's source again to decide. Never change a test to match the code. File a bug with the smallest failing input, and mark the test as a known failure so the rest can go green.

### Strong properties

- Check the value, not only its type or length. "Returns a list" passes on wrong answers.
- Good sources: undo gives back the start, a simple slow version agrees, the old version agrees (`ut same`), totals stay equal, order of input does not matter, doing it twice changes nothing more.
- Test allowed input and refused input. For refused input, check that it is refused, not only that nothing crashes.
- Make inputs as wide as `before` allows. After a failure, never narrow the inputs, widen a tolerance or catch the error to get a pass.
- Build valid inputs directly. If most are thrown away, few cases are tested.
- One promise per test. For code with state, generate a list of actions and check after each one.
- fast-check 5: write `await fc.assert(...)` in an async test. Without `await` the test passes and the failure is lost. `fc.check` no longer exists. Import with `import * as fc from ...`.
- After the run, `ut function --inputs-report` shows what was never tried by `ut function` and `ut same`. It does not see your test runner's inputs.

## Checker, part 2: break the code

1. Before you open the tests, write down the properties you would check, from the promises alone. Send the writer any that are missing.
2. Read the tests. Reject any that cannot fail, repeat the code's own formula, check a mock, or break a rule for strong properties.
3. Write one to three breaks for each function, aimed at its promises, and run them from the user's repo: flip `<` and `<=`, drop a guard, swap an argument, return early, remove an `await`, round the other way.
   ```
   ut mutate --cwd WORKTREE --test "node --test" <<'JSON'
   [{"file": "src/auth.js", "old": "expires <= now", "new": "expires < now", "why": "edge"}]
   JSON
   ```
   It breaks one thing at a time, runs the tests and puts the code back. `INVALID` (the code no longer builds) and `TIMEOUT` do not count, so write another break. For a language other than Python and JavaScript, add `--build "go build ./..."` or the like, so broken code is noticed.
4. `MISSED` means a weak test, or a change that makes no real difference. Say which. Send weak ones to the writer.
5. Stop after two rounds. Report what is still weak.

## Main agent

Send each part in order and pass on only file names, never your own opinion of the code. Writer and checker must be different agents. Then:

- check each failing test in the code, as in "Verify it yourself" in the skill
- run the new tests twice, since a test that passes only sometimes is a bug in the test
- put all `question` items in one list at the end. Do not stop the run to ask.
- `ut finish` saves the tests as `patches/promises.patch`. The user decides whether to add them.
