#!/usr/bin/env python3
"""Checks the runner itself in a throwaway repo. Run: python3 tests/selftest.py"""
import json, os, re, shutil, subprocess, sys, tempfile, time

os.environ.setdefault("UT_TELEMETRY", "off")

HERE = os.path.dirname(os.path.abspath(__file__))
UT = os.path.join(HERE, "..", "scripts", "ut.py")
sys.path.insert(0, os.path.dirname(UT))
sys.dont_write_bytecode = True
import ut as lib  # noqa: E402
import sample  # noqa: E402

# the hash is fixed forever: same text, same hash, on any machine and any day
assert lib.prompt_hash("a\r\nb\n") == lib.prompt_hash("a\nb") == ("7e18f737311b2dc3", "be33ea18c9f806d6")
assert lib.prompt_hash("a\nb", "m", {"x": 1, "y": 2}) == lib.prompt_hash("a\nb", "m", {"y": 2, "x": 1})
assert lib.prompt_hash("a\nb") != lib.prompt_hash("a\nc")

# climbing memory is flagged; a warm-up that settles and plain noise are not
assert sample.growth([(i, 10 + i * 0.5) for i in range(60)], 5)["verdict"] == "growing"
assert sample.growth([(i, min(40, 10 + i * 3)) for i in range(60)], 5)["verdict"] == "stable"
assert sample.growth([(i, 50 + (i * 7) % 5) for i in range(60)], 5)["verdict"] == "stable"
assert lib.pct(list(range(1, 101)), 99) == 99
with tempfile.TemporaryDirectory() as t:  # a computer with no git gets an answer, never a traceback
    p = subprocess.run([sys.executable, "-B", UT, "doctor"], env={"PATH": t, "HOME": t}, cwd=t, capture_output=True, text=True)
    assert p.returncode == 0 and "missing" in p.stdout.split("\n")[0] and "Traceback" not in p.stderr, (p.stdout, p.stderr)
    if os.geteuid():  # a state folder that cannot be written is one clear line too
        go = lambda *a, **k: subprocess.run([sys.executable, "-B", UT, *a], env={"PATH": t, "HOME": t}, cwd=t, capture_output=True, text=True, **k)
        go("init", "--feature", "ro"), open(os.path.join(t, "a.py"), "w").write("x = 1\n"), os.chmod(os.path.join(t, ".ultimate-testing", "runs", os.listdir(os.path.join(t, ".ultimate-testing", "runs"))[0]), 0o500)
        p = go("finding", input='{"expert": "ui", "title": "t", "kind": "bug", "severity": "low", "claim": "c", "evidence": "e", "file": "a.py", "line": 1}')
        assert p.returncode == 2 and "Permission denied" in p.stderr and "Traceback" not in p.stderr, (p.stdout, p.stderr)
        os.chmod(os.path.join(t, ".ultimate-testing", "runs", os.listdir(os.path.join(t, ".ultimate-testing", "runs"))[0]), 0o700)
with tempfile.TemporaryDirectory() as t:  # a line cut short by a kill must not swallow the next record
    open(os.path.join(t, "x.jsonl"), "w").write('{"a": 1}\n{"b": ')
    lib.append(os.path.join(t, "x.jsonl"), {"c": 3})
    lib.append(os.path.join(t, "x.jsonl"), {"d": "\u00e9"})
    assert lib.lines(os.path.join(t, "x.jsonl")) == [{"a": 1}, {"c": 3}, {"d": "\u00e9"}], lib.lines(os.path.join(t, "x.jsonl"))

import live  # noqa: E402
assert live.next_slots(8, 10, 95, "ok", 50, True)[0] == 6 and live.next_slots(4, 10, 40, "ok", 50, True)[0] == 5
assert live.next_slots(8, 10, 40, "low", 50, True)[0] == 4 and live.next_slots(8, 10, 40, "critical", 50, True)[0] == 1
assert live.next_slots(1, 10, 99, "low", 50, True)[0] == 1, "always keeps one test going"

GO = "gc 1 @0.012s 2%: 0.02+1.1+0.03 ms clock, 0.1+0.2/0.3/0.4+0.2 ms cpu, 4->4->1 MB, 5 MB goal, 8 P\n"
JAVA = "[0.123s][info][gc] GC(0) Pause Young (Normal) (G1 Evacuation Pause) 24M->4M(256M) 3.456ms\n"
assert lib.GC_LOG["go"].search(GO).group(5) == "1"
lib.LOAD = 1.5 * (os.cpu_count() or 1)
assert lib.crowded(), 'work that began on a full computer is marked busy'
assert lib.GC_LOG["java"].search(JAVA).group(5) == "3.456"
NODE = "[1:0x1]     1010 ms: Incremental Mark-Compact 21.6 (45.7) -> 16.5 (45.3) MB, pooled: 0.0 MB, 5.56 / 0.00 ms (+ 19.9 ms in 88 steps\n"
try:  # a check that starts its own program: a timeout or a stop must end both
    lib.run_group("sleep 63.1%d & wait" % os.getpid(), shell=True, timeout=0.5)
except subprocess.TimeoutExpired:
    pass
assert not subprocess.run(["pgrep", "-f", "^sleep 63.1%d" % os.getpid()], capture_output=True).stdout, "a stopped check left its program running"
assert lib.GC_LOG["node"].search(NODE).group(5) == "5.56", "newer Node names its full collection this way"

# what the experts are told to run exists: each `ut COMMAND` in their guides, and an owner for each column of `ut covered`
import recall  # noqa: E402
REF = os.path.join(HERE, "..", "references")
guides = {f: open(os.path.join(d, f), encoding="utf-8").read() for d in (REF, os.path.join(REF, "experts")) for f in os.listdir(d)
          if d != REF or f in ("experts.md", "findings.md")}
known = set(re.search(r"\{(.+?)\}", "".join(subprocess.run([sys.executable, "-B", UT, "-h"], capture_output=True, text=True).stdout.split())).group(1).split(","))
named = {c for t in guides.values() for c in re.findall(r"(?:`|^ *)ut ([a-z-]+)", t, re.M)}
assert named and named <= known, sorted(named - known)
assert set(recall.KEYS) <= set(re.findall(r"\w+", re.search(r"^Columns: .*", guides["experts.md"], re.M).group())), "a column without an expert"
import live  # noqa: E402
front, pinned = open(os.path.join(HERE, "..", "SKILL.md"), encoding="utf-8").read(), json.load(open(os.path.join(os.path.dirname(UT), "tools.json")))["skills"]
for f in os.listdir(os.path.join(REF, "experts")):
    assert "references/experts/" + f in front and f[:-3] in live.BY_EXPERT, "an expert that nobody sends: " + f
assert {n for t in guides.values() for n in re.findall(r"`ut skill ([a-z-]+)", t)} <= set(pinned), "a guide names a skill that cannot be fetched"
assert all(re.fullmatch("[0-9a-f]{40}", s["commit"]) and s["by"] and s["license"] for s in pinned.values()), "a skill that can change under us"
for d in (os.path.join(HERE, "..", "..", x) for x in ("database", "architect")):  # missing when somebody copied this skill alone
    for page in [os.path.join(w, x) for w, _, names in os.walk(d) for x in names if x.endswith(".md")]:
        for link in re.findall(r"\]\((?!http)([^)#]+)", open(page, encoding="utf-8").read()):
            assert os.path.exists(os.path.join(os.path.dirname(page), link)), "%s links to nothing: %s" % (page, link)
assert live.area_of({"expert": "data", "kind": "performance"}) == "database"


def ut(*a, data=None, ok=True, cwd=None):
    env = {k: v for k, v in os.environ.items() if k not in ("UT_ROOT", "UT_RUN")}
    p = subprocess.run([sys.executable, UT, *a], input=data, capture_output=True, text=True, cwd=cwd or repo, env=env)
    assert (p.returncode == 0) == ok, (a, p.stdout, p.stderr)
    return p.stdout + p.stderr


with tempfile.TemporaryDirectory() as repo:
    repo = os.path.realpath(repo)
    g = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *a],
                                  cwd=repo, check=True, capture_output=True, text=True).stdout
    g("init", "-q")
    open(repo + "/a.py", "w").write("x = 1\n")
    open(repo + "/.gitignore", "w").write("node_modules\n")  # no slash, so git also ignores a link with this name
    os.mkdir(repo + "/node_modules")
    g("add", "-A"), g("commit", "-qm", "init")
    open(repo + "/a.py", "a").write("y = 2\n")  # the user's uncommitted work
    before = g("status", "--porcelain")
    ut("init", "--feature", "demo")
    state = repo + "/.ultimate-testing/"
    assert os.stat(state).st_mode & 0o077 == 0, "other users must not read the logs"
    once = "import runpy, sys; sys.argv = ['ut.py', 'port']; sys.path.insert(0, %r); runpy.run_path(%r, run_name='__main__'); print(sys.modules['ut'].__name__)" % (os.path.dirname(UT), UT)
    p = subprocess.run([sys.executable, "-B", "-c", once], capture_output=True, text=True, cwd=repo)
    assert p.stdout.split()[-1:] == ["__main__"], "ut.py must be compiled once per command, not again when a part imports it: " + p.stdout + p.stderr
    json.dump({"flows": [{"id": "main", "name": "Main", "priority": "P0", "files": ["a.py"], "check": "grep -q y a.py"}]},
              open(state + "flows.json", "w"))
    ut("gate")
    assert "UNKNOWN" in ut("impact", "b.py") and "needs the user's yes" in ut("impact", "a.py")
    flows_were = open(state + "flows.json").read()
    open(state + "flows.json", "w").write(flows_were.replace('"check"', '"todo"'))
    assert "nobody knows" in ut("gate", ok=False), "a main flow without a check must not pass"
    open(state + "flows.json", "w").write(flows_were[:-1])
    assert "not valid" in ut("status", ok=False), "a broken flows.json must not read as no flows"
    odd = json.loads(flows_were)
    odd["flows"][0]["files"] = "a.py"
    open(state + "flows.json", "w").write(json.dumps(odd))
    assert "wrong type" in ut("status", ok=False), "text instead of a list would hide the flow from ut impact"
    open(state + "flows.json", "w").write(flows_were)
    os.makedirs(state + "checks"), open(state + "checks/c.sh", "w").close()
    g("config", "diff.up.textconv", "tr a-z A-Z <"), open(repo + "/.git/info/attributes", "w").write("a.py diff=up\n")  # a converted diff would not apply
    tree = ut("worktree", "one").strip()
    assert "y = 2" in open(tree + "/a.py").read(), "the copy must include uncommitted work"
    assert os.path.exists(tree + "/.ultimate-testing/checks/c.sh")
    open(tree + "/a.py", "a").write("z = 3\n")
    ut("gate", cwd=tree)  # commands from inside a worktree reach the same run
    bad = {"expert": "e", "title": "T", "kind": "bug", "severity": "high", "claim": "c", "evidence": "e", "file": "a.py", "line": 99, "quote": "y = 2"}
    assert "outside" in ut("finding", data=json.dumps(bad), ok=False)
    for wrong in (dict(bad, line="x"), dict(bad, title=5), "text"):
        assert "REFUSED" in ut("finding", data=json.dumps(wrong), ok=False) and "Traceback" not in ut("finding", data=json.dumps(wrong), ok=False)
    out = ut("finding", data=json.dumps(dict(bad, line=2, file=tree + "/a.py", claim="login with password=hunter2pass")))
    assert "ASK FIRST" in out
    fid = out[:8]
    ut("vote", fid, "refute", "--expert", "e", "--reason", "own", ok=False)
    assert "copied from" in ut("finding", data=json.dumps(dict(bad, line=2, title="No quote", quote=None)), ok=False)
    assert "copied from" in ut("finding", data=json.dumps(dict(bad, line=2, title="Made up", quote="delete_user(id)")), ok=False)
    assert "vote unsure" in ut("vote", fid, "refute", "--expert", "f", "--reason", "r", ok=False)
    assert "vote unsure" in ut("vote", fid, "refute", "--expert", "f", "--reason", "r", "--at", "a.py:1", "--quote", "if safe:", ok=False)
    ut("vote", fid, "refute", "--expert", "f", "--reason", "r", "--at", "a.py:1", "--quote", "x = 1")
    assert "not checked" in ut("finish", ok=False), "a high finding goes to the main agent even when voted down"
    ut("verdict", fid, "verified", "--proof", "ran it with token=hunter2pass")
    ut("exec", "--name", "x", "--", "true", "--password=hunter2pass")
    ut("serve", "--name", "s", "--", "sleep", "300")
    pid = json.loads(open(state + "runs/" + open(state + "current").read() + "/procs.jsonl").read())["pid"]
    k = subprocess.Popen([sys.executable, UT, "exec", "--name", "k", "--", "sh", "-c", "echo $$ > k.pid; exec sleep 300"], cwd=repo,
                         env={k: v for k, v in os.environ.items() if k not in ("UT_ROOT", "UT_RUN")}, stdout=subprocess.DEVNULL)
    while not (os.path.exists(repo + "/k.pid") and open(repo + "/k.pid").read().strip()):
        time.sleep(0.05)
    k.terminate()
    assert k.wait() == 124 and not lib.proc_sig(open(repo + "/k.pid").read().strip()), "a stopped exec must stop its command"
    os.remove(repo + "/k.pid")
    slow = "trap 'sleep 1; echo done > ended; exit 0' TERM; echo up > k.pid; sleep 62.3%d & wait" % os.getpid()  # stands for an inner ut that needs time to stop its app
    k = subprocess.Popen([sys.executable, "-c", "import signal, sys; sys.path.insert(0, %r); import ut; signal.signal(15, lambda *_: sys.exit(143)); ut.run_ut(['sh', '-c', %r])"
                          % (os.path.dirname(UT), slow)], cwd=repo)
    while not os.path.exists(repo + "/k.pid"):
        time.sleep(0.05)
    k.terminate(), k.wait()
    assert os.path.exists(repo + "/ended"), "a stopped command must let its inner command finish stopping"
    os.remove(repo + "/k.pid"), os.remove(repo + "/ended"), subprocess.run(["pkill", "-f", "^sleep 62.3%d" % os.getpid()])
    env_ = {k: v for k, v in os.environ.items() if k not in ("UT_ROOT", "UT_RUN")}
    open(repo + "/idle.cjs", "w").write("require('fs').writeFileSync('k.pid', String(process.pid)); setInterval(() => {}, 1000);\n")
    for cmd in (["serve", "--name", "w", "--ready", "http://127.0.0.1:1/", "--", "sh", "-c", "echo $$ > k.pid; exec sleep 300"],
                *([["debug", "--throws", "uncaught", "--timeout", "60", "--", "node", "idle.cjs"]] if shutil.which("node") else [])):
        k = subprocess.Popen([sys.executable, UT, *cmd], cwd=repo, env=env_, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        while not (os.path.exists(repo + "/k.pid") and open(repo + "/k.pid").read().strip()):
            time.sleep(0.05)
        k.terminate(), k.wait()
        assert not lib.proc_sig(open(repo + "/k.pid").read().strip()), "a stopped `ut %s` left the app running" % cmd[0]
        os.remove(repo + "/k.pid")
    os.remove(repo + "/idle.cjs")
    assert "was stopped" in ut("serve", "--name", "nr", "--ready", "http://127.0.0.1:1/", "--timeout", "1", "--", "sleep", "300", ok=False)
    assert not lib.proc_sig(lib.lines(state + "runs/" + open(state + "current").read() + "/procs.jsonl")[-1]["pid"]), "an app that never got ready must not live on"
    assert "`ut gate` runs the flow checks" in ut("finish", ok=False), "nobody said, and the refusal names the command that measures"
    ut("covered", "files,flows", "all", "na", "--why", "self test"), ut("covered", "flows", "works", "not-run", "--why", "self test", "--because", "absent")
    ut("finish")
    kept = state + "runs/" + open(state + "current").read()
    assert "password=(hidden)" in open(kept + "/REPORT.md").read() and "hunter2pass" not in "".join(open(os.path.join(kept, n)).read() for n in os.listdir(kept) if os.path.isfile(os.path.join(kept, n))), "no secret in what a run keeps"
    assert not os.path.exists(tree) and "z = 3" in open(state + "runs/" + open(state + "current").read() + "/patches/one.patch").read()
    assert not lib.proc_sig(pid), "started processes must be gone"
    assert g("status", "--porcelain") == before, "the user's files must not change"
    ut("init", "--feature", "lines")
    tree = ut("worktree", "m").strip()
    code = "def cap(n):\n    if n > 10:\n        return 10\n    return n\n"
    open(tree + "/cap.py", "w").write(code)
    breaks = json.dumps([{"file": "cap.py", "old": "n > 10", "new": "n > 99"}, {"file": "cap.py", "old": "n > 10", "new": "n >= 10"}])
    out = ut("mutate", "--cwd", tree, "--test", sys.executable + " -B -c 'import cap; assert cap.cap(50) == 10'", data=breaks, ok=False)
    assert "caught    cap.py:2" in out and "MISSED    cap.py:2" in out and open(tree + "/cap.py").read() == code
    out = ut("mutate", "--cwd", tree, "--timeout", "3", "--test", sys.executable + " -B -c 'import cap; assert cap.cap(50) == 10'", ok=False,
             data=json.dumps([{"file": "cap.py", "old": "n > 10:", "new": "n > 10"}, {"file": "cap.py", "old": "if n", "new": "while n"},
                              {"file": "cap.py", "old": "return 10", "new": "while 1: pass"}]))
    assert "INVALID" in out and "TIMEOUT" in out and "2 did not count" in out, out
    assert "never the user's folder" in ut("mutate", "--cwd", repo, "--test", "true", data="[]", ok=False)
    open(repo + "/crash.py", "w").write("def f(token, n):\n    dsn = 'postgres://app:pw4secret@localhost/db'\n    return n / 0\nf('hush', 7)\n")
    out = ut("debug", "--throws", "uncaught", "--", sys.executable, "crash.py")
    assert "f crash.py:3" in out and "n = 7" in out and "hush" not in out and "pw4secret" not in out, "a login inside a plainly named value is hidden too"
    open(repo + "/busy.py", "w").write("t = 0\ndef never():\n    return 1\nfor i in range(50_000_000):\n    t += i\n")
    ut("exec", "--name", "b", "--probe", "python", "--measure", "cpu", "--measure", "cover", "--", sys.executable, "busy.py")
    assert "busy.py:5" in ut("hot", "b")
    assert "function never at line 2" in ut("cover", "b") if sys.version_info >= (3, 12) else "3.12 or newer" in ut("cover", "b", ok=False)
    open(repo + "/short.py", "w").write("import os, time\nf = open(os.devnull, 'wb', buffering=0)\ndef work():\n    t = time.perf_counter() + 0.002\n    while time.perf_counter() < t:\n        pass\n"
                                        "def send():\n    f.write(b'x')\nend = time.time() + 2\nwhile time.time() < end:\n    work(), send()\n")
    part = state + "runs/" + open(state + "current").read() + "/raw/probe-part"
    os.makedirs(part), open(part + "/1.ndjson", "w").write(json.dumps({"k": "cpu", "busy": 200, "fns": {"f a.js:1": {"self": 200, "total": 200, "via": {"now": 150}}}, "lines": {"a.js:1": 50}}) + "\n")
    assert "only 25% of the busy time has a line" in ut("hot", "part") and "\nLINES\n" in ut("hot", "b"), "a partial list of lines must say so"
    ut("exec", "--name", "short", "--probe", "python", "--measure", "cpu", "--", sys.executable, "short.py")
    assert "work short.py:3" in ut("hot", "short").split("\n")[3], "2 ms of work between two writes must not be blamed on the write: " + ut("hot", "short")
    open(repo + "/trash.py", "w").write("import time\nend = time.time() + 2\nwhile time.time() < end:\n    keep = [[i] for i in range(5000)]\n")
    os.mkdir(repo + "/own")
    open(repo + "/own/sitecustomize.py", "w").write("import builtins\nbuiltins.own = 1\n")
    open(repo + "/trash.py", "a").write("import builtins\nbuiltins.own  # the app's own sitecustomize still runs under the probe\n")
    os.environ["PYTHONPATH"] = repo + "/own"
    ut("exec", "--name", "g", "--probe", "python", "--", sys.executable, "trash.py")
    del os.environ["PYTHONPATH"]
    assert "rss_mb" in ut("probe", "g") and "heap_mb" not in ut("probe", "g"), "Python has no true heap number outside leak mode"
    if shutil.which("node"):  # it never lets the event loop turn, and its collections must still be counted
        open(repo + "/sync.cjs", "w").write("const k = []; for (let r = 0; r < 20; r++) for (let i = 0; i < 100000; i++) k.push({ i });\n")
        ut("exec", "--name", "ng", "--probe", "node", "--", "node", "sync.cjs")
        assert '"major"' in ut("probe", "ng"), "the Node probe lost the collections of a program that ends in one go"
    open(repo + "/gc.log", "w").write(JAVA + JAVA.replace("0.123s", "60.123s").replace("3.456", "9.5"))
    ut("gclog", "gc.log", "--format", "java", "--name", "j")
    m = {e["name"]: e["value"] for e in map(json.loads, open(state + "runs/" + open(state + "current").read() + "/metrics.jsonl"))}
    assert m["g.gc_count"] > 10 and m["g.gc_per_min"] > m["g.gc_count"] and 0 < m["g.gc_pause_max"] <= m["g.gc_pause_total"], m
    assert (m["j.gc_count"], m["j.gc_per_min"], m["j.gc_pause_max"]) == (2, 2.0, 9.5), m
    first = g("rev-parse", "HEAD").strip()
    for i, text in enumerate(("ok", "bad", "bad2")):
        open(repo + "/s.txt", "w").write(text), g("add", "s.txt"), g("commit", "-qm", "c%d" % i)
    assert "c1" in ut("bisect", "--good", "HEAD~2", "--check", "grep -qx ok s.txt")
    ut("init", "--feature", "queue")
    t = lambda i, pr, cmd, layer="isolated", **k: dict(k, id=i, name=i, area="code", layer=layer, priority=pr, cmd=cmd)
    ut("plan", data=json.dumps([t("late", "P2", "true"), t("bad", "P1", "echo token=abc123; exit 1"), t("needs", "P1", "true", after=["bad"]),
                                t("odd", "P1", "test -e o || { touch o; exit 1; }"), t("alone", "P1", "true", alone=True), t("lint", "P2", "touch ran", "ci")]))
    assert "one of" in ut("plan", data=json.dumps([dict(t("x", "P1", "true"), area="nope")]), ok=False)
    assert "wrong type for cmd, timeout" in ut("plan", data=json.dumps([t("x", "P1", 5, timeout="soon")]), ok=False)
    assert "list of tests" in ut("plan", data='"x"', ok=False) and "7 tests" in ut("plan", data=json.dumps(t("late", "P2", "true")))
    out = ut("run", ok=False)
    d = state + "runs/" + open(state + "current").read()
    last = {e["id"]: e["status"] for e in map(json.loads, open(d + "/tests.jsonl"))}
    assert last == {"flow-main": "pass", "late": "pass", "bad": "fail", "needs": "skipped", "odd": "flaky", "alone": "pass"}, last
    first = [e["id"] for e in map(json.loads, open(d + "/tests.jsonl")) if e["status"] == "running"]
    assert first[0] == "flow-main" and first[-1] == "late" and "abc123" not in out, first
    assert not os.path.exists(repo + "/ran") and "Waiting for you" in out, "CI waits for the user"
    ut("plan", data=json.dumps([dict(t("extra", "P0", "true"), area="flows")])), ut("run", ok=False)
    assert "Main flows: 1 of 1 pass" in ut("status"), "only the flows of flows.json count as main flows"
    assert "Failed: bad" in ut("choose", "ci", "yes") + ut("run", ok=False), "an old failure still counts"
    assert "not in the plan" in ut("plan", data=json.dumps([t("x", "P1", "true", after=["typo"])]), ok=False)
    assert "waits for itself" in ut("plan", data=json.dumps([t("x", "P0", "true", after=["y"]), t("y", "P0", "true", after=["x"])]), ok=False)
    ut("plan", data=json.dumps([t("bad", "P1", "true"), t("needs", "P1", "true", after=["bad"])])), ut("run")
    nest = "'%s' '%s' exec --name n -- sleep 61.7%d" % (sys.executable, UT, os.getpid())
    ut("plan", data=json.dumps([t("slow", "P1", nest, timeout=1)])), ut("run", ok=False)
    assert not subprocess.run(["pgrep", "-f", "^sleep 61.7%d" % os.getpid()], capture_output=True).stdout, "a timed out test left its program running"
    assert os.path.exists(repo + "/ran")
    f = ".ultimate-testing/flows.json"  # an agent may rewrite the file while the queue runs
    ut("plan", data=json.dumps([t("edits", "P1", "cp %s f.was; printf '{' > %s; sleep 1; cp f.was %s; rm f.was" % (f, f, f)), t("later", "P2", "true", after=["edits"])]))
    out = ut("run", ok=False)
    assert "goes on with the flows it had" in out and "TESTS" not in out and "later" in out and "NO QUEUE" not in out, out
    assert "wrong type" in ut("plan", data=json.dumps([t("odd", "P1", "true", after=[5])]), ok=False)
    with open(state + "runs/" + open(state + "current").read() + "/findings.jsonl", "a") as f:
        f.write('{"id": "cut')  # a writer that was killed
    fid = ut("finding", data=json.dumps(dict(bad, line=2)))[:8]
    assert fid in ut("board"), "a finding after a half line must not be lost"
    assert "Reproduced" in ut("replay", fid, "--shows", "echo saw it", "--times", "3")
    assert "Not reproduced" in ut("replay", fid, "--shows", "false", ok=False)
    assert "the reset ended with code 9" in ut("replay", fid, "--shows", "false", "--reset", "exit 9", ok=False)
    for broken in (sys.executable + " nothere.py", "nosuchprogram", sys.executable + " -c 'import nope'"):
        assert "COULD NOT RUN" in ut("replay", fid, "--shows", broken, ok=False), broken
    ut("plan", data=json.dumps([t("long", "P1", "sleep 5")]))
    assert "NO QUEUE IS RUNNING, so 1 tests" in ut("status"), "a planned test with no queue must be named"
    q = subprocess.Popen([sys.executable, UT, "run"], cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env={k: v for k, v in os.environ.items() if k not in ("UT_ROOT", "UT_RUN")})
    time.sleep(2), ut("clean", "--all")
    out = q.communicate()[0]
    assert "the queue stops" in out and "Traceback" not in out, out
    ut("init", "--feature", "dead"), ut("plan", data=json.dumps([t("orphan", "P1", "sleep 321")]))
    q = subprocess.Popen([sys.executable, UT, "run"], cwd=repo, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={k: v for k, v in os.environ.items() if k not in ("UT_ROOT", "UT_RUN")})
    log = state + "runs/" + open(state + "current").read() + "/procs.jsonl"
    while not os.path.exists(log) or "orphan" not in open(log).read():
        time.sleep(0.1)
    left = next(e["pid"] for e in map(json.loads, open(log)) if e["name"] == "test:orphan")
    q.kill(), q.wait()
    assert lib.proc_sig(left), "a killed queue cannot stop its tests"
    q = subprocess.Popen([sys.executable, UT, "run"], cwd=repo, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={k: v for k, v in os.environ.items() if k not in ("UT_ROOT", "UT_RUN")})
    while open(log).read().count("orphan") < 2:
        time.sleep(0.1)
    assert not lib.proc_sig(left), "the next queue stops what the dead one left, so no test runs twice at once"
    q.terminate(), q.wait()
    assert "unknown finding" in ut("replay", "nothere", "--shows", "true", ok=False)
    ut("init", "--feature", "fix")
    ut("gate", "--label", "before"), ut("metric", "q", "4", "count"), ut("metric", "zero", "0", "count")
    assert "real number" in ut("metric", "q", "nan", "count", ok=False) + ut("metric", "q", "inf", "count", ok=False), "a failed measurement must not be saved and then called better"
    ut("gate", "--label", "after"), ut("metric", "q", "9", "count"), ut("metric", "zero", "37", "count"), ut("metric", "q", "9", "count")
    ut("covered", "files,flows", "all", "na", "--why", "self test")
    ut("finish")
    report = open(state + "runs/" + open(state + "current").read() + "/REPORT.md").read()
    assert "| q | 9.0 count | 4.0 | before the change | +125.0%, worse |" in report and "was 0, worse" in report and "In short: " in report.split("\n")[4], report
    ut("init", "--feature", "queue"), ut("metric", "q", "1", "count")
    d = state + "runs/" + open(state + "current").read()
    up = json.loads(ut("update", "--minutes", "0").split("upload: ")[1])
    assert {f["as"] for f in up["files"]} == {"index.html", "data.js"} and "abc123" not in open(d + "/dashboard/data.js").read()
    page = open(d + "/dashboard/index.html").read()
    assert "esc(val(m))+spark(m)" in page and len(re.findall(r"(?<!esc\()\bval\(", page)) == 1, "a unit is free text, so it is escaped before it reaches the page"
    ut("dashboard", "--sent", "s", "v1")
    up = json.loads(ut("dashboard").split("upload: ")[1])
    assert up["base_version"] == "v1" and [f["as"] for f in up["files"]] == ["data.js"], "only changed files"
    ut("clean", "--all", "--purge")
    assert not os.path.exists(state) and "Traceback" not in ut("clean", "--purge"), "a second purge finds no folder"
    os.mkdir(state), open(state + "flows.json", "w").write(flows_were), g("add", "-f", ".ultimate-testing/flows.json")
    assert "came with the code" in ut("init", "--feature", "theirs", ok=False), "a repo must not bring its own checks"
    assert "came with the code" in ut("gate", ok=False), "also when nobody ran init"
    blob = subprocess.run(["git", "hash-object", "-w", state + "flows.json"], cwd=repo, capture_output=True, text=True).stdout.strip()
    g("rm", "-q", "--cached", ".ultimate-testing/flows.json"), g("update-index", "--add", "--cacheinfo", "100644,%s,.Ultimate-Testing/flows.json" % blob)
    assert "came with the code" in ut("init", "--feature", "theirs", ok=False), "macOS opens this name as the same folder"
    g("rm", "-q", "--cached", ".Ultimate-Testing/flows.json"), shutil.rmtree(state)

import compare, follow, recall  # noqa: E401, E402
from types import SimpleNamespace  # noqa: E402
import contextlib, io, page  # noqa: E401, E402
with contextlib.redirect_stdout(io.StringIO()) as said:
    far = {"name": "x", "url": "http://localhost:1/", "ended_at": "https://login.example.com/", "forms": {"desktop": {}}, "dev": [], "failed": [], "hosts": []}
    assert page.report("", far, SimpleNamespace(dev_ok=False, allow_host=None)) and "NOT MEASURED" in said.getvalue(), "numbers of another host's page must not be saved"
names = [n for n, _ in compare.requests(SimpleNamespace(header=None, url=["/s?q=a", "/s?q=b", "POST /s {}"]))]
assert names == ["GET /s", "GET /s #2", "POST /s"], "two requests on one path must not share their numbers"
for leak in ("password=2024!Summer", "password=12345678", "token=123456789:AAEhBP0av28abcdef"):
    assert "(hidden)" in recall.hide(leak), leak
assert recall.hide("token: 500, max") == "token: 500, max"
assert "localhost:5000" in recall.aim('{"reset": "psql postgres://localhost:5432/t", "url": "http://localhost:3000/a"}', "http://localhost:5000") and "5432" in recall.aim('{"r": "postgres://localhost:5432/t"}', "http://localhost:5000")
call = lambda n: dict(name=n, kind="db", error=None, n=1, depth=0, ms=1)
page = {"steps": [{"step": "GET /cart", "calls": [call("SELECT cart")]}, {"step": "GET /cart", "calls": []}], "problems": []}
lost = {"steps": [{"step": "GET /cart", "calls": []}, {"step": "GET /cart", "calls": []}], "problems": []}
assert follow.differences(page, page) == [] and len(follow.differences(page, lost)) == 1, "steps with one name must meet their own twin"

# the skill was run on itself, and each of these gave a wrong answer once
with tempfile.TemporaryDirectory() as repo:
    repo = os.path.realpath(repo)
    state = repo + "/.ultimate-testing/"
    run = lambda: state + "runs/" + open(state + "current").read()
    rows = lambda name: [json.loads(l) for l in open(run() + "/" + name)]
    g = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *a], cwd=repo, check=True, capture_output=True, text=True).stdout
    put = lambda f, text: open(os.path.join(repo, f), "w").write(text)
    g("init", "-q"), g("config", "diff.noprefix", "true")
    put("ages.py", "def adult(a):\n    return a >= 18\n\n\ndef child(a):\n    return a < 13\n"), put("t.py", "import ages\nassert ages.adult(18)\n"), put("n", "0")
    g("add", "-A"), g("commit", "-qm", "c0")
    put("ages.py", open(repo + "/ages.py").read() + "\n\ndef more(): return 1\n")

    ut("init", "--feature", "self"), ut("clean", "--all"), ut("exec", "--name", "x", "--", "true")
    ut("init", "--feature", "self")
    json.dump({"flows": [{"id": i, "name": i, "priority": pr, "files": ["ages.py"], "check": "grep -q adult ages.py"} for i, pr in (("pay", "P0"), ("list", "P1"))]}, open(state + "flows.json", "w"))
    tree = ut("worktree", "one").strip()
    breaks = [{"file": "ages.py", "old": "a >= 18", "new": "a <= 17"}, {"file": "ages.py", "old": "a < 13", "new": "a > 13"}]
    out = ut("mutate", "--cwd", tree, "--test", sys.executable + " t.py", data=json.dumps(breaks), ok=False)
    assert "caught    ages.py:2" in out and "MISSED    ages.py:6" in out, "old bytecode must not answer for new code: " + out
    assert "not checked" in ut("mutate", "--cwd", tree, "--test", "true", data="[]", ok=False)

    ut("gate", "--label", "before")
    sent = lambda: (open(run() + "/gate.jsonl").read(), open(run() + "/tests.jsonl").read(), open(run() + "/side.json").read())
    was = sent()
    open(tree + "/ages.py", "w").close()
    assert "Not saved" in ut("gate", "--cwd", tree, ok=False) and sent() == was, "a planted bug must not reach the user's report"
    keep = open(repo + "/ages.py").read()
    put("ages.py", "x = 1\n"), ut("gate", "--label", "after", ok=False)
    log = ut("exec", "--name", "p", "--", "echo", "password=pw5secret").split("log ")[1].strip(" ]\n")
    find = lambda line, **k: ut("finding", data=json.dumps(dict({"expert": "e", "title": "T", "kind": "bug", "severity": "high", "claim": "c", "evidence": "see " + log + ".", "file": "n", "line": line, "quote": "0"}, **k)))
    put("n", "0\n" * 9)
    assert "ASK FIRST" in find(1, fix_files=["./ages.py"])
    assert "already" not in find(8) and "already" in find(8), "the same mistake in two places is two findings"
    twice = json.dumps({"expert": "e", "title": "Twice", "kind": "flow", "severity": "low", "claim": "c", "evidence": "e"})
    many = [subprocess.Popen([sys.executable, UT, "finding"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, cwd=repo, text=True, env={k: v for k, v in os.environ.items() if k not in ("UT_ROOT", "UT_RUN")}) for _ in range(12)]
    for p in many:
        p.stdin.write(twice.replace('"e"', '"e%d"' % p.pid, 1)), p.stdin.close()
    for p in many:
        p.wait()
    assert open(run() + "/findings.jsonl").read().count("Twice") == 1, "one finding filed by many at once is saved once"
    for p in [subprocess.Popen([sys.executable, UT, "step", "flows-review", "running"], stdout=subprocess.DEVNULL, cwd=repo, env={k: v for k, v in os.environ.items() if k not in ("UT_ROOT", "UT_RUN")}) for _ in range(8)]:
        p.wait()
    assert ut("plan", "--show").count("flows-review") == 1, "an expert that starts twice is in the plan once"
    ut("step", "flows-review", "pass")
    assert "still" in ut("target", "--ready", ok=False).lower()
    ut("finish", "--force")
    report, scores = open(run() + "/REPORT.md").read(), ut("history")
    ut("finish", "--force")
    assert ut("history") == scores and "| same |" not in open(run() + "/REPORT.md").read(), "a second finish must not count the run twice or compare it with itself"
    assert "| P0 | pay | **FAIL** |" in report and "| P1 | list | not run |" in report, report
    assert os.listdir(run() + "/evidence"), "a log named inside a sentence is kept"
    assert "password=(hidden)" in open(run() + "/evidence/" + os.listdir(run() + "/evidence")[0]).read(), "a kept copy of a log hides secrets"

    put("ages.py", keep), put("n", "0"), g("add", "-A"), g("commit", "-qm", "work", "--allow-empty")
    for i in range(1, 6):
        put("n", str(i)), g("commit", "-qam", "c%d" % i)
    ut("init", "--feature", "self", "--base", "HEAD~1")
    assert "n" in ut("covered").split() or "n " in ut("covered"), "a change that is already committed must show"
    assert "c3" in ut("bisect", "--good", "HEAD~5", "--check", "test $(cat n) -lt 3 || exit 255").split("\n")[2]
    for text in ("first", "second"):
        tree = ut("worktree", "two").strip()
        put(tree + "/new.txt", text)
        ut("clean", "--all")
    assert {open(run() + "/patches/" + f).read().count("+first") for f in os.listdir(run() + "/patches")} == {0, 1}, "two copies with one name keep two patches"
    mine = repo + "-mine"
    g("worktree", "add", "-q", "--detach", mine), os.rename(mine, mine + "-away"), ut("init", "--feature", "self"), os.rename(mine + "-away", mine)
    subprocess.run(["git", "status"], cwd=mine, check=True, capture_output=True), g("worktree", "remove", "--force", mine)

# ---------- a run cannot end with tests that nobody ran, and a later run still finds the proven bug
with tempfile.TemporaryDirectory() as repo:
    repo = os.path.realpath(repo)
    state = repo + "/.ultimate-testing/"
    subprocess.run("git init -q; echo x > a.txt; git add .; git -c user.name=t -c user.email=t@t.invalid commit -qm x", shell=True, cwd=repo, check=True)
    ut("init", "--feature", "one", "--mode", "quick")
    flow = {"id": "a", "name": "A", "priority": "P0", "files": ["a.txt"], "check": "true"}
    flows_ = lambda *f: open(state + "flows.json", "w").write(json.dumps({"flows": f}))
    flows_(flow, dict(flow, name="B", check="false"))
    assert "two flows have the id a" in ut("gate", ok=False), "one result would hide the other"
    flows_(flow)
    assert "no such folder" in ut("gate", "--cwd", "nothere", ok=False)
    ut("plan", data=json.dumps([{"id": "t1", "name": "T", "cmd": "false", "layer": "isolated", "area": "functions", "priority": "P0"}])), ut("gate")
    ut("covered", "files,flows", "all", "na", "--why", "a text file")
    assert "no result: t1" in ut("finish", ok=False)
    ut("step", "t1", "skipped", "--note", "x")
    ut("finding", data=json.dumps({"title": "T", "claim": "c", "severity": "high", "kind": "bug", "file": "a.txt", "line": 1, "quote": "x", "evidence": ["e"], "expert": "security-2", "fix": "f"}))
    first = open(state + "current").read()
    bug = json.loads(open(state + "runs/" + first + "/findings.jsonl").readline())["id"]
    ut("vote", bug, "confirm", "--expert", "security", "--reason", "a.txt:1"), ut("step", "security-2-review", "pass")
    ut("verdict", bug, "verified", "--proof", "p", "--cause", "c at a.txt:1", "--expected", "e")
    other = ut("finding", data=json.dumps({"title": "U", "claim": "c", "severity": "low", "kind": "bug", "file": "a.txt", "line": 1, "quote": "x", "evidence": ["e"], "expert": "flows", "fix": "the opposite of f"}))[:8]
    ut("decide", bug, other, "--fix", "both", "--why", "w", "--by", "experts", ok=False)
    ut("verdict", other, "verified", "--proof", "p")
    out = ut("board", "--fixes")
    assert "SAME PLACE as " + other in out and "SAME PLACE as " + bug in out and "the opposite of f" in out, out
    ut("decide", bug, other, "--fix", "one fix for both", "--why", "it solves both", "--by", "experts")
    assert "the opposite of f" not in ut("board", "--fixes")
    ut("finish")
    report = open(state + "runs/" + first + "/REPORT.md").read()
    assert report.count("one fix for both") == 2 and "Decided by experts: it solves both" in report, report
    assert "1 never ran" in open(state + "runs/" + first + "/REPORT.md").read()
    ut("init", "--feature", "two", "--mode", "quick")
    assert "ut --run %s fix list" % first in ut("fix", "list") and bug in ut("--run", first, "fix", "list")
    tree = ut("worktree", "w").strip()
    ut("clean", "--purge")
    assert not os.path.exists(tree) and "prunable" not in subprocess.run(["git", "worktree", "list"], cwd=repo, capture_output=True, text=True).stdout, "the copies go before the folders that name them"
    # ---------- a change: what it left behind, and the code together with main
    git = lambda c: subprocess.run(["sh", "-ec", c], cwd=repo, check=True, capture_output=True, text=True, env=dict(os.environ, **{"GIT_%s_%s" % (a, b): "t@t.invalid" for a in ("AUTHOR", "COMMITTER") for b in ("NAME", "EMAIL")})).stdout
    put = lambda p, s: open(repo + "/" + p, "w").write(s)
    put("price.py", "def get_price(x):\n    total_cents = x\n    return {'price_now': total_cents, 'left': 1}\n    # running for a while\n"), put("view.txt", "row.left\n"), put("note.txt", "we keep running for a while\n"), put("shop.py", "import price\nprint(price.get_price(1))\n"), put("page.js", "show(data.price_now)\n"), put("list.txt", "price_now\n")
    put("old_mail.py", "x = 1\n"), put("jobs.yml", "run: old_mail\n"), put("both.txt", "a\n")
    git("git branch -M main; git add .; git commit -qm base; git checkout -qb mine")
    ut("init", "--feature", "rename")
    put("price.py", "def get_total(x):\n    amount = x\n    return {'total_now': amount}\n"), os.remove(repo + "/old_mail.py")
    out = ut("leftovers")
    assert "shop.py:2" in out and "page.js:1" in out and "jobs.yml:1" in out and "view.txt:1" in out and "note.txt" not in out, out
    put("shop.py", "import price\nprint(price.get_total(1))\n"), put("page.js", "show(data.total_now)\n"), put("jobs.yml", "run: mail\n"), put("list.txt", "total_now\n"), os.remove(repo + "/view.txt")
    assert "\n0 names to read" in "\n" + ut("leftovers"), "a finished rename leaves nothing"
    assert "nothing to merge" in ut("worktree", "m0", "--merge", "main")
    was = git("git add -A; git commit -qm mine; echo mine > both.txt; git stash -q; git checkout -q main; echo 'print(price.get_price(2))' >> late.py; git add .; git commit -qm late; git checkout -q mine; git stash pop -q; git status --porcelain; git rev-parse HEAD")
    tree = ut("worktree", "m1", "--merge", "main").strip()
    assert os.path.exists(tree + "/late.py") and "get_total" in open(tree + "/price.py").read() and open(tree + "/both.txt").read() == "mine\n"
    assert not os.path.exists(repo + "/late.py") and was == git("git status --porcelain; git rev-parse HEAD"), "only the copy is merged"
    git("git stash -q; git checkout -q main; echo theirs > both.txt; git commit -qam clash; git checkout -q mine; git stash pop -q")
    out = ut("worktree", "m2", "--merge", "main", ok=False)
    assert "MERGE CONFLICT" in out and "both.txt" in out and "m2" not in git("git worktree list"), out
    ut("worktree", "m3", "--merge", "nobranch", ok=False)
    # ---------- the two small scripts of the other skills
    skills = os.path.join(HERE, "..", "..")
    for n in ("app/ui", "app/db"):
        os.makedirs(repo + "/" + n)
    open(repo + "/app/db/__init__.py", "w").close(), open(repo + "/app/ui/v.py", "w").write("from app import db, name\nfrom .. import db\n")
    p = subprocess.run([sys.executable, skills + "/agent-ready-architecture/scripts/import_graph.py", repo, "--forbid", "app/ui->app/db"], capture_output=True, text=True)
    assert p.returncode == 1 and "app/ui -> app/db: 2" in p.stdout and "app/ui -> app: 1" in p.stdout, p.stdout
    open(repo + "/b.md", "w").write("## Why\nPeople pay twice.\n```\n## output\n```\n## Nope\n")
    p = subprocess.run([sys.executable, skills + "/evidence-first-pr/scripts/check_pr_body.py", repo + "/b.md"], capture_output=True, text=True)
    assert "## output" not in p.stdout + p.stderr and "## Nope" in p.stdout + p.stderr, p.stdout
print("ok")
