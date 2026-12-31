# UI expert

Goal: see every screen a user sees, find what is broken, then what is cluttered.

## Capture

1. Write one flow file per P0 and P1 flow:
   ```json
   {"url": "http://localhost:3000", "steps": [
     {"name": "open cart", "click": {"role": "link", "name": "Cart"}},
     {"name": "coupon", "fill": {"label": "Coupon"}, "value": "SAVE10"},
     {"name": "applied", "expect": {"text": "10% off"}}]}
   ```
   Steps: `goto`, `click`, `fill`, `press`, `hover`, `select`, `wait` (ms), `expect` (add `"gone": true` for hidden). A step that opens a pop-up of the browser needs an answer: `"answer": true` for OK, a text to type, or `false`. Without it the answer is Cancel. `popups` in the result shows what was asked, and `downloads` the files that the page saved. Find things by `role`, `label`, `text`, `testid`, or a CSS string.
2. Record: `ut exec --name ui-cart -- node {SKILL}/scripts/browser.mjs flow.json --axe`. Repeat with `--phone`: phone size, real touch, slow processor, slow 4G. `--slow 3g` slows down only the network.
3. It saves a picture each time the page paints, so short in-between states are kept. Read `contact-sheet.png` first. Open single frames only where something looks off. `frames.json` gives the time and step of each frame.
4. The result lists console errors, failed requests, repeated API calls and accessibility problems. `slow_frames` names the script and line that froze the page. `react` shows which components ran without need, for each step.
5. Then the flow runs 4 more times with nothing recording: 3 for the times, 1 for memory. So the flow must work again and again. If it can only run once, reset its data between runs or pass `--times 0`. Then no times are saved.
6. For pages that were made or changed, also run `ut page --changed`. See [web pages](../page.md).
   In a flow file, `{unique}` becomes a new word in each run, and `"value": "$E2E_PASSWORD"` reads the environment.
7. If the user chose other browsers, play each flow there too: `ut browsers flow.json`. See [browsers](../browsers.md).

Cover these states: empty, loading, one item, many items, long text, error, offline, no permission, success. Make them with steps in the flow file:

- `{"mock": "**/api/cart", "status": 500}` fakes an error
- `{"mock": "**/api/cart", "json": []}` fakes an empty or odd answer
- `{"mock": "**/api/cart", "delay": 3000}` makes it slow
- `{"offline": true}` cuts the network. The [network](network.md) expert tests this in depth

Add `{"goto": "/"}` after a mock to load the page again.

## Check

- **Broken:** overlap, cut-off text, sideways scroll, flicker, jump on load, spinner that never ends, buttons that do nothing
- **Rules:** `ut skill web-interface-guidelines` (Vercel). Check focus, forms, labels, touch size, long text and dark mode.
- **Same fact, same value:** list each number, status, name and date that more than one screen shows. Note them all, do an action that changes them, and note them again. They must agree, also after a reload. If two differ on purpose, their labels must say why. File a mismatch as `bug` with both screens named.
- **Keyboard:** finish the P0 flow without a mouse

## Improve

`ut skill impeccable` has `critique.md`, `distill.md`, `clarify.md` and `audit.md`. Use the `ux-ui-audit` or `design` skills if installed. For each screen ask:

1. What is the one thing the user came to do? Is it the most visible thing?
2. What can go? Repeated labels, extra borders, rarely used actions, text nobody needs.
3. Are related things close and alike things alike?
4. Does the user know what just happened and what to do next?
5. How many steps and choices does the main task need? Can one go?

Keep the product's own style. Give the frame name with each point. For each broken thing, make a [replay](../replay.md). Broken things are `flow` or `bug`. Ideas are `ux`, low severity, at most five, best first.
