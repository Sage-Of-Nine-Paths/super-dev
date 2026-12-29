// Model-code conformance for Player (model: ../model/Player.tla).
// Run: node --test player.conformance.test.ts        (Node >= 23.6; else: npx tsx --test ...)
// Mutation check: MUTANT=stale-load node --test player.conformance.test.ts  -> must FAIL
import { test } from "node:test";
import assert from "node:assert/strict";
import fc from "fast-check";
import { Player, type Playback } from "./player.ts";

const MAX_LOADS = 3; // same bound as MaxLoads in Player.cfg

// ---- The model: a direct transcription of the TLA+ actions (one function per action) ----
type Model = {
  playback: Playback;
  intent: "play" | "stop";
  pending: Set<number>;
  current: number;
  nextId: number;
};
// The real side: the code plus the environment the model also describes (in-flight requests).
type Real = { player: Player; pending: Set<number>; intent: "play" | "stop" };

// Abstraction relation: what must agree after every step.
function assertConforms(m: Model, r: Real): void {
  assert.equal(r.player.state, m.playback, "code state differs from model state");
  assert.deepEqual([...r.pending].sort(), [...m.pending].sort(), "in-flight requests differ");
  // The rule itself, checked on the REAL code, not only on the model:
  if (r.player.state === "playing" || r.player.state === "paused") {
    assert.equal(r.intent, "play", "NoPlayAfterStop broken in the code");
  }
}

const pick = (s: Set<number>, k: number) => [...s].sort((a, b) => a - b)[k % s.size];

class YouPressPlay implements fc.Command<Model, Real> {
  check = (m: Readonly<Model>) => (m.playback === "idle" || m.playback === "error") && m.nextId < MAX_LOADS;
  run(m: Model, r: Real) {
    const id = r.player.play();
    assert.equal(id, m.nextId, "play() did not start the load the model expects");
    r.pending.add(id!); r.intent = "play";
    Object.assign(m, { playback: "loading", intent: "play", current: m.nextId, nextId: m.nextId + 1 });
    m.pending.add(m.current);
    assertConforms(m, r);
  }
  toString = () => "YouPressPlay";
}
class YouPressStop implements fc.Command<Model, Real> {
  check = (m: Readonly<Model>) => m.playback !== "idle";
  run(m: Model, r: Real) {
    r.player.stop(); r.intent = "stop";
    Object.assign(m, { playback: "idle", intent: "stop", current: -1 });
    assertConforms(m, r);
  }
  toString = () => "YouPressStop";
}
class YouPressPause implements fc.Command<Model, Real> {
  check = (m: Readonly<Model>) => m.playback === "playing";
  run(m: Model, r: Real) { r.player.pause(); m.playback = "paused"; assertConforms(m, r); }
  toString = () => "YouPressPause";
}
class YouPressResume implements fc.Command<Model, Real> {
  check = (m: Readonly<Model>) => m.playback === "paused";
  run(m: Model, r: Real) { r.player.resume(); m.playback = "playing"; assertConforms(m, r); }
  toString = () => "YouPressResume";
}
class LoadSucceeds implements fc.Command<Model, Real> {
  readonly k: number;
  constructor(k: number) { this.k = k; }
  check = (m: Readonly<Model>) => m.pending.size > 0;
  run(m: Model, r: Real) {
    const id = pick(m.pending, this.k);
    r.pending.delete(id); r.player.onLoaded(id);
    m.pending.delete(id);
    if (id === m.current && m.playback === "loading") { m.playback = "playing"; m.current = -1; }
    assertConforms(m, r);
  }
  toString = () => `LoadSucceeds(#${this.k})`;
}
class LoadFails implements fc.Command<Model, Real> {
  readonly k: number;
  constructor(k: number) { this.k = k; }
  check = (m: Readonly<Model>) => m.pending.size > 0;
  run(m: Model, r: Real) {
    const id = pick(m.pending, this.k);
    r.pending.delete(id); r.player.onFailed(id);
    m.pending.delete(id);
    if (id === m.current && m.playback === "loading") { m.playback = "error"; m.current = -1; }
    assertConforms(m, r);
  }
  toString = () => `LoadFails(#${this.k})`;
}

const commands = [
  fc.constant(new YouPressPlay()),
  fc.constant(new YouPressStop()),
  fc.constant(new YouPressPause()),
  fc.constant(new YouPressResume()),
  fc.nat(3).map((k) => new LoadSucceeds(k)),
  fc.nat(3).map((k) => new LoadFails(k)),
];

test("code conforms to the Player model on random event sequences", () => {
  fc.assert(
    fc.property(fc.commands(commands, { maxCommands: 40 }), (cmds) => {
      const setup = () => ({
        model: { playback: "idle", intent: "stop", pending: new Set<number>(), current: -1, nextId: 0 } as Model,
        real: { player: new Player(), pending: new Set<number>(), intent: "stop" } as Real,
      });
      fc.modelRun(setup, cmds);
    }),
    { numRuns: 1000 },
  );
});

// ---- Replayed TLC counterexample (from PlayerMutant.cfg / the shortest bug path) ----
// 1. you press play  2. you press stop  3. the first load succeeds  => must stay idle
test("TLC path NoPlayAfterStop: play, stop, late load result", () => {
  const p = new Player();
  const id = p.play()!;
  p.stop();
  p.onLoaded(id);
  assert.equal(p.state, "idle");
});
