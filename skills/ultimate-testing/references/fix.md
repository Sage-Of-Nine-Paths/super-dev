# Fix it for me

Use this when the user says "fix it", "fix all serious bugs" or names a bug. Only proven bugs, and only those the user picked. The danger is a fix that passes its own test and is still wrong, so scripts check it on old and new code, and a second agent reads it.

## Before

`ut fix list` shows each proven bug, and what it still needs. A bug can be fixed when it has:

- **a cause and the right result:** `ut verdict ID verified --proof "..." --cause "..." --expected "..."`. The cause names the wrong line and why it is wrong. "It returns NaN" is the symptom.
- **a steady replay** that shows it every time. See [replay](replay.md).

Run `ut board --fixes`. If two fixes contradict each other, settle that first, as in [when fixes clash](experts.md#when-fixes-clash). Whoever writes the fix follows the decided one.

Show the user the list. Ask which ones, and ask by name about those that touch a main flow. No replay is possible? Then say so, and offer the fix as a suggestion only.

Flow checks and replay scripts must read the address from `UT_URL`, such as `${UT_URL:-http://localhost:3000}`. Otherwise they would test the old app, and `ut fix check` refuses them.

## The steps

1. **`ut fix start ID --by NAME`** makes a copy of the code. Give several ids only when they share one cause. For a main flow, add `--approved "what the user said"`. Fixes in different files can go to different agents at once. Fixes in the same file go one after the other.
2. **Edit in the copy only.** The smallest change at the cause. Dependency folders such as `node_modules` are shared with the user's real folder, so install and edit nothing in them. Look for the same mistake elsewhere, and file it as its own finding. Add a test that fails without the fix, in the project's own test folder and style. It should call code that both versions have, or it fails for the wrong reason. Leave old tests alone.
3. **Start the fixed app** from the copy, next to the old one: `ut serve --name fix-ID-app --cwd COPY --ready http://localhost:4001 -- COMMAND`. Both must run. Use a test database for each, or `--reset` in the replay.
4. **`ut fix check ID --url http://localhost:4001 --test "npm test -- pay" --suite "npm test"`**. It refuses when:
   - the replay still shows the bug, or no longer shows it on the old code either
   - the new test passes on the old code too
   - a line in an old test was changed, a test is skipped or ends early, a warning is silenced or the test setup changed. If the old test itself was wrong, ask the user, then `--ok-test "their words"`
   - a flow, an old bug near it or the project's tests now fail
5. **`ut fix review ID --by reader --says yes|no --ran LOG --why "..."`** by an agent that did not write it. Prompt below.
6. **`ut fix apply ID`** puts the change into the user's code. It commits nothing. Files that the app itself wrote in the copy, such as a database, are left out. If the user's code changed in the same place, nothing goes in, and the fix is kept in `patches/`.
7. **`ut fix final --url URL --suite "npm test"`** after all fixes are in and the user's own app was restarted. Stop the app of the copy first. It tests all of them together on the real code. Then `ut dashboard`, and `ut finish` again.

"CANNOT TELL" is not a pass and not a failed try. Clear its cause and check again. After two failed tries it stops. Tell the user what was tried. The cause is probably wrong, so go to [find the line](find-the-line.md) before a third. `ut fix undo ID` takes a fix out again.

## How much is tested again

The script picks the widest row that fits:

| The change | What runs again |
|---|---|
| any | the bug, its new test, main flows, old bugs near it, the project's tests |
| other files rely on it, or a main flow uses it | also every flow, and `ut compare` for the parts that rely on it |
| money, login, access, stored data, dependencies, settings, or nobody can tell what relies on it | also a second reviewer, named `security` |

## The reviewer's prompt

> Read finding ID, its cause and expected result, then `git diff HEAD` in COPY. You did not write this fix. Try to show that it is wrong.
> 1. Does it remove the cause, or only hide the symptom, such as by catching the error or treating this one input as special?
> 2. Name three other inputs or orders of steps with the same cause. Run at least one on the copy: `ut exec --name review-ID --cwd COPY -- COMMAND`.
> 3. Who calls the changed code? Does each caller still get what it expects?
> 4. Is there anything in the change that the bug does not need?
>
> Then vote with `ut fix review`. When you are not sure, say no and why.

Tell the user, for each bug: what was wrong, what changed, what was run again, and that nothing is committed.
