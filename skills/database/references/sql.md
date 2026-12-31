# SQL

Everything marked "tried" was run on PostgreSQL 18.7, with real parallel connections. MySQL was not run. The rest comes from the manuals.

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
- With 200,000 rows, page 3,800 by `OFFSET` took 23 ms and by "after this id" 0.2 ms.
- Column order: the ones compared with `=`, then the sort, then ranges.
- An index on a column that changes all the time, such as `last_seen_at`, makes each change cost more.
- `(a, b)` also serves a filter on `a`. A second index on `a` alone only slows writes.
- A function on the column, `lower(email)`, needs an index on that same expression.
- Rows that are mostly skipped, such as deleted ones: an index with `WHERE deleted_at IS NULL` in PostgreSQL and SQLite.

## Queries

- One write with its condition: `UPDATE stock SET n = n - 1 WHERE id = $1 AND n > 0`. No row changed means sold out.
- A limit over several rows: in one transaction, `SELECT … FROM payments WHERE id = $1 FOR UPDATE`, add up, insert. Tried with 40 refunds of 100 at once on a payment of 1,000: without the lock 4,000 went back, with it 1,000. `SERIALIZABLE` also protects, but then the app must try again after error 40001. Without that, only one of the 40 went through.
- "Create it or update it": `ON CONFLICT` or `ON DUPLICATE KEY`, with a unique rule under it.
- Many rows by id: `WHERE id = ANY($1)`, or `IN (…)`. Not a loop.
- Next page: `WHERE (created_at, id) < ($1, $2) ORDER BY created_at DESC, id DESC LIMIT 50`.
- Two or more writes that belong together: one transaction. Always touch tables in the same order, so two of them cannot block each other.
- Plan: `EXPLAIN (ANALYZE, BUFFERS)` in PostgreSQL, `EXPLAIN ANALYZE` in MySQL, `EXPLAIN QUERY PLAN` in SQLite. `ANALYZE` really runs the statement, so use it on a test database.

## Migrations on a big table

- PostgreSQL: `CREATE INDEX CONCURRENTLY`, outside a transaction. Add a check or foreign key as `NOT VALID`, then `VALIDATE` it. Set `lock_timeout`, so a waiting migration does not stop everyone. Tried: while a migration waited for one long transaction, a plain read waited too, for as long as that lasted. With `lock_timeout` the migration gave up and the read took 1 ms.
- A `CREATE INDEX CONCURRENTLY` that fails leaves an `INVALID` index. It slows writes, and a unique one can still refuse rows. Look for it after the migration (`pg_index.indisvalid`), drop it and build again.
- **A foreign key also locks the parent table.** So a new, empty child table can stop writes on a busy parent. Name the parent in the plan, and set `lock_timeout` here too.
- Give up quickly and try again, instead of one long wait for a lock.
- **A required column:** add it as optional and fill it. Then, on a large PostgreSQL table: from version 18, add the not-null constraint as `NOT VALID`, then `VALIDATE` it. Before 18: `CHECK (c IS NOT NULL) NOT VALID`, `VALIDATE`, `SET NOT NULL`, then drop the check. `SET NOT NULL` alone reads the whole table while everybody waits.
- A `CHECK` looks at its own row only. A rule over several rows needs a unique index, a lock or a condition.
- MySQL: ask for `ALGORITHM=INSTANT` or `INPLACE, LOCK=NONE`. It then refuses instead of quietly locking. `INSTANT` works only a limited number of times per table (64 in 8.4). A foreign key in place needs `foreign_key_checks` off, else the table is copied. A `VARCHAR` that grows past 255 bytes needs a copy.

## Connections

- PostgreSQL uses a process per connection, so its limit is low. Keep pools small, around 5 to 20 per server process, and put a pooler in front of serverless.
- With `node-postgres`, `pool.query()` returns the connection by itself. After `pool.connect()` you must call `client.release()` in `finally`. We tried it with a pool of one: the next query was still waiting after 3 seconds, without an error. Set `connectionTimeoutMillis`.
- Python: `with pool.connection() as conn:`. Go: `defer rows.Close()`. Java: try-with-resources.
- Set `idle_in_transaction_session_timeout` in PostgreSQL. It ends a transaction that somebody forgot.
