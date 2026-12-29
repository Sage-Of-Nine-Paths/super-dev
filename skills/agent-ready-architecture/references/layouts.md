# Target layouts and file-name conventions

In Lauren Tan's words, directory structure "is a form of context". A good layout lets an agent that sees one file infer what it may import. Pick the template closest to the repo, rename to the repo's vocabulary, and write the boundary matrix next to it.

## Dune-style desktop app (Electron, Tauri)

Shown on her slide (directory names as on the slide):

```
electron-renderer/
  features/      one folder per feature
  client/        renderer-side app framework (navigation, rendering)
  primitives/    UI building blocks
electron-main/
  startup/  notifications/  update/
shared/          shared types: the only thing both sides import
```

| from \ to | renderer/features | renderer/client | renderer/primitives | main/* | shared |
|---|---|---|---|---|---|
| renderer/features | own folder only; others via index | yes | yes | **no, not even types** | yes |
| renderer/client | no | yes | yes | **no** | yes |
| main/* | **no** | **no** | **no** | yes | yes |
| shared | no | no | no | no | yes |

IPC goes through a typed channel definition in `shared/` (for example `shared/ipc.ts` exports the channel names and payload types), so neither side imports the other to learn the contract.

## Web full-stack (Next.js, Remix, SvelteKit, Vite + API)

```
app/ or routes/       routing shell only; thin
features/<name>/      ui/, server/, model.ts, index.ts (public entry)
framework/            data fetching, effects, auth, analytics wrappers: the nuanced APIs
server/               server-only modules (db, secrets); ban from client bundles
shared/               zod schemas, types, pure helpers
```

Rules: `features/*/ui` may not import `server/` or `features/*/server`. Use `"server-only"` / `"client-only"` marker packages where the framework supports them, in addition to the lint. Features import other features only via `index.ts`. Raw `fetch`, `useEffect` and `localStorage` are banned outside `framework/`.

## Backend service (any language)

```
api/ (or cmd/, handlers/)   transport: parse at the boundary, call domain
domain/                     pure logic, types, ports (interfaces)
infra/ (or platform/)       adapters implementing ports: db, http, queue
features/<name>/            optional vertical slices that each own api+domain+infra
shared/                     ids, errors, clock, pure helpers
```

This follows pstack's boundary-discipline principle: validate and parse at the boundary, trust types inside, and keep business logic in pure functions behind a thin shell. Rules: `domain` imports nothing from `infra`, `api` or frameworks. `infra` implements `domain` ports. Features are independent.

## Python package

The same as the backend layout, under `src/<pkg>/`, enforced with import-linter `layers` + `forbidden` + `independence`. Mark private modules with `_name.py` and enforce them with a `private_modules` contract.

## Monorepo

One package per layer or feature (`packages/shared`, `packages/feature-x`, `apps/desktop`). The package manager and the `dependencies` field become the boundary. Add Nx tags or a dependency-cruiser rule on `^packages/` so a package can't reach into another package's `src/` by a relative path.

## File-name conventions that carry constraints

Each convention needs an enforcer. Without one it is a comment in disguise.

| Convention | Meaning | Enforcer |
|---|---|---|
| `*.hot.ts` / `*_hot.py` / `hot/` (from tibo.dog) | runs every tick or frame: no allocations, closures, string building | ESLint `no-restricted-syntax` with `:function` selectors; ast-grep rule with `inside: function_definition`; an allocation-count test |
| `*.server.ts` / `server/` | never shipped to the client | dependency-cruiser rule from client entry points; `server-only` package |
| `*.worker.ts` | runs off the main thread; no DOM | ESLint override with `no-restricted-globals: ["window", "document"]` |
| `*.pure.ts` / `domain/` | no I/O, no clock, no randomness | ban `fs`, `fetch`, `Date.now`, `Math.random` via `no-restricted-imports` / `no-restricted-properties` |
| `*.test.*` | tests: never imported by product code | dependency-cruiser `from: { pathNot: "\\.test\\." }, to: { path: "\\.test\\." }` |
| `_private.py` / `internal/` | private to the parent package | import-linter `private_modules`; Go compiler |
| `index.ts` in a feature | the feature's only public surface | eslint-plugin-boundaries `fileInternalPath: "index.ts"`; dependency-cruiser `pathNot` |
| `*.generated.*` | generated: do not edit by hand | CI check that regenerating produces no diff |

Name things for the constraint, not the history. `tick.hot.ts` tells the next agent the rule. `tick-optimized-v2.ts` tells it nothing.
