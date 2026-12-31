---
name: architect
description: "Decides how a feature is built before code is written, and fits it to the repo: which API calls exist, what each one returns, what goes together and what stays apart, where data lives, and whether a new library, language, service or database is needed. Use before you add or change an endpoint, a client call, a dependency, a service or a new kind of file. Keeps designs small. Triggers: \"design the API\", \"too many API calls\", \"one endpoint or two\", \"which library\", \"tech stack\", \"where should this live\", \"architecture\", \"is this overkill\". For folder layers and import rules, use agent-ready-architecture."
---

# Architect

The best design is the smallest one that does the job, in the style of this repo. Look, decide, write it down in a few lines, build.

Small change, small design. A fix inside one function needs none of this. A new endpoint needs steps 1 to 3. A new language, service or database needs step 4 too.

## 1. Learn the repo

Find, with `file:line`:

- languages, framework, and what is already installed. Read the manifest files.
- two endpoints near the feature: address style, input checks, error shape, login, paging
- how the client calls them: one shared client, a cache, hooks, generated types
- who else calls the API: mobile app, other services, partners
- where settings, fixed data and files live today
- decisions that are written down, in docs or in the README

**The repo wins over your taste.** You know some tools better than others. That is no reason to bring them in.

## 2. Start from what people do

Do not start from tables. List each screen or action, then what it needs:

| Action | Data it shows | What it changes | Calls today |
|---|---|---|---|

Then check if an endpoint that exists already gives this, or would with one more field.

## 3. One call, or more?

Two mistakes pull in opposite directions. Fixing one often causes the other, so check both each time:

- **Too many calls**: a screen asks five times for what belongs together.
- **Too much data**: one call loads what nobody looks at.

| The two things | Do |
|---|---|
| are always shown together and are ready at the same time | one call |
| the second call needs an answer from the first | one call. Calls in a row cost the most, since each waits for a full trip. |
| must be saved together or not at all | one call, one transaction |
| one list, then a call for each item | put the fields in the list, or ask for all ids at once |
| one is slow, below the fold, or only seen after a click | apart. Load it when it is needed. |
| one changes each second, the other once a week | apart, so that the second can be cached |
| one is private, the other is the same for everybody and can be cached | apart, at the same time |
| only some people may see one of them | apart, or left out of the answer for the others |
| one may fail and the screen is still useful | apart, or one answer that can say "this part is missing" |

If two lines fit, take the one that is wrong at a higher cost: first saving together, then who may see it, then calls in a row, then the rest.

A few calls at the same time are fine. A few in a row are not.

**What an answer holds:**
- the fields that a caller uses today. Not the whole row, and never a secret or an internal field.
- a list has a limit and a way to get the next page
- what the client needs next after a change, so that it does not have to load again
- the same names, error shape and types as the other endpoints

**What to avoid:**
- an endpoint for one field, or one per button
- one endpoint with many switches that does everything
- a new endpoint that is a copy of an old one with one field more. Extend the old one: a new optional field is safe if leaving it out works exactly as before. A new limit, default or error for the old callers is not.
- polling, when the change can come with the answer of the action
- work in the request that the user does not wait for, such as sending an email. Put it in the queue that the repo has.

**Work at a fixed time**, such as a reminder: use the scheduler that the repo or its host has. Store that a job was taken before you do it, so that a restart or a second server does not do it twice. Say which time zone counts, and what happens if the server was down at that time.

**No login, or no client code in the repo?** Say it at the top of the plan. Do not invent a login. An id that the caller sends proves nothing.

GraphQL, gRPC and a layer for each client are answers to problems of many clients. Use them if the repo has them. Do not bring one in for one screen.

For what the query does and what the app does, and for tables, use the `database` skill.

## 4. Something new needs a reason

Go down this list and stop at the first that works:

1. Do we need it at all?
2. The repo has it already.
3. The language or platform has it built in.
4. A library that is already installed does it.
5. A few clear lines of our own, in the language of the repo.
6. A new library.
7. A new language, service, database or queue.

**For 6**, say in two lines why 2 to 5 do not work, and check: is it kept up to date, how many packages does it bring, how large is it in what users download, and what is its license?

**For 7**, make a short proposal and wait for the user:

- Two or three options. **The first is always the best one with what the repo has now.**
- For each: does it meet the need, what it costs to run and to deploy, who has to learn it, what breaks when it is down, how to undo it.
- Then let a second agent argue against your favourite, with the need and the options, but without your choice. Change your mind if it is right.
- Name what would change the decision, such as a size or a number of users. Below that line, take the simple one.

"Faster" or "standard" needs a number or a link. If the user already chose, build that, and name a serious problem once.

### Where does fixed data live?

| The data | Place |
|---|---|
| is small, and changes only with the code | a file in the code, in a format that the repo uses |
| is small, but other people change it, or it changes without a release | the database or the settings the repo has |
| is large, or not text | file storage. The code holds its address, version and checksum. |
| differs per environment | settings |
| is secret | the secret store. Never in the code. |

If old results must be explained or repeated later, keep a version with the data, and store that version next to each result.

## 5. Write it down

In your reply, at most this. Make a file only if the repo keeps such files.

- **Actions and calls**: the table from step 2, with the new calls. For each call its input, its answer and its errors.
- **Reused**: what exists and stays.
- **New**: each new thing, and why the ones before it on the list do not work.
- **Left out**: what you did not build, and when it would be needed.

Then look at it once more as somebody who has to maintain it. Remove each layer, setting and option that has only one use.

When it is built, the architect of the `ultimate-testing` skill counts the real calls and the unused data. Offer that to the user.
