"""Backend and memory, any language: watch a process tree, prove a leak, find the load limit, time the start."""
import contextlib
import ctypes
import fcntl
import glob
import http.client
import json
import math
import os
import random
import re
import signal
import socket
import statistics
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import ut as u

MB = 1048576


# ---------- is it growing?

def theil_sen(pts):
    s = [(b[1] - a[1]) / (b[0] - a[0]) for i, a in enumerate(pts) for b in pts[i + 1:] if b[0] != a[0]]
    return statistics.median(s) if s else 0.0


def fit(points, drop=0.3):
    """Slope of (x, value) after warm-up, its 95% range, and the slope of the second half. None with too few points."""
    s = sorted(points)[int(len(points) * drop):]
    if len(s) < 12 or s[0][0] == s[-1][0]:
        return None
    k = math.ceil(len(s) / 30)  # medians of small groups: one odd sample or a GC sawtooth cannot steer the line
    b = [(statistics.mean(x for x, _ in g), statistics.median(y for _, y in g)) for g in (s[i:i + k] for i in range(0, len(s), k))]
    rnd = random.Random(1)  # same data, same verdict
    tries = sorted(theil_sen(rnd.choices(b, k=len(b))) for _ in range(300))
    end = b[len(b) // 2:]
    last = b[-max(4, len(b) // 3):]
    lates = sorted(theil_sen(rnd.choices(last, k=len(last))) for _ in range(300))
    return {"slope": theil_sen(b), "low": tries[7], "high": tries[292], "late": theil_sen(end), "late_high": lates[292],
            "from": b[0][1], "to": b[-1][1], "span": s[-1][0] - s[0][0], "n": len(s)}


def climbing(f):
    return f["low"] > 0 and f["late"] > f["slope"] / 3  # a cache that has filled up goes flat in the second half


def growth(samples, floor):
    """Verdict on (seconds, value): growing needs a certain climb of more than `floor` that has not levelled off."""
    f = fit(samples)
    if not f:
        return {"verdict": "too few samples", "n": len(samples) - int(len(samples) * 0.3)}
    rise = f["slope"] * f["span"]
    flat = not climbing(f) or rise * 10 <= floor
    stopped = "levelled off" if f["low"] > 0 and rise > floor else "stable"  # a heap that grows in steps also rests between two steps
    return {"verdict": stopped if flat else "growing" if rise > floor else "unclear",
            "from": round(f["from"], 3), "to": round(f["to"], 3), "per_minute": round(f["slope"] * 60, 3), "n": f["n"]}


# ---------- what a process uses, read from the system without starting other programs

class Mac:
    """libproc, part of macOS. "footprint" is what Activity Monitor shows; resident memory falls when macOS compresses it."""

    def __init__(self):
        self.c = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        t = (ctypes.c_uint32 * 2)()
        ctypes.CDLL("/usr/lib/libSystem.B.dylib").mach_timebase_info(t)
        self.tick = t[0] / t[1] / 1e9

    def children(self, pid):
        buf = (ctypes.c_int * 4096)()
        n = self.c.proc_listchildpids(pid, buf, ctypes.sizeof(buf))
        return [p for p in buf[:max(0, n)] if p]

    def info(self, pid, flavor, size):
        buf = ctypes.create_string_buffer(size)
        n = self.c.proc_pidinfo(pid, flavor, ctypes.c_uint64(0), buf, size)
        return buf.raw[:max(0, n)]

    def read(self, pid):
        buf = ctypes.create_string_buffer(1024)
        if self.c.proc_pid_rusage(pid, 4, buf):
            return None
        v = struct.unpack_from("<30Q", buf.raw, 16)  # struct rusage_info_v4 in sys/resource.h, after its uuid
        r = {"mem": v[7] / MB, "kind": "footprint", "peak": v[28] / MB, "cpu": (v[0] + v[1]) * self.tick, "disk": (v[16] + v[17]) / MB}
        task = self.info(pid, 4, 96)
        if len(task) == 96:
            r["threads"] = struct.unpack_from("<i", task, 48 + 9 * 4)[0]
        size = 8192
        while True:  # the call fills the buffer it gets, so a full one means there may be more
            fds = self.info(pid, 1, size)
            if len(fds) < size:
                break
            size *= 4
        kinds = [k for _, k in struct.iter_unpack("<iI", fds)]
        r["sockets"], r["files"] = kinds.count(2), len(kinds) - kinds.count(2)
        return r


class Linux:
    """/proc and cgroup v2. PSS shares common pages between processes, so a sum over workers is right."""

    def __init__(self, root="/"):
        self.root = root
        self.tick = 1 / os.sysconf("SC_CLK_TCK")
        self.page = os.sysconf("SC_PAGE_SIZE")

    def text(self, *p):
        try:
            with open(os.path.join(self.root, *p)) as f:
                return f.read()
        except OSError:
            return ""

    def stat(self, pid):
        return self.text("proc", str(pid), "stat").rpartition(")")[2].split()  # the program name may hold spaces and brackets

    def parents(self):
        out = {}
        for p in os.listdir(os.path.join(self.root, "proc")):
            s = self.stat(p) if p.isdigit() else ()
            if s:
                out.setdefault(int(s[1]), []).append(int(p))
        return out

    def read(self, pid):
        s = self.stat(pid)
        if not s or s[0] == "Z":
            return None
        r = {"cpu": (int(s[11]) + int(s[12])) * self.tick, "threads": int(s[17])}
        pss = re.search(r"^Pss:\s+(\d+)", self.text("proc", str(pid), "smaps_rollup"), re.M)
        r["mem"], r["kind"] = (int(pss.group(1)) / 1024, "PSS") if pss else (int(s[21]) * self.page / MB, "RSS")
        io = dict(re.findall(r"^(\w+): (\d+)", self.text("proc", str(pid), "io"), re.M))
        if io:
            r["disk"] = (int(io["read_bytes"]) + int(io["write_bytes"])) / MB
        d = os.path.join(self.root, "proc", str(pid), "fd")
        with contextlib.suppress(OSError):
            r["files"] = r["sockets"] = 0
            for f in os.listdir(d):
                with contextlib.suppress(OSError):
                    r["sockets" if os.readlink(os.path.join(d, f)).startswith("socket:") else "files"] += 1
        return r

    def cgroup(self, pid):
        """Limits and what they did to the app, from the nearest group that has one."""
        m = re.search(r"^0::(/.*)$", self.text("proc", str(pid), "cgroup"), re.M)
        path, out = (m.group(1).strip("/") if m else None), {}
        while path is not None:
            g = lambda f: self.text("sys/fs/cgroup", path, f).strip()
            num = lambda f, k: int(dict(re.findall(r"^(\w+) (\d+)$", g(f), re.M)).get(k, 0))
            if "memory_limit_mb" not in out and g("memory.max").isdigit():
                out.update(memory_limit_mb=round(int(g("memory.max")) / MB, 1), oom_kills=num("memory.events", "oom_kill"), hit_limit=num("memory.events", "max"))
                if g("memory.peak").isdigit():
                    out["memory_peak_mb"] = round(int(g("memory.peak")) / MB, 1)
            cpu = g("cpu.max").split()
            if "cpu_limit" not in out and len(cpu) == 2 and cpu[0] != "max":
                out.update(cpu_limit=round(int(cpu[0]) / int(cpu[1]), 2), throttled_ms=num("cpu.stat", "throttled_usec") / 1000)
            path = os.path.dirname(path) if path else None
        return out


def tree(system, pid):
    """Every process below pid, however deep."""
    kids = system.parents() if isinstance(system, Linux) else None
    out, todo = [], [pid]
    while todo:
        p = todo.pop()
        if p not in out:
            out.append(p)
            todo += kids.get(p, []) if kids is not None else system.children(p)
    return out


def total(system, pid):
    got = {p: r for p in tree(system, pid) for r in [system.read(p)] if r}
    if not got:
        return None
    out = {k: sum(r[k] for r in got.values()) for k in ("mem", "files", "sockets", "threads", "disk") if all(k in r for r in got.values())}
    kinds = {r["kind"] for r in got.values()}
    out.update(cpu={p: r["cpu"] for p, r in got.items()}, kind="RSS" if "RSS" in kinds else kinds.pop(), peak=max(r.get("peak", 0) for r in got.values()))
    return out


def cmd_watch(a):
    """True memory, CPU, files, sockets and threads of a process and all its children, in any language."""
    d = u.run_dir(a)
    system = Mac() if sys.platform == "darwin" else Linux()
    limits = system.cgroup(a.pid) if isinstance(system, Linux) else {}
    rows, cpu, busiest, own = [], 0.0, 0.0, time.process_time()
    began = time.time()
    while time.time() < began + a.seconds:
        now = time.time()
        r = total(system, a.pid)
        if not r:
            break
        if rows:
            used = sum(max(0, v - rows[-1][1]["cpu"].get(p, 0)) for p, v in r["cpu"].items())
            cpu += used
            busiest = max(busiest, used / (now - rows[-1][0]))
        rows.append((now, r))
        time.sleep(a.interval)
    if len(rows) < 2:
        u.die("process %d is not running, or belongs to another user" % a.pid)
    span = rows[-1][0] - rows[0][0]
    of = lambda k: [(t, r[k]) for t, r in rows if k in r]
    mem = growth(of("mem"), 8)
    peak = max([v for _, v in of("mem")] + [r["peak"] for _, r in rows])
    out = {"seconds": round(span, 1), "processes": len(rows[-1][1]["cpu"]), "memory_is": rows[-1][1]["kind"], "memory_mb": mem, "memory_peak_mb": round(peak, 1),
           "cpu_pct_of_one_core": {"average": round(cpu / span * 100, 1), "busiest": round(busiest * 100, 1)}}
    save = lambda k, v, unit: u.save_metric(d, "%s.%s" % (a.name, k), v, unit)
    save("memory_peak", round(peak, 1), "MB")
    save("cpu", out["cpu_pct_of_one_core"]["average"], "%")
    if mem["verdict"] in ("growing", "stable"):
        save("memory_growth", mem["per_minute"] if mem["verdict"] == "growing" else 0, "MB/min")
    if a.requests:
        out["cpu_ms_per_request"] = round(cpu / a.requests * 1000, 3)
        save("cpu_per_request", out["cpu_ms_per_request"], "ms")
    notes = []
    for k in ("files", "sockets", "threads"):
        v = of(k)
        if not v:
            out[k] = "could not read"
            continue
        out[k] = growth(v, 5)
        out[k]["now"] = v[-1][1]
        save(k, v[-1][1], "count")
        if out[k]["verdict"] == "growing":
            notes.append("%s keep growing: %s to %s. Something opens them and never closes them." % (k, v[0][1], v[-1][1]))
    if of("disk"):
        out["disk_mb"] = round(of("disk")[-1][1] - of("disk")[0][1], 1)
    if isinstance(system, Linux):
        end = system.cgroup(a.pid) or limits
        for k in ("oom_kills", "hit_limit", "throttled_ms"):
            if k in end:
                end[k] = round(end[k] - limits.get(k, 0), 1)
        out["container"] = end or "no limit found"
        if end.get("oom_kills"):
            notes.append("the system killed a process for using too much memory")
        if end.get("throttled_ms"):
            save("throttled", end["throttled_ms"], "ms")
            notes.append("the CPU limit stopped the app for %s ms" % end["throttled_ms"])
    if mem["verdict"] == "unclear":
        notes.append("memory climbs by %.1f MB a minute, but this run was too short to be sure. Run it longer" % mem["per_minute"])
    if mem["verdict"] == "growing":
        notes.append("memory is still rising. Runtimes also do this before they clean up, so check with ut leak.")
    if mem["verdict"] == "levelled off":
        notes.append("memory rose from %.1f to %.1f MB and then stopped. A cache that filled does this, and so does a heap that grows in steps. Run it longer, or check with ut leak." % (mem["from"], mem["to"]))
    if rows[-1][0] < began + a.seconds - 2 * a.interval - 1:
        notes.append("the process ended after %.0f seconds" % span)
    out["watching_cost_pct_of_one_core"] = round((time.process_time() - own) / span * 100, 2)
    print(json.dumps(out, indent=2))
    print("\n".join("LOOK: " + n for n in notes))


# ---------- leaks

class Stay(urllib.request.HTTPRedirectHandler):
    """A redirect is an answer. Following it could reach a computer that is not ours."""
    def redirect_request(self, *a):
        return None


ask = urllib.request.build_opener(Stay).open


def check_local(url, allow=None):
    host = urllib.parse.urlsplit(url).hostname or u.die("needs a full URL, such as http://localhost:3000/")
    if "\\" in url:  # programs disagree on which host this names
        u.die("refused: an address must not have a backslash in it")
    if not re.search(r"^(localhost|127\.0\.0\.1|::1)$|\.(localhost|test)$", host) and host != allow:
        u.die("refused: %s is not local. Get the user's OK, then pass --allow-host %s" % (host, host))


class Load:
    """Requests at a fixed rate. Remembers when each one was answered. For memory only: use ut load for times."""

    def __init__(self, a):
        self.a, self.url, self.next, self.lock = a, urllib.parse.urlsplit(a.url), 0, threading.Lock()
        self.done, self.bad, self.began = [], 0, time.time()
        self.all = int(a.rate * a.seconds)
        self.threads = [threading.Thread(target=self.work, daemon=True) for _ in range(16)]
        for t in self.threads:
            t.start()

    def work(self):
        a, c = self.a, None
        head = json.loads(a.headers or "{}")
        path = (self.url.path or "/") + ("?" + self.url.query if self.url.query else "")
        while True:
            with self.lock:
                i, self.next = self.next, self.next + 1
            if i >= self.all:
                return
            time.sleep(max(0, self.began + i / a.rate - time.time()))
            try:
                c = c or (http.client.HTTPSConnection if self.url.scheme == "https" else http.client.HTTPConnection)(self.url.netloc, timeout=30)
                c.request(a.method, path.replace("{n}", str(a.first + i)), a.body and a.body.replace("{n}", str(a.first + i)), head)
                r = c.getresponse()
                r.read()
                ok = r.status < 400
            except (OSError, http.client.HTTPException):
                c, ok = None, False
            with self.lock:
                self.done.append(time.time())
                self.bad += not ok

    def running(self):
        return any(t.is_alive() for t in self.threads)


def probe_series(d, name, lo, hi):
    """Live memory of all probed processes together, as (time, bytes): the heap after a full clean-up plus memory outside it."""
    series = []
    for f in glob.glob(os.path.join(d, "raw", "probe-" + u.slug(name), "*.ndjson")):
        pts, ext = [], 0
        for e in u.lines(f):
            if e["k"] == "mem":
                ext = e.get("ext", 0)
            elif e["k"] == "fgc" and lo <= e["t"] <= hi:
                pts.append((e["t"], (e["heap"] + e.get("ext", ext)) * MB))
        if pts:
            series.append(pts)
    n = min(120, max(map(len, series), default=0) // 2)  # windows wide enough to hold a sample of every worker
    out = []
    for i in range(n):
        a, b = lo + (hi - lo) * i / n, lo + (hi - lo) * (i + 1) / n
        got = [[v for t, v in pts if a <= t < b] for pts in series]
        if all(got):
            out.append(((a + b) / 2, sum(map(statistics.median, got))))
    return out


def java_live(pid):
    env = {k: v for k, v in os.environ.items() if k != "JAVA_TOOL_OPTIONS"}  # else jcmd would take over the app's log file
    p = subprocess.run(["jcmd", str(pid), "GC.class_histogram"], capture_output=True, text=True, env=env)
    m = re.search(r"^Total\s+\d+\s+(\d+)", p.stdout, re.M)
    return int(m.group(1)) if m else u.die("jcmd gave no totals: " + (p.stdout + p.stderr).strip()[-300:])


def live_command(cmd):
    p = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    try:
        return float(p.stdout.split()[-1])
    except (IndexError, ValueError):
        u.die("--live must print the live bytes as its last word. It printed: " + (p.stdout + p.stderr).strip()[-300:])


def read_series(path):
    out = []
    for l in open(path):
        try:
            x, y = map(float, re.split(r"[,\s]+", l.strip())[:2])
            out.append((x, y))
        except ValueError:
            pass  # a header or a blank line
    return out


def judge(pts, floor):
    f = fit(pts, 0.4)
    if not f:
        return {"verdict": "too few samples", "n": len(pts), "say": "Run longer. At least 20 samples are needed."}
    word = ("leak" if climbing(f) and f["low"] > floor else "no leak" if f["high"] <= floor
            else "levelled off" if f["low"] > 0 and not climbing(f) and f["late_high"] < f["slope"] / 2 else "unclear")
    say = {"leak": "Every request leaves memory behind. A cache that is still filling looks the same: run twice as long, and name the line that keeps it.",
           "no leak": "Anything under %g bytes per request is not reported." % floor,
           "levelled off": "Memory rose and then stopped, as a filling cache does.",
           "unclear": "Run twice as long."}[word]
    return {"verdict": word, "bytes_per_request": round(f["slope"]), "range_95": [round(f["low"]), round(f["high"])],
            "live_mb": [round(f["from"] / MB, 2), round(f["to"] / MB, 2)], "requests": round(f["span"]), "n": f["n"], "say": say}


def cmd_leak(a):
    """Send the same request many times and tell whether each one leaves memory behind."""
    d = u.run_dir(a)
    if a.series:
        pts, sent = read_series(a.series), None
    else:
        check_local(a.url or u.die("needs a URL, or --series FILE"), a.allow_host)
        ask = (lambda: java_live(a.java)) if a.java else (lambda: live_command(a.live)) if a.live else None
        if not ask and not glob.glob(os.path.join(d, "raw", "probe-" + u.slug(a.name), "*.ndjson")):
            u.die("no probe output for %s. Start it with: ut serve --name %s --probe node|python --measure leak. Other languages: --java PID, --live COMMAND or --series FILE" % (a.name, a.name))
        load, own = Load(a), []
        while load.running():
            t = time.time()
            if ask:
                own.append((t, ask()))
            time.sleep(max(0.05, t + a.seconds / 40 - time.time()) if ask else 0.2)
        if load.bad > load.all * 0.01:
            u.die("%d of %d requests failed, so this says nothing about memory. Fix the request first." % (load.bad, load.all))
        time.sleep(1)  # the probe writes its last lines
        done = sorted(load.done)
        series = own if ask else probe_series(d, a.name, done[0], done[-1])
        if not series and not ask:
            u.die("the server was not started with --measure leak")
        i, pts, sent = 0, [], len(done)
        for t, v in series:
            while i < len(done) and done[i] <= t:
                i += 1
            pts.append((i, v))
    own_floor, a.floor = a.floor is not None, 100 if a.floor is None else a.floor
    r = judge(pts, a.floor)
    if r["verdict"] == "no leak" and r["range_95"][0] >= 1:
        r["say"] = "About %d bytes stay after every request. A server that restarts often never notices. A device or a program that runs for months does: divide its free memory by this." % r["bytes_per_request"]
        if a.series and not own_floor:
            r["verdict"] = "small leak"
    if sent:
        r["sent"] = sent
    print(json.dumps(r, indent=2))
    if "bytes_per_request" in r:
        u.save_metric(d, a.name + ".leak_per_request", max(0, r["bytes_per_request"]), "bytes", state="bad" if r["verdict"] in ("leak", "small leak") else None)
        u.save_metric(d, a.name + ".live_memory", r["live_mb"][1], "MB")
    sys.exit({"leak": 1, "small leak": 1, "no leak": 0, "levelled off": 0}.get(r["verdict"], 2))  # 2: this proved nothing


# ---------- the limit

@contextlib.contextmanager
def alone():
    """Keeps other logged commands from running at the same time, as ut exec --exclusive does."""
    with open(os.path.join(u.HOME, "bench.lock"), "a") as f:
        if not os.environ.get("UT_LOCKED"):
            fcntl.flock(f, fcntl.LOCK_EX)
        yield


def k6(d, a, label, **settings):
    out = os.path.join(d, "raw", "limits-" + u.slug(a.name), label + ".json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with contextlib.suppress(OSError):
        os.remove(out)
    env = dict({"URL": a.url, "METHOD": a.method, "OUT": out, "FROM": a.first}, **settings)
    env.update({k: v for k, v in (("BODY", a.body), ("HEADERS", a.headers), ("ALLOW_HOST", a.allow_host)) if v})
    cmd = u.tool_path("k6") + ["run", "-q"] + [x for k, v in env.items() for x in ("-e", "%s=%s" % (k, v))] + [os.path.join(u.HERE, "load.k6.js")]
    p = subprocess.run(cmd, capture_output=True, text=True, env=dict(os.environ, K6_NO_USAGE_REPORT="true"))
    r = u.rjson(out) or u.die("k6 failed: " + (p.stderr or p.stdout)[-600:])
    a.first += r["samples"] + r["not_sent"] + settings["RATE"] * 2 + 20  # the next step goes on with new numbers
    return r


def recovery(seconds, drop, slow, want):
    """Seconds after the load drops until every later second is normal again. None if it never is."""
    good = lambda s: s["n"] >= want * 0.5 and s["failed"] <= s["n"] * 0.01 and s["p95"] <= slow
    back = None
    for i, s in enumerate(seconds[drop:]):
        if good(s):
            back = i if back is None else back
        else:
            back = None
    return back if back is not None and back <= len(seconds) - drop - 3 else None  # one good second at the very end proves nothing


def cmd_limits(a):
    """Raise the load until the server gives way, hold it there, drop back, and time the recovery."""
    check_local(a.url, a.allow_host)
    d = u.run_dir(a)

    def step(rate):
        p95, why = once(rate)
        if why:
            time.sleep(3)  # lets the queue empty, and tells a true limit from another program's burst
            p95, why = once(rate)
        return p95, why

    def once(rate):
        r = k6(d, a, "at-%d" % rate, RATE=rate, SECONDS=a.step)
        p95 = r["latency_ms"]["p95"]
        if not isinstance(p95, (int, float)):
            u.die("p95 needs 200 answers per step. Raise --start or --step.")
        if r.get("redirects"):
            u.die("%s answers with a redirect, so the limit found would be the redirect's. Give the address it points to." % a.url)
        n = r["samples"] + r["not_sent"]
        why = ("requests failed" if r["failed"] > n * 0.01 else "p95 went over %.0f ms" % slow if slow and p95 > slow
               else "requests waited so long that new ones could not be sent" if r["not_sent"] > n * 0.01 else None)
        print("%6d per second: p95 %.1f ms, %d failed, %d not sent%s" % (rate, p95, r["failed"], r["not_sent"], "  <- " + why if why else ""), flush=True)
        return p95, why
    if u.crowded():
        print("This computer is busy with other programs, so the limit will look lower than it is.")
    with alone():
        slow = None
        base, why = step(a.start)
        if why:
            u.die("requests already fail at %d per second. If one request alone fails too, fix the route first. If not, lower --start." % a.start if why == "requests failed" else "already too much at %d per second. Lower --start." % a.start)
        slow = max(2 * base, base + 50)  # doubling from 1 to 2 ms is noise
        good, bad = a.start, None
        while bad is None and good < a.most:
            rate = min(good * 2, a.most)
            _, why = step(rate)
            good, bad = (good, rate) if why else (rate, None)
        if bad is None:
            print("No limit found up to %d per second. Raise --most to go on." % a.most)
            return
        for _ in range(2):  # narrows it to a quarter of the last jump
            time.sleep(3)  # let the queue from the bad step empty
            rate = (good + bad) // 2
            _, why = step(rate)
            good, bad = (good, rate) if why else (rate, bad)
        print("Limit: about %d per second, with k6 on the same computer. Gave way at %d." % (good, bad))
        if u.crowded():
            print("Not saved: other programs kept this computer busy, so the true limit is higher.")
        else:
            u.save_metric(d, a.name + ".limit", good, "count", "higher")
        time.sleep(3)
        before, back, over = 5, 20, round(bad * 1.5)
        stages = [{"target": a.start, "duration": "%ds" % before}, {"target": over, "duration": "0s"}, {"target": over, "duration": "%ds" % a.hold},
                  {"target": a.start, "duration": "0s"}, {"target": a.start, "duration": "%ds" % back}]
        r = k6(d, a, "overload", RATE=a.start, STAGES=json.dumps(stages), PER_SECOND=before + a.hold + back)
    sec = r.get("per_second")
    if not sec:
        u.die("recovery not measured: load.k6.js gave no numbers per second")
    held = sec[before:before + a.hold]
    n, bad_ones = sum(s["n"] for s in held), sum(s["failed"] for s in held)
    print("Overload, %d per second for %d s: %d answered, %d of them failed, worst p95 %.0f ms, %d not sent." % (
        over, a.hold, n, bad_ones, max((s["p95"] for s in held if s["n"]), default=0), r["not_sent"]))
    s = recovery(sec, before + a.hold, slow, a.start)
    if s is None and u.crowded():  # a server that gets no CPU looks the same as one that stays broken
        print("CANNOT TELL if it recovered: other programs kept this computer busy during the test. Measure again when it is quiet.")
        sys.exit(3)
    if s is None:
        u.save_metric(d, a.name + ".recovery", back, "s", state="bad")
        print("DID NOT RECOVER: %d s after the load dropped, the server was still slow or failing. This is a finding." % back)
        sys.exit(1)
    print("Recovered: normal again %d s after the load dropped." % s)
    u.save_metric(d, a.name + ".recovery", s, "s")


# ---------- start-up

def port_open(url):
    p = urllib.parse.urlsplit(url)
    try:
        socket.create_connection((p.hostname, p.port or (443 if p.scheme == "https" else 80)), timeout=1).close()
        return True
    except OSError:
        return False


def wait_ready(url, proc, began, timeout):
    """(seconds to an open port, seconds to the first answer, its status), or None if the program ended or time ran out."""
    opened = None
    while time.monotonic() < began + timeout and proc.poll() is None:
        if opened is None and port_open(url):
            opened = time.monotonic() - began
        if opened is not None:
            try:
                with ask(url, timeout=max(1, began + timeout - time.monotonic())) as r:
                    r.read(1)
                    return opened, time.monotonic() - began, r.status
            except urllib.error.HTTPError as e:
                return opened, time.monotonic() - began, e.code
            except (OSError, http.client.HTTPException):
                pass
        time.sleep(0.01)
    return None


def cmd_startup(a):
    """Start a server several times and time the open port and the first answer. Without --ready: time a command until it ends."""
    if not a.cmd:
        u.die("usage: ut startup --name N [--ready URL] -- START COMMAND")
    d, got = u.run_dir(a), []
    if a.ready:
        check_local(a.ready)
    with alone():
        for i in range(a.times):
            if a.ready and port_open(a.ready):
                u.die("something already listens there, so the time would be wrong. Stop it first.")
            log = os.path.join(d, "logs", u.slug(a.name) + "-startup.log")
            with open(log, "wb") as f:
                began = time.monotonic()
                p = subprocess.Popen(a.cmd, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, cwd=a.cwd, env=u.base_env(d), start_new_session=True)
            try:
                if a.ready:
                    r = wait_ready(a.ready, p, began, a.timeout)
                    if r and r[2] >= 500:
                        u.die("the first answer was an error, status %d" % r[2])
                else:
                    r = (time.monotonic() - began,) if p.wait(a.timeout) == 0 else None
            except subprocess.TimeoutExpired:
                r = None
            finally:
                for s in (signal.SIGTERM, signal.SIGKILL):
                    with contextlib.suppress(OSError):
                        os.killpg(p.pid, s)
                    with contextlib.suppress(subprocess.TimeoutExpired):
                        p.wait(5)
                        break
                end = time.monotonic() + 5
                while a.ready and port_open(a.ready) and time.monotonic() < end:
                    time.sleep(0.05)
            if not r:
                u.die("no answer in time, or the program ended with an error (exit %s):\n" % p.returncode + open(log, errors="replace").read()[-800:])
            got.append(r)
            print("run %d: %s" % (i + 1, "port open %.2f s, first answer %.2f s" % r[:2] if a.ready else "%.2f s" % r[0]), flush=True)
    for i, k in enumerate(("start_port", "start_answer") if a.ready else ("run_time",)):
        v = round(statistics.median(r[i] for r in got), 3)
        u.save_metric(d, "%s.%s" % (a.name, k), v, "s")
        print("%s: %.2f s, the middle of %d" % (k, v, len(got)))


def register(add):
    sends = (("--method", {"default": "GET"}), ("--body", {"help": "{n} here or in the address becomes a new number in each request, for things that work only once"}), ("--from", {"dest": "first", "type": int, "default": 1, "help": "first number for {n}"}), ("--headers", {"help": "JSON"}), ("--allow-host", {"help": "only after the user said yes to this host"}))
    add("watch", cmd_watch, ("--pid", {"type": int, "required": True}), ("--name", {"default": "process"}), ("--seconds", {"type": float, "default": 30}),
        ("--interval", {"type": float, "default": 0.5}), ("--requests", {"type": int, "help": "requests sent meanwhile, for CPU per request"}))
    add("leak", cmd_leak, ("url", {"nargs": "?"}), ("--name", {"required": True}), ("--rate", {"type": int, "default": 100}), ("--seconds", {"type": int, "default": 60}),
        ("--java", {"type": int, "help": "PID of a Java app"}), ("--live", {"help": "command that prints live bytes after a full clean-up"}),
        ("--series", {"help": "file with 'requests live_bytes' per line"}), ("--floor", {"type": float, "help": "bytes per request that count as nothing. Default 100"}), *sends)
    add("limits", cmd_limits, ("url", {}), ("--name", {"required": True}), ("--start", {"type": int, "default": 50}), ("--most", {"type": int, "default": 5000}),
        ("--step", {"type": int, "default": 5, "help": "seconds per step"}), ("--hold", {"type": int, "default": 10}), *sends)
    add("startup", cmd_startup, ("--name", {"required": True}), ("--ready", {}), ("--times", {"type": int, "default": 3}), ("--cwd", {}),
        ("--timeout", {"type": float, "default": 60}), ("cmd", {"nargs": "..."}))
