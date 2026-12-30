# Dashboard

The first page has three parts, always in this order:

1. **Metrics**: tests done, one bar per test with main flows first, proven bugs, new code against old, and the most telling measurement of each area. Below them, the main numbers before, now and against the target from the [product expert](experts/product.md).
2. **Next**: the goal, then what to do, most useful first. Each line says whether it waits for the user or for you.
3. **Bugs**: each screen bug has its video next to its steps. A click on a step jumps to that moment. A side list opens each quality area. **Network** shows, for each flow, what the user saw when the connection broke, and the time of each step on slow 4G and slow 3G. The list also has all tests, old against new code, the click traces, what was measured and the update log. `ut` writes the page from the run's own records. Never edit it by hand. A target shows only after `ut target --check ID yes`. The goal comes from `ut init --goal`.

**Learn** has up to three short [lessons](learn.md) from the user's own bugs. **Screens** shows other browsers, **Fits the app** the [API contract](contract.md), **AI prompts** the [attacks](ai-attacks.md).

Times taken while other programs fill the CPU are marked "computer was busy". They stay out of the metrics and are never compared. Measure them again when the computer is quiet.

`ut dashboard` refreshes it and prints two lines: the local page, and the files that changed since the last upload.

## Show it as an artifact

Do this right after the first `ut plan`, so the user can watch from the start.

1. Use your artifact tool that publishes files from disk. Pass the `files` from the `upload:` line. The first time, leave out `slug` and set a title such as "Test dashboard: checkout".
2. Give the user the link.
3. Save what the tool returned: `ut dashboard --sent SLUG VERSION`.
4. After each `ut update`, send only the files it lists, with the same `slug` and its `base_version`. Then save the new version. An open page refreshes itself.

The artifact is private to the user. Screenshots and videos show what was on the screen, so use test data only. Ask before you upload if real people's data could be in them.

Without an artifact tool, give the user the local page. It rereads its data every 10 seconds.

Send it at these moments: the start, each update, a broken main flow, each replayed bug, the end.
