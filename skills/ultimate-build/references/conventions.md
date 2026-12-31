# Write it like the repo does

New code must look as if the team wrote it. That covers names, but more often it is about which helper to call, where a file goes, and whether a thing is a class or a function.

One expert (`architect`, or you if it sleeps) fills **one card**, `conventions.md` in the run folder. Each builder and reviewer gets it. For a small change no card is needed: read the lines around, run the lint.

## Where the rules come from

For each topic stop at the first that answers it **and** has a recent example in the code:

1. What a program enforces: formatter, lint, compiler settings, commit hooks, CI steps.
2. Written rules: CLAUDE.md, AGENTS.md, CONTRIBUTING, style guides, decision records. **Check that a rule is alive:** look at up to five recent files. If hardly any follows it, the code wins for now, and you tell the user. Rules on security, data or law always count.
3. The two or three nearest examples of the **same role**. A repo can use classes for services and functions for helpers, and both are right.
4. Shared helpers. Search by meaning: "money", "price", "currency", "format".
5. The history of these files in the last months. Which way do new files go?
6. The default of the framework, then of the language.
7. The user, only if two ways are really open and a change later is costly.

If the contributing guide does not allow code by AI, stop and tell the user.

**Old and new style side by side:** new files take the newer one. A small edit in an old file keeps the style of that file. Never add a third style. Do not convert old code on the way.

**Names that cross a border** follow the border: a JSON field, a column or an environment variable has the style that the others there have, whatever the language does.

**A bad habit of the repo:**
- only taste: follow it.
- costs work, such as the same helper copied five times: do not write the sixth, call one of the five.
- dangerous, such as a query glued from text, a swallowed error or a missing check of rights: do not copy it. Write it safely, in the same form, and tell the user where the old places are. Dangerous means that you can say who is harmed and how.

## The card, one page

Write orders, not "if ... then". Each line has a `file:line`. Leave out what the formatter does anyway.

```
Checks:        format, lint, types, and tests of this area, as commands
Copy the shape of:   service FILE, endpoint FILE, test FILE
Names:         file, type, function, constant, test, JSON field, column: style and example
Form:          class or function, for each role this feature needs
Dependencies:  how a part gets its database, client, settings
Errors:        what is raised or returned, and where it is caught
Logs:          logger, level, prefix, ids and cost of the nearest feature. See logging.md
Imports, comments:   one line each
Use these:     need, helper, file:line
Files:         new ones, and the one place that connects them
Patterns:      the repo's own. New: none, or which and why
Do not copy:   old or unsafe places
Not certain:   the rule, what speaks for and against, what we do now
```

## Class or function?

- The nearest code of the same role decides.
- No such code yet: a class only if there is state to keep, or two or more functions share the same dependencies. Else a function.
- A framework that asks for a class gets a class.
- Never a loose function that opens its own connection where services get theirs passed in. Never a class that only holds functions where the repo uses modules.

## Design patterns: factory, singleton and others

1. **The repo has a way for this kind of problem? Use it**, also when plain code is shorter. `ponytail` may not cut it if there are two examples of the same role.
2. Else the plainest code: a function, an `if`, a table of values, an argument.
3. A **new** pattern only for a need that exists today, named with a `file:line` or a sentence of the requirement.
4. A small change never brings a new pattern.

| Pattern | Worth it when, today | Try first |
|---|---|---|
| factory | the type is chosen while running, from two or more real types, in more than one place | a call, a function, a map from name to type |
| singleton | hardly ever by hand. One costly shared thing, such as a pool of connections | made once at the start and passed in, or the container's single instance |
| repository | the repo has them, or there are two real stores | the ORM and one named function |
| strategy | two or more ways exist now, chosen by input or setting | a function as an argument |
| adapter | an outside service called from several places | one small module |
| events | the repo has them, or several parts react that the sender must not know | a direct call |
| state machine | many states, and a wrong jump does harm | allowed values and one function that checks the jump |
| interface, base class | two real versions, or the rule of the repo or framework | the concrete type, a shared function |

Before anything shared: what if two requests use it at once? Does data of one user stay inside? What after it fails?

## Own files, small calls

An independent feature sits in its own files, and the existing code makes a small call into it. The folder scheme of the repo comes first: in a repo by layers that means one new file in each layer.

| | Own files | Existing file |
|---|---|---|
| could be deleted and the rest still works | yes | |
| new screen, endpoint group, job, outside service | yes | |
| new field or branch in an existing flow, or a fix | | yes |
| must be saved together with the old code | the logic, but the transaction stays with the caller | if the split would cut it |

**Connect it**, best first: the place the repo made for this (route list, hook, middleware, menu). One import and one call. One optional argument that changes nothing when left out. Never a changed copy of the old function.

If the feature is optional, say whether its failure may stop the main flow.

**Split too far:** a file with one tiny function used once, both files needed to understand either, many values passed across, each change touches both. Put it back together.

**Join copies?** The same business rule twice, such as a price, a tax or a right: join now. Equal by chance: leave them. A shared helper that would need a switch per caller: leave it.

## After the build

Run the checks after each step, not only at the end. The output of a program convinces more than an opinion.

1. Format, lint and types pass, without new lines that switch a rule off.
2. No new findings of the lint on our files. **On a large feature, if the repo has a tool for unused code:** run it here and on the state before (`ub copy before --at base`, then install there), and compare. Our files alone do not show an old function that lost its last caller.
3. All new names against the card.
4. Each new file beside its example: same way to get dependencies, raise errors, log and test.
5. For each new function: the closest existing one, by meaning.
6. Each new class, layer and setting: who uses it today?
7. Old files: only the connecting lines changed. No reformatting, no renames.

**Dead or unfinished?** The owner of the part decides, with the contract in hand:

| Question | Then |
|---|---|
| Does the requirement or a contract line need it? | unfinished: finish it and test it through the real entrance |
| Is it called by name, by the framework, by settings or from another repo? | alive: note where |
| We wrote it, and none of the above? | dead: remove it with its test, setting and package |
| Our change made old code unused? | remove it if it is private to this repo. Else tell the user. |
| Not ours? | leave it, one line in the report |

In doubt it is unfinished. Do not call a dead part from somewhere only to quiet the tool.
