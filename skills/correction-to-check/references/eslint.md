# ESLint recipes (flat config, ESLint 9)

Verified on 2026-12-21 with ESLint 9.39 and Node 26, using the runnable copy in
[../examples/eslint-flat-local-plugin](../examples/eslint-flat-local-plugin).
Run `npm i -D eslint@9 && npm run test:rules && npx eslint src` there. Expect
RuleTester to pass and `eslint src` to exit 1 on the bad fixtures.

## 1. Quick wins: no custom code

Try these first. Each takes one config entry and lets you write the message.

| Correction | Rule | Snippet |
|---|---|---|
| "Don't import X" / "use our wrapper" | `no-restricted-imports` `paths` | `{ name: "axios", message: "Use src/lib/http.ts (retries, auth, tracing)." }` |
| "Don't use useEffect" | `no-restricted-imports` `importNames` + `no-restricted-syntax` | see below |
| "Renderer must not import main" | `no-restricted-imports` `patterns` in a `files:`-scoped block | see below |
| "Don't call `Date.now()` in reducers" | `no-restricted-properties` | `{ object: "Date", property: "now", message: "Inject clock from src/time.ts." }` |
| "Don't use global `fetch`" | `no-restricted-globals` | `{ name: "fetch", message: "Use http.get() from src/lib/http.ts." }` |
| Any AST shape | `no-restricted-syntax` + an esquery selector | `{ selector: "CallExpression[callee.name='setTimeout'][arguments.1.value=0]", message: "…" }` |

Scope by path, so the one allowed place stays legal without inline disables:

```js
// eslint.config.js
export default [
  { files: ["src/**/*.{ts,tsx,js,jsx}"], rules: {
      "no-restricted-syntax": ["error", {
        selector: "CallExpression[callee.name='useEffect'], CallExpression[callee.property.name='useEffect']",
        message: "useEffect is banned in product code. Derive the value during render, or use the hook in src/framework/ (useSubscription)." }],
      "no-restricted-imports": ["error", { paths: [{ name: "react", importNames: ["useEffect", "useLayoutEffect"],
        message: "Use the framework hooks in src/framework/ instead." }] }],
  }},
  { files: ["src/electron-renderer/**"], rules: {
      "no-restricted-imports": ["error", { patterns: [{ group: ["**/electron-main/**"],
        message: "electron-renderer must not import electron-main (not even types). Move the shared type to src/shared/." }] }],
  }},
  { files: ["src/framework/**"], rules: { "no-restricted-syntax": "off", "no-restricted-imports": "off" } },
];
```

Gotchas found while testing:
- A later `files` block that sets the same rule **replaces** the earlier
  options. It does not merge them. Repeat the `paths` entries in the scoped
  block, as the example config does.
- With `@typescript-eslint/parser`, the core `no-restricted-imports` also flags
  `import type { X } from "../electron-main/…"`. That gives the "not even
  types" boundary from her talk. (Tested.) Don't use typescript-eslint's
  `allowTypeImports: true` for a hard process boundary.
- `no-restricted-syntax` sees only syntax. A renamed import (`import { useEffect as ue }`)
  slips past the call selector, which is why the `importNames` ban sits
  alongside it.

## 2. Custom rule in a local plugin (no publishing needed)

Layout used in the example:

```
eslint-local/
  index.js                         export default { meta: { name: "eslint-plugin-local" }, rules: { "no-timer-as-fix": rule } }
  rules/no-timer-as-fix.js         the rule
  rules/no-timer-as-fix.test.js    RuleTester
eslint.config.js                   import local from "./eslint-local/index.js"; plugins: { local }, rules: { "local/no-timer-as-fix": "error" }
```

Rule skeleton (see the example for the full file):

```js
/** @type {import("eslint").Rule.RuleModule} */
export default {
  meta: {
    type: "problem",
    docs: { description: "Disallow timers used to paper over ordering bugs" },
    schema: [],
    messages: { zeroDelay: "{{name}}(..., 0) hides an ordering bug. Find the state owner and derive the value, or use the framework scheduler. Do not add a comment to justify it." },
  },
  create(context) {
    return {
      CallExpression(node) {
        if (node.callee.type === "Identifier" && node.callee.name === "setTimeout") {
          const d = node.arguments[1];
          if (!d || (d.type === "Literal" && d.value === 0)) context.report({ node, messageId: "zeroDelay", data: { name: "setTimeout" } });
        }
      },
    };
  },
};
```

Test with RuleTester. It throws on failure, so a plain `node file.test.js`
works, and so do vitest, jest and `node --test`:

```js
import { RuleTester } from "eslint";
import rule from "./no-timer-as-fix.js";
new RuleTester({ languageOptions: { ecmaVersion: 2024, sourceType: "module" } }).run("no-timer-as-fix", rule, {
  valid: ["setTimeout(retry, 5000);"],
  invalid: [{ code: "setTimeout(() => setOpen(true), 0);", errors: [{ messageId: "zeroDelay" }] }],
});
```

For TypeScript sources, pass `languageOptions: { parser: (await import("@typescript-eslint/parser")).default }`
to RuleTester. For type-aware rules, use `@typescript-eslint/utils`
`RuleCreator` with `parserOptions.projectService`.

Rules worth knowing before writing your own: `eslint-plugin-boundaries`, or
`import/no-restricted-paths` (layer boundaries); dependency-cruiser (dependency
graph rules, including type-only imports, run as `depcruise src`); `react-hooks`
and the React Compiler lint (compiler diagnostics are signals agents should
see too); `@typescript-eslint/switch-exhaustiveness-check`.

## 3. Ratchet when the pattern is already common

- **ESLint bulk suppressions** (ESLint 9.24+): run `npx eslint . --suppress-rule local/no-timer-as-fix`
  once. It writes `eslint-suppressions.json` with per-file counts. If a file
  goes over its count, ESLint reports **every** violation of that rule in that
  file. (Tested.) Run `--prune-suppressions` after cleanups so the count only
  goes down. Commit the JSON.
- Without bulk suppressions, set the rule to `"error"` for new directories and
  `"warn"` for a listed set of legacy files, and shrink that list over time.
- Exceptions go inline, on one line, with a reason and an expiry:
  `// eslint-disable-next-line local/no-timer-as-fix -- vendor callback, remove by 2027-03-01`.
  Turn on `linterOptions: { reportUnusedDisableDirectives: "error" }`.

## 4. Banning comments (her "ban ~99% of comments")

No core rule bans comments. Pick one of these:
- an ast-grep rule (`kind: comment` minus a directive regex). This is tested in
  [ast-grep-semgrep.md](ast-grep-semgrep.md#comment-ban).
- a 10-line ESLint rule using `context.sourceCode.getAllComments()`. Report
  each comment whose value does not match `/^\s*(eslint-|@ts-expect-error|SPDX-)/`.

Expect pushback on license headers and generated files. Exempt them by path.
pstack's `/no-comments` handles the one-time cleanup.
