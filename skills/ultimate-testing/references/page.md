# Web pages

Measure every web page you make or change. Do it on a production build. Start with this:

```
ut page --changed
```

It finds the changed page files, builds a private copy of the project, starts it on a free port, runs Lighthouse, and stops it. Your build folder is not touched. For pages that already run:

```
ut page http://localhost:3000/ http://localhost:3000/cart
```

Each page is loaded 5 times as a phone and 5 times as a desktop. The middle value is saved. Allow one minute for each page.

- **Names:** `cart-phone.lcp`, `cart-desktop.lcp`, `cart.js_size`.
- **Before and after:** run `ut gate --label before`, then `ut page`. Make the change. Run `ut gate --label after`, then the same `ut page` again.
- **Dev builds are refused.** They are bigger and slower. `--dev-ok` shows the numbers and saves nothing.
- **Behind a login:** save the login with Playwright's `storageState` and pass `--storage FILE`. Delete the file after use.
- **Fewer runs:** `--runs 3 --only phone`.

## When it cannot tell how to build

It knows Next, Vite, Create React App, Astro, Remix, React Router and plain files. For others, read the README and pass the commands:

```
ut page --changed --build "npm run build" --start "npm run serve -- --port {port}" --paths / /cart
```

Use `--static dist` when the build makes plain files. `--cwd packages/web` picks the app in a big repo.

Only the page is started. If it shows data, start the API too. The result lists requests that failed and other computers the page calls. If one is a live server, stop and ask the user.

## Read the numbers

| Number | Meaning | Good |
|---|---|---|
| `fcp`, `lcp` | first and largest thing on screen | lcp under 2,500 ms |
| `tbt`, `blocked` | time the page could not react | tbt under 200 ms |
| `cls` | how much things jump | under 0.1 |
| `inp` | slowest reaction to a press | under 200 ms |
| `unneeded_renders` | React components that ran with the same props, state and context | near 0 on big lists |
| `detached_nodes` | removed parts of the page that are still in memory | steady |

`tbt` counts blocking only between the first paint and the end of the load. A 400 ms loop before the first paint, or in a timer after the load, gave `tbt` 0 here. Blocking before the first paint shows in `fcp`. For blocking after the load, use a flow file and read `blocked`.

Lighthouse works out phone times from a fast load. `browser.mjs --phone` really slows the page down, with a slow processor and slow 4G. For slow 3G and broken connections use [ut network](experts/network.md). Compare each one only with itself.

On a busy computer, a button that does nothing took 50 to 100 ms here. So look at `slow_frames`: a frame with no script in it is the computer, not the page.

`cls` is counted from Chrome's own record. Lighthouse leaves out jumps right after a phone page appears, so its report can say 0 while we say more.

## Clicks, memory and React

Lighthouse only loads the page. Use a flow file for the rest. See [ui](experts/ui.md). Its numbers are named `NAME-flow.*`.

React counts need no change to the code. For real component names, run the flow once on a dev build. Vue, Svelte, Angular and others: not measured. Use the framework's own developer tools, count renders for one click before and after, and save them: `ut metric cart-flow.renders 42 count`.

## Other tools and languages

`ut page URL` works with any server language. If Lighthouse cannot open the page, use the browser's own trace. Check your method first: add 200 ms of blocking code and see the number rise. Then save it with `ut metric cart-phone.tbt 180 ms`.

## Not tested

Tried on a real Vite app. The Next, Astro, Remix and Create React App commands come from their documents and have not been run. Linux has not been tried.
