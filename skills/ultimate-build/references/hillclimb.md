# Improve a prompt step by step (hill climb)

Change one thing, test it on the same cases, keep it only if it is really better. Do this after the feature works, not while it is built.

**Only if all of these are true.** Else read 20 answers, fix the prompt by hand, compare old and new once, and keep the cases as a test.
1. The prompt is used often, or a mistake is costly.
2. There is a grade that a person agrees with. Never climb on taste.
3. There are 45 cases or more. 60 is a good start.
4. The failures come from the prompt. Missing data, a missing tool or a wrong grade is fixed first.
5. It passes less than about 95% now.

**The app calls Claude and the skill `claude-api` is there?** Its `build-eval` and `hillclimb` do this. Tell it to keep its files in the run folder, and keep back 20 or more cases that it never sees, for one last comparison.

## With our script

`climb` is `python3 SKILL_FOLDER/scripts/climb.py`. Work in `climb/NAME/` in the run folder.

1. **Cases**, one JSON per line: `{"input": ..., "expected": ..., "group": ...}`. Near copies get the same group. Show the user the riskiest ones.
2. **A small program** that reads the input, takes the prompt from `$PROMPT_FILE`, and calls the app through its real entrance. Tools that send, pay or delete are replaced.
3. **The grade:** `exact`, or a program that gives a score from 0 to 1. Prove it first: known good answers pass; empty ones, "I don't know" and confident wrong ones fail. A model as judge gets one yes/no question at a time.
4. `climb init DIR --cases FILE --run "..." --grade "..." --lock FILES --cap CALLS`. It splits into train (15), dev (20) and sealed (25), and locks cases and grade. Commands run in an empty folder, so use absolute paths in `--run` and `--grade`.
5. **Price.** Make 5 calls, multiply, and ask the user once: "This tests up to 6 versions on 60 examples and costs at most X. It finds large gains, not small ones. Go ahead?"
6. `climb compare DIR old old --on dev`. The same prompt twice shows how much is only luck. Is that larger than the gain you want? Stop.

**Each round, at most 6:**
- `climb compare DIR current current --on train` writes `train-results.json`.
- A new agent gets the current prompt, `train-results.json` and the rejected ideas. It never sees dev or sealed. It names **one** cause and makes **one** change. It first tries to change or delete a line, then to add one. No text from the cases in the prompt.
- `climb compare DIR current new --on dev`: KEEP needs 5 points or more, beyond the noise. REJECT goes on the list with the reason.
- Three rejects in a row: sort the failures by cause. Try one different idea, or stop.

**The end, once:**
- Take out each added line. If dev does not get worse, it stays out.
- `climb compare DIR first best --on sealed`. Only "GAIN PROVEN" changes the prompt. "No proven gain" is a normal result, and the old prompt stays.
- Show the user: the change, both scores with their range, precision, recall and F1 for labels, cases that got worse, time, cost and length.

The sealed cases are used up now. The script refuses a second look, changed cases, and calls above the budget. Do not work around it.
