// The implementation under test: a player whose loads finish asynchronously.
// Mutants (for the mutation check): MUTANT=stale-load drops the staleness check
// (the bug the TLA+ mutant models); MUTANT=swallow-error ignores failed loads.
export type Playback = "idle" | "loading" | "playing" | "paused" | "error";

const MUTANT = process.env.MUTANT ?? "";

export class Player {
  state: Playback = "idle";
  private current: number | null = null;
  private nextId = 0;

  /** Starts a load and returns its request id, or null if play is not allowed now. */
  play(): number | null {
    if (this.state !== "idle" && this.state !== "error") return null;
    const id = this.nextId++;
    this.current = id;
    this.state = "loading";
    return id;
  }

  stop(): void {
    if (this.state === "idle") return;
    this.state = "idle";
    this.current = null; // the fetch is not aborted: its result can still arrive
  }

  pause(): void { if (this.state === "playing") this.state = "paused"; }
  resume(): void { if (this.state === "paused") this.state = "playing"; }

  onLoaded(id: number): void {
    const stale = id !== this.current || this.state !== "loading";
    if (stale && MUTANT !== "stale-load") return;
    this.state = "playing";
    this.current = null;
  }

  onFailed(id: number): void {
    if (MUTANT === "swallow-error") return;
    if (id !== this.current || this.state !== "loading") return;
    this.state = "error";
    this.current = null;
  }
}
