# Memory of bugs

The skill keeps every proven bug and every lesson of a repo. It lives in git's own folder (`.git/ultimate-testing/`). Git never lists it, and every worktree of the repo shares it. Look things up with a command. Never open the whole file.

## At the start

```
ut recall --files src/cart.js src/pay.js
ut recall --symptom "total shows NaN"
ut recall --stack error.txt
```

You get at most five short notes: what broke, why, how it was found, and how to replay it. Use them to decide where to look first. A note is a hint from an earlier run. Check it in the code. "OLD: its files are gone" means the note may no longer apply.

## Replay old bugs

```
ut regress --url http://localhost:4000
```

- It takes bugs near the changed files first, then bugs of P0 flows. `--all` takes every bug.
- It puts them in the queue. `--now` runs them at once. `--id ID` runs one.
- `--url` points old replays at the port in use now. Check scripts can read it as `$UT_URL`.

| It prints | Meaning |
|---|---|
| still fixed | every step ran and the bug did not show |
| BUG IS BACK | it was fixed and shows again. Tell the user at once |
| still there, known | nobody has fixed it yet |
| gone now, fixed | it was open and no longer shows after a code change |
| gone now, unsteady | it no longer shows, but the code is the same. Look for a race |
| COULD NOT RUN | this says nothing about the bug. Fix the replay or check by hand. The queue counts it as failed, so read the line under it before you say a bug is back |

Old bugs run next to other tests to save time. When one seems to show there, the queue runs it again with nothing else running, and only that answer counts. If it then passes, the note says that the tests disturb each other. Give those tests their own data.

A bug without a replay is listed as "CHECK BY HAND". Do that, or say in the report that you did not.

## At the end

`ut history` shows how many findings of each expert were proven, over all runs. Add `--metric NAME` for how one number moved.

`ut finish` saves each verified bug, its replay and the result. You do nothing. A replay that holds a password, an email or a home folder is not saved. Read such values from an environment variable instead.

`ut bugs` writes `.ultimate-testing/BUG-REPORT.md`, the list for the user.

After a fix, offer to add a test to the project for that bug. The memory stays on this computer. A test in the project also protects teammates and CI.

## The same bug twice

The same error in the same function is joined by itself. When only the words are close, `ut finding` prints "LOOKS LIKE OLD BUG". Read both. If they are one bug: `ut remember --same NEW OLD`.

## Lessons

Save what would have made this run faster or better. One or two sentences, only if the code does not already show it:

```
ut remember --lesson worked --text "Seed 200 orders first, or the slow list stays hidden" --files src/orders.js
ut remember --lesson missing --text "No check for uploads over the proxy limit" --edit "references/experts/flows.md: add large uploads"
```

`worked`, `failed` (did not help) or `missing` (the skill lacked it). A wrong note: `ut remember --forget ID`. To correct one: `--id ID` with the new text.

`ut lessons` lists them for the user, with the suggested edits. Change the skill only for those the user accepts. Then run the skill's tests, and `ut lessons --done ID accepted`.

`ut lessons --share ID` shows the exact text that other repos would see. Add `--yes` only after the user agrees. It refuses secrets and names from this project. The check can miss things, so read the text yourself.

## Limits

- Function names are found from the text of the file. In some languages the name stays empty. Then give `function` in the finding.
- A replay keeps the check scripts it names, but not other files those scripts load.
- `ut clean --purge` keeps the memory. Delete the folder only when the user asks.
