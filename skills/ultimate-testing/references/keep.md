# Tests the user keeps

Most checks here end with the run. `ut keep` turns a main flow into a normal Playwright test in the user's own project. It runs in their CI, without this skill. When the page changes, `ut keep` repairs the test, and never changes what it expects without the user's word.

Offer it at the end of a run, for P0 flows with a screen that work now. Writing into the project needs a yes. So does installing Playwright.

## Make one

1. Take the flow file from [ui](experts/ui.md). End it with an `expect` for the result that matters, not only a greeting. Best is to load the page again and see that the order is there.
2. Find things by `role` and `name`, then `label`, `text`, `testid`. A CSS path breaks first.
3. For things that may exist only once, use `{unique}`: `"value": "ann+{unique}@example.com"`. For a password, use `"$E2E_PASSWORD"`.
4. `ut keep new checkout.json --url http://localhost:3000`. Without Playwright settings in the project, it drafts those too. Add `--start "npm run dev"`.
5. Show the user the draft. After a yes, the same command with `--approved "their words"`.

You can also write the test yourself: `ut keep new --with DRAFT --to e2e/checkout.spec.ts`.

It goes in only if:

- it passes 3 of 3 times
- it fails when the server call behind it fails. The script makes each call that saves something fail, one at a time. If every test stays green, nobody looked. If a call has nothing to do with the tests: `--fine "POST /api/log=only counts visits"`
- no test in the file stays green whatever breaks. If one needs no server: `--fine "TITLE=reason"`

"CANNOT TELL" means that no server call was seen, as on a page that the server builds whole. Break the feature by hand once and see the test fail.

## Run them

`ut keep run`, or `ut keep run FILE --url NEW --old-url OLD`. It also runs Playwright tests that the project had before. Do it after each change. A failed test runs again before it gets a name:

| Answer | What to do |
|---|---|
| LIKELY A BUG | the server refused or failed, the page threw an error, a control is dead or gone, or the result is wrong. Prove it and file it. Leave the test red |
| PAGE CHANGED | the control is not there, but one with a similar name is. Look at the page and the last commits. Changed on purpose? Repair |
| UNSTEADY | failed once, passed once. Look for a race, shared data or a fixed wait. Do not add retries |
| COULD NOT RUN | the app or the settings do not work |
| CANNOT TELL | read the message yourself |

These are first guesses. A renamed button can also be a mistake, so check that somebody meant it.

## Repair one

1. Write the new version to a file of its own. Change only how the test finds things, or add a step that users now need.
2. `ut keep repair e2e/checkout.spec.ts --with NEW --url URL`. For a shared file with locators, add `--tests` with the tests that use it.
3. Show the user each line it prints, above all each NEW STEP and NEW CHECK. After a yes, run it again with `--approved "their words"`. The old version stays in `patches/keep/before/`.

| The new version | Then |
|---|---|
| finds a control in another way, adds a click that users now need, or adds a check | allowed, and shown |
| does anything else: changes a check or what it rests on, drops a step, types other data, adds code | refused, until the user says the new result is right: `--ok-change "their words"` |
| skips a test, swallows an error, forces a click, fakes an answer, takes "the first" of several, or only waits longer | always refused |

Then it must pass 3 of 3 times, and still fail when the server fails. Never skip a test because the feature seems broken. That red test is the bug report.

## Limits

- `ut keep` uses the project's Chromium settings only, and names those it left out. In CI, the project's settings can run more browsers.
- A server on `https` or a web socket hides its calls, so the answer is CANNOT TELL.
- The script reads the test as text. When it is not sure that a change is harmless, it asks.
- Projects with Cypress, WebdriverIO or `pytest-playwright`: write the test in that tool and style, see it pass three times, then break the feature once and see it fail. For a repair, follow the table above by hand.
- Android: `ut replay` with Maestro files. `ut keep` does not make those.
