# Tests

`python3 tests/selftest.py` checks the runner in a throwaway repo: prompt hash, leak detection, finding checks, votes, cleanup, and that the user's files stay unchanged.

`node tests/replaytest.mjs` checks bug replays in a real browser: a true bug, a bug that shows only sometimes, and a false claim.

`node tests/phonetest.mjs` checks the Android logic with a stand-in phone and a stand-in Maestro. It needs `ffmpeg`. It has not been run on a real emulator yet.

| Test | Checks |
|---|---|
| `python3 tests/followtest.py` | click traces from request to database and cache |
| `python3 tests/comparetest.py` | old code against new, with a planted slowdown |
| `python3 tests/sampletest.py` | memory, leaks, load limits, start time |
| `python3 tests/functest.py` | single functions: cost, growth, old against new |
| `node tests/pagetest.mjs` | Lighthouse, page memory, React renders |
| `node tests/networktest.mjs` | slow 4G and 3G, lost answers, offline, unstable lines, on a good shop and three bad ones |
| `python3 tests/effecttest.py` | any other stack: `ut effect`, printed numbers, and no skip or pass for a wrong reason |
| `python3 tests/fixtest.py` | "fix it for me" and lessons: wrong and cheating fixes are refused, a good one goes in and can be undone |
| `python3 tests/contracttest.py` | 34 kinds of API change, old app against new, odd requests |
| `python3 tests/attacktest.py` | the 24 AI attacks on a stand-in that obeys and one that holds. No real model is called |
| `node tests/browsertest.mjs` | Firefox and WebKit against Chromium, and the new dashboard pages. Downloads nothing. Without those browsers, pass `--no-browsers`, or set `UT_PLAYWRIGHT` to the folder of a `playwright-core` whose browsers you have |
| `python3 tests/keeptest.py` | browser tests the user keeps: 61 repairs judged, a blind test stays out, and each kind of failure gets its name. Set `UT_PLAYWRIGHT_TEST` to a folder that has `@playwright/test`, or it installs one into a temporary folder |
| `python3 tests/guardtest.py` | live databases: which settings lead to one, that nothing starts, and which reads are refused. Set `UT_PG_TEST` as its first lines say to also read a real PostgreSQL |
| `python3 tests/recalltest.py` | bug memory and old replays |
| `python3 tests/telemetrytest.py` | time, cost, numbers and findings of a run, logged outside the repo. The other tests turn this log off |
| `python3 tests/targettest.py` | the product expert's targets and its place in the order |

Each takes 10 seconds to 2 minutes. Run timing tests on a quiet computer.

`fixture-app/` is a tiny shop with planted bugs, for trying the whole skill. Copy it out, run `git init` and commit, then test it. Do not run it in public.

<details><summary>Planted bugs (spoilers, do not show the experts)</summary>

1. Parallel buys oversell stock
2. SQL injection in search
3. Any user can read any order
4. One review query per product
5. `recent` keeps every request
6. Cart adds a listener on every open
7. Products load twice
8. `Orders.jsx`: interval never cleared
9. `Orders.jsx`: an old reply can replace a new one
10. `refund` is unfinished
11. `legacyTax` is dead
12. Prompt: order details forbidden and required
13. Prompt: length and format rules clash
14. Low-contrast text
15. `applyDiscount` goes below zero over 100%
16. `splitPayment` parts do not add up
17. `topSellers` has a loop inside a loop

</details>

## Results, 2026-12-28

**Experts.** Bugs 1 to 14, six Sonnet agents: 13 of 14 found, 33 findings, 25 after removing repeats, no false alarms among them. Number 9 was missed. After a change to `production.md`, a fresh agent found it. The run also found bugs nobody planted, such as a request for `//` that stops the server.

**Promises.** One Sonnet writer and one Sonnet checker, with no help in between: 30 agreed promises, 35 tests, 11 bugs, all confirmed by the main agent. They found 15 and 16, and a bug the six experts missed: a letter such as "é" is damaged when a request arrives in two pieces. The tests caught 19 of 20 deliberate breaks. The missed one changes nothing a user can see today.

**Slow line.** With 20,000 orders, `ut hot` put 86% of the busy time on one line of `topSellers`, bug 17.

**Queue.** 36 tests on a computer other programs kept at 100% CPU: it started with one test at a time and climbed to five as room came back. Main flows ran first and the load test ran alone.

**Replays.** One agent followed the guide on the shop and filed three screen bugs. Each showed up 2 of 2 times, and each video ended on the screenshot.

**Weak networks, 2026-12-30.** One Sonnet agent with only the guide chose all five cases for buying, and slow 4G, slow 3G and unstable for browsing. It found the double order after a lost answer (replayed 3 of 3 times), the endless "Paying…", and the empty list without a message.

**Data expert.** A small shop with nine planted database mistakes, one Sonnet agent per run. First run: 7 of 9, and it never read the Supabase pages. After the guide made that step firm, a fresh agent read them and found 7 of 9: it caught the price in a float, and did not report the lost rows of the way back. That step is firmer now and was not run again. The counter row that all orders update needs two connections, and PGlite has one.

**Database skill, 2026-12-31.** Two Sonnet agents, on MongoDB 9.0.9 and on PGlite.

- *Writing:* one added refunds to a PostgreSQL shop with only the `database` skill. It made a new table in the shape of the old one, kept a refund limit under parallel requests, and held no connection during the payment call. We ran its eight tests again: all pass. It named seven weak spots in the skill, all fixed since. The new text was not tried by another agent. PGlite runs one thing at a time, so the row lock was not tested.
- *Checking:* the data expert got a MongoDB shop with 12 planted mistakes. It found 12 of 12, and more that were real. We confirmed four of its claims ourselves: overselling, leaked connections, a filter from outside, and open transactions.

**Architect and personas, 2026-12-31.** Six Sonnet agents, on real PostgreSQL 18.7 and MongoDB 9.0.9. The sample apps are not kept.

- *Checking:* a ticket shop with these planted mistakes: calls in a row, one call per ticket, two calls for one field, secret and unused fields, a copied endpoint, a package and a second language that nobody needs, and a failure shown as success. The architect found all of them. It left the slow call alone that was apart for a reason. Its fix, on slow 4G: 18 calls to 4, 83 KB to 3 KB, 10.2 s to 1.2 s. We repeated the calls and the KB. It also found a ticket that pays back twice, which nobody planted. We saw that too.
- *Building:* one agent added class bookings with the `architect` and `database` skills. Two calls for the screen, no new package. We tried its limits: 50 people for 10 seats gave 10 bookings, and one person with 29 requests at once got 5, the most allowed. It named seven weak spots in the skills. All are fixed, and the new text was not tried again.
- *Personas:* three walked through the same shop with no hint. Together they found the false "Sent!", the dead Download button, the count that stays wrong, the missing refund, and a list that moves under the pointer. A fourth agent judged them against a written requirement. It kept out both wishes that the requirement rules out, and turned them into questions. It filed the two broken promises as bugs.
- The trials led to three things in `browser.mjs`: a step can answer a pop-up, and the result shows saved files and the calls, KB and calls in a row for each action.
- Not tried: personas on Android, and the vote of the other experts on what they file.

**The skill on itself, 2026-12-31.** Six kinds of expert read and ran this repo: 31 findings, all proven by the main agent, all fixed. 25 of them are in scripts and have a test that covers them. Six are in the guides.

- The worst: `ut network` called a double charge on a normal line fine, `ut finish` accepted tests that never ran, the live database guard missed several common ways to name a database, and random clicks could submit a form on another host.
- Not covered: the scanners, a full trace, Android, Firefox and WebKit, `ut leak`, `ut limits` and `ut watch`. Linux and Windows were not tried.
