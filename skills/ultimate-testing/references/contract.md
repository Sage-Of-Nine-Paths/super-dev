# API contract

Did this change break somebody else who uses the API: the web page, a phone app that is already installed, another service, a customer, a reader of the queue? Do this when a route, a message or a public function changed.

The script compares and judges the shape. You find out who calls it and what a value means.

| You have | Command |
|---|---|
| an OpenAPI file, in JSON or YAML | `ut contract diff openapi.json --base COMMIT`, or `ut contract diff OLD NEW` |
| an app that makes its own, such as `/openapi.json` | save it from the old and the new app, then `diff OLD NEW` |
| no description | `ut contract live --requests requests.json --old-url URL --new-url URL` |
| a queue message, an event, a file, a webhook | one sample from each version: `ut contract diff old.json new.json`. Add `--sends` when others send it to us |
| Protocol Buffers | `buf breaking --against ".git#ref=COMMIT"` from [Buf](https://github.com/bufbuild/buf), if the project has it. Else compare samples |
| GraphQL | save the answer to one query for each changed type from both apps, then `diff`. Also compare the two schema files by hand: a removed field or a new required argument breaks callers |

**No description?** Read the routes, and write one request for each into `requests.json`: `[{"method": "GET", "path": "/api/items/1", "headers": {}}]`. Use test data that fills every list, or the script says that it could not look inside. Requests that write need the same fresh data on both sides. Run old and new side by side: `ut worktree`, then `ut serve` on a second port.

**Odd requests.** `ut contract odd openapi.json --new-url URL` sends missing, wrong, huge and strange values made from the description. A crash, or an answer that breaks its own description, is a bug. `--writes` also sends POST, PUT, PATCH and DELETE. Use it only with a test database.

## Read the result

- **BREAKS CALLERS:** something they send or read is gone, has another type, or is newly required.
- **CHECK:** the shape is fine, but the meaning may differ. `price 1200 → 12` is the same number type and still breaks everyone.
- **CANNOT TELL:** the description has several forms, points to another file, uses a word this script does not know, or a list was empty. Read it yourself.
- **NOTE, the files differ here:** nothing in the difference should reach a caller. Look once.

## Then you

For each line that is not safe:

1. Who calls it? The script names files in this repo. Then look for other repos, installed phone apps, customers, scheduled jobs and saved messages. An installed app cannot be updated on your day.
2. Nobody can know? Ask the user. Do not guess.
3. File a `bug` when a known caller breaks. Suggest the usual way out: add the new field next to the old one, move the callers, then remove the old one. For a public API, a new version.
