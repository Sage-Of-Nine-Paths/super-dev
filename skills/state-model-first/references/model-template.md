# State model template

Copy this into `docs/state-models/<feature>.md` (or the PR description) and fill
it in. Keep names in the user's words. Mark guesses `(assumed)`.

```markdown
# <Feature> state model

Source: extracted from <files> at <commit> | written from <ticket/spec>

## States (what the user sees)
| State | Means | Hidden variables that matter |
|---|---|---|
| Stopped | nothing plays | — |
| Loading | spinner; waiting for request `current` | pending request ids |
| Playing | audio plays | — |
| Paused | audio paused, position kept | — |
| Couldn't play | error banner with Try again | retry count |

## Events
| Event | Source | Code entry point |
|---|---|---|
| you press play | user | `Player.play()` src/player.ts:14 |
| you press stop | user | `Player.stop()` src/player.ts:22 |
| a load finishes | network (any in-flight request, possibly stale) | `Player.onLoaded(id)` src/player.ts:31 |
| a load fails | network | `Player.onFailed(id)` src/player.ts:38 |

## Guards
- a load result counts only if it is for the request the UI is waiting for (`id === current`)

## Invariants (promise / harm)
| Rule | Promise | Harm if broken |
|---|---|---|
| NoPlayAfterStop | Audio plays only if the user's last command was play | Sound starts after the user pressed stop |
| NoOrphanSpinner | The spinner shows only while a request it waits for is in flight | A spinner that never goes away |

## (state, event) matrix
| state \ event | play | stop | load finishes | load fails |
|---|---|---|---|---|
| Stopped | -> Loading | ignored | ignored (stale) | ignored (stale) |
| Loading | ignored | -> Stopped | -> Playing if current, else ignored | -> Couldn't play if current |
| Playing | ignored | -> Stopped | ignored (stale) | ignored (stale) |
| Paused | **UNDECIDED**: resume, or restart? | -> Stopped | ignored | ignored |
| Couldn't play | -> Loading | -> Stopped | ignored | ignored |

## Escalation
Level 3 (TLA+): load results arrive asynchronously and can be stale after stop/replay.

## Not modeled
Seeking, playlists, volume. Bound: at most 3 loads per run.
```

## Mermaid statechart

```mermaid
stateDiagram-v2
  direction LR
  state "Couldn't play" as CouldntPlay
  [*] --> Stopped
  Stopped --> Loading: you press play
  Loading --> Playing: the load finishes [for this request]
  Loading --> CouldntPlay: the load fails [for this request]
  Loading --> Stopped: you press stop
  Playing --> Paused: you press pause
  Paused --> Playing: you press resume
  Playing --> Stopped: you press stop
  Paused --> Stopped: you press stop
  CouldntPlay --> Loading: you press play
  CouldntPlay --> Stopped: you press stop
  classDef breaks fill:#fde8e8,stroke:#c81e1e,stroke-width:2px
```

Rules for the chart:
- Arrow labels say what the user sees happen ("the load finishes"), with
  guards in brackets in plain words.
- Apply `class <State> breaks` to states that break a rule. Name the rule in
  the hand-off.
- Use parallel regions (`state "At the same time" as all { ... -- ... }`) for
  independent dimensions instead of multiplying states.
- If pstack `/statechart` is available and you have a TLA+ model, let it draw
  the chart from the model instead. Then the chart cannot drift from the
  checked model.
