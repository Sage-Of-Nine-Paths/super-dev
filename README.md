# super-dev

Skills for coding agents that plan, build, test and prove the code they write. They work in any codebase.

## Install

In Claude Code:

```
/plugin marketplace add Sage-Of-Nine-Paths/super-dev
/plugin install super-dev@super-dev
```

Or copy the four main skills:

```bash
git clone https://github.com/Sage-Of-Nine-Paths/super-dev
mkdir -p ~/.claude/skills
cp -r super-dev/skills/ultimate-build super-dev/skills/ultimate-testing super-dev/skills/database super-dev/skills/architect ~/.claude/skills/
```

Then ask: "build coupons with ultimate-build", or "test the checkout flow with ultimate-testing".

## ultimate-build

Builds a feature from idea to working code, in any repo and language.

- **Routes first.** A simple change goes to one agent. A change that can fail in silence, is hard to take back, calls something outside, adds a screen or leaves the wish open gets experts and a reviewer. You can overrule it: "quick, no team" or "with the full team".
- **Wakes only the experts the feature needs**, and writes down why: product manager, architect, database, security, UI/UX designer, frontend, operations, AI, ML, and one who asks what can be left out.
- **They design apart, then disagree with proof.** A suggestion goes only to the experts it touches. After two rounds the main agent decides. You decide what is hard to undo.
- **Asks you a few questions once**, together, each with a suggestion.
- **Writes code the way your repo does**: names, structure, classes or functions, patterns. It reads that from your code first.
- **Checks every new package** before it is installed: does it exist, is it kept up, has it known holes, do you need it at all?
- **Treats a model's answer as input.** It uses a fixed format, checks each answer, and compares prompts on examples that the prompt never saw.
- **Reviews again after the build.** The experts check the result, then unused and unfinished code of the feature goes.
- **Leaves your repo clean.** Notes stay in `~/build-runs`, a folder per feature. It commits only on the branch of the feature, and never pushes.
- **Records itself.** Time, tokens and cost per step and agent, measured scores, and how many findings of each expert were right. `ub stats --all` compares all runs. `ultimate-testing` keeps the same record, in the same place.

**Does it help?** We compared it with one agent that makes a plan first, on 15 features of one small web app. Judges who did not know which build was which ran the same attacks on both.

| | One agent with a plan | This skill |
|---|---|---|
| Ten clear features, first version of the skill with the full team: hidden tests failed, of 77 | 1 | 1 |
| Five harder wishes, reworked skill: first or equal in correctness | 1 | 5 |
| Same five: medium faults found | 6 | 1 |
| Same five: easier to read | 4 | 1 |
| Same five: time per feature | 2 to 4 minutes | 7 to 13 minutes |

So the skill routes each request first, and a simple, clear change goes to one agent without a team. After these runs we added a step that keeps rare worries out of the code. Two of the five features were built again with it. Both had about a quarter less code and were still more correct than the single agent's, and one was also the easiest to read. One small app is a hint, not a proof for yours.

It needs Python 3.9 or newer and git.

## ultimate-testing

Tests any app in any language with parallel expert agents.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/testing-map-dark.svg">
  <img src="assets/testing-map-light.svg" alt="Map of a test run. Every run sets the goal, learns the app and recalls old bugs. Then five lines: new feature, fix or change, find the cause, fix it for me, and tests to keep. They join at the experts, at the proof, or at the report. A script checks each finding, the experts vote, the main agent proves it, and fixes that clash are settled before the report.">
</picture>

Pick a line by what you want. Quick mode skips the experts. It is made for one small change.

- **Follows each click** through the API, database and Redis, and shows what changed in the data.
- **Works with any database, queue, file or device.** Ready scripts are shortcuts. For anything else, the agent writes one command that reads the state, and the skill proves that it sees changes.
- **Runs old and new code side by side**, then says "slower", "no worse" or "cannot tell".
- **Measures** speed, load limits, memory, leaks, garbage collection, page speed and single functions, down to the slow line.
- **Tries slow 4G, slow 3G and lost connections**, and picks the tests by what the feature does. For a payment it checks that nobody is charged twice.
- **Looks for** broken flows, security holes, production traps, dead code, weak prompts and poor screens.
- **Compares your numbers with strong products**, with a link to each source.
- **Checks who your API change breaks.** A script compares old and new, field by field. The agent then finds who calls it.
- **Tries 24 fixed attacks on AI features**, such as hidden orders in a document, and any that the agent adds for your app.
- **Fixes bugs when you say so.** The fix must remove the bug, pass the old tests unchanged, and get a yes from a second agent. You commit it.
- **Writes browser tests that you keep**, as normal Playwright files, and repairs them when the page changes. It never changes what a test expects without your word. If the feature is broken, the test stays red.
- **Teaches you from your own bugs**, with up to three short lessons and a question each.
- **Tests in Firefox and WebKit too**, the engine of Safari, if you choose them. The default is Chromium.
- **Checks your tables** when a change touches them: do they fit, do they hold 100 times more, do they keep wrong data out, and can the change go back?
- **Checks your API design.** It counts the calls behind each click, and finds data that nobody uses. It also asks if a new tool or language is needed.
- **Walks through the changed screens as different users**, made for your feature. Each says what they expect before they click. Your requirement decides who is right.
- **Keeps away from your live database.** If a setting leads to one, nothing starts. With your yes it can read one, one small query at a time.
- **Remembers bugs** and replays them later, so an old bug cannot come back quietly.

The main agent proves each finding before you see it. A live dashboard shows progress, and screen bugs come with a video.

It needs Python 3.9 or newer, Node 22.19 or newer, and git. It has been tested on macOS. Android support is written but not yet run on a real phone or emulator.

## database

Helps the agent design tables and write queries, for SQL and MongoDB. It reads how your repo does it, and follows that.

- **Extend or new?** It checks if an old table should hold the data, and asks you before it makes a new one.
- **Easy to merge later.** A new table stays small, and shared facts get the same names and types as in the old one.
- **Query or app?** The query makes the set small, the app does the thinking.
- **Gives connections back**, also after an error.
- **Changes tables in safe steps**, with a way back. It never writes to a live database.

The data expert of ultimate-testing then checks the work against the same rules.

## architect

Decides how a feature is built, before the code is written. It follows your repo and keeps things small.

- **One call or more?** It starts from what people do on the screen. What belongs together comes together, and nothing that nobody uses.
- **Your stack first.** A new language, service or database needs a short proposal, a second agent that argues against it, and your yes.
- **A place for fixed data**: in the code, the database or file storage.

## The other skills

| Skill | What it does |
|---|---|
| [trust-pyramid-audit](skills/trust-pyramid-audit/SKILL.md) | Scores a repo on how well it catches bad code, and ranks what to fix next |
| [agent-ready-architecture](skills/agent-ready-architecture/SKILL.md) | A folder per feature, with import rules that agents cannot break |
| [correction-to-check](skills/correction-to-check/SKILL.md) | Turns each correction into a lint rule, type or API change, and proves it works |
| [test-portfolio-planner](skills/test-portfolio-planner/SKILL.md) | Picks the cheapest test that catches each risk |
| [feature-map-verification](skills/feature-map-verification/SKILL.md) | Lists the features and checks them in the real running app |
| [state-model-first](skills/state-model-first/SKILL.md) | Maps every state of a feature before you build it |
| [model-code-conformance](skills/model-code-conformance/SKILL.md) | Checks that the code matches its state model |
| [evidence-first-pr](skills/evidence-first-pr/SKILL.md) | Collects proof that a change works before the pull request |

Some of these use skills from [pstack](https://github.com/cursor/plugins/tree/main/pstack) when it is installed.

## Credits

We learned from many people and teams. They are all in [CREDITS.md](CREDITS.md).
