# Flows expert

Goal: the main paths work, and odd paths do not break them.

1. **Happy path.** Run each P0 flow like a normal user. Check the result, the stored data and the next screen. Reload and check again.
2. **Break one thing at a time**, P0 first:
   - empty, one, many, too long, wrong type, zero, negative, emoji, right-to-left text, names like O'Brien
   - click twice, press back, reload mid-way, two tabs, expired login
   - failed request, timeout, response that arrives after leaving the page. Slow and lost connections belong to the [network](network.md) expert
   - dates at midnight, month end, leap day and across time zones
3. **Many combinations.** Do not write them by hand.
   - List the flow's actions and the rules that must always hold: totals match, no lost items, no double charge.
   - Let `fast-check` commands or a `hypothesis` state machine try hundreds of orders. They shrink a failure to its shortest form. `ut tool fast-check` prints the folder to import (`FOLDER/lib/fast-check.js`), and `ut tool hypothesis` the words to put before `python`.
   - For many independent options, cover every pair of values. Most option bugs need only two.
4. **Races.** Find code that reads, waits, then writes. Send the same request 20 times at once. Then check the stored result.
5. **Screens.** `node {SKILL}/scripts/browser.mjs --url URL --explore 80 --seed 1 --out DIR` clicks around with a fixed seed. It skips buttons such as pay, send and delete, so test those with a flow file (see [ui](ui.md)). Run seeds 1 to 3. Replay a failure with its seed.
6. **Chat apps.** Write 15 to 20 conversations across: user type, goal, tone, and what goes wrong. Include a topic change, a correction, a vague message, two messages at once, a very long message and a request the bot should refuse. Check facts with code first. Use a yes-or-no judge only for what code cannot check, one question per judge. Run each conversation three times and report how many passed all three.

Put tests in a worktree or `.ultimate-testing/checks/`. Plant one bug in your worktree and run `ut gate --cwd WORKTREE` to prove a test can fail, then undo it. Checks run side by side, so give each its own data, or use `ut gate --serial`. Without `--label` that result is not saved.

When the cause is unclear, use the debugger in [find the line](../find-the-line.md).

Give each failure a [replay](../replay.md) with the shortest steps.
