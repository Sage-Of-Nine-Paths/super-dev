# PR description template

A one-minute briefing, under 40 lines. Headings in this order; drop any that would be empty. Write in plain words (run pstack `unslop` / `technical-writing` if installed): real symbol names, no "this PR aims to", no buzzwords.

```markdown
## Why

<Goal in one sentence a user would recognize: "Saving a note offline no longer loses the draft.">
<One or two sentences of context: the report, the metric, the incident. Link it.>

## What changed

- <User-visible change first.>
- <Mechanism, naming the real symbol: `NoteStore.flush` now queues writes while `navigator.onLine` is false.>

## Scope

<What is deliberately not in this PR, and the follow-up that covers it.>

## Tradeoffs

<Only rejected alternatives a reviewer would otherwise ask about, one line each with the reason.>

## Blast Radius

- Safe because: <the one fact>, proven by `<script or test>` (level: ran it | reproduced in app | unproven).
- Risks: <how it breaks, `file:line`, likelihood, how to check>.
- Cleared: <checked and fine, one line each>.

## Verification

- Repro: `<command>` fails on parent (`evidence/.../repro-before.txt`), passes here (`evidence/.../repro-after.txt`).
- In the app: <feature ids driven, entry points> → `evidence/.../settings-open.png`, `.../flow.webm`.
- State: `evidence/.../statechart.mmd` (<model-checked with TLC | drawn from code, not model-checked>).
- Perf: p50 41 ms → 33 ms, median of 7 alternating runs, range 32-35 ms, bound by JSON parse (`evidence/.../perf.md`).
- Independent verdict: PASS by <agent/model> on `<sha>`.
```

## Rules

- `## Why` starts with the goal, not the implementation and not "This PR".
- One primary number in the body; runs, ranges, and profiles go in the linked `perf.md`.
- Paste only the decisive lines of output; link the rest.
- Every claim in `## Verification` links an artifact. A claim without an artifact is marked `unverified` or removed.
- Strip anything private (tokens, customer data, internal hostnames) from artifacts before linking them anywhere public.

## Title

`type(scope): subject`, e.g. `fix(notes): queue NoteStore.flush writes while offline`. Name a real symbol when one carries the change.

## Statechart snippet (Mermaid)

```mermaid
stateDiagram-v2
    [*] --> Editing
    Editing --> Saving: you press Save (online)
    Editing --> Queued: you press Save (offline)
    Queued --> Saving: connection returns
    Saving --> Saved: server accepts
    Saving --> Error: server rejects
    Error --> Editing: you dismiss the error
    Saved --> [*]
```

Label states with what the user sees and arrows with what the user does or what happens to them, not variable names.
