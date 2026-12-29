"""The implementation under test: a player whose loads finish asynchronously.

Mutants (for the mutation check): MUTANT=stale-load drops the staleness check;
MUTANT=swallow-error ignores failed loads.
"""
import os

MUTANT = os.environ.get("MUTANT", "")


class Player:
    def __init__(self) -> None:
        self.state = "idle"  # idle | loading | playing | paused | error
        self._current: int | None = None
        self._next_id = 0

    def play(self) -> int | None:
        if self.state not in ("idle", "error"):
            return None
        rid = self._next_id
        self._next_id += 1
        self._current = rid
        self.state = "loading"
        return rid

    def stop(self) -> None:
        if self.state != "idle":
            self.state = "idle"
            self._current = None  # the request is not cancelled

    def pause(self) -> None:
        if self.state == "playing":
            self.state = "paused"

    def resume(self) -> None:
        if self.state == "paused":
            self.state = "playing"

    def on_loaded(self, rid: int) -> None:
        stale = rid != self._current or self.state != "loading"
        if stale and MUTANT != "stale-load":
            return
        self.state, self._current = "playing", None

    def on_failed(self, rid: int) -> None:
        if MUTANT == "swallow-error":
            return
        if rid == self._current and self.state == "loading":
            self.state, self._current = "error", None
