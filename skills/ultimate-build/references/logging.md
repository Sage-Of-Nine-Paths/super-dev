# Logs and cost

For each feature that saves something, runs in the background, or calls something outside. A change of text or style needs none of this.

## First: how does this repo log?

Open the two nearest features that do the same kind of work. Take over their logger, level, prefix, field names and ids. Write one example with `file:line` on the style card. If the repo has traces, metrics or a usage table, the same facts go there. No second logger, no new log package.

## Where a log line belongs

| Place | Log |
|---|---|
| a call to something outside ends | target, result, time taken, which try, the id that the other side gave |
| a background job ends | which job, for what id, result, how many done, skipped and failed |
| something important changes: money, rights, deletion, state of an order | who, which id, from what to what |
| the code decides to skip, stop or use a fallback | the reason. Else nobody can explain later why nothing happened |
| an error | once, where it is handled, with the cause and the ids. Not again in each layer above |

**Not:** at the start of each function, per row in a loop, "here 1", or what the web server logs already.

Levels as in the repo. If it has no habit: error = somebody must act, warning = wrong but handled, info = a finished piece of work, debug = only for the search of a mistake.

**Never** passwords, tokens, keys, whole prompts or answers, message texts, names or mail addresses. Ids are enough. An error of an outside service can quote the input: log its type and code.

## Cost: each call that costs money

Models, mail, text messages, maps, search, speech, storage, payment. **Do not ask whether to do it.**

1. **Does the repo record usage or cost already?** Do it in the same place, with the same names. Extend its shared client, so that all callers get it.
2. If not, one line per call from the place that wraps the client:

```
feature, provider, model or endpoint, units, tries, time, result, user or tenant id, request id of the provider
```

- **Units** are what the provider bills: tokens in, cached and out, or requests, seconds, characters, images. Take them from the answer of the provider. Do not estimate them.
- **Failed, cut-off and repeated calls cost too.** Log each try, or the sum of all tries.
- Money only if the provider returns it, or the repo has a price list. Do not write prices from memory into the code. An unknown price is "unknown", never 0.
- The feature name is needed: "which feature costs us the most?" must have an answer.
- A new table or a page for costs is a wish of its own. Offer it in the report.

In the report: about how much 1,000 uses cost, with the price, its link and its date, or "price not found".

## After the build

Cause one good run and one failure. Then read only the log, as a stranger: what happened, to which id, why, and what did it cost? Search the output for private text.
