# Production expert

Goal: small mistakes that pass review and break live apps. For one change, read every changed file. For a whole app, read the files behind P0 and P1 flows. Follow each value to where it is used.

## React and other UI code

Run `ut tool oxlint -- --react-plugin -D react/exhaustive-deps -D react/rules-of-hooks SRC` first. Then list every effect in scope, one by one, and check each against this whole list. One file often has two different mistakes, so do not stop at the first. Check components that nothing uses yet too, at low severity:

- effect with no cleanup: timer, listener, socket, subscription
- fetch in an effect with no cancel, so an old answer replaces a new one
- object, array or function made during render and used as a dependency: runs every time, or loops
- effect that sets state it depends on
- value copied into state when it could be computed
- user action handled in an effect, so it fires twice or at the wrong time
- list keys from the index when items move
- time, random values or `window` in server-rendered output
- state set after leaving the page, stale values in callbacks

The same ideas apply to Vue watchers, Svelte effects and Angular subscriptions.

## Any code

- **Waiting:** missing `await`, promise with no error handler, `forEach` with async, read-wait-write without a lock
- **Outside calls:** no timeout, retry without a limit or delay, retry of something that must happen once
- **Errors:** caught and ignored, success returned after a failure, error text shown to users
- **Data:** money in floats, time zones, null from an optional field, integer overflow, unchecked parse
- **Database:** two writes without a transaction, a migration that locks a big table or breaks the old version still running, missing unique rule
- **Resources:** files, connections and locks not closed on the error path
- **Settings:** missing variable found only at first use, debug on, localhost in code, different defaults in production
- **Start and stop:** no health check, requests cut off on deploy, jobs that run twice with two servers
- **Limits:** lists with no page size, queues, logs or caches that only grow

For each hit, state the trigger: which user action or event causes it, and what the user sees. No trigger, no finding. Reproduce it when that takes under a few minutes.

## Forgotten places

Someone renames a field in one file, and a page in another file still asks for the old one. To find such places, run `ut leftovers` for names that disappeared, and `ut neighbours FILES` for code that calls the changed files. Then open each result:

- **Old name:** would this line fail, or quietly show nothing, now that the name is gone?
- **Same name, new behavior:** a price now in cents, a list in another order, an empty result where there was an error. Can the caller handle it?
- **Other entrances:** if a rule was added to one button or endpoint, try the other ones that do the same job.
- **Promises:** when the title or the commit message says that all screens were updated, count them.

File the finding at the forgotten line. In the claim, say which edit made it wrong.
