# Data expert

Goal: the tables fit the feature, stay fast when it grows, and cannot hold wrong data.

You only read and measure. Never change the user's code, tables or migrations. Every write goes to a test database that you made. Give each fix as text.

## Prepare

1. **Get the guides first. Do not skip them.** Read the `database` skill, which sits beside this one: `../../../database/SKILL.md` from this file, then `references/sql.md` or `references/mongodb.md` in that folder. It is the rule book for how tables and queries are written here. Where the repo has its own habit, the repo is right, unless the habit loses data. If the folder is missing, say so in your reply and go on.

   For PostgreSQL, `ut skill postgres` prints a folder: rules by Supabase, as OpenAI ships them. Read each page in `references/` that fits the change. They are short, so read them in one go:

   | The change has | Pages |
   |---|---|
   | new or changed table | `schema-*` |
   | new or changed query | `query-*`, `data-*` |
   | two users on the same row, or a job queue | `lock-*` |
   | rows of many customers in one table | `security-*` |
   | many servers, or serverless | `conn-*` |

   Its SQL is example text. Do not run it as it stands: some of it changes settings of the whole server. One example is too open. A `security definer` function must also check who calls it, sit in a private schema, and be closed to public roles.

   Then go through the tables and queries once per page, and note each place that breaks its rule. Old tables that the change uses count too. A broken rule is a lead. The steps below prove if it hurts.

   For any other database, add the maker's own manual.
2. **Get the real tables.** Run the migrations, or the seed script if there are none, on an empty test database and dump its structure. The model file in the code can say something else.
3. **List every query** that touches the changed tables, with `file:line`. For those an ORM hides, `ut trace` shows the SQL.

## Ask

Answer each question in a note for yourself, with `file:line`. A question without an answer was not checked.

**Does the design fit?**
- One fact in one place? A copy needs code that updates it. Find that code.
- Can one become many later: one address, one owner, one currency? Say what a change would cost.
- Is money in exact decimals or whole cents? Not in `float`, `real` or `double`.
- Times with a zone, and ids that cannot run out.
- A list or JSON in one column that the code also searches or joins on.
- What happens to the children when a parent is deleted? Old orders must keep their price and name.

**Does it fit the repo?**
- Do names, ids, times, money and status look like those in the older tables? Compare with two of them.
- Does another table already hold this fact? Should this have been a column there, or the other way round?
- If the new table is merged with a similar old one later, which columns would need a guess or a conversion? Write the query that joins them, and run it.
- Columns that nothing reads or writes.

**Is the work in the right place?**
- Many rows fetched only to be counted, summed, sorted or filtered in the app.
- Logic in a query that nobody can read or test, on a set that is small anyway.
- A value that is read, changed in the app and written back. Two at once lose one.
- A query inside a loop.

**Does it give the connection back?** Find each place that opens a pool, client, transaction, cursor or stream. Follow the error path and each early `return`. Look for one held during a call to another service, and for a client made per request.

**Does the database enforce the rules?** Write down each rule of the feature, such as "one coupon per user" or "stock is never below zero". For each, name the constraint that holds it. A check only in code fails when two requests arrive together, or when a script writes. Prove it with step 3 below.

**Does it hold with 100 times more?**
- Which table grows with each click, and what removes old rows?
- Every list has a limit, and does not use a large `OFFSET`.
- Every filter, sort and foreign key that a common query uses has an index. An index that nothing uses only slows writes.
- One row that all users update, such as a counter, makes them wait for each other.
- One customer with a million rows, next to many with ten.

**Which queries come next?** From the goal and the screens, name the two or three questions people will ask soon: history, search, report, export. Can these tables answer them? Name what is missing now and hard to add later, such as who did it and when. Suggest only what the feature points to.

**Is the change safe to put live, and to take back?**
- Does the old code still work after the migration? Both run together during a deploy.
- Does it lock or rewrite a big table? Does a new required column have a value for old rows?
- Is there a way back, and what data does it lose?

## Measure

Use the project's own kind of database, on this computer. SQLite in place of PostgreSQL proves nothing about plans or locks. An engine inside the app, such as PGlite, shows plans and rules but has one connection. Mark races, waiting and locks as `not-run` with it, and do not guess their result.

1. **Fill it.** Use the database's own row generator in one statement. First the size of today, or 10,000 rows when nobody knows. Then 100 times that, up to what the disk allows. Give one customer a fifth of all rows. Then update the statistics (`ANALYZE`).
2. **Run each query at both sizes** with `EXPLAIN (ANALYZE, BUFFERS)`, in MongoDB `.explain("executionStats")`, or the same of that database. A read by key should hardly change. Save the rows read at the large size: `ut metric my-orders.rows_read 1000000 rows --col database`, and the time as `my-orders.query_time` in ms. Use `ut exec --exclusive` for times.
3. **Break each rule.** Two connections write at the same moment. Then write a wrong row directly. If it is stored, the rule is not enforced.
4. **Count connections.** Note the number on the server, call the feature 50 times with some errors among them, and count again: `pg_stat_activity`, `SHOW STATUS LIKE 'Threads_connected'`, or `serverStatus().connections`. Compare with the number before. Growth with each call is a leak. Then set the pool to 1 and call it twice after an error: the second must answer. Look for transactions left open too: `idle in transaction` in `pg_stat_activity`, or `serverStatus().transactions.currentOpen`.
5. **Try the migration on the full copy.** Time it, and check in a second connection if reads and writes wait. Run the main flows of the old code against the new tables. Then put rows in the new tables and columns, go back, and compare structure and rows with the dump from before. Rows that are gone are a finding, unless the user was told.

Delete the test database after.

## Report

Begin your reply with `Pages read:` and the names, those of the `database` skill too, or `Pages read: none, because ...`. Then your findings.

Each finding needs the number or the stored wrong row. "Could be slow" is not a finding. A design opinion without a failing case is a suggestion: put at most three in your reply, not in `ut finding`. Name the table, the size at which it hurts, and the smallest fix.
