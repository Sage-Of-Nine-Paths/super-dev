# Live databases

Tests write, so they never touch a live store. `ut` checks this before every command that starts a program of the project. It looks at the environment, `.env` files, common config files, compose files and the command itself, and opens an env file that the command or a compose file loads. If a database, cache or queue is on another computer, nothing starts. A local port that `ssh`, `cloud-sql-proxy` or `kubectl` passes on counts as live too. It prints the setting and the host, never the password.

```
ut db
```

## When it stops

Take the first that fits:

1. **A test database here.** `echo "postgres://localhost:5432/shop_test" | ut db use DATABASE_URL`. Every program that `ut` starts gets this value instead of the one in the file. Most apps let the environment win over `.env`. If this app does not, change how it starts, and check that a row you add shows up in the test database.
2. **A remote database made for tests.** Ask the user. Only after a clear yes: `ut db test-host HOST`.
3. **A config file that the tests do not load.** `ut db not-used HOST --why "the test profile uses H2"`. The report shows this to the user.

Never edit the user's `.env`, and never guess that a host is a test one from its name.

## Read a live one

Sometimes only live data can answer a question: how big is this table, which values exist, was this error there last month? Try the code, the migrations and the test data first. If that is not enough, write one query, show it to the user, and ask. After the yes:

```
echo "SELECT status, count(*) FROM orders WHERE created_at > now() - interval '1 day' GROUP BY status LIMIT 20" \
  | ut db read DATABASE_URL --allow-host db.shop.com
```

It works for PostgreSQL and MySQL, with the driver that the project already has. The connection is read-only and gives up after 3 seconds. Before it runs, `ut` reads the plan of the query. It refuses:

| Refused | Do this |
|---|---|
| anything but one `SELECT`, or a function that is not plain counting, text or date | ask the user to run it |
| a step that reads over 10,000 rows, 100,000 in all, or a plan that costs too much | filter on a column with an index |
| a view, a recursive query | ask the tables under the view |
| a column that looks like a password, token or key | ask without it |
| the same tables and filter a fourth time with another value | one query with `IN (...)` or a `JOIN` |
| no `LIMIT`, over 200 rows, `OFFSET`, `SELECT *` | name the columns, filter on the last id you saw |
| more than 20 queries in a run | join them, or ask the user |

Queries run one at a time, also when several experts ask. For the size of a table, read `reltuples` from `pg_class`, or `table_rows` from `information_schema.tables`. Both are free.

Ask for counts and ages, not for people. Emails and secrets are hidden in the output, names are not. Do not copy live rows into tests, findings or reports.

## Limits

- It finds addresses in settings. An address that the code holds or builds by itself, or fetches from a secret store, is not seen. Settings for production only count when the command is a production start or build. If `map.md` names such a store, check it by hand.
- MySQL and MariaDB reads have not been run on a real server yet. PostgreSQL has.
- MongoDB, Redis and others: no reads. Ask the user to run them.
