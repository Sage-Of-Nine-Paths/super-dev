# Calls to a language model

For each call that the feature makes. These are rules. Do not ask the user about them, except where it says so. The `ai` expert may break one with a fact, and logs it.

**Providers differ and change.** Before you build, open the provider's own page for this exact model: structured output, limits, settings, end reasons. Note link and date. Names, prices and settings from memory are often wrong.

## One card per call, in the plan

```
Job:        one sentence, and why plain code cannot do it
Who waits:  a person now, a person later, a program
Mode:       live, live and streamed, background, batch
Client:     file:line of the repo's client. Does it retry? How often?
Model:      exact id. Effort and output limit, written down
Input:      fields, largest size, which parts come from strangers, too long: what then?
Output:     plain text, or the type in the code
Unknown:    what comes back if the input does not hold the answer
Checks:     ranges, lengths, ids that must exist, sums
Failures:   cut off, refused, wrong form, wrong value, too slow, provider down
Money:      worst case = tries x price. Limit per user and per day
Twice:      what stops the same job from running or being saved twice
```

## The form of the answer

**Does code read the answer? Then it has a schema and is checked. Always.**

1. Use the provider's schema feature. "Answer only in JSON" in the prompt, or cutting JSON out of text, is not enough.
2. **One type in the code is the source**, made with the library the repo has: Pydantic, Zod, or that of the stack. The schema is made from it.
3. **Every field has a description**: meaning, unit, format, range, and when it is empty. Descriptions and names are instructions to the model.
4. Fixed choices are a list of allowed values, with a way out such as `unclear`.
5. A value that may be missing can be null, and the description says when. A required field without a way out makes the model invent.
6. **Ranges and lengths stand in the description and in the check in the code.** Some providers refuse them in the schema, others accept and ignore them.
7. Flat and small. Only fields that something uses. No open maps, no private data in names.
8. No field for the model's thinking. Ask for `evidence` with the exact words from the source, and let code look them up.
9. Do not build decisions on a confidence number from the model, unless you measured it.

Plain text is better when a person reads it and no code needs its parts.

## Reading the answer

1. **Look at the end reason before you parse.** A cut-off answer has failed, also if the JSON is valid.
2. Check with the type, even if the provider promises the form.
3. Then check the meaning: ids exist, sums add up, dates are in order. Valid is not correct.
4. **One function turns the raw answer into a checked result or a named reason**, and does nothing else. Clean first (spaces and line breaks at the ends, line breaks inside a one-line field), then check the length. The code around it only decides what to save, log and answer.
5. The answer is input from outside: escape it on a page, never put it into a query or run it.
6. Never fill a failed answer with a default that looks real. No `{}`, no zero.

| Cause | Do |
|---|---|
| cut off | once more with more room, or ask for less |
| wrong type or range | one repair: send the answer and the exact error |
| meaning wrong, and money, health or safety depend on it | a person looks at it |
| value is not in the input | accept null. Do not ask again |
| refused | an own message. Not the same request again |
| too many requests, provider down | the client of the repo handles it |

One extra call at most. **Do not write a retry module**, and do not wrap a client that retries already. If the repo has no client, use the official SDK with its own retries. A module for calls and retries is built only when the user asks for it.

## Settings

- **Do not cut input in silence.** The end of a long text is often the point of it. Take a limit that the model and the budget really need. Above it: refuse with a clear message, or keep start and end and say so in the input. Never cut through a character.
- Write down effort, output limit, time limit and input limit. Defaults differ and change with the model.
- Leave out temperature and similar unless the page of this model says that it takes them.
- The output limit also pays for hidden thinking. Too low gives an empty answer that still costs. To get shorter text, say so in the prompt.
- Allowed ranges live in one place with the other settings, and are checked at the start.
- Keys stay on the server.
- The same request twice at once pays twice. Let the second one wait for the first, if that is cheap to do.
- Save the user's request before the call, the answer once after it, with prompt version, model, request id and end reason.
- Limits per user: input size, requests per minute, amount per day.

## Stream the answer?

| | Stream? |
|---|---|
| a person reads a long text live | **offer it to the user** |
| done in about a second, or short | no. Show "working" |
| JSON that a program reads | no |
| JSON shown as cards | maybe, one finished card at a time |
| must be checked before anybody sees it | no |
| leads to an action | never act before the end signal |
| takes minutes, or people leave the page | a background job, then tell them |
| thousands of items, nobody waits | batch, often at half the price |

Ask only in the first case, together with the other questions:

> When the AI answers, should the text appear bit by bit, or all at once?
> **Bit by bit:** people see something sooner and can stop it. The full answer does not come sooner, and if something breaks they see half an answer.
> **All at once:** simpler, and we can check the answer before it is shown. People wait with a "working" sign.

If you stream: a partial answer is a draft. Do not save, count or act on it. A stream that ends without an end signal is broken. The stop button really stops the call. Try it through the real proxy, since many hold text back. Save once at the end with a state: complete, stopped, cut off, failed.

## Tests, with a pretend answer, no cost

**At least these six for each call with a schema.** Bundle them in one table of cases if the repo does it so.

| Pretend answer | Must happen |
|---|---|
| good | read into the type, saved once |
| valid, but the end reason says cut off | not used |
| half JSON | a clear error, nothing saved |
| right form, value out of range | refused by our own check |
| refused, with and without text | own message, no second try |
| input lacks the answer | null or `unclear`, no invented value |

A plain-text call needs the first, second and fifth. For a stream add: broken in the middle, ended without a signal, stopped by the user.

Then one real call, if there is a key and the user agreed to the cost: does the provider accept the schema?
