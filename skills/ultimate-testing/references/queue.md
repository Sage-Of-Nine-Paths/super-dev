# Queue, layers and updates

## Plan

Put every test of the run in the queue at the start, so "how many are left" is true. Add more at any time. A running queue picks them up.

```
ut plan <<'JSON'
[{"id": "starts", "name": "App starts", "area": "flows", "layer": "smoke", "priority": "P0", "cmd": "node .ultimate-testing/checks/up.mjs"},
 {"id": "cart-total", "name": "Cart total is right", "area": "functions", "layer": "isolated", "priority": "P1", "cmd": "node --test test/cart.test.js", "after": ["starts"]},
 {"id": "browse-load", "name": "Product list under load", "area": "speed", "layer": "e2e", "priority": "P1", "alone": true, "cmd": "sh .ultimate-testing/checks/load.sh"},
 {"id": "security-review", "name": "Security expert", "area": "security", "layer": "review", "priority": "P1"}]
JSON
```

- `area`: flows, functions, integration, speed, database, network, memory, security, screens, code, prompts, ci. Each has its own entry in the side list on the dashboard.
- `priority`: P0 is the happy path of a main flow. P1 is the feature's other behavior. P2 is the rest.
- `cmd` exits 0 on a pass. It must be safe next to other tests: own port, own data. `cwd` can point to a worktree.
- `alone`: for timing tests. Nothing else runs next to it.
- `covers`: the flow ids and changed files this test measures, such as `["checkout", "src/cart/**"]`. Its result fills their cells in the table below.
- `after`: wait for these. If one fails, this is skipped. Each must be in the plan already or in the same list.
- Send a failed or changed test again with `ut plan` and it runs again. `ut run` exits 1 while any test of this run is failed.
- Without `cmd` it is agent work. The agent reports it with `ut step ID running`, then `pass` or `fail`.
- Checks in `flows.json` are added for you.

Name tests in words the user would use. They read these on the dashboard.

## Layers

| Layer | Question | For a new feature |
|---|---|---|
| smoke | Does it start and answer? | one or two, seconds each |
| isolated | Does each part work alone? | every new or changed function that has logic. See [promises](experts/promises.md) |
| integration | Does it work with the rest of the app? | below |
| e2e | Can a user finish the job? | the main flows |
| ci | Do the project's own checks pass? | below |

Smoke, isolated and end to end always run. **Integration and CI are optional.** The queue holds them until the user answers.

## Ask first: integration and CI

Run `ut ci`, then ask once where they should run: this computer, GitHub, both or neither. Save it with `ut choose`. The steps are in [CI](ci.md). Carry on with the other tests while you wait.

## Old bugs

After `ut plan`, run `ut regress --url http://localhost:PORT`. It adds a replay for each old bug near the changed files, then for the main flows. See [memory of bugs](memory-of-bugs.md).

## What was measured

`ut covered` prints a table. Rows are the flows and the changed files. Columns are works, speed, network, memory, database, security, screen and functions. `database` means all stored data and the calls to it: tables, documents, keys, queues, files. The run fills what it can from:

- flow checks, and tests with `covers`
- metrics named after a flow, such as `checkout.p95`
- `ut effect`, for the `database` column
- `ut metric NAME VALUE UNIT --col database`, for a number the name does not explain
- `ut function`, `ut mutate` and proven bugs
- `ut compare --run ... --name FLOW`, when the name starts with the flow id. A compare with `--url` is named after the request, so it fills no cell. Fill that one by hand and give the verdict as the reason

A file takes the result of the flows that list it, but not for security and functions. That shows the flow ran. It does not show that each changed line ran. `ut cover` shows that.

Fill the rest by hand. Patterns and lists keep it short:

```
ut covered "src/api/**" security measured --why "read every route, tried another user's id"
ut covered files screen na --why "server code only"
ut covered checkout memory not-run --because tried --tried heap-dump --tried leak-tool --why "the app stops when a tool attaches"
```

`ut finish` stops while a cell is empty. Write `measured` only for something you ran or read in this run. Quick mode asks only for `works`.

`not-run` needs `--because`:

- `user`: it needs the user's yes, and they said no or have not answered
- `absent`: it needs hardware or an account that is not here
- `tried`: two different ways failed. Name both `ut exec` runs with `--tried`
- `time`: the time ran out. Not allowed for a P0 flow

"There is no script for it" is refused. Use [any part](parts.md).

## Integration tests for a feature

A flow's own database, queue and jobs are part of the flow, so their tests are `e2e` and need no question. `integration` means the rest of the app.

List every place where the feature meets the app: who calls its code, and what it calls. For each one, test:

- the real parts together, with only outside services faked
- the shape of the data passed: names, types, empty values, errors
- old data and old callers, which must still work
- shared things it changes: database tables, cache, events, settings, styles
- the rest of the app: the project's existing tests, before and after the change

Give these `"area": "integration", "layer": "integration"`.

## Run

`ut run` in the background. It starts P0 first and runs as many tests at once as the machine can take. Each second it reads CPU, memory and disk use, from all programs. It adds one test at a time while there is room, and cuts back fast when the machine struggles. A failed test runs once more. If it then passes, it counts as unsteady, which is a problem worth finding.

Before you start another agent, run `ut pace`. It says how many more this machine can take now.

## Updates

The user hears from you at least every 7 minutes until the end. Run this in the background and start it again each time it returns:

```
ut update --minutes 7
```

It returns after 7 minutes, or at once when a P0 test fails or when all tests and experts are done. Then:

1. Tell the user what it printed, in two or three short lines: done, left, bugs, and anything you need from them.
2. Send the changed files to the [dashboard](dashboard.md).

With no background commands, run it in the foreground between other steps with `--minutes 0`.
