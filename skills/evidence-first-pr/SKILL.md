---
name: evidence-first-pr
description: "Before claiming done or opening a PR, assemble a proof bundle a reviewer can check faster than the diff: user-visible change, failing-then-passing repro, screenshots/video from the real app, perf numbers vs baseline, Mermaid statechart for state logic, blast radius; then a PR body whose ## Why opens with the goal. Also sets the contract for overnight/unattended runs: finish predicate, decision log, morning audit by another model. Use for 'open a PR', 'show me your work', 'prove it', 'I'm going to bed', 'run this overnight'."
---

# Evidence-first PR

Lauren Tan's team reviews evidence, not code. In her 2026 AI Engineer talk, code review shrinks to checking verification artifacts: videos, screenshots, diagrams, formal proofs. Her rule for those artifacts ("verification is the entrypoint"): they must prove the work is correct, show it matches intent, and be **easier to review than the diff**. From "Loops You Can Trust": she wants the failing-then-passing test, the before/after video, the trace or heap snapshot, and the same check rerun on main after merge. "Artifacts beat plausible explanations."

This skill makes the agent build that bundle before it says "done", then write the PR around it.

**If pstack is installed:** call `blast-radius` (step 5), `benchmark-checklist` / `principle-explain-the-number` (step 4), `statechart` (step 3), `show-me-your-work` (unattended runs), and follow `poteto-mode` playbook `opening-a-pr.md` (step 7). This skill adds the bundle layout, recipes for TS/JS and Python, a PR body checker, and a harness-agnostic overnight contract.

## When to use

- About to say "done", "fixed", "works", or open a PR.
- The user asks "show me", "prove it", "evidence", "before/after".
- The user hands off unattended work: "I'm going to bed", "run overnight", "loop until done".

## The proof bundle

Keep it in `evidence/<branch-or-task>/` (gitignored unless a reviewer needs it committed). Only include what applies; every item answers a reviewer question.

| Item | Reviewer question | Required when |
|---|---|---|
| `summary.md` | What changed for the user, in one paragraph? | always |
| `repro-before.txt`, `repro-after.txt` | Was it broken, and is it fixed by this change? | bug fix |
| `*.png`, `*.aria.yaml`, `*.mp4`/`*.webm` | Does it look and behave right in the real app? | UI / CLI / API behavior |
| `perf.md` | Is it faster, by how much, measured how? | perf claim |
| `statechart.mmd` | Which states and transitions exist now? | state logic changed |
| `blast-radius.md` | What else could break, and what makes it safe? | always (one line for trivial diffs) |
| `decisions.tsv` | Why these choices? | multi-step or unattended runs |

Details and commands per item: [references/proof-recipes.md](references/proof-recipes.md).

## Procedure

### 1. State the goal and the finish condition

Write `summary.md` first: the goal in the user's words, then the checks that mean done ("text output stays byte-identical, JSON parses, both run on the sample project"). Match the check to the change: CLI runs the real command; UI walks the changed flow in the running app; parser or migration replays saved input; perf compares before/after profiles; storage reads the written value back.

If the open question is a design choice, not a defect, she prefers prototypes over plans ("come back with a demo"): build 2-3 throwaway variants, drive and screenshot each, and bring the comparison instead of a written plan.

Check: every finish condition is a command or observation someone else could rerun.

### 2. Reproduce before, pass after

For a bug: hit the broken state on the unchanged code first. Her repro automation must hit it **twice**, with screenshots or video. Capture the failing output, then the passing output on the fix, on the same surface.

- Commit the failing test before the fix, so history shows red then green (TDD cadence; pstack `tdd`).
- TS/JS: `npx vitest run path/to.test.ts 2>&1 | tee evidence/.../repro-before.txt` on `git stash` or the parent commit, then again after.
- Python: `pytest tests/test_x.py::test_case -x 2>&1 | tee .../repro-before.txt`.
- No cheap test path? Drive the real app with the feature-map driver (`feature-map-verification`) and save the before/after screenshots or transcript.

Check: `repro-before` shows the failure, `repro-after` shows the pass, both from the same command. "Inconclusive" or a different surface is not a pass; say so.

### 3. Capture the behavior and, for state logic, the statechart

Drive every entry point of every touched feature (use `feature-map-verification` step 6) and save trigger + end state. Video when the behavior is motion or a sequence; screenshots + ARIA snapshot otherwise.

If the change adds or alters states (modes, async flows, retries, wizards, connection status), add a Mermaid `stateDiagram-v2` from the user's point of view. She reviews the statechart **alongside** the videos: a wrong assumption about "what happens next" becomes a transition you can point at. With pstack, `/statechart` draws it from a TLC-checked TLA+ model; without it, use the sibling `state-model-first` skill if present, or draw it from the code and label it `drawn from code, not model-checked`.

Check: every state in the chart appears in at least one screenshot/video or is marked unreached with the reason.

### 4. Numbers with a baseline

For any perf claim, write the claim before running ("p50 export is 30% faster on the 60k-row set"). Then answer the seven benchmark questions with evidence: limiter ("why not double?"), both sides tuned like production, no physical limit broken, errors counted, at least 5 alternating runs with median and range, end-to-end relevance, work actually happened in the timed region. Verdict: faster, slower, no measurable difference, or inconclusive.

Recipes: `hyperfine` for commands; `node --cpu-prof`, `py-spy record` for the limiter; Playwright trace or Chrome performance trace for UI. See [references/proof-recipes.md](references/proof-recipes.md).

Check: `perf.md` gives one primary number with unit, run count, range, and limiter. Missing limiter or untuned side means the verdict is "inconclusive".

### 5. Blast radius

Look past the diff: callers grep will not show (serialized formats, DB columns, feature flags, other languages reading the same bytes, timing). Find the one fact the change is safe because of, and prove it by running code (a script or test that calls the real function), not by arguing. Rate how sure you are: said so < pointed at the line < walked the failure < ran it < reproduced in the app.

Check: `blast-radius.md` names that fact, the level it reached, and lists confirmed risks separately from cleared ones, each with a real `file:line`.

### 6. Independent check

The author checks what it meant to build. Before the PR is called verified, have a fresh agent (ideally another model family) rerun the finish conditions from `summary.md` on the head commit and answer PASS, PASS+NOTES, or FAIL. Green CI and an approving bot review are not verdicts, because neither runs the change as a user would.

Check: the verdict names who produced it and the commit SHA it ran on.

### 7. Write the PR body

Use [references/pr-template.md](references/pr-template.md). Title `type(scope): subject`, naming a real symbol when one carries the change. Body under 40 lines, `##` headings in order: `Why`, `What changed`, `Scope`, `Tradeoffs`, `Blast Radius`, `Verification` (drop empty ones). `## Why` opens with the goal as one sentence a user would recognize. `## Verification` links artifacts and pastes the decisive lines (failing→passing output, the primary number). Small, landable commits; stack follow-ups.

Check: `python3 scripts/check_pr_body.py PR_BODY.md --evidence-root .` exits 0 (headings in order, Why opens with a goal sentence, body under 40 lines, every linked local artifact exists).

## Unattended and overnight runs

She runs agents overnight only under a contract, and only after the loop has earned trust. Full recipe: [references/unattended-runs.md](references/unattended-runs.md). In short:

1. **Earn it first ("don't automate a bad loop").** The task was done once by hand or watched; the agent has your tools (verify skill, profiler, logs); every stage can stop the line; repeated failures already became checks. If any is missing, run it supervised.
2. **Contract:** goal; a pass/fail finish predicate ("a duration is not a finish condition"); isolated worktree or cloud agent; permissions pre-answered; a loop (check predicate → smallest change → verify real artifact → commit or discard → log one row); an escape hatch ("if truly stuck, stop and write up why").
3. **Decision log:** append-only TSV `ts, phase, decision, why, evidence, result`, one row per decision or iteration; evidence is a pointer, never prose. pstack `show-me-your-work/scripts/log.sh` writes rows safely.
4. **Morning audit:** reconcile the log with the transcript (add superseding rows, never edit history), then a reviewer on a different model family reads trail + transcript and the hand-back ends with an `Attention` section: `reviewed by <model>`, then flags pointing at rows. "No flags" is allowed; omitting the model is not.

Check: the predicate's final state is reported verbatim, with what landed, what was discarded, and the Attention section.

## Done when

- The bundle exists, each applicable item answers its reviewer question, and every claim in the PR body links to an artifact.
- Bug fixes show the same command failing before and passing after; perf claims carry baseline, run count, range, limiter.
- An independent verdict exists for the head SHA, and `check_pr_body.py` passes.
- After merge, the same check reruns on main (or the follow-up to do so is stated).

## Anti-patterns

- "It compiles" / "tests pass" as the only evidence for a behavior change.
- A plausible paragraph instead of an artifact; screenshots of the start state only.
- Perf numbers from one run, a debug build, or a warm cache on one side.
- A statechart drawn from intent rather than code, presented as checked.
- Leading the PR with what files changed instead of the goal; 200-line PR bodies.
- Grading your own homework: the author's PASS counts for nothing.
- Relaxing the finish predicate to declare victory; treating a plateau as a stop; "run for 8 hours" as the goal.

---
Adapted from pstack by Lauren Tan (MIT), github.com/cursor/plugins/tree/main/pstack (show-me-your-work, blast-radius, benchmark-checklist, poteto-mode playbooks opening-a-pr / autonomous-run / shipping, guide ch.06-07).
