#!/usr/bin/env python3
"""Checks `ut compare`, `ut cost` and `ut neighbours` in a throwaway repo. Run: python3 tests/comparetest.py"""
import json, os, random, signal, subprocess, sys, tempfile, time

os.environ.setdefault("UT_TELEMETRY", "off")

HERE = os.path.dirname(os.path.abspath(__file__))
UT = os.path.join(HERE, "..", "scripts", "ut.py")
sys.path.insert(0, os.path.dirname(UT))
sys.dont_write_bytecode = True
import compare as c  # noqa: E402

# the verdict, on made-up numbers with 3% noise between starts
random.seed(4)
run = lambda true, n=7: [40 * true * random.lognormvariate(0, 0.03) for _ in range(n)]
said = lambda true: [c.judge("p50", run(1), run(true), run(1), 5)["verdict"] for _ in range(400)]
same, ten, thirty = said(1), said(1.10), said(1.30)
assert same.count("slower") <= 12, "false alarms: %d of 400" % same.count("slower")
assert ten.count("no worse than 5%") <= 12, "a 10%% slowdown passed %d of 400 times" % ten.count("no worse than 5%")
assert thirty.count("slower") >= 380, thirty.count("slower")
assert c.judge("p50", [1, 9, 1, 9, 1, 9, 1], [5] * 7, [9, 1, 9, 1, 9, 1, 9], 5)["verdict"] == "cannot tell"
assert c.judge("startup", [20] * 7, [30] * 7, [20] * 7, 5)["verdict"] == "no worse than 50 ms"
assert c.judge_failed([0], [0], [0], 9)["state"] == "good" and c.judge_failed([0], [3], [0], 9)["state"] == "bad"
assert c.judge_failed([5], [5], [5], 9)["verdict"] == "cannot tell", "failing on both sides is no pass"
assert c.printed("err_rate .5 %\nparse 4 ms\nleft 3. mb") == {"err_rate": 0.5, "parse": 4.0, "left": 3.0}
quick = {s: {i: v + i for i in range(6)} for s, v in (("old", 300), ("new", 20), ("same", 301))}
for fails, want in ((1, "cannot tell: the new code fails"), (0, "faster")):
    got = {r["kind"]: r["verdict"] for r in c.rows_of({("x", "wall"): quick, ("x", "failed"): {s: {i: fails * (s == "new") for i in range(6)} for s in quick}}, {}, None, 5)[0]}
    assert got["wall"] == want, got  # a crash is quick
assert c.perf_count("29817,,instructions:u,100,100.00,,\n") == 29817 and c.perf_count("<not supported>,,instructions:u,0,,,\n") is None

APP = """import os, sqlite3
from http.server import BaseHTTPRequestHandler, HTTPServer
from lib.price import total
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def do_GET(s):
        if s.path == "/cart":
            body = b"%d" % total()
        elif s.path == "/":
            body = b"up"
        else:
            return s.send_error(404)
        s.send_response(200); s.send_header("Content-Length", str(len(body))); s.end_headers(); s.wfile.write(body)
    def log_message(s, *a): pass
HTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()
"""
PRICE = "def total():\n    return sum(i * i for i in range(%d))\n"

with tempfile.TemporaryDirectory() as repo:
    repo = os.path.realpath(repo)
    state = repo + "/.ultimate-testing/"
    env = {k: v for k, v in os.environ.items() if k not in ("UT_ROOT", "UT_RUN", "UT_LOCKED")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    def ut(*a, code=0):
        p = subprocess.run([sys.executable, UT, *a], capture_output=True, text=True, cwd=repo, env=env)
        assert p.returncode in (code if isinstance(code, tuple) else (code,)), (a, p.returncode, p.stdout, p.stderr)
        return p.stdout + p.stderr

    def write(name, text):
        os.makedirs(os.path.dirname(os.path.join(repo, name)), exist_ok=True)
        with open(os.path.join(repo, name), "w") as f:
            f.write(text)

    def rows():
        with open(state + "current") as f:
            return {r["name"]: r for r in json.load(open(state + "runs/" + f.read() + "/compare.json"))["rows"]}
    g = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *a], cwd=repo, check=True, capture_output=True, text=True).stdout
    g("init", "-q")
    write("app.py", APP), write("lib/__init__.py", ""), write("lib/price.py", PRICE % 10000), write("lib/far.py", "from . import price\n")
    write("web.py", "from lib import far\n@app.get('/total')\ndef t(): return db.execute('select * from orders where id=1')\n")
    write("job.py", "SQL = 'update orders set paid=1'\n"), write("alone.py", "x = 1\n"), write("main.go", "package main\n")
    g("add", "-A"), g("commit", "-qm", "init")
    ut("init", "--feature", "demo")
    write(".ultimate-testing/flows.json", json.dumps({"flows": [{"id": "pay", "name": "Pay", "priority": "P0", "files": ["app.py"]}]}))
    start = ["--start", sys.executable + " app.py", "--rounds", "5"]

    # planted: twice the work, not committed
    write("lib/price.py", PRICE % 20000)
    before = g("status", "--porcelain")
    out = ut("compare", "--base", "HEAD", *start, "--url", "/cart", "--seconds", "1.2", code=1)
    r = rows()
    assert r["GET /cart.p50"]["verdict"] == "slower" and 50 < r["GET /cart.p50"]["change_pct"] < 150, out
    assert r["GET /cart.failed"]["verdict"] == "none failed" and "WORSE" in out and "waiting on a database" in out
    if c.MAC:
        assert r["GET /cart.instructions"]["verdict"] == "slower", out
    # healthy: the same code. Times may be unclear on a busy computer, but nothing steady may look worse
    write("lib/price.py", PRICE % 10000)
    out = ut("compare", "--base", "HEAD", *start, "--url", "/cart", "--seconds", "1.2", code=(0, 1, 3) if not c.MAC else (0, 3))
    r = rows()
    assert "same code" in out and r["GET /cart.bytes"]["state"] == "good" and len([k for k in r if k == "GET /cart.p50"]) == 1, out
    if c.MAC:
        assert r["GET /cart.instructions"]["verdict"] == "no worse than 5%", out
    with open(state + "runs/" + open(state + "current").read() + "/metrics.jsonl") as f:
        assert sum('"GET /cart.p50"' in l for l in f) == 2, "a second compare replaces the first"
    # a broken route in the new code, and one broken on both sides
    write("app.py", APP.replace('"/cart"', '"/basket"'))
    ut("compare", "--base", "HEAD", *start, "--url", "/cart", "--seconds", "0.3", code=1)
    assert rows()["GET /cart.failed"]["verdict"] == "more failures"
    assert "both sides" in ut("compare", "--base", "HEAD", *start, "--url", "/nothere", code=2)
    write("app.py", APP)

    # a plain command
    write("lib/price.py", PRICE % 4000000)
    cmd = ["compare", "--base", "HEAD", "--rounds", "5", "--name", "sum", "--run", sys.executable + " -c 'from lib.price import total; total()'"]
    ut(*cmd, code=1)
    assert rows()["sum.wall"]["verdict"] == "slower"
    write("lib/price.py", PRICE % 10000)

    # packages that lead back to the user's folder would run the new code on the old side
    write(".git/info/exclude", ".ultimate-testing/\n.venv/\n"), write(".venv/lib/python3/site-packages/me.pth", repo + "\n")
    assert "leads back" in ut(*cmd, code=2)
    os.remove(repo + "/.venv/lib/python3/site-packages/me.pth")
    assert not c.points_home(repo + "/.venv")

    # stopped half way: no copies and no apps left
    p = subprocess.Popen([sys.executable, UT, "compare", "--base", "HEAD", *start, "--url", "/cart"], cwd=repo, env=env, stdout=subprocess.PIPE, text=True)
    p.stdout.readline(), p.stdout.readline()
    p.send_signal(signal.SIGTERM), p.wait(20), p.stdout.close()
    time.sleep(0.2)
    assert g("worktree", "list").count("\n") == 1 and not os.path.exists(state + "worktrees/" + open(state + "current").read())
    with open(state + "runs/" + open(state + "current").read() + "/procs.jsonl") as f:
        assert not [x for x in map(json.loads, f) if subprocess.run(["pgrep", "-g", str(x["pid"])], capture_output=True).stdout]
    assert g("status", "--porcelain") == before.replace(" M lib/price.py\n", ""), "the user's files must not change"

    out = ut("cost", "--probe", "python", *start, "--url", "/cart", "--seconds", "0.5")
    assert "with probe" in out, out

    out = ut("neighbours", "lib/price.py")
    assert "1  app.py" in out and "1  lib/far.py" in out and "2  web.py" in out and "alone.py" not in out, out
    assert "P0 pay" in out and '--url "/total"' in out, out
    assert "job.py" in ut("neighbours", "web.py"), "shares a table"
    write("zz_many.py", "import lib.price\n" + "".join('@app.get("/r%d")\ndef r%d(): pass\n' % (i, i) for i in range(6)) + 'def old(path):\n    return path.startswith("/r7/")\n')
    out = ut("neighbours", "lib/price.py")
    assert "/r7/" in out and "more routes are listed above" in out, out  # a prefix route is a route, and five picked by name are not the five that matter
    os.remove(repo + "/zz_many.py")
    assert "go list" in ut("neighbours", "main.go", code=3)
print("ok")
