# Network expert

Goal: the feature still works, and tells the truth, when the connection is slow or breaks. You choose the tests by what the feature does.

## 1. Say what the feature is

Read the code of each flow. Ask: what is the worst thing that happens if one answer gets lost? That gives the kind. `ut network` then picks the tests.

| Kind | Features | Slow 4G and 3G | Lost in the middle | Offline, then back | Unstable |
|---|---|---|---|---|---|
| `payment` | pay, order, book, send money, spend credits | yes | yes, first | yes | yes |
| `form` | sign up, settings, comments, anything typed | yes | yes | yes | |
| `upload` | photos, files | yes | yes | yes | yes |
| `live` | chat, shared editing, live prices | yes | | yes | yes |
| `media` | video, sound | yes | | yes | yes |
| `search` | search, filters, suggestions | yes | | | yes |
| `read` | articles, product lists, reports | yes | | | |

A flow with two kinds takes the stricter one. A cart that ends in paying is `payment`. Change the choice when the code gives a reason: an app that promises to work offline needs `offline` for reading too. `--cases` replaces the choice and takes any of the five. Say why. Test P0 flows first. This works on apps that already exist: only a running copy is needed.

## 2. Write the flow

The same file as in [ui](ui.md), with a few more lines:

```json
{"url": "http://localhost:3000/cart",
 "steps": [{"name": "Type card name", "fill": {"label": "Card name"}, "value": "Ann"},
           {"name": "Pay", "click": {"role": "button", "name": "Pay"}, "important": true}],
 "done": {"text": "Order placed"},
 "count": "sqlite3 test.db 'select count(*) from orders'",
 "reset": "sh .ultimate-testing/checks/fresh-db.sh"}
```

- `important`: the one step that saves, pays or sends. The connection breaks there.
- `done`: what the user sees when it worked. It must not show before that step.
- `count`: prints how many records are stored. Always give it for `payment`. Without it the test sees requests only, and cannot say if something was saved twice.
- `reset`: puts the data back before each case, for flows that can run only once.
- `upload` with `file` picks a file: `{"upload": {"label": "Photo"}, "file": "/path/a.jpg"}`.

Use a production build. A dev build is far bigger, so its times on 3G mean nothing.

## 3. Run

```
ut network checkout.json --kind payment
```

Name the file after the flow's id, or pass `--name`. It takes about a minute. `--cases cut` repeats one case and keeps the others.

| Case | What happens | What must be true |
|---|---|---|
| slow-4g | 1.4 Mbit/s, each request waits 0.56 s | page and every step finish, and a wait over 1 s shows on the screen |
| slow-3g | 0.4 Mbit/s, each request waits 2 s | the same, slower. Also: pressing twice saves once |
| cut | the server gets the request, the answer is lost, then the user tries again | the page says so, and it is saved once |
| offline | the request never leaves, later the line is back | the page says so, typed text stays, and it works again |
| unstable | some requests fail, answers come at uneven times | the flow can be finished, and no part stays empty in silence |

It tries first on a normal line. If that fails, repair the flow file.

## 4. Check what it found

Look at each picture. Then read the code of the request: its time limit, what happens in the `catch`, whether a retry sends the same key, and whether the server refuses the second one.

- "Saved 2 times" needs a server fix: the page sends one key for each order, and the server answers a known key with the first result. A disabled button alone does not help after a lost answer.
- "Nothing says that it failed" is a guess from the words on the page. An icon without text counts as nothing, so look at the picture.
- File each cause once with `ut finding`. Money or data stored twice or lost: critical. Stuck with no way on in a P0 flow: high. No message, but trying again works: medium. A step over 10 s on slow 3G alone: low.
- Make a [replay](../replay.md). These steps work there too: `{"slow": "3g"}`, `{"lose": "**/api/pay"}` for a lost answer, `{"lose": "**/api/pay", "before": true}` for a request that never arrives, `{"offline": true}`. `lose` drops one request, the next that saves something. For a failed read, use `mock` with a status of 500.

## Not a web page

- **Android:** the `offline` step in [android](../android.md).
- **API, job or command:** the service it calls is the network. Point it at a small local stand-in that waits 30 s, closes the connection, or does the work and never answers. Check the time limit, the number of tries, and that a repeat saves once. Never do this to a real payment provider.
- **No network at all:** fill the column with `na` and the reason. Then test the cut that fits: power, a full disk, a pulled cable, a killed process. See [any part](../parts.md).
- **Not a browser:** stop the server or its port in the middle of the action, start it again, repeat the action, and check the data with `ut effect`.

## Limits

- Slow lines work on the page's own requests. A WebSocket stays open through `cut` and `unstable`. For chat, `offline` is the case that counts.
- `unstable` drops whole requests. Lost packets on a phone also show up as slow answers, which it copies with uneven waiting.
- `unstable` drops one to three requests. When a page asks for the same thing twice, the second answer can hide the loss. Try `--seed 2`, and read the code for requests without a `catch`.
- Requests from a service worker are not slowed down.
- Times come from this computer with a slow line added. A real phone is slower. `browser.mjs --phone` adds the slow processor.
