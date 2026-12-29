---------------------------- MODULE Player ----------------------------
(* Template: a media player whose loads are asynchronous.                *)
(* Replace the variables, actions and rules with ones from YOUR code.    *)
(* Every action names the code entry point it models (see the comments). *)
EXTENDS Integers, FiniteSets

CONSTANTS
    MaxLoads,   \* bound: how many loads one run may start (keep it small)
    Buggy       \* TRUE = mutant: a late load result is not checked for staleness

VARIABLES
    playback,   \* what the user sees: "idle" | "loading" | "playing" | "paused" | "error"
    intent,     \* the user's last command: "play" | "stop"
    pending,    \* ids of load requests still in flight
    current,    \* id of the load the UI is waiting for (or -1)
    nextId      \* next request id

vars == <<playback, intent, pending, current, nextId>>

States == {"idle", "loading", "playing", "paused", "error"}

TypeOK ==
    /\ playback \in States
    /\ intent \in {"play", "stop"}
    /\ pending \subseteq 0..MaxLoads
    /\ current \in -1..MaxLoads
    /\ nextId \in 0..MaxLoads

Init ==
    /\ playback = "idle"
    /\ intent = "stop"
    /\ pending = {}
    /\ current = -1
    /\ nextId = 0

\* code: Player.play()
YouPressPlay ==
    /\ playback \in {"idle", "error"}
    /\ nextId < MaxLoads
    /\ playback' = "loading"
    /\ intent' = "play"
    /\ pending' = pending \cup {nextId}
    /\ current' = nextId
    /\ nextId' = nextId + 1

\* code: Player.stop()  (the request stays in flight: fetch is not aborted)
YouPressStop ==
    /\ playback # "idle"
    /\ playback' = "idle"
    /\ intent' = "stop"
    /\ current' = -1
    /\ UNCHANGED <<pending, nextId>>

\* code: Player.pause() / Player.resume()
YouPressPause  == playback = "playing" /\ playback' = "paused"  /\ UNCHANGED <<intent, pending, current, nextId>>
YouPressResume == playback = "paused"  /\ playback' = "playing" /\ UNCHANGED <<intent, pending, current, nextId>>

\* code: Player.onLoaded(id)
LoadSucceeds(r) ==
    /\ r \in pending
    /\ pending' = pending \ {r}
    /\ playback' = IF Buggy \/ (r = current /\ playback = "loading")
                   THEN "playing" ELSE playback
    /\ current' = IF playback' = "playing" THEN -1 ELSE current
    /\ UNCHANGED <<intent, nextId>>

\* code: Player.onFailed(id)
LoadFails(r) ==
    /\ r \in pending
    /\ pending' = pending \ {r}
    /\ playback' = IF r = current /\ playback = "loading" THEN "error" ELSE playback
    /\ current' = IF playback' = "error" THEN -1 ELSE current
    /\ UNCHANGED <<intent, nextId>>

\* Named wrappers so TLC traces say which event happened (not just "Next").
ALoadSucceeds == \E r \in pending : LoadSucceeds(r)
ALoadFails    == \E r \in pending : LoadFails(r)

\* A finished run may stay where it is (keeps TLC's deadlock check meaningful).
Done == nextId = MaxLoads /\ pending = {} /\ UNCHANGED vars

Next ==
    \/ YouPressPlay \/ YouPressStop \/ YouPressPause \/ YouPressResume
    \/ ALoadSucceeds \/ ALoadFails
    \/ Done

Spec == Init /\ [][Next]_vars

\* ---- Rules (one INVARIANT each; write the promise and the harm in plain words) ----
\* Promise: music plays only if the user's last command was play.
\* Harm: audio starts after the user pressed stop.
NoPlayAfterStop == playback \in {"playing", "paused"} => intent = "play"

\* Promise: the spinner shows only while the UI waits for a load that is in flight.
\* Harm: a spinner that never goes away.
NoOrphanSpinner == playback = "loading" => current \in pending
=============================================================================
