# Other browsers

Chromium is the default, and nothing else runs unless the user picks it. When the feature has a web page and the user said nothing about browsers, ask once, together with the question about integration and CI:

> Should I also test in Firefox and in WebKit, the engine of Safari? If a browser is missing on this computer, that is a download of about 300 MB each. Without an answer I test in Chromium only.

- A yes to one or both: `ut init --browsers firefox webkit`, or later `ut browsers --choose firefox webkit`.
- No, or no answer: go on with Chromium. Do not ask again. In the report, say "tested in Chromium only".

Then, for each main flow with a screen: `ut browsers flow.json`, and again with `--phone`. The flow file is the same as in [ui](experts/ui.md). It plays the flow twice in Chromium, to learn what changes by itself, such as a clock. Then it plays it in the others and compares words, numbers, fields, pictures and controls. If the flow changes data, add `--reset COMMAND`, or numbers that move are not compared.

| Answer | Meaning |
|---|---|
| SAME AS CHROMIUM | same steps, words and controls |
| DIFFERS | it works, but something looks different. Open both pictures |
| BROKEN HERE | a step does not work, or a control is switched off or covered, so a user of this browser is stuck |
| CANNOT TELL | the flow fails in Chromium too, or the browser could not play it |

It exits with 4 when a browser is missing. Add `--fetch` only if the user knows the size.

For a bug that shows in one browser only, make the replay there: `ut replay ID --flow bug.json --browser webkit`.

WebKit here is the engine from Playwright, close to Safari but not Safari itself. Real iPhones also differ in keyboard, video and storage. Speed, memory and slow networks are measured in Chromium only.
