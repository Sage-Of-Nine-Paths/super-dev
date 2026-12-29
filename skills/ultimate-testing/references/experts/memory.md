# Memory expert

Goal: memory settles instead of climbing, and garbage collection stays cheap. [measure](../measure.md) lists what else is worth a look.

## Server

1. Look from outside while you send load. This works for any language and includes child processes:
   ```
   ut watch --pid PID --name api --seconds 60 --requests 6000
   ```
   It shows true memory, CPU, files, sockets and threads. Files or sockets that keep growing are a leak. Memory that grows here is only a hint. `levelled off` means it rose and then rested, so run longer or go to step 2.
2. Prove a leak. Leak mode does a full clean-up before each sample:
   ```
   ut serve --name leak --probe node --measure leak --ready URL -- START COMMAND
   ut leak URL --name leak --seconds 60
   ```
   Use `--probe python` for Python. The probe finds Node and Python workers on its own. For Java, start the app as usual and add `--java PID` to `ut leak`. For others see [stacks](../stacks.md).
3. Read the verdict:
   - `leak`: each request leaves `bytes_per_request` behind. Run twice as long to rule out a cache that is still filling.
   - `no leak`: under 100 bytes per request. Read `say`: it names a small steady rest. `--floor` changes the limit. On a small device, set it from the free memory and the time it must run.
   - `small leak`: a few bytes stay every time, in numbers given with `--series`.
   - `levelled off`: a cache filled up. Check that it has a limit.
   - `unclear` or `too few samples`: run longer. This run proved nothing.
4. GC cost. Start again with `--probe node` and without `--measure leak`, run `ut load`, then `ut probe NAME`. It reports the count, total and longest pause for each kind of collection. In Node the times are V8's cost for each collection. The longest one matches `--trace-gc`, and the total can be a third higher. Compare at the same load. `gc_share_pct` above 5, or a pause above 50 ms on a request path, is worth a finding.

Leak mode makes each request use about three times the CPU in Node, and up to ten times in Python. Lower `--rate` if requests fail. Never take times from it. Test each important route: `ut leak` sends one request again and again. Node worker threads are not seen by the probe.

## Stack

- Threads or tasks that keep rising: each one holds a stack.
- Recursion on user data: send input nested 10,000 deep. A crash is a finding.

## Browser

`node {SKILL}/scripts/browser.mjs flow.json --repeat 15` repeats a flow (file format in [ui](ui.md)) that starts and ends on the same screen. It collects garbage each time and compares heap, page nodes and listeners. Rising listeners usually mean an effect without cleanup. Timers are not counted, so search the code for `setInterval` without `clearInterval`. A leak under 20 KB a loop needs `--repeat 60` to show.

## Find the cause

Name the exact object and the line that keeps it. Read the code first. Then:

- Browser: the `--repeat` run above already uses `memlab`. Its `held_by` is the path that keeps the objects.
- Python: `ut tool memray -- run -o FILE APP ARGS`, send the load, stop the app, then `ut tool memray -- stats FILE`. It names the lines that made the most memory. It runs the app with its own Python. An app with packages needs memray installed next to them.
- Node server: `memlab find-leaks` said "No leaks found" for a real server leak. Use the number from `ut leak` and read the code for the causes below.

Usual causes: a global map or array that only grows, a listener or timer never removed, a cache with no limit, a closure that holds a large object, streams and connections left open, data kept per user and never dropped.

Garbage collection too often? Look for large short-lived objects in hot code: parsing the same JSON again, copying arrays in loops, joining strings in loops.

A `leak` verdict is a signal. A finding also needs the line that causes it.
