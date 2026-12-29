# Level 4: a Lean 4 invariant proof

Use Lean when a property must hold for **every** input size and sequence
length, and a model checker's bound is not enough. Her example: their custom
virtualization (list) library, proved free of flicker and jitter.

The route for application code: **re-implement the algorithm as a pure step
function in Lean, state the invariant, and prove that every step preserves
it.** Then tie the Lean model back to the real code with a differential or
property test, using the `model-code-conformance` skill. Code-extraction
routes (Aeneas or Hax for Rust; Verus or Kani as code-level alternatives)
apply when the code itself is Rust.

## Skeleton: "no jitter" for an anchored viewport

The property: content above the anchored item changing height (images load,
rows measured) never moves the anchored item on screen. Only the user's own
scrolling moves it.

```lean
/-! Invariant-proof skeleton. Replace `Viewport`, `Event` and `step` with a
    faithful transcription of your algorithm; keep the proof shape:
    state -> step -> invariant over every event sequence (by induction). -/

structure Viewport where
  anchorIndex  : Nat   -- the item the user is looking at
  anchorOffset : Int   -- its y position on screen
  scrollTop    : Int
  deriving Repr

inductive Event where
  | itemMeasured (index : Nat) (delta : Int)  -- an item's height changed by `delta`
  | userScroll   (dy : Int)

/-- One step of the algorithm. When an item above the anchor grows, the
    algorithm compensates `scrollTop` by the same amount. -/
def step (v : Viewport) : Event → Viewport
  | .itemMeasured i delta =>
      if i < v.anchorIndex then { v with scrollTop := v.scrollTop + delta } else v
  | .userScroll dy =>
      { v with scrollTop := v.scrollTop + dy, anchorOffset := v.anchorOffset - dy }

def run (v : Viewport) : List Event → Viewport
  | []      => v
  | e :: es => run (step v e) es

/-- Total distance the user scrolled. -/
def userScrolled : List Event → Int
  | []                        => 0
  | .userScroll dy :: es      => dy + userScrolled es
  | .itemMeasured _ _ :: es   => userScrolled es

/-- No jitter: after any sequence of events, the anchored item has moved only
    by what the user scrolled. Measurements never move it. -/
theorem no_jitter (v : Viewport) (es : List Event) :
    (run v es).anchorOffset = v.anchorOffset - userScrolled es := by
  induction es generalizing v with
  | nil => simp [run, userScrolled]
  | cons e es ih =>
    cases e with
    | itemMeasured i delta =>
      simp only [run, userScrolled, ih]
      by_cases h : i < v.anchorIndex <;> simp [step, h]
    | userScroll dy =>
      simp only [run, userScrolled, ih, step]
      omega
```

If a `simp` step leaves a different goal on your Lean version, inspect it with
`lean_goal` (lean-lsp-mcp) and finish the goal with `omega` or `simp_all`.
Keep the theorem statement fixed: change the proof, not the property.

**Not compiled while writing this skill** (no Lean toolchain on the authoring
machine). Treat it as a skeleton. Build it with `lake env lean NoJitter.lean`
or in a Lake project, and fix tactic details for your Lean version.

## Process

1. **Statement first.** Write the theorem in plain English and in Lean. Get
   the human to agree with the English. That is the intent check.
2. **Show it can fail.** Break `step` (drop the `scrollTop` compensation, or
   move the anchor on `itemMeasured`) and confirm the proof no longer goes
   through. If it still does, the statement is too weak.
3. **Prove it.** Write one tactic at a time and do the hardest case first (as
   in the leanprover/skills `lean-proof` method). lean-lsp-mcp (`uvx
   lean-lsp-mcp`) gives the agent goals and diagnostics after each step.
4. **Audit.** No `sorry`, no custom `axiom`, no `native_decide`:
   `#print axioms no_jitter` must list only `propext`, `Classical.choice` and
   `Quot.sound` (or nothing). **If pstack is installed**, `/statechart
   File.lean no_jitter` draws the lemma graph and proof tree in plain English
   and exits non-zero on `sorry`, custom axioms or native code. It requires a
   specific Lean pin, so check its SKILL.md.
5. **Connect to code.** The Lean `step` is a re-implementation and can drift.
   Add a property test that runs the real implementation and a transcription of
   `step` on the same random events and compares `anchorOffset`
   (`model-code-conformance`). Record the commit it matched.
