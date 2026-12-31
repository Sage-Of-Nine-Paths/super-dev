# Follow one click

`ut trace` starts the app, clicks through a flow, and shows every call each click causes: requests, SQL, Redis, other services. It also shows which rows and keys changed. The app's code stays as it is.

Use it on each main flow, and before and after a fix. Use a test database. Use test keys for paid services, because the calls are real.

```
ut trace --name buy --url http://127.0.0.1:4100/ --flow .ultimate-testing/checks/buy.json \
  --db .data/test.db --db redis://127.0.0.1:6379/1 -- node server.js
```

- `--url`: where the app answers. The port must be free, since this command starts the app and stops it.
- `--flow`: browser steps, the same format as [replay](replay.md). For an API, use `--request 'POST /api/buy {"id":1}'` once for each step. `--header 'Cookie: ...'` adds a login.
- `--with`: `node` (default), `python`, `java`, or `other`.
- `--db`: a local store to compare before and after each step. A SQLite file, or a `postgresql`, `mysql`, `mongodb` or `redis` address. It only reads. Other hosts are refused. Leave out live data.
- `--look`: for any other store, a command that prints its state. See [any part](parts.md).
- `--reset`: a command that puts the test data back first.

## Read the result

Each step prints a tree. A call sits under the call that caused it. `x10` means ten times.

| Problem | Meaning | Check before you report it |
|---|---|---|
| N+1 | the same query 5 or more times in one request | can one query do it? |
| same call twice | same call, same values | is the second one needed? |
| failure hidden | a call failed, the user saw success | does the code handle it on purpose? |
| work after the response | it ran after the answer was sent | what happens when it fails? |
| key with no expiry | a new Redis key stays forever | is it meant to stay? |
| cache not updated | the table changed, the cached copy did not | load the page and see the old value |
| full table scan | the query reads every row | is there an index for it? |
| silence | the server did nothing visible for 300 ms | find the line with `ut hot` |
| request failed | no answer, or a 5xx | read the log |

- These are leads. Open the code and prove each one.
- Read "Not checked" every time. It lists libraries and stores nobody looked at. Never report those as fine.
- "cache not updated" needs a step that fills the cache first, then a step that changes the data.
- MongoDB: calls, repeats and changed data show, "full table scan" does not. Ask with `.explain("executionStats")`.
- "full table scan" needs 100 rows or more in the table. Fill the test data.
- Times include the cost of tracing. Use them to see which call is slowest. Take real speed with `ut load`.

## Before and after a fix

1. `ut gate --label before`, then `ut trace ...`
2. Make the fix.
3. `ut gate --label after`, then the same `ut trace ...`
4. `ut trace-compare`

It lists calls that are missing, new, more often, or failing now. Reset the data before both. For another run, add `--old FILE`, a `trace.json` you kept.

## Other languages

Any program that sends OpenTelemetry works with `--with other`. The command sets the address and the settings. You turn the recording on.

- **Go**: build with `otelc go build` (OpenTelemetry's compile-time tool, Go 1.26 or newer), then trace the new program.
- **.NET, PHP, Ruby**: use the zero-code package from opentelemetry.io/docs/zero-code. Install it outside the user's project.
- **App with its own OpenTelemetry**: use `--with other`, so it does not start twice.

Prove it works first: send one request that runs one query you know. The tree must show that query. If it does not, fix the setup before you trust an empty tree. When nothing works, count queries with the database's own log (see [stacks](stacks.md)) and save the number: `ut metric buy.db_calls 12 count`.

## Limits

- Work done by a BullMQ job is not linked to the click. Check the job's result with `--db`.
- Websocket messages are not recorded, only the opening.
- The app sends a random trace number to the services it calls. It holds no user data.
- SQL text is saved with every value replaced. Table names, column names and plain words in web addresses stay.
- Python hides Redis key names here, so "cache not updated" does not work for Python apps.
- Bundled server code can hide its database library. Run the one-query proof above.
- Run for real: Node, Python and Java apps, SQLite, Redis, and Postgres through PGlite. MongoDB 9 with the Node drivers 6, 7 and 8. Not run on real systems: reading MySQL, Go, .NET, PHP, Ruby, Linux.
