#!/usr/bin/env python3
"""Checks that a run logs its time, cost, numbers and findings outside the repo. Uses a pretend session record. Run: python3 tests/telemetrytest.py"""
import datetime, filecmp, json, os, re, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
UT = os.path.join(HERE, "..", "scripts", "ut.py")
tmp = os.path.realpath(tempfile.mkdtemp(prefix="ut-telemetry-"))
repo, out, claude, sid = tmp + "/shop", tmp + "/out", tmp + "/claude", "11111111-2222-3333-4444-555555555555"
env = {k: v for k, v in os.environ.items() if not k.startswith("UT_")}
env.update(UB_HOME=out, CLAUDE_CONFIG_DIR=claude, CLAUDE_CODE_SESSION_ID=sid)
lead, n = [], [0]


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def says(to, blocks):
    n[0] += 1
    to.append({"type": "assistant", "timestamp": stamp(), "message": {"id": "m%d" % n[0], "model": "claude-opus-5-6", "content": blocks,
               "usage": {"input_tokens": 1000, "output_tokens": 100, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}})


def hears(to, text, tid):
    to.append({"type": "user", "timestamp": stamp(), "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": text}]}})


def ut(*a, code=0, data=None, who=lead, more=None):
    says(who, [{"type": "tool_use", "id": "t%d" % n[0], "name": "Bash", "input": {}}])
    p = subprocess.run([sys.executable, UT, *a], cwd=repo, input=data, capture_output=True, text=True, env={**env, **(more or {})})
    assert p.returncode == code, "ut %s ended with %d\n%s%s" % (" ".join(a), p.returncode, p.stdout, p.stderr)
    hears(who, p.stdout, "t%d" % (n[0] - 1))
    return p.stdout + p.stderr


def save():
    base = claude + "/projects/shop/"
    os.makedirs(base + sid + "/subagents", exist_ok=True)
    for name, recs in ((sid + ".jsonl", lead), (sid + "/subagents/agent-a1.jsonl", expert)):
        with open(base + name, "w") as f:
            f.writelines(json.dumps(r) + "\n" for r in recs)
    with open(base + sid + "/subagents/agent-a1.meta.json", "w") as f:
        json.dump({"description": "Look for races", "toolUseId": "spawn"}, f)


def git(*a):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", *a], cwd=repo, check=True, capture_output=True)


def finding(title, line):
    return {"expert": "flows-2", "title": title, "kind": "bug", "severity": "high", "claim": "c", "evidence": ["e"], "file": "a.py", "line": line, "quote": "x%d = %d" % (line, line)}


try:
    for f in ("telemetry.py", "prices.json"):
        twin = os.path.join(HERE, "..", "..", "ultimate-build", "scripts", f)
        assert not os.path.exists(twin) or filecmp.cmp(twin, os.path.join(HERE, "..", "scripts", f), False), f + " differs between the two skills"
    os.makedirs(repo)
    with open(repo + "/a.py", "w") as f:
        f.write("".join("x%d = %d\n" % (i, i) for i in range(1, 40)))
    git("init", "-q"), git("add", "."), git("commit", "-qm", "a")
    expert = [{"type": "user", "timestamp": stamp(), "message": {"content": "You are the flows expert, one of several."}}]

    folder = re.search(r"telemetry (.+)", ut("init", "--feature", "Pay once"))[1]
    assert folder.startswith(out + "/shop-") and "/testing/" in folder, folder
    with open(repo + "/.ultimate-testing/flows.json", "w") as f:
        json.dump({"flows": [{"id": "pay", "name": "Pay", "priority": "P0", "files": ["a.py"], "check": "test ! -e broken"}]}, f)
    open(repo + "/broken", "w").close()
    ut("gate", "--label", "before", code=1), ut("metric", "pay.p95", "90", "ms")
    os.remove(repo + "/broken")
    ut("gate", "--label", "after"), ut("metric", "pay.p95", "40", "ms"), ut("metric", "pay.p95", "oops", "ms", code=2), ut("verdict", "nothing", "verified", "--proof", "x", code=2)
    says(lead, [{"type": "tool_use", "id": "spawn", "name": "Agent", "input": {}}])
    assert "t-" not in ut("step", "flows-review", "running", who=expert), "an expert that sees a mark would count as the lead"
    ids = re.findall(r"^(\w{8}) saved", ut("finding", data=json.dumps([finding("Pays twice", 1), finding("Wrong sum", 10), finding("No lock", 20)]), who=expert), re.M)
    ut("step", "flows-review", "pass", who=expert)
    assert "phase verify, t-" in ut("verdict", ids[0], "verified", "--proof", "ran it")
    assert "phase" not in ut("verdict", ids[1], "rejected", "--proof", "ran it")
    ut("verdict", ids[2], "duplicate", "--proof", "same as the first")
    ut("finish", code=2)
    save()
    assert "telemetry " in ut("finish", "--force")

    t = json.load(open(folder + "/telemetry.json"))
    assert t["finished"] and t["kind"] == "test" and t["name"] == "Pay once" and t["size"] == "standard" and re.fullmatch(r"\w{8}", t["version"]), t
    assert list(t["phases"]) == ["start", "before and change", "after the change", "experts", "verify"], t["phases"]
    evs = [json.loads(x) for x in open(folder + "/events.jsonl")]
    gate = next(e for e in evs if e["kind"] == "command" and e["name"] == "gate")
    assert next(e["at"] for e in evs if e.get("step") == "before and change") <= gate["at"] - gate["ms"] / 1000 + 0.01, "a phase begins with its first command, not after it"
    assert [a["role"] for a in t["agents"]] == ["lead", "flows"] and t["agents"][1]["model_calls"] == 3, t["agents"]
    assert abs(t["agents"][1]["cost_usd"] - 3 * 0.006) < 1e-6 and t["cost_usd"] > t["agents"][1]["cost_usd"], t["agents"]
    assert t["experts"] == {"flows": {"findings": 3, "findings_reported": 1, "findings_wrong": 1, "findings_refused": 1}}, t["experts"]
    assert t["measures"]["flows that work"] == {"unit": "count", "before": 0, "after": 1} and t["measures"]["tests passed"]["after"] == 1, t["measures"]
    assert t["measures"].get("pay.p95", {"before": 90, "after": 40, "unit": "ms"}) == {"before": 90, "after": 40, "unit": "ms"}, t["measures"]
    assert t["commands"]["failed"] == 2, "a red gate is an answer. A refused verdict and a refused finish are failed commands: %s" % t["commands"]
    assert not subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True).stdout, "nothing new in the repo"

    # a fix after the end gets its own record, so the hours in between do not count
    run = os.path.join(repo, ".ultimate-testing", "runs", os.path.basename(folder))
    ut("fix", "start", ids[0], code=2)
    with open(run + "/fix.json", "w") as f:
        json.dump({ids[0]: {"ids": [ids[0]], "state": "fixed", "done": time.time() + 5, "tries": 0}}, f)
    part = "import argparse, sys; sys.path.insert(0, %r); import ut; ut.log_command(argparse.Namespace(run=None, c='fix', do='final'), %r, 0)" % (os.path.dirname(UT), time.time())
    subprocess.run([sys.executable, "-B", "-c", part], cwd=repo, env=env, check=True, capture_output=True)
    x = json.load(open(folder + "-fix01/telemetry.json"))
    assert x["name"] == "Pay once (fix)" and x["experts"] == {"flows": {"findings": 1, "findings_fixed": 1}}, x
    ut("finish", "--force")
    assert sum(json.loads(line)["kind"] == "finish" for line in open(folder + "/events.jsonl")) == 1, "a second finish does not stretch the run"
    assert "Agents" in ut("stats") and "Pay once" in ut("stats", "--all")

    # telemetry that cannot be written changes nothing else
    with open(tmp + "/file", "w") as f:
        f.write("x")
    said = ut("init", "--feature", "b", more={"UB_HOME": tmp + "/file"})
    assert "telemetry not saved" in said and "run 2" in said, said
    ut("metric", "x", "1", "count"), ut("stats", code=2)
    assert "telemetry" not in ut("init", "--feature", "c", more={"UT_TELEMETRY": "off"})
    print("telemetry: ok")
finally:
    shutil.rmtree(tmp, ignore_errors=True)
