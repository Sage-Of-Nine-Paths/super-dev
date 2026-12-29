# TS/JS recipes

These were tested on 2026-12-21 with eslint 10.17, typescript-eslint 8.76, eslint-plugin-boundaries 7.4.5, dependency-cruiser 18.9.1 and typescript 6.0. Plugin option names change between major versions, so check `npx eslint --print-config <file>` and each tool's migration guide if a key is rejected.

Example layout (Dune-style, adapt the names):

```
src/framework/            nuanced APIs live here only (effects, IPC, timers)
src/shared/               types and pure helpers, a leaf
src/main/                 Electron main / server / worker
src/renderer/features/*/  one folder per feature, public entry = index.ts
src/sim/*.hot.ts          per-tick code: no allocations
```

Install: `npm i -D eslint typescript-eslint eslint-plugin-boundaries eslint-import-resolver-typescript dependency-cruiser`.
Do not run `npx depcruise` before this install, because npx would fetch an unrelated placeholder package of that name.

## 1. Graph rules: dependency-cruiser (the "dependency graph analyzer")

`.dependency-cruiser.cjs`:

```js
/** @type {import('dependency-cruiser').IConfiguration} */
module.exports = {
  forbidden: [
    { name: "renderer-not-main", severity: "error",
      comment: "Renderer must not load main-process code, not even types. Put shared types in src/shared.",
      from: { path: "^src/renderer" }, to: { path: "^src/main" } },
    { name: "main-not-renderer", severity: "error",
      comment: "Main must not import renderer code. Put shared types in src/shared.",
      from: { path: "^src/main" }, to: { path: "^src/renderer" } },
    { name: "shared-is-a-leaf", severity: "error",
      comment: "src/shared holds types and pure helpers only; it imports no app layer.",
      from: { path: "^src/shared" }, to: { path: "^src/(renderer|main|framework)" } },
    { name: "feature-internals-private", severity: "error",
      comment: "Import another feature only through its index.ts.",
      from: { path: "^src/renderer/features/([^/]+)/" },
      to: { path: "^src/renderer/features/[^/]+/",
            pathNot: ["^src/renderer/features/$1/", "^src/renderer/features/[^/]+/index\\.ts$"] } },
    { name: "no-circular", severity: "error", comment: "Cycles hide the real layering.",
      from: {}, to: { circular: true } },
  ],
  options: {
    tsPreCompilationDeps: true,
    tsConfig: { fileName: "tsconfig.json" },
    doNotFollow: { path: "node_modules" },
  },
};
```

- `tsPreCompilationDeps: true` keeps `import type` edges, which TypeScript would otherwise erase. This is what enforces "not even types". In the test, a type-only import through the `@/main/*` alias was caught.
- `$1` in `pathNot` refers back to the capture group in `from.path`, so a feature may import its own files.
- Run: `npx depcruise src --config .dependency-cruiser.cjs` (exits non-zero on errors).
- Ratchet: `npx depcruise src --config .dependency-cruiser.cjs --output-type baseline > .dependency-cruiser-known-violations.json`, then run CI with `--ignore-known`. In the test, a new violation still failed (exit 1) while the 3 known ones were ignored.
- Graph for humans: `npx depcruise src --config .dependency-cruiser.cjs --output-type dot | dot -T svg > deps.svg`.
- Ban an npm package from a layer: `to: { path: "^node_modules/(electron|fs-extra)" }` or `to: { dependencyTypes: ["core"], path: "^(fs|child_process)$" }` from the renderer.

## 2. Editor-level rules: ESLint (the agent sees these as it writes)

`eslint.config.mjs`:

```js
import tseslint from "typescript-eslint";
import boundaries from "eslint-plugin-boundaries";

const why = "renderer must not load main-process code, not even types (long tasks, jank).";

export default tseslint.config(
  { files: ["src/**/*.{ts,tsx}"],
    languageOptions: { parser: tseslint.parser },
    plugins: { boundaries, "@typescript-eslint": tseslint.plugin },
    settings: {
      "import/resolver": { typescript: { project: "./tsconfig.json" } },
      "boundaries/elements": [
        { type: "framework", pattern: "src/framework" },
        { type: "shared", pattern: "src/shared" },
        { type: "main", pattern: "src/main" },
        { type: "feature", pattern: "src/renderer/features/*", capture: ["feature"] },
      ],
    },
    rules: {
      "boundaries/dependencies": [2, {
        default: "disallow",
        message: "{{ from.element.type }} may not import {{ to.element.type }} here. Allowed: feature -> shared, framework, another feature's index.ts; main -> shared.",
        policies: [
          { from: { element: { type: "feature" } },
            allow: { to: { element: { types: ["shared", "framework"] } } } },
          { from: { element: { type: "feature" } },
            allow: { to: { element: { type: "feature", fileInternalPath: "index.ts" } } } },
          { from: { element: { type: "main" } }, allow: { to: { element: { types: ["shared"] } } } },
          { from: { element: { type: "framework" } }, allow: { to: { element: { types: ["shared"] } } } },
        ],
      }],
    } },
  { files: ["src/renderer/**"],
    rules: {
      "@typescript-eslint/no-restricted-imports": ["error", {
        patterns: [{ group: ["**/main/**", "**/main", "@/main/**"], message: why }],
        paths: [{ name: "react", importNames: ["useEffect", "useLayoutEffect"],
          message: "Use a framework hook from src/framework (e.g. useMountTask); raw effects need nuance agents get wrong." }],
      }],
      "no-restricted-syntax": ["error",
        { selector: "MemberExpression[object.name='React'][property.name=/^use(Layout)?Effect$/]",
          message: "Use a framework hook from src/framework; raw effects need nuance agents get wrong." }],
    } },
  { files: ["**/*.hot.ts"],
    rules: { "no-restricted-syntax": ["error",
      { selector: ":function ObjectExpression", message: "*.hot.ts runs every tick: no allocations. Reuse a module-level scratch object." },
      { selector: ":function ArrayExpression", message: "*.hot.ts runs every tick: no allocations. Preallocate the array at module scope." },
      { selector: ":function NewExpression", message: "*.hot.ts runs every tick: no `new`. Preallocate at module scope or use a pool." },
      { selector: ":function :function", message: "*.hot.ts runs every tick: no closures. Hoist the function to module scope." },
      { selector: ":function TemplateLiteral[expressions.length>0]", message: "*.hot.ts runs every tick: no string building." },
      { selector: ":function SpreadElement", message: "*.hot.ts runs every tick: spread allocates. Copy fields into a preallocated object." },
    ] } },
);
```

Notes:

- `@typescript-eslint/no-restricted-imports` bans `import type` too by default (`allowTypeImports` defaults to false). Keep it that way at process boundaries.
- The effect ban sits only on `src/renderer/**`, so `src/framework/**` may use raw effects. That is Dune's "allowed only inside framework APIs". If one config block covers everything, add `{ files: ["src/framework/**"], rules: { "@typescript-eslint/no-restricted-imports": "off" } }` after it.
- The `:function` prefix limits the allocation ban to code inside functions, so module-scope preallocation (`const scratch = { x: 0 }`) stays legal. That is the point of the convention.
- In eslint-plugin-boundaries v7, `entry-point` and `element-types` are deprecated in favour of `boundaries/dependencies` with `policies`. The plugin prints a migration warning if you use the old names.
- Two tools, one boundary: dependency-cruiser sees the whole graph (cycles, transitive edges, baseline). ESLint shows the error in the editor at write time. Use both, as Dune did ("a dependency graph analyzer plus lint rules").

## 3. Prove each rule fires, without leaving fixture files

ESLint reads stdin with a virtual filename, so file-glob rules apply:

```sh
printf "import type { X } from '@/main/notify'\nexport type Y = X\n" \
  | npx eslint --stdin --stdin-filename src/renderer/features/chat/proof.ts; echo "exit=$?"   # expect 1
printf "export function t(){ return { a: 1 } }\n" \
  | npx eslint --stdin --stdin-filename src/sim/proof.hot.ts; echo "exit=$?"                 # expect 1
printf "const a = { a: 1 }\nexport function t(){ return a }\n" \
  | npx eslint --stdin --stdin-filename src/sim/proof.hot.ts; echo "exit=$?"                 # expect 0
```

dependency-cruiser needs real files. Write the bad import in a temp file, run depcruise, read the rule name in the output, then delete the file. To keep the proof permanently, add a fixture folder and a test that runs `depcruise fixtures/boundary --config ...` and asserts that it exits non-zero with the rule name.

For custom ESLint rules (not needed for the above), use `RuleTester` from `eslint` with `valid` and `invalid` cases.

## 4. Other JS tools

- **oxlint**: fast. Its JS plugins (alpha) run most ESLint-API rules. Use it for speed and keep ESLint for boundaries until you have checked that the plugin works under oxlint.
- **Biome**: GritQL plugins for pattern bans. Biome has no boundary plugin as complete as eslint-plugin-boundaries.
- **ast-grep**: language-agnostic structural bans with `files:` globs, useful in polyglot repos (see python.md for the rule shape, and set `language: typescript`).
- **Nx / Turborepo**: in a monorepo, Nx `@nx/enforce-module-boundaries` with project tags does the same job at the package level.
- **Path aliases**: a `tsconfig` `paths` entry like `@main/*` that renderer code can resolve is an invitation to cross the boundary. Split the tsconfig per process (`tsconfig.renderer.json` with no main paths), so the compiler fails too.
