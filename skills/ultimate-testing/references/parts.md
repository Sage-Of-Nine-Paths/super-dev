# Any part: a store, queue, cache, file or device no script knows

The questions never change. Only the command that reads the state does. That command is yours to write.

| Part of a feature | Ask | Column |
|---|---|---|
| the action | Does it do its job? Is bad input refused? | `works` |
| what is stored | What is there afterwards, and is anything there that should not be? | `database` |
| what was called | Which calls, and how many for one action? | `database` |
| the connection | What is left when it breaks in the middle, and when it is done twice? | `network` |
| the program | How long, how much memory, and what stays? | `speed`, `memory` |

## Choose how to read it

1. A ready script: `ut trace --db` for SQLite, PostgreSQL, MySQL, MongoDB and Redis. CockroachDB answers to a `postgresql://` address, though this is untested.
2. The project's own tool: its shell, admin command, driver or test helper.
3. A saved recipe: `ut recipe list NAME`.
4. A small command you write, called a look.

## A look

A look is a command that only reads. It prints one `name value` on each line, with a space or tab between them. Put the id in the name.

```
order:1001 paid 41.20
order:1002 new 12.00
stock:7 49
```

Then do the action and say what must change:

```
ut effect checkout --look "sh .ultimate-testing/looks/orders.sh" --do "curl -sf -X POST localhost:4000/pay -d @cart.json" \
  --want "order:* +1" --want "stock:7 -1" --want "user:* same"
```

| Want | Meaning |
|---|---|
| `stock:7 -1` | this number went down by 1 |
| `order:* +1` | one more line fits this name |
| `total =50`, `order:* =3` | the value afterwards, or the number of lines |
| `NAME same`, `added`, `removed`, `changed` | as it says |
| `NAME any` | it may change, and you do not judge it |

`RIGHT` ends with 0, `WRONG` with 1, `CANNOT TELL` with 3. A change you did not name is `WRONG`: it is how a forgotten index or a second record shows. `order:* +1` allows a new order, not an old one that changed. The result fills the `database` cell of the flow.

It refuses to guess:

- It looks twice before the action. Lines that change on their own are left out and named. If that hits a line you asked about, it cannot tell.
- A look that has never seen a change cannot prove "nothing changed". First run an action that surely changes the data.
- An action that could not run is never a pass.

## Five runs for each important action

1. **Once.** Each record it makes, changes or removes.
2. **Twice**, with two `--do`. The same payment or message again must not count again.
3. **At once**, with `--together 20`. `$UT_N` is a different number in each. This finds a last seat sold twice. Run it five times, since a race does not show each time.
4. **Refused**, with `--fails "sold out"` and `--want "* same"`. Bad input, no rights, sold out. Give the words of the refusal, or any other failure passes for it. The action must end with an error code and print the answer, such as `curl --fail-with-body`. If it skips bad input and still ends with 0, leave `--fails` out: `--want "* same"` is the check.
5. **Cut.** Stop the process, port or worker in the middle, start it again, and look. For a file or a board, stop after each write.

`--reset` puts the data back before each run. Add a `=N` want when the start must not be empty. `--wait 30` gives a slow worker time.

## Count calls in any store

Most stores count their own calls. Print the counters as a look, and the change is the number of calls for one action:

| Store | Look |
|---|---|
| Redis, Valkey | `redis-cli info commandstats \| sed -n 's/cmdstat_\(.*\):calls=\([0-9]*\).*/\1 \2/p'` |
| PostgreSQL | `psql -At -F ' '` with `queryid` and `calls` from `pg_stat_statements` |
| MongoDB | the count by operation and collection in `system.profile` |
| Kafka | the end offset of each partition, and the lag of each group. A transaction adds a marker, so its offset moves by one more |
| RabbitMQ | `rabbitmqctl -q list_queues --no-table-headers name messages` |
| any program | count the lines of its own log, or of `strace` or `dtruss` output, by kind |

Leave out what the look itself adds. Make 10 records, then 100. Calls that grow with them are a call in a loop.

In `ut trace`, `--look` works next to `--db`, so each step also shows what it changed. Any library that sends OpenTelemetry appears there under `--with other`.

## Looks for other parts

| Part | Print |
|---|---|
| files or object storage | path and hash of each file |
| search index | id and version of each document |
| schedule | the next run and the last result of each job. Start the job by hand |
| Android app data | rows read with `adb shell run-as APP` |
| board or sensor | a dump of its records over the serial port, or the file its simulator writes |
| GPU job | rows of the result, and memory used from `nvidia-smi` |
| model | the score on questions with known answers. Set a limit, since answers differ |

The examples in both tables come from each tool's own guide. Only the file and log ones have been run here. Prove yours in this repo.

## An action that works only once

A seat books once, a name registers once. Put `{n}` in the address or body, and each request gets a new number:

```
ut load http://localhost:4000/book --name book --method POST --body '{"seat": {n}}' --rate 50
```

`ut limits` and `ut leak` take it too. `--from 5001` starts later. Make enough test data first.

If the store lives inside the server's memory, a look from outside sees old data. Then let the look ask the app itself.

## Numbers from any tool

- `ut metric checkout.rows_read 1200 count --col database` saves one.
- `ut compare --base REF --numbers --run "CMD" --name FLOW` judges numbers that CMD prints as `name value unit`. Add the word `higher` when more is better.
- `ut leak --name FLOW --series FILE` takes `requests live_bytes` lines.
- `ut serve --ready-cmd "CMD"` starts a worker or a server that does not speak HTTP.

## Prove the look, then keep it

Break the code on purpose in a copy: skip one write. `ut effect --cwd COPY` must say `WRONG`. A run in a copy is not counted against the flow. Then save the look with [recipes](recipes.md), so the next run has it.

## When nothing works

Two different ways must fail before a cell says `not-run`. [Queue](queue.md) lists the reasons it takes.
