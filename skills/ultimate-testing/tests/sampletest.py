#!/usr/bin/env python3
"""Checks ut watch, leak, limits and startup on small servers it starts itself. No network, no k6. Run: python3 tests/sampletest.py"""
import concurrent.futures, contextlib, io, json, os, random, subprocess, sys, tempfile, time, types, urllib.error

os.environ.setdefault("UT_TELEMETRY", "off")

HERE = os.path.dirname(os.path.abspath(__file__))
UT = os.environ.get("UT_PY") or os.path.join(HERE, "..", "scripts", "ut.py")
sys.dont_write_bytecode = True
tmp = tempfile.TemporaryDirectory()
repo = os.environ["UT_ROOT"] = os.path.realpath(tmp.name)
os.environ.pop("UT_RUN", None)
os.environ["UT_EVERY_MS"] = "100"  # more samples, so the runs can be short
sys.path.insert(0, os.path.dirname(os.path.abspath(UT)))
import sample as s, ut as u  # noqa: E402

rnd = random.Random(7)
noise = lambda: rnd.uniform(-1, 1)

# growth: a slow climb on a large heap counts, a full cache and noise do not
assert s.growth([(i, 110 + i * 0.09 + noise() * 0.3) for i in range(60)], 0.5)["verdict"] == "growing"
assert s.growth([(i, min(40, 10 + i * 1.5)) for i in range(60)], 5)["verdict"] == "stable"
assert s.growth([(i, 50 + noise() * 5) for i in range(60)], 5)["verdict"] == "stable"
assert s.growth([(i, 30 + 2 * (min(i, 44) // 4)) for i in range(60)], 8)["verdict"] == "levelled off"  # rose 12 in steps, then rested: never "stable"
assert s.growth([(i, 1) for i in range(5)], 5)["verdict"] == "too few samples"
up = s.growth([(i, 10 + i) for i in range(60)], 5)
assert abs(up["per_minute"] - 60) < 0.1, up

# leak verdicts, in bytes per request
series = lambda f: [(i * 50, 100 * s.MB + f(i * 50) + noise() * 40000) for i in range(100)]
assert s.judge(series(lambda n: 1000 * n), 100)["verdict"] == "leak"
assert s.judge(series(lambda n: 0), 100)["verdict"] == "no leak"
assert s.judge(series(lambda n: 1000 * min(n, 1500)), 100)["verdict"] == "no leak"
assert s.judge(series(lambda n: 1000 * min(n, 4000)), 100)["verdict"] == "levelled off"

# recovery: normal again 2 s after the drop, never, or only in the last second
ok, bad = {"n": 50, "failed": 0, "p95": 5}, {"n": 50, "failed": 0, "p95": 900}
assert s.recovery([ok, bad, bad, bad, bad] + [ok] * 6, 3, 60, 50) == 2
assert s.recovery([ok, bad, bad] + [bad] * 8, 3, 60, 50) is None
assert s.recovery([ok, bad, bad] + [bad] * 8 + [ok], 3, 60, 50) is None
assert s.recovery([ok, bad, bad] + [dict(ok, failed=9)] * 8, 3, 60, 50) is None

# Linux, from a made-up /proc: shared memory counted by share, sockets told from files, limits found one group up
fake = repo + "/linux/"


def put(path, text):
    os.makedirs(os.path.dirname(fake + path), exist_ok=True)
    open(fake + path, "w").write(text)


stat = "%d (odd) name) S %d 0 0 0 0 0 0 0 0 0 200 100 0 0 20 0 %d 0 0 0 2560 0"
for pid, up_, threads in ((10, 1, 3), (11, 10, 2), (12, 11, 1), (99, 1, 1)):
    put("proc/%d/stat" % pid, stat % (pid, up_, threads))
    put("proc/%d/smaps_rollup" % pid, "x\nRss: 90000 kB\nPss:   2048 kB\nPss_Anon: 1 kB\n")
    os.makedirs(fake + "proc/%d/fd" % pid)
    for n, to in enumerate(("/a", "/b", "socket:[5]")):
        os.symlink(to, fake + "proc/%d/fd/%d" % (pid, n))
put("proc/10/cgroup", "0::/app/web\n")
put("sys/fs/cgroup/app/web/memory.max", "max\n")
put("sys/fs/cgroup/app/memory.max", "104857600\n"), put("sys/fs/cgroup/app/memory.events", "low 0\nhigh 0\nmax 7\noom 1\noom_kill 1\n")
put("sys/fs/cgroup/app/cpu.max", "50000 100000\n"), put("sys/fs/cgroup/app/cpu.stat", "usage_usec 9\nthrottled_usec 2500\n")
box = s.Linux(fake)
all_ = s.total(box, 10)
assert (all_["mem"], all_["kind"], all_["threads"], all_["files"], all_["sockets"]) == (6.0, "PSS", 6, 6, 3), all_
assert box.cgroup(10) == {"memory_limit_mb": 100.0, "oom_kills": 1, "hit_limit": 7, "cpu_limit": 0.5, "throttled_ms": 2.5}, box.cgroup(10)
os.remove(fake + "proc/12/smaps_rollup")
assert s.total(box, 10)["kind"] == "RSS", "a fallback must be labelled"

SERVER = '''
import sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
mode, port, keep = sys.argv[1], int(sys.argv[2]), []
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def do_GET(self):
        if mode == "leak": keep.append(bytearray(3000))
        if mode == "files": keep.append(open(__file__))
        if mode == "slow" and not keep: keep.append(time.sleep(0.4))
        self.send_response(500 if mode == "broken" else 200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass
if mode == "slow": time.sleep(0.5)
class S(ThreadingHTTPServer):
    daemon_threads = True
S(("127.0.0.1", port), H).serve_forever()
'''
open(repo + "/server.py", "w").write(SERVER)


def ut(*a, code=0):
    p = subprocess.run([sys.executable, UT, *map(str, a)], capture_output=True, text=True, cwd=repo)
    assert p.returncode == code, (a, p.returncode, p.stdout, p.stderr)
    return p.stdout + p.stderr


def free():
    return ut("port").strip()


def serve(name, mode, *extra, wrap=()):
    port = free()
    ut("serve", "--name", name, *extra, "--ready", "http://127.0.0.1:%s/" % port, "--", *wrap, sys.executable, "server.py", mode, port)
    return "http://127.0.0.1:%s/" % port, next(p["pid"] for p in u.lines(os.path.join(u.run_dir(), "procs.jsonl")) if p["name"] == name)


def saved():
    return {m["name"]: m["value"] for m in u.lines(os.path.join(u.run_dir(), "metrics.jsonl"))}


def found(out):
    return json.loads(out[out.index("{"):out.rindex("}") + 1])  # a busy computer adds a line around it


def watch(name, mode):
    url, pid = serve(name, mode, wrap=["sh", "-c", 'eval "$@"; true', "x", "sh", "-c", "'\"$@\"; true'", "x"])  # the server is a grandchild
    load = s.Load(types.SimpleNamespace(url=url, rate=60, seconds=7, method="GET", body=None, headers=None, first=1))
    out = ut("watch", "--pid", pid, "--name", name, "--seconds", 6, "--interval", 0.2, "--requests", 360)
    while load.running():
        time.sleep(0.05)
    return found(out), out


def leak(name, code):
    url, _ = serve(name, name, "--probe", "python", "--measure", "leak")
    return found(ut("leak", url, "--name", name, "--seconds", 10, "--rate", 150, code=code))


try:
    ut("init", "--feature", "sample")
    pool = concurrent.futures.ThreadPoolExecutor(4)  # side by side, to stay under a minute
    files, steady = pool.submit(watch, "wf", "files"), pool.submit(watch, "wo", "steady")
    leaks = [(code, pool.submit(leak, name, code)) for name, code in (("leak", 1), ("steady", 0))]
    r, out = files.result()
    assert r["processes"] >= 3 and r["files"]["verdict"] == "growing" and "files keep growing" in out, out
    r, out = steady.result()
    assert r["files"]["verdict"] == r["threads"]["verdict"] == r["memory_mb"]["verdict"] == "stable" and "LOOK" not in out, out
    m = saved()
    assert m["wf.files"] > 200 and m["wo.memory_growth"] == 0 and m["wo.memory_peak"] > 5 and m["wo.cpu_per_request"] > 0, m
    assert "not running" in ut("watch", "--pid", 999999, code=2)

    for code, job in leaks:
        r = job.result()
        assert r["verdict"] == ("leak" if code else "no leak") and (not code or 2900 < r["bytes_per_request"] < 3400), r
    url, _ = serve("plain", "broken")
    assert "--measure leak" in ut("leak", url, "--name", "plain", code=2)
    assert "requests failed" in ut("leak", url, "--name", "plain", "--live", "echo 5", "--seconds", 1, code=2), "errors must not pass as no leak"
    assert "not local" in ut("leak", "http://example.com/", "--name", "x", code=2)
    assert "backslash" in ut("leak", "http://example.com\\@localhost/", "--name", "x", code=2), "a browser would open example.com"
    open(repo + "/s.txt", "w").write("requests bytes\n" + "\n".join("%d %d" % p for p in series(lambda n: 700 * n)))
    assert found(ut("leak", "--name", "go", "--series", "s.txt", code=1))["verdict"] == "leak"

    open(repo + "/s.txt", "w").write("1 5\n2 5\n")
    assert "too few samples" in ut("leak", "--name", "go", "--series", "s.txt", code=2), "no proof must not pass"

    port = free()
    ut("startup", "--name", "st", "--times", 2, "--ready", "http://127.0.0.1:%s/" % port, "--", sys.executable, "server.py", "slow", port)
    m = saved()
    assert 0.5 < m["st.start_port"] and m["st.start_answer"] - m["st.start_port"] > 0.35, m
    assert "ended with an error" in ut("startup", "--name", "no", "--", "false", code=2)
    assert "already listens" in ut("startup", "--name", "st", "--ready", url, "--", "true", code=2), "must not time someone else's server"

    # a load test that fails must not save old numbers, or zero failures
    u.wjson(os.path.join(u.run_dir(), "raw", "load-old.json"), {"samples": 9, "latency_ms": {"p50": 123.0}, "failed": 0})
    ut("load", "--name", "old", "--rate", 0, "--seconds", 1, url, code=104)
    assert "nothing was measured" in ut("load", "--name", "none", "--rate", 5, "--seconds", 1, "--headers", "notjson", url, code=2)
    assert not [k for k in saved() if k.startswith(("old.", "none."))], saved()
    assert "not local" in ut("load", "--name", "far", "http://example.com/", code=2), "refused before any request"
    import http.server, threading
    asked = []

    class Two(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            self.send_response(200 if self.path == "/landed" else 302)
            self.send_header("Location", "/landed"), self.end_headers()
        do_HEAD, log_message = do_GET, lambda *_: None
    srv = http.server.HTTPServer(("127.0.0.1", 0), Two)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with contextlib.suppress(urllib.error.HTTPError):
        s.ask("http://127.0.0.1:%d/go" % srv.server_port, timeout=5).close()
    srv.shutdown()
    assert asked == ["/go"], "the first look must not follow a redirect to another host: %s" % asked
    assert "redirects: 0" in open(os.path.join(u.HERE, "load.k6.js")).read(), "a redirect must not move the load to another host"
    out = ut("load", "--name", "allbad", "--rate", 20, "--seconds", 1, url, code=1)  # every answer is a 500
    assert "requests failed and their times are counted" in out and "no latency was saved" in out and saved()["allbad.failed"] > 0, out
    assert not [k for k in saved() if k.startswith("allbad.p")], "the time of a failed answer must not be saved as the route's latency"

    # the search for the limit, against a pretend server that gives way above 330 a second
    def k6(d, a, label, **e):
        if "STAGES" in e:
            return {"not_sent": 0, "per_second": [ok] * 5 + [bad] * 10 + [bad] * 3 + [ok if heals else bad] * 17}
        return {"latency_ms": {"p95": 5 if e["RATE"] <= 330 else 900}, "failed": 0, "not_sent": 0, "samples": 1000}
    s.k6, s.time = k6, types.SimpleNamespace(sleep=lambda t: None)
    a = types.SimpleNamespace(url="http://localhost/", allow_host=None, name="lim", start=50, step=5, most=5000, hold=10, first=1)
    real_load, s.u.LOAD = os.getloadavg, 0
    for heals, load in ((True, 0), (False, 0), (False, 999)):  # 999: other programs took the CPU, so a slow server proves nothing
        os.getloadavg, text = (lambda: (load, 0, 0)), io.StringIO()
        with contextlib.redirect_stdout(text), contextlib.suppress(SystemExit):
            s.cmd_limits(a)
        want = "Recovered: normal again 3 s" if heals else "CANNOT TELL" if load else "DID NOT RECOVER"
        assert "Limit: about 300" in text.getvalue() and want in text.getvalue(), text.getvalue()
        assert ("Not saved" in text.getvalue()) == bool(load), "a limit found on a busy computer is too low to keep"
    os.getloadavg = real_load
    print("ok")
finally:
    s.time = time
    u.stop_procs(u.run_dir())
    tmp.cleanup()
