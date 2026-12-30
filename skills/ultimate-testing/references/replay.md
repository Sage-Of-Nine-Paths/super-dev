# Replay a bug

A script repeats the same clicks, so nobody has to guess the steps. Do this for every bug a user can see, and for critical and high bugs of any kind.

## On a screen

Write the shortest steps that show the bug. The steps are the same as in [ui](experts/ui.md) and [network](experts/network.md). Add `bug`:

```json
{"url": "http://localhost:3000", "viewport": "1280x800",
 "steps": [{"name": "Open the cart", "click": {"role": "button", "name": "Cart"}},
           {"name": "Remove the last item", "click": {"role": "button", "name": "Remove"}}],
 "bug": {"see": {"text": "NaN"}, "note": "Total shows NaN when the cart is empty"}}
```

- `see`: what proves the bug on the screen. Add `"gone": true` when the proof is that it is missing.
- `test`: or a line of JavaScript that is true when the bug shows, such as `document.documentElement.scrollWidth > innerWidth`.
- `mark`: what to draw the red box around, if not `see`.
- `mask`: parts that change each time, such as a clock.

```
ut replay ID --flow bug.json --reset "sh .ultimate-testing/checks/fresh-db.sh"
```

`--reset` puts the data back before each try. If it fails, the answer is COULD NOT RUN. The script then:

1. runs the steps and takes the screenshot
2. draws a second copy with a red box and the note
3. starts a fresh browser, repeats the steps and records a video, with a cursor and the name of each step
4. checks that the bug showed every time, and that the last frame of the video matches the screenshot

The files go to `dashboard/bugs/ID/` in the run folder. Look at `marked.png` yourself.

`see` with a `text` looks at what is visible and minds capital letters, so "NaN" does not match "Finance". It looks at the first page only. When the proof shows in a new tab or inside an iframe, the answer is COULD NOT RUN: point `url` at the page that holds it. An error page counts as COULD NOT RUN, unless the bug itself shows on it.

`video_matches: true` means both held. If the bug showed but the picture differs, `mask` the changing part or fix the reset.

The note must say only what the replay shows. "The button can be clicked again while paying" needs a screen. "It charges twice" needs a second replay that counts the orders.

To hold a screen still, such as "Paying", fake the slow answer with a `delay` of 30000. A shorter one can end before the check on a busy computer.

## On Android

See [android](android.md). The command and the result are the same.

## Not on a screen

Read the app's address from `UT_URL`, such as `${UT_URL:-http://localhost:3000}`. `ut regress` and `ut fix` set it to test another copy of the app. Give a command that prints what it saw and exits 0 when the bug shows, 1 when it looked and the bug is not there, and 2 when it could not look. Check first that the app answers, such as `curl -sf "$URL" > page.txt || exit 2`. Without that, a stopped app looks like a fixed bug.

```
ut replay ID --times 3 --shows "sh .ultimate-testing/checks/other-users-order.sh"
```

## After

`ut replay` answers in one of four ways:

- Seen every time: use it as the proof in your verdict.
- UNSTEADY, seen sometimes: say "2 of 3 times" in the finding, and look for a race.
- Not reproduced: the steps or the finding are wrong, or the bug is fixed.
- COULD NOT RUN: a step or the script broke, so it says nothing about the bug. Repair the replay. Never count this as fixed.

Exit codes: 0 seen, 1 not reproduced, 2 could not run, 3 unsteady. After a fix, 1 is the good answer, so put `ut regress` in the queue, never a bare `ut replay`.

Steps, screenshot and video stay in `dashboard/bugs/ID/` after cleanup. After a fix by hand, `ut replay ID` runs the same steps again. It should end with "Not reproduced". `ut finish` keeps the replay, and `ut regress` runs it in later runs. See [memory of bugs](memory-of-bugs.md).

Run replays through the agent that found the bug, next to other work. Several can run at once.
