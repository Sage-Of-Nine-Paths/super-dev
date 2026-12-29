# CI: here, GitHub, both or neither

## Ask first

1. `ut ci` lists the project's own checks and what CI already runs on push. It runs nothing.
2. Add the useful ones to the queue. Never add deploy, publish or release steps, or anything that needs live secrets.
3. Ask once, with facts: "Your CI already runs lint and tests on push. Where should these run: this computer, GitHub, both or neither? Here it takes about 3 minutes."
4. `ut choose ci here`, `github`, `both` or `neither`. For `integration`, use `yes` or `no`.

The answer is kept for this repo, so ask again only when the user wants a change or the checks have changed. Tell the user which saved answer you use.

Ask at the start and carry on with the other tests while you wait. If the user is away, leave it unanswered and say so at the end.

If the branch is already pushed, read CI's own result instead: `gh run list --branch BRANCH --limit 3`.

| Answer | What you do |
|---|---|
| here | add the checks to the queue |
| github | leave them out of the queue. Read the result with `gh run list` |
| both | do both |
| neither | leave them out, and say so in the report |

`ut` runs the queue's CI tests for `here` and `both`.

## Before and after numbers on a pull request

`ut ci-file` prints a workflow. It checks out the pull request, puts the base next to it, and measures both on one machine, in turns. The table goes to the job summary.

1. Write a benchmark in the project that prints one line for each number: `checkout.db_reads 4 count`. Queries, requests, bytes and file sizes are best, because a shared runner does not change them.
2. Try it on this computer. It must run after a fresh install, with no secrets.
3. `ut ci-file --setup "npm ci" --bench "node bench/run.mjs"`, and show the user the file.
4. Ask: "May I add this file to your repo?" After a yes, run it again with `--write`. Do not commit or push without a yes for that too.

The benchmark and its data must be committed. `.ultimate-testing/` is hidden from git, so GitHub does not have the checks you wrote there.

## Reading it

- "higher every time": the lowest new value is above the highest old one.
- "no clear change": the values overlap. That does not prove they are equal.
- Times on shared runners are noisy. Use `ut compare` on this computer for a claim about speed.
- The first pull request has no benchmark in its base, so it shows only new numbers.
- Each side runs its own benchmark file. If the pull request changes the benchmark, the numbers are not comparable.
- Set `BLOCK: "yes"` only when the user wants a red check for higher counts or sizes. Times never block.

## Keep it safe

- The workflow reads the repo, gets no secrets and writes no comment. Keep it that way.
- Never use `pull_request_target` or `workflow_run` to build or run code from a pull request. They can hold secrets and write access.
- Actions are pinned to a full commit. When you update one, take the commit from the action's own repo.
- After an edit, check the file with zizmor if the project has it.

## Other CI systems

The Python part in `ci-compare.yml` needs only `SETUP`, `BENCH`, `ROUNDS` and `BLOCK` in the environment and two folders. It works on GitLab, Jenkins and others. Write the few lines around it yourself.

## Tested so far

The Python part was run on this computer with better, worse, equal and broken sides. zizmor 1.33.1 found no problem. The workflow has not been run on GitHub.
