# SQL

Defaults for a repo that has no style yet. Otherwise the repo wins.

## Tables

| Fact | Type |
|---|---|
| id | `bigint` that counts up, or a UUID that sorts by time. Not `int` for a table that grows. |
| money | whole cents, or `numeric`/`decimal`, with a currency column. Never `float`. |
| time | `timestamptz` in PostgreSQL. In MySQL and SQLite, UTC and say so. |
| status | text with a `CHECK`, or a small table. Easier to change than an enum. |
| yes or no | `boolean not null default false`. If the moment matters, a time such as `paid_at`. |

- Let the database hold the rules: `NOT NULL`, `CHECK`, `UNIQUE`, `FOREIGN KEY`. A check only in code fails when two requests arrive together.
- Say what happens to children when a parent is deleted. Refuse is the safe default. Old orders must stay.
- JSON is for data that you store and show. A field that you filter, sort or join on gets a column.
- SQLite checks foreign keys only after `PRAGMA foreign_keys = ON`, on each connection.

## Indexes

- PostgreSQL does not index a foreign key by itself. MySQL does.
- Column order: the ones compared with `=`, then the sort, then ranges.
- `(a, b)` also serves a filter on `a`. A second index on `a` alone only slows writes.
- A function on the column, `lower(email)`, needs an index on that same expression.
- Rows that are mostly skipped, such as deleted ones: an index with `WHERE deleted_at IS NULL` in PostgreSQL and SQLite.

## Queries

- One write with its condition: `UPDATE stock SET n = n - 1 WHERE id = $1 AND n > 0`. No row changed means sold out.
- A limit over several rows: in one transaction, `SELECT … FROM payments WHERE id = $1 FOR UPDATE`, add up, insert. Without the lock, two at once can both pass.
- "Create it or update it": `ON CONFLICT` or `ON DUPLICATE KEY`, with a unique rule under it.
- Many rows by id: `WHERE id = ANY($1)`, or `IN (…)`. Not a loop.
- Next page: `WHERE (created_at, id) < ($1, $2) ORDER BY created_at DESC, id DESC LIMIT 50`.
- Two or more writes that belong together: one transaction. Always touch tables in the same order, so two of them cannot block each other.
- Plan: `EXPLAIN (ANALYZE, BUFFERS)` in PostgreSQL, `EXPLAIN ANALYZE` in MySQL, `EXPLAIN QUERY PLAN` in SQLite. `ANALYZE` really runs the statement, so use it on a test database.

## Migrations on a big table

- PostgreSQL: `CREATE INDEX CONCURRENTLY`, outside a transaction. Add a check or foreign key as `NOT VALID`, then `VALIDATE` it. Set `lock_timeout`, so a waiting migration does not stop everyone.
- MySQL: ask for `ALGORITHM=INSTANT` or `INPLACE, LOCK=NONE`. It then refuses instead of quietly locking.
- A required column: add it as optional, fill it, then make it required.

## Connections

- PostgreSQL uses a process per connection, so its limit is low. Keep pools small, around 5 to 20 per server process, and put a pooler in front of serverless.
- With `node-postgres`, `pool.query()` returns the connection by itself. After `pool.connect()` you must call `client.release()` in `finally`. We tried it with a pool of one: the next query was still waiting after 3 seconds, without an error. Set `connectionTimeoutMillis`.
- Python: `with pool.connection() as conn:`. Go: `defer rows.Close()`. Java: try-with-resources.
- Set `idle_in_transaction_session_timeout` in PostgreSQL. It ends a transaction that somebody forgot.
