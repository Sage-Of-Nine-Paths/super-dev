"""Model-code conformance for Player (model: ../model/Player.tla).

Run:            python -m pytest -q test_player_conformance.py
Mutation check: MUTANT=stale-load python -m pytest -q test_player_conformance.py   -> must FAIL
"""
from hypothesis import settings, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from player import Player

MAX_LOADS = 3  # same bound as MaxLoads in Player.cfg


class PlayerConformance(RuleBasedStateMachine):
    """Drives the model (a transcription of the TLA+ actions) and the code side by side."""

    def __init__(self) -> None:
        super().__init__()
        self.player = Player()  # real
        # model state, one field per TLA+ variable
        self.playback, self.intent = "idle", "stop"
        self.pending: set[int] = set()
        self.current, self.next_id = -1, 0

    # ---- one rule per TLA+ action; precondition = the action's enabling condition ----
    @precondition(lambda s: s.playback in ("idle", "error") and s.next_id < MAX_LOADS)
    @rule()
    def you_press_play(self) -> None:
        rid = self.player.play()
        assert rid == self.next_id, "play() did not start the load the model expects"
        self.playback, self.intent, self.current = "loading", "play", self.next_id
        self.pending.add(self.next_id)
        self.next_id += 1

    @precondition(lambda s: s.playback != "idle")
    @rule()
    def you_press_stop(self) -> None:
        self.player.stop()
        self.playback, self.intent, self.current = "idle", "stop", -1

    @precondition(lambda s: s.playback == "playing")
    @rule()
    def you_press_pause(self) -> None:
        self.player.pause()
        self.playback = "paused"

    @precondition(lambda s: s.playback == "paused")
    @rule()
    def you_press_resume(self) -> None:
        self.player.resume()
        self.playback = "playing"

    @precondition(lambda s: s.pending)
    @rule(k=st.integers(min_value=0, max_value=3))
    def load_succeeds(self, k: int) -> None:
        rid = sorted(self.pending)[k % len(self.pending)]
        self.pending.discard(rid)
        self.player.on_loaded(rid)
        if rid == self.current and self.playback == "loading":
            self.playback, self.current = "playing", -1

    @precondition(lambda s: s.pending)
    @rule(k=st.integers(min_value=0, max_value=3))
    def load_fails(self, k: int) -> None:
        rid = sorted(self.pending)[k % len(self.pending)]
        self.pending.discard(rid)
        self.player.on_failed(rid)
        if rid == self.current and self.playback == "loading":
            self.playback, self.current = "error", -1

    # TLA+ `Done`: a finished run may stay put. Without it Hypothesis stops with
    # "no available rule had a True precondition" (the same thing TLC calls a deadlock).
    @precondition(lambda s: s.next_id == MAX_LOADS and not s.pending)
    @rule()
    def done(self) -> None:
        pass

    # ---- abstraction relation + the rule, checked on the real code after every step ----
    @invariant()
    def code_matches_model(self) -> None:
        assert self.player.state == self.playback, (self.player.state, self.playback)

    @invariant()
    def no_play_after_stop(self) -> None:
        if self.player.state in ("playing", "paused"):
            assert self.intent == "play", "NoPlayAfterStop broken in the code"


PlayerConformance.TestCase.settings = settings(max_examples=300, stateful_step_count=40, deadline=None)
TestPlayerConformance = PlayerConformance.TestCase


def test_tlc_path_no_play_after_stop() -> None:
    """Replayed TLC counterexample: play, stop, the late load succeeds -> must stay idle."""
    p = Player()
    rid = p.play()
    p.stop()
    p.on_loaded(rid)
    assert p.state == "idle"
