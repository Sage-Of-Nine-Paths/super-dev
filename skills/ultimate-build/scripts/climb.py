#!/usr/bin/env python3
"""climb: compares two prompts fairly and stops at a budget. It keeps the cases for the final test sealed."""
import argparse
import collections
import concurrent.futures
import hashlib
import json
import math
import os
import random
import statistics
import subprocess
import sys
import tempfile
import time


def die(msg, code=2):
    print("error: " + msg, file=sys.stderr)
    sys.exit(code)


def load(d, name):
    with open(os.path.join(d, name)) as f:
        return json.load(f)


def store(d, name, x):
    tmp = os.path.join(d, name + ".tmp")
    with open(tmp, "w") as f:
        json.dump(x, f, indent=1)
    os.replace(tmp, os.path.join(d, name))


def digest(paths):
    h = hashlib.sha256()
    for p in paths:
        with open(p, "rb") as f:
            h.update(f.read())
    return h.hexdigest()


def cmd_init(a):
    """Split the cases by group into train, dev and sealed, and lock cases and grader."""
    with open(a.cases) as f:
        cases = [json.loads(x) for x in f if x.strip()]
    for i, c in enumerate(cases):
        if "input" not in c:
            die("case %d has no input" % (i + 1))
        c["id"] = i + 1
    if len(cases) < 45 and not a.few:
        die("%d cases. Below 45 a result is mostly luck. Add cases, or use --few: then it only gives a direction and never says that a prompt won" % len(cases))
    groups = collections.OrderedDict()
    for c in cases:
        groups.setdefault(str(c.get("group", "case %d" % c["id"])), []).append(c)
    order = list(groups.values())
    random.Random(a.seed).shuffle(order)
    parts = {"train": [], "dev": [], "sealed": []}
    want = {"train": 0.25 * len(cases), "dev": len(cases) / 3, "sealed": len(cases)}
    for g in order:
        parts[next(k for k in parts if len(parts[k]) < want[k])] += g
    if not all(parts.values()):
        die("too few groups to split. Near copies must share a group, but not all cases may")
    os.makedirs(a.dir, exist_ok=True)
    if os.path.exists(os.path.join(a.dir, "config.json")):
        die("%s is in use. A new climb needs a new folder and new sealed cases" % a.dir)
    for k, v in parts.items():
        store(a.dir, k + ".json", v)
    lock = [os.path.abspath(p) for p in a.lock]
    store(a.dir, "config.json", {"run": a.run_cmd, "grade": a.grade, "runs": a.runs, "cap": a.cap, "used": 0, "few": len(cases) < 45, "locked": lock,
                                 "digest": digest([os.path.join(a.dir, k + ".json") for k in parts] + lock), "sealed_used": False})
    print("train %d, dev %d, sealed %d. Only train.json may be read by the agent that changes the prompt." % tuple(map(len, parts.values())))


def one(cfg, case, prompt):
    """One answer and its grade. A program that fails is an error, not a wrong answer."""
    env = dict(os.environ, PROMPT_FILE=os.path.abspath(prompt))
    with tempfile.TemporaryDirectory() as tmp:
        t = time.time()
        try:
            p = subprocess.run(cfg["run"], shell=True, input=json.dumps({"input": case["input"]}), capture_output=True, text=True, timeout=300, cwd=tmp, env=env)
        except subprocess.TimeoutExpired:
            return {"error": "no answer in 300 s"}
        ms = (time.time() - t) * 1000
        if p.returncode:
            return {"error": p.stderr.strip()[-300:] or "exit %d" % p.returncode}
        out = {"output": p.stdout.strip()}
        try:
            got = json.loads(p.stdout)
            if isinstance(got, dict) and "output" in got:
                out = got
        except ValueError:
            pass
        out.setdefault("ms", ms)
        if cfg["grade"] == "exact":
            got, want = out["output"], case.get("expected")
            if not isinstance(want, str) and isinstance(got, str):
                try:
                    got = json.loads(got)
                except ValueError:
                    pass
            text = lambda x: x.strip() if isinstance(x, str) else json.dumps(x, sort_keys=True)
            g = {"score": float(text(got) == text(want)), "got": text(got), "want": text(want)}
        else:
            q = subprocess.run(cfg["grade"], shell=True, input=json.dumps({"case": case, "output": out["output"]}), capture_output=True, text=True, timeout=300, cwd=tmp)
            try:
                g = json.loads(q.stdout)
                g["score"] = float(g["score"])
            except (ValueError, KeyError, TypeError):
                return {"error": "the grader gave no score: " + (q.stderr or q.stdout).strip()[-200:]}
    if not 0 <= g["score"] <= 1:
        return {"error": "the score must be between 0 and 1"}
    return {**out, **g}


def labels(rs):
    """Precision, recall and F1 per label, when the grader says what was wanted and what came."""
    rs = [r for r in rs if "want" in r and "got" in r]
    out = {}
    for x in sorted({r["want"] for r in rs}):
        hit = sum(r["want"] == r["got"] == x for r in rs)
        said, real = sum(r["got"] == x for r in rs), sum(r["want"] == x for r in rs)
        p, q = hit / said if said else 0, hit / real
        out[x] = (p, q, 2 * p * q / (p + q) if p + q else 0)
    return out if 1 < len(out) <= 12 else {}


def cmd_compare(a):
    """Run two prompts on the same cases, in mixed order. Use the same file twice to see the noise."""
    cfg = load(a.dir, "config.json")
    if digest([os.path.join(a.dir, k + ".json") for k in ("train", "dev", "sealed")] + cfg["locked"]) != cfg["digest"]:
        die("cases or grader changed since the start. Scores before and after cannot be compared. Start again in a new folder", 3)
    if a.on == "sealed" and cfg["sealed_used"]:
        die("the sealed cases were used once. A second look would make them training data", 3)
    cases, sealed = load(a.dir, a.on + ".json"), load(a.dir, "sealed.json")
    cost = len(cases) * cfg["runs"] * 2 + 1
    keep = 0 if a.on == "sealed" else len(sealed) * cfg["runs"] * 2 + 1
    if cfg["used"] + cost + keep > cfg["cap"]:
        die("budget: %d of %d calls used, this needs %d, and %d are kept for the final test" % (cfg["used"], cfg["cap"], cost, keep), 4)
    cfg["used"] += 1
    store(a.dir, "config.json", cfg)
    first = one(cfg, load(a.dir, "train.json")[0], a.new)
    if "error" in first:
        die("the first call failed, so no other was made: %s. Commands run in an empty folder: use absolute paths in --run and --grade" % first["error"], 5)
    cfg["used"] += cost - 1
    store(a.dir, "config.json", cfg)
    jobs = [(c, side) for c in cases for side in (0, 1) for _ in range(cfg["runs"])]
    random.shuffle(jobs)
    got = {(c["id"], s): [] for c in cases for s in (0, 1)}
    with concurrent.futures.ThreadPoolExecutor(a.parallel) as pool:
        for (c, s), r in zip(jobs, pool.map(lambda j: one(cfg, j[0], (a.old, a.new)[j[1]]), jobs)):
            got[c["id"], s].append(r)
    flat = [[r for (_, s), rs in got.items() if s == side for r in rs] for side in (0, 1)]
    bad = [r["error"] for side in flat for r in side if "error" in r]
    if bad:
        print("%d of %d calls failed, for example: %s" % (len(bad), cost, bad[0]))
    mean = lambda rs: statistics.mean([r["score"] for r in rs if "score" in r]) if any("score" in r for r in rs) else None
    pairs = [(mean(got[c["id"], 0]), mean(got[c["id"], 1])) for c in cases]
    whole = [(x, y) for x, y in pairs if x is not None and y is not None]
    if len(whole) < 2 or len(bad) > 0.05 * cost:
        die("too many failed calls to compare. Fix the program first", 5)
    if a.on == "sealed":
        cfg["sealed_used"] = True
        store(a.dir, "config.json", cfg)
    diff = [y - x for x, y in whole]
    d, se = statistics.mean(diff), statistics.stdev(diff) / math.sqrt(len(diff))
    span = (1.96 + 2.5 / (len(diff) - 1)) * se
    for name, rs in zip(("old", "new"), flat):
        ok = [r for r in rs if "score" in r]
        ms = sorted(r["ms"] for r in ok)
        line = "%s: score %.1f%%, middle time %.0f ms, slow 5%% above %.0f ms" % (name, 100 * mean(rs), statistics.median(ms), ms[min(len(ms) - 1, int(0.95 * len(ms)))])
        for k in ("calls", "tokens", "cost"):
            if all(isinstance(r.get(k), (int, float)) for r in ok):
                line += ", %s %.4g each" % (k, statistics.mean(r[k] for r in ok))
        with open((a.old, a.new)[name == "new"]) as f:
            print(line + ", prompt %d characters" % len(f.read()))
        for x, (p, q, f1) in labels(ok).items():
            print("   %-20s precision %.2f, recall %.2f, F1 %.2f" % (x[:20], p, q, f1))
    print("difference: %+.1f points, 95%% sure it is between %+.1f and %+.1f. Better in %d cases, worse in %d, of %d." % (100 * d, 100 * (d - span), 100 * (d + span), sum(x > 0 for x in diff), sum(x < 0 for x in diff), len(diff)))
    if a.on == "sealed":
        print("result: " + ("only a direction, too few cases" if cfg["few"] else "GAIN PROVEN" if d - span > 0 else "NO PROVEN GAIN. The old prompt stays"))
    elif a.on == "dev":
        print("result: " + ("KEEP" if d >= 0.05 and d > se else "REJECT"))
    else:
        store(a.dir, "train-results.json", [{"case": c, "old": got[c["id"], 0], "new": got[c["id"], 1]} for c in cases])
        print("answers and grades: " + os.path.join(a.dir, "train-results.json"))
    print("calls used: %d of %d" % (cfg["used"], cfg["cap"]))


def main():
    p = argparse.ArgumentParser(prog="climb", description=__doc__)
    sub = p.add_subparsers(required=True)
    c = sub.add_parser("init", help=cmd_init.__doc__)
    c.add_argument("dir")
    c.add_argument("--cases", required=True, help='one JSON per line: {"input": ..., "expected": ..., "group": ...}')
    c.add_argument("--run", dest="run_cmd", required=True, help="command that reads {\"input\"} on stdin and the prompt from $PROMPT_FILE, and prints the answer, or {\"output\", \"calls\", \"tokens\", \"cost\"}")
    c.add_argument("--grade", default="exact", help="`exact`, or a command that reads {case, output} on stdin and prints {\"score\": 0 to 1, \"why\": ...}")
    c.add_argument("--lock", nargs="*", default=[], help="files that must not change: grader, runner, settings")
    c.add_argument("--runs", type=int, default=3)
    c.add_argument("--cap", type=int, default=1500)
    c.add_argument("--seed", type=int, default=1)
    c.add_argument("--few", action="store_true")
    c.set_defaults(fn=cmd_init)
    c = sub.add_parser("compare", help=cmd_compare.__doc__)
    c.add_argument("dir")
    c.add_argument("old")
    c.add_argument("new")
    c.add_argument("--on", choices=["train", "dev", "sealed"], required=True)
    c.add_argument("--parallel", type=int, default=4)
    c.set_defaults(fn=cmd_compare)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
