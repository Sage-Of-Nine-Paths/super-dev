# A new package? The gate

Also for build actions, base images, editor add-ons, agent skills and scripts loaded from the web.

**First: is it needed?** The repo has a library for this job: use it. The language or platform does it: use that. A few clear lines do it: write them.

Then `ub package npm|pypi|go|cargo|maven|nuget|rubygems NAME [VERSION]`. It asks public registries and installs nothing. Do not send names of private packages.

**Take the name from the project's own page.** Models invent names, different models invent the same ones, and attackers register them. That a name exists proves nothing.

| Result | Do |
|---|---|
| STOP: does not exist, or recorded as malicious | do not install. If it was installed before, tell the user now: the secrets on that machine may be known. |
| light check passed: 5,000+ stars, no known hole, 7+ days old, no script at install, few others with it | you decide. Pin the version, list it in the plan and in "Decided for you". |
| CHECK, only because the version is too new | take the older version that it names, and run the gate again |
| CHECK, for a famous package backed by big tech, a foundation or the language team, and the reason is harmless and documented | you decide, and name the reason |
| CHECK, all others | the deep check, then the **user** decides, with the best known option beside it |
| UNKNOWN, or a system the script does not know | look at the registry and the project page yourself. Without an answer, no install. |

**Under 1,000 stars** the answer is no, unless big tech, a foundation or the language team stands behind it and the user agrees.

**Deep check:** who can publish, and did that change lately? Does the release match a tag in the source? Are releases steady, and are security reports answered? Which known projects use it? Read what runs at install and import: files, network, settings. Did it have an incident, and what changed after?

## Something better than what the repo has?

Staying is the default. A change needs all of this:
1. A real problem with today's library **in this repo**, with a number or a missing feature. "Modern" is none.
2. The gain measured on our own case, both set up well.
3. A known team or an independent test that says the same. An article is a hint, not proof.
4. The deep check.
5. It does all that we use today, also errors and edge cases.
6. A way back, and the old one leaves. Not two libraries for one job.
7. The yes of the user, who saw what the move costs.

If 1 or 2 is missing, stop there.

**After the build:** the lock file holds only what was approved, nothing came in at the side, and the package is really used.
