# Unattended runs: loops you can trust

From Lauren Tan's "Loops You Can Trust" (June 2026) and pstack guide ch.07. Her frame is Andy Grove's breakfast factory: throughput is set by the limiting step, and in software that step is reproduction and verification. A loop without trustworthy verification "just creates compounding slop".

## 1. Gate: has this loop earned it?

All four must hold, or run it supervised:

- [ ] The task was done once by hand, or an agent did it while you watched, so "good" is known.
- [ ] The agent has the tools you would use: the verify skill, profiler, logs, seeded data.
- [ ] Every stage proves its work and can stop the line when it misses the bar.
- [ ] You read transcripts of earlier runs and turned repeated failures into checks, tools, or skills.

"Don't automate a bad loop": automating a slop loop yields more slop and burns tokens.

## 2. The contract (paste into the hand-off)

```text
Goal: <one sentence>.
Done means: <pass/fail predicate the agent can run, e.g. "zero callers of oldParse (rg -c 'oldParse\(' src = 0), all parser fixtures pass, oldParse deleted">.
Where: fresh worktree / cloud agent off <base>. Never touch other checkouts.
Permissions: commit without asking; open PRs ready; never merge, force-push, or delete branches you did not create.
Loop: until done. Each iteration: check the predicate, make the smallest justified change, verify against the real artifact, commit if it advanced, else discard; log one row.
Log: decisions.tsv (ts, phase, decision, why, evidence, result).
Escape hatch: if truly stuck after <N> iterations or hours without the predicate moving, stop and write up why, with the evidence.
```

"A duration is not a finish condition." "Run for 8 hours" or "make progress" gives the agent nothing to check.

## 3. The loop body

```text
check predicate --> smallest change --> verify real artifact --> advanced? --yes--> commit --> log row --> repeat
                                                              \--no---> discard --> log row --> repeat
```

- One change, one check, one row per iteration.
- "Might help" belt-and-suspenders gets reverted, not left to ride.
- A plateau means pivot the approach, not stop. Never relax the predicate.
- Side fixes that unblock the goal (flaky check, broken tool) go in their own commit or PR, then return to the predicate.
- Surface only irreversible actions, real product/preference calls, or a genuine dead end.

Harness notes: Claude Code `/loop` or a scheduled task; Cursor `/loop`; Codex or CI cron for headless runs; or a plain shell `until <predicate>; do <agent run>; done` with a cap. Prefer event triggers (CI finished, PR merged) over polling when the harness offers them.

## 4. Decision log

Append-only TSV, single-line cells, evidence as a pointer (SHA, `file:line`, artifact path), never prose.

```text
ts	phase	decision	why	evidence	result
2026-12-21T01:10:00Z	start	run started on branch parser-migrate	overnight contract	agent run 7f3a	open
2026-12-21T01:42:00Z	migrate	moved src/cli callers to newParse	smallest unit with its own tests	commit 3a9f1c2	tests green, 41 callers left
2026-12-21T02:15:00Z	migrate	reverted retry wrapper	predicate did not move; hypothesis refuted	commit 9b0e2d1 (revert)	reverted
```

Write rows with pstack `show-me-your-work/scripts/log.sh <log> <phase> <decision> <why> <evidence> <result>` when available (it strips tabs/newlines and defuses spreadsheet formulas). Without it:

```bash
row() { local c=() a; for a in "$@"; do a=${a//$'\t'/ }; a=${a//$'\r'/ }; c+=("${a//$'\n'/ }"); done
        printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$(date -u +%FT%TZ)" "${c[@]}" >> decisions.tsv; }
row migrate "moved src/cli callers" "smallest testable unit" "commit 3a9f1c2" "tests green"
```

Python: `csv.writer(f, delimiter='\t').writerow([...])` after replacing `\t`/`\n` in each cell. Wrong calls get a new superseding row; never edit history.

## 5. Morning audit

1. **Reconcile the log with the transcript.** Each row maps to a real action; each evidence pointer resolves and shows what the row claims; any unlogged fork or pivot gets a new row. Do not delete invented rows; supersede them.
2. **Cross-model review.** Spawn a reviewer on a different model family from the one that did the work (self-review does not count). It reads the trail and transcript and flags: weak or missing evidence, verification claimed but not in the transcript, risky choices (premature, scope creep, symptom patches), gaps a skim would miss.
3. **Hand-back format:**

```markdown
Finish predicate: <verbatim> -> <met | not met: current value>
Iterations: <n>. Landed: <commits/PRs>. Discarded: <what and why>.

## Attention
reviewed by <model name>
- <flag> (rows 12-14)
- ...
```

"No flags" is a valid Attention list; omitting the reviewer model is not.

## 6. Scaling up (only after the single loop is trusted)

- Queues of independent changes: one owner agent per PR, a fresh verifier per PR, no owner merges on its own verdict.
- Event-started loops (bug report → triage → repro → fix → verify): every stage can stop the line. Her repro stage must hit the broken state twice with screenshots/video before a fixer starts; the fixer writes a test, makes the smallest provable fix, records before/after, opens a draft PR; a human can object while the thread is open.
- Migrations: do the first unit by hand, have the agent write a codemod plus a checker, migrate small units (her StyleX migration moved to one leaf component per day after a huge one-shot PR still shipped bugs), and stop the run on the first failed check. "Catch defects at the lowest value stage."
