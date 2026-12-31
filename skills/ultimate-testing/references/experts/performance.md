# Performance expert

Goal: how fast it feels, where it breaks, and how much work each action causes.

## Measure

1. Use a production build. Fill the database with realistic amounts: at least 1,000 rows in lists users see.
2. Start it without a probe: `ut serve --name performance-app --ready http://localhost:PORT/ -- START COMMAND`.
3. Steady load:
   ```
   ut load http://localhost:PORT/api/x --name products --rate 100 --seconds 20
   ```
   It saves p50, p95 and p99. For a slow route, lower the rate and run longer: p95 needs 200 samples.
4. Find the limit: raise `--rate` in steps until p95 doubles or requests fail. The last good step is the limit.
5. Counts per request, for Node and Python: `ut stop performance-app`, start it again with `--probe node` or `--probe python`, run `ut load`, then `ut probe performance-app`. For the Python probe add `--requests N`. The probe slows the app, so `ut load` does not save these times. `ut cost` shows how much slower.
6. Save any other number that matters: `ut metric checkout.p95 41.2 ms`.

**No server:** `ut startup` for a program, and `ut compare --run "CMD" --numbers` for the numbers it prints. For calls to any store, count them as [any part](../parts.md) shows.

## After a change

1. `ut neighbours FILES` for the changed files. It lists who relies on them, and their routes.
2. `ut compare --base OLD_COMMIT --start "COMMAND" --url /changed --url /neighbour`. See [compare](../compare.md).

## Read the numbers

- p50 is the usual user. p95 and p99 are the unlucky ones. Give both.
- A percentile needs at least 10 samples beyond it: 1,000 for p99, 100,000 for p99.99. The script says so when there are too few.
- `not_sent` above zero means the server fell behind, so the latencies look too good.
- `redirects` above zero means the server sent the request on, for example to a login page. `ut load` does not follow it. These times are of the redirect alone. Test the address it leads to.
- Compare two versions with `ut compare`. Two single runs prove nothing: the same code can look 10% slower by chance.
- "Cannot tell" is not a pass. Say it is undecided.
- Ask why it is not twice as slow or twice as fast. If you cannot name the limit (CPU, database, lock, network), you have not finished.

## Look for

Start with the list and search routes. Then:

- the same query many times in one request (the probe shows `repeated_query`)
- queries with no limit, or no index: run `EXPLAIN` on slow ones. Only a live database knows its real size: see [live databases](../live-db.md)
- calls made one after another that could run together
- the same API called twice for one screen (`browser.mjs` lists these)
- writes on a page that only reads
- slow work inside the request that could run later
- no cache on data that rarely changes, or a cache that never expires
- large responses, large bundles, long tasks on the main thread
- no timeout on calls to other services

Then name the line: add `--probe node --measure cpu` (or `python`) to `ut serve`, send traffic, and run `ut hot NAME`. See [find the line](../find-the-line.md).

Tie each finding to a flow. A slow page nobody opens is low severity.
