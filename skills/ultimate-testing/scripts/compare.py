"""Old code against new code on the same machine at the same time, who relies on a changed file, and what our probe costs."""
import ast
import contextlib
import ctypes
import fcntl
import http.client
import io
import itertools
import json
import math
import os
import random
import re
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace

import ut as u

MAC = sys.platform == "darwin"
HIGHER = set()  # printed numbers where more is better
SIDES = ("old", "new", "same")  # "same" is the old code once more: the gap between it and "old" is the noise
T95 = {4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262, 10: 2.228, 11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145,
       15: 2.131, 16: 2.120, 17: 2.110, 18: 2.101, 19: 2.093, 24: 2.064, 29: 2.045, 39: 2.023}
KINDS = {  # kind: label, unit, words for up and down, change too small to matter
    "p50": ("usual time", "ms", "slower", "faster", 0), "p95": ("slow requests (p95)", "ms", "slower", "faster", 0),
    "wall": ("run time", "ms", "slower", "faster", 0), "instructions": ("CPU instructions", "count", "slower", "faster", 0),
    "cpu": ("CPU time", "ms", "slower", "faster", 0), "bytes": ("answer size", "bytes", "larger", "smaller", 0),
    "peak_memory": ("peak memory", "MB", "more", "less", 5), "startup": ("start-up", "ms", "slower", "faster", 50)}
LIMITS = "CPU instructions and CPU time miss waiting on a database, the network or a lock. Only the times show that."


# ---------- counters for a whole process tree

def tree(pid):
    rows = [l.split() for l in subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True).stdout.splitlines()]
    out, todo = set(), {str(pid)}
    while todo:
        out |= todo
        todo = {r[0] for r in rows if r[1] in todo} - out
    return {int(p) for p in out}


def usage(pid):
    """CPU ms, instructions (None when unknown) and peak memory in MB of one process."""
    if MAC:
        global LIB, TICK
        if "LIB" not in globals():
            LIB, base = ctypes.CDLL("/usr/lib/libproc.dylib"), (ctypes.c_uint32 * 2)()
            ctypes.CDLL(None).mach_timebase_info(base)
            TICK = base[0] / base[1] / 1e6
        buf = ctypes.create_string_buffer(1024)
        if LIB.proc_pid_rusage(pid, 4, buf):
            raise OSError("no counters for process %d" % pid)
        v = (ctypes.c_uint64 * 31).from_buffer(buf, 16)  # rusage_info_v4 after its 16-byte id
        return (v[0] + v[1]) * TICK, v[29] or None, v[28] / 1048576
    with open("/proc/%d/stat" % pid) as f:
        s = f.read().rsplit(")", 1)[1].split()
    with open("/proc/%d/status" % pid) as f:
        peak = re.search(r"VmHWM:\s+(\d+)", f.read())
    return (int(s[11]) + int(s[12])) * 1000 / os.sysconf("SC_CLK_TCK"), None, int(peak.group(1)) / 1024 if peak else 0


class Meter:
    """Counters between two moments. None when a process came or went, because its share is then lost."""
    def __init__(self, pid):
        self.pid, self.perf = pid, None
        self.pids = tree(pid)
        if not MAC and shutil.which("perf"):
            self.perf = subprocess.Popen(["perf", "stat", "-x,", "-e", "instructions:u", "-p", ",".join(map(str, self.pids))],
                                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        self.was = {p: usage(p) for p in self.pids}

    def stop(self, n):
        try:
            now = {p: usage(p) for p in tree(self.pid)}
        except (OSError, IndexError):
            now = {}
        ins = None
        if self.perf:
            self.perf.send_signal(signal.SIGINT)
            ins = perf_count(self.perf.communicate(timeout=10)[1])
        if set(now) != self.pids:
            return {}
        out = {"cpu": sum(now[p][0] - self.was[p][0] for p in now) / n}
        if MAC and all(x[1] for x in now.values()):
            ins = sum(now[p][1] - self.was[p][1] for p in now)
        if ins:
            out["instructions"] = ins / n
        return out


def perf_count(text):
    m = re.search(r"^(\d+),[^,]*,instructions", text, re.M)
    return int(m.group(1)) if m else None


# ---------- verdict

def interval(ratios):
    """Middle and 95% range of the change in percent. One start of the app is one sample."""
    v = [math.log(r) for r in ratios]
    t = next((T95[k] for k in sorted(T95, reverse=True) if k <= len(v) - 1), 2.776)
    m, h = statistics.mean(v), t * statistics.stdev(v) / math.sqrt(len(v))
    return [(math.exp(x) - 1) * 100 for x in (m, m - h, m + h)]


def judge(kind, old, new, same, margin):
    label, unit, up, down, small = KINDS[kind]
    est, lo, hi = interval([n / math.sqrt(o * s) for o, n, s in zip(old, new, same)])
    noise = max(map(abs, interval([s / o for o, s in zip(old, same)])[1:]))
    was = statistics.median(old + same)
    room, text = margin, "no worse than %g%%" % margin
    if small and small / was * 100 > margin:
        room, text = small / was * 100, "no worse than %g %s" % (small, unit)
    if hi < 0 and -est > noise:
        verdict, state = down, "good"
    elif hi < room and noise < room:
        verdict, state = text, "good"
    elif lo > 0 and est > noise and hi >= room:
        verdict, state = up, "bad"
    else:
        verdict, state = "cannot tell", "unknown"
    return {"kind": kind, "label": label, "unit": unit, "old": float("%.4g" % was), "new": float("%.4g" % statistics.median(new)),
            "change_pct": round(est, 1), "interval": [round(lo, 1), round(hi, 1)], "noise_pct": round(noise, 1), "verdict": verdict, "state": state}


def judge_failed(old, new, same, total):
    o, n, s = sum(old), sum(new), sum(same)
    base = (o + s) / 2
    state = "good" if n == 0 else "bad" if n > max(o, s) + 2 * math.sqrt(max(o, s)) else "unknown"
    return {"kind": "failed", "label": "failed requests", "unit": "count", "old": base, "new": n, "change_pct": None, "interval": None, "noise_pct": None,
            "verdict": {"good": "none failed", "bad": "more failures", "unknown": "cannot tell"}[state], "state": state, "of": total}


# ---------- the two folders

LOCKS = {"package-lock.json": "npm ci", "pnpm-lock.yaml": "pnpm install --frozen-lockfile", "yarn.lock": "yarn install --frozen-lockfile",
         "bun.lock": "bun install --frozen-lockfile", "uv.lock": "uv sync --frozen", "poetry.lock": None, "requirements.txt": None}
MORE_LOCKS = ("Gemfile.lock", "composer.lock", "go.sum", "Cargo.lock", "mix.lock", "Pipfile.lock", "pdm.lock", "pubspec.lock", "Package.resolved", "Podfile.lock")
DEPS = ("node_modules", ".venv", "venv", "vendor")


def points_home(dep):
    """True when installed packages lead back to the user's folder. Linked into the old copy, they would run the new code."""
    root = u.ROOT + os.sep
    if os.path.basename(dep) == "node_modules":
        for base in [dep] + [e.path for e in os.scandir(dep) if e.name.startswith("@") and e.is_dir()]:
            for e in os.scandir(base):
                real = os.path.realpath(e.path) + os.sep
                if e.is_symlink() and real.startswith(root) and os.sep + "node_modules" + os.sep not in real:
                    return True
        return False
    for here, dirs, files in os.walk(dep):
        if os.path.basename(here) == "site-packages":
            dirs[:] = []
            for f in files:
                if f.endswith(".pth") or f.startswith("__editable__"):
                    with open(os.path.join(here, f), errors="replace") as fh:
                        if u.ROOT in fh.read():
                            return True
    return False


def same_file(a, b):
    try:
        with open(a, "rb") as x, open(b, "rb") as y:
            return x.read() == y.read()
    except OSError:
        return os.path.exists(a) == os.path.exists(b)


def shell(cmd, cwd, env, what):
    p = subprocess.run(cmd, shell=True, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    if p.returncode:
        u.die("%s failed in %s:\n%s" % (what, os.path.basename(cwd), p.stdout[-1500:]))


def make_trees(d, a, env, made):
    parent = os.path.join(u.HOME, "worktrees", os.path.basename(d))
    base = u.git("rev-parse", "--verify", a.base + "^{commit}", cwd=u.ROOT)
    head = u.git("rev-parse", "--verify", a.head + "^{commit}", cwd=u.ROOT) if a.head else None
    ignored = u.git("ls-files", "-o", "-i", "--exclude-standard", "--directory", "-z", cwd=u.ROOT).decode().split("\0")
    deps = [p.rstrip("/") for p in ignored if os.path.basename(p.rstrip("/")) in DEPS]
    deps += [n for n in DEPS if n not in deps and os.path.isdir(os.path.join(u.ROOT, n)) and not u.git("ls-files", "--", n, cwd=u.ROOT)]
    home = [p for p in deps if points_home(os.path.join(u.ROOT, p))]
    out, trees = {}, {}
    for side, ref in (("old", base), ("new", head), ("same", base)):
        path = os.path.join(parent, "compare-" + side)
        if os.path.exists(path):
            u.die("%s is left from another compare. If none is running: git worktree remove --force '%s'" % (path, path))
        made.append({"name": "compare-" + side, "path": path, "linked": []})
        if ref:
            u.git("worktree", "add", "--detach", "-q", path, ref, cwd=u.ROOT)
        else:
            with contextlib.redirect_stdout(io.StringIO()):
                u.cmd_worktree(SimpleNamespace(run=os.path.basename(d), name="compare-new", link=["-"]))
        trees[side] = u.snapshot(path, [])
        if side != "new" or ref:
            u.append(os.path.join(d, "worktrees.jsonl"), dict(made[-1], tree=trees[side], linked=deps))
        out[side] = path
        for f in a.link or []:
            os.symlink(os.path.join(u.ROOT, f), os.path.join(path, f))
            made[-1]["linked"].append(f)
        changed = [l for l in LOCKS if not same_file(os.path.join(u.ROOT, a.cwd, l), os.path.join(path, a.cwd, l))]
        lock = next((l for l in MORE_LOCKS if not same_file(os.path.join(u.ROOT, a.cwd, l), os.path.join(path, a.cwd, l))), None) if deps else None
        if changed or home or a.install or lock:
            why = "%s differs from your folder" % (changed or [lock])[0] if changed or lock else "%s leads back to your folder" % home[0] if home else "you gave --install"
            cmd = a.install or next((LOCKS[l] for l in LOCKS if os.path.exists(os.path.join(path, a.cwd, l)) and LOCKS[l]), None)
            if not cmd:
                u.die("%s, so the %s copy needs its own packages. Pass --install \"COMMAND\"" % (why, side))
            print("%s: %s. Installing: %s" % (side, why, cmd))
            shell(cmd, os.path.join(path, a.cwd), env, "install")
        else:
            for p in deps:
                dst = os.path.join(path, p)
                if not os.path.lexists(dst) and os.path.isdir(os.path.dirname(dst)):
                    os.symlink(os.path.join(u.ROOT, p), dst)
                    made[-1]["linked"].append(p)
        if a.build:
            shell(a.build, os.path.join(path, a.cwd), env, "build")
    if trees["old"] == trees["new"]:
        print("Both sides are the same code, so this run only shows the noise.")
    return {s: os.path.join(p, a.cwd) for s, p in out.items()}


def drop_trees(made):
    for w in made:
        for l in w["linked"]:
            if os.path.islink(os.path.join(w["path"], l)):
                os.unlink(os.path.join(w["path"], l))
        u.git("worktree", "remove", "--force", w["path"], cwd=u.ROOT, check=False)  # never `prune`: it also forgets worktrees of the user
        shutil.rmtree(w["path"], ignore_errors=True)
    if made:
        with contextlib.suppress(OSError):
            os.rmdir(os.path.dirname(made[0]["path"]))


# ---------- a server

def fill(cmd, side, folder, port=""):
    return cmd.replace("{port}", str(port)).replace("{side}", side).replace("{dir}", folder)


class App:
    def __init__(self, d, a, side, folder, env):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        env = dict(env, PORT=str(self.port))
        if a.prepare:
            shell(fill(a.prepare, side, folder, self.port), folder, env, "prepare")
        os.makedirs(os.path.join(d, "logs"), exist_ok=True)  # a finished run has none
        self.log = os.path.join(d, "logs", "compare-%s.log" % side)
        t = time.perf_counter()
        with open(self.log, "wb") as f:
            self.p = subprocess.Popen(["sh", "-c", fill(a.start, side, folder, self.port)], cwd=folder, env=env, stdout=f,
                                      stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        u.append(os.path.join(d, "procs.jsonl"), {"name": "compare", "pid": self.p.pid, "sig": u.proc_sig(self.p.pid)})
        self.conns = {}
        try:
            while True:
                try:
                    c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
                    c.request("GET", a.ready)
                    c.getresponse().read()
                    c.close()
                    break
                except (OSError, http.client.HTTPException):
                    if self.p.poll() is not None or time.perf_counter() - t > a.timeout:
                        with open(self.log, errors="replace") as f:
                            u.die("the %s app did not answer on port %d:\n%s" % (side, self.port, f.read()[-1500:]))
                    time.sleep(0.01)
        except BaseException:
            self.stop()
            raise
        self.startup = (time.perf_counter() - t) * 1000

    def send(self, req, who):
        """One request: ms, answer size, worked or not."""
        t = time.perf_counter()
        for again in (True, False):
            c = self.conns.get(who)
            fresh = c is None or c.sock is None
            if c is None:
                c = self.conns[who] = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
            try:
                c.request(*req)
                r = c.getresponse()
                n = len(r.read())
                return (time.perf_counter() - t) * 1000, n, r.status
            except (OSError, http.client.HTTPException):
                c.close()
                if fresh or not again or req[0] != "GET":  # an idle connection the app closed is no failure
                    return (time.perf_counter() - t) * 1000, 0, 0

    def stop(self):
        for c in self.conns.values():
            c.close()
        for sg in (signal.SIGTERM, signal.SIGKILL):
            with contextlib.suppress(OSError):
                os.killpg(self.p.pid, sg)
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.p.wait(3)


def requests(a):
    head = dict(h.split(":", 1) for h in a.header or [])
    head = {k.strip(): v.strip() for k, v in head.items()}
    out = []
    for x in a.url:
        m = re.match(r"(?:([A-Z]+) )?(/\S*)(?: (.+))?$", x, re.S)
        if not m:
            u.die("--url needs \"/path\" or \"METHOD /path BODY\", not " + x)
        h = dict({"Content-Type": "application/json"} if m.group(3) else {}, **head)
        name = "%s %s" % (m.group(1) or "GET", m.group(2).split("?")[0])
        same = sum(o[0].split(" #")[0] == name for o in out)
        name += " #%d" % (same + 1) if same else ""  # another query or body on one path is judged on its own
        out.append((name, (m.group(1) or "GET", m.group(2), (m.group(3) or "").encode() or None, h)))
    return out


def drive(apps, req, n, parallel, until=None):
    """The same request to every app in turn, in a new random order each time, so a busy moment hits all sides."""
    got = {s: [] for s in apps}
    perms = list(itertools.permutations(apps))

    def work(who):
        for _ in range(-(-n // parallel)):
            for s in random.choice(perms):
                got[s].append(apps[s].send(req, who))
            if until and time.monotonic() > until:
                return
    ts = [threading.Thread(target=work, args=(i,)) for i in range(parallel)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return got


def server_rounds(d, a, folders, envs):
    reqs, data, count, miss = requests(a), {}, {}, set()
    put = lambda name, kind, side, v: data.setdefault((name, kind), {s: {} for s in folders})[side].__setitem__(rnd, v)
    orders = list(itertools.permutations(folders))
    for rnd in range(a.rounds):
        if rnd % len(orders) == 0:
            random.shuffle(orders)
        apps = {}
        try:
            for s in orders[rnd % len(orders)]:
                apps[s] = App(d, a, s, folders[s], envs(s))
                put("app", "startup", s, apps[s].startup)
            for name, req in reqs:
                warm = drive(apps, req, 300, a.parallel, time.monotonic() + 3 / len(reqs))
                if name not in count:
                    ms = sum(statistics.median(x[0] for x in w) for w in warm.values())
                    count[name] = int(min(1500, max(10, a.seconds / len(reqs) * 1000 / ms * a.parallel)))
                    bad = {s: w[-1][2] for s, w in warm.items() if not 200 <= w[-1][2] < 400}
                    if "old" in bad and "new" in bad:
                        u.die("%s answers with status %s on both sides, so there is nothing to compare. Fix the path, body or header." % (name, bad["old"] or "none"))
                n = count[name]
                meters = {s: Meter(apps[s].p.pid) for s in apps}
                got = drive(apps, req, n, a.parallel)
                for s, g in got.items():
                    used = meters[s].stop(len(g))
                    ms = [x[0] for x in g]
                    put(name, "p50", s, statistics.median(ms))
                    if len(g) >= 200:
                        put(name, "p95", s, u.pct(ms, 95))
                    for k in ("cpu", "instructions"):
                        if used.get(k):
                            put(name, k, s, used[k])
                        else:
                            miss.add(k)
                    put(name, "bytes", s, statistics.mean(x[1] for x in g))
                    put(name, "failed", s, sum(not 200 <= x[2] < 400 for x in g))
            for s in apps:
                with contextlib.suppress(OSError):
                    put("app", "peak_memory", s, sum(usage(p)[2] for p in tree(apps[s].p.pid)))
        finally:
            for x in apps.values():
                x.stop()
        print("round %d of %d" % (rnd + 1, a.rounds), flush=True)
    return data, count, miss


# ---------- a plain command

def printed(text):
    """Numbers a command printed, as `name value unit` lines. A fourth word `higher` means more is better."""
    out = {}
    for l in text.split("\n"):
        w = l.split()
        if len(w) in (3, 4) and re.fullmatch(r"[+-]?(\d+(\.\d*)?|\.\d+)(e[+-]?\d+)?", w[1], re.I) and (len(w) == 3 or w[3] in ("higher", "lower")):
            out[w[0]] = float(w[1])
            KINDS["n:" + w[0]] = (w[0], w[2], "worse", "better", 0)
            HIGHER.discard("n:" + w[0]) if w[3:] != ["higher"] else HIGHER.add("n:" + w[0])
    return out


def once(d, a, side, folder, env):
    if a.prepare:
        shell(fill(a.prepare, side, folder), folder, env, "prepare")
    cmd, out = ["sh", "-c", fill(a.run_cmd, side, folder)], os.path.join(d, "raw", "compare-perf.txt")
    if not MAC and shutil.which("perf"):
        cmd = ["perf", "stat", "-x,", "-e", "instructions:u", "-o", out, "--"] + cmd
    os.makedirs(os.path.join(d, "logs"), exist_ok=True)
    log = os.path.join(d, "logs", "compare-%s.log" % side)
    with open(log, "wb") as f:
        t = time.perf_counter()
        p = subprocess.Popen(cmd, cwd=folder, env=env, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    dead = threading.Timer(a.timeout, lambda: os.killpg(p.pid, signal.SIGKILL))
    dead.start()
    try:
        if MAC:  # wait without collecting it (P_PID, WEXITED | WNOWAIT), because its counters go with it
            ctypes.CDLL(None).waitid(1, p.pid, ctypes.create_string_buffer(256), 0x24)
            wall, own = time.perf_counter() - t, usage(p.pid)
        _, code, ru = os.wait4(p.pid, 0)
        r = {"wall": (wall if MAC else time.perf_counter() - t) * 1000}
        p.returncode = code
    finally:
        dead.cancel()
        with contextlib.suppress(OSError):
            os.killpg(p.pid, signal.SIGKILL)
    r["cpu"] = (ru.ru_utime + ru.ru_stime) * 1000
    r["peak_memory"] = ru.ru_maxrss / (1048576 if MAC else 1024)
    if MAC and own[1] and own[0] > 0.95 * r["cpu"]:  # the counter leaves out programs the command starts
        r["instructions"] = own[1]
    elif not MAC and os.path.exists(out):
        with open(out) as f:
            r["instructions"] = perf_count(f.read())
    with open(log, errors="replace") as f:
        said = f.read()
    if code and side != "new":
        u.die("the command fails on the old code:\n" + said[-1500:])
    r["said"] = said.replace(folder, "")
    if a.numbers:
        nums = printed(said)
        if not nums and not code:
            u.die("--numbers found none. Print one `name value unit` on each line, such as: parse 41.2 ms. It printed:\n" + said[-500:])
        r.update(("n:" + k, v) for k, v in nums.items())
    return r, bool(code)


def command_rounds(d, a, folders, envs):
    data, miss, name, said = {}, set(), a.name or "command", {s: set() for s in folders}
    t = time.monotonic()
    for s in folders:
        once(d, a, s, folders[s], envs(s))
    print("about %.1f minutes" % ((time.monotonic() - t) * a.rounds / 60), flush=True)
    orders = list(itertools.permutations(folders))
    for rnd in range(a.rounds):
        if rnd % len(orders) == 0:
            random.shuffle(orders)
        for s in orders[rnd % len(orders)]:
            r, bad = once(d, a, s, folders[s], envs(s))
            said[s].add(r["said"])
            for k in ("wall", "cpu", "instructions", "peak_memory", *[k for k in r if k.startswith("n:")]):
                if r.get(k) or k.startswith("n:"):
                    data.setdefault((name, k), {x: {} for x in folders})[s][rnd] = r[k]
                else:
                    miss.add(k)
            data.setdefault((name, "failed"), {x: {} for x in folders})[s][rnd] = int(bad)
    steady = len(said["old"] | said["same"]) == 1
    if steady and said["new"] != said["old"]:
        miss.add("DIFFERENT")
    elif not steady:
        miss.add("UNSTEADY")
    return data, {}, miss


# ---------- commands

@contextlib.contextmanager
def alone(d):
    """The machine to ourselves, and a cleanup that also runs when we are told to stop."""
    was = signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    with open(os.path.join(u.HOME, "bench.lock"), "a") as lock:
        if not os.environ.get("UT_LOCKED"):
            fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield dict(u.base_env(d), UT_LOCKED="1")
        finally:
            signal.signal(signal.SIGTERM, was)


def rows_of(data, count, a, margin):
    rows, thin = [], []
    for (name, kind), by in data.items():
        rounds = sorted(set.intersection(*(set(v) for v in by.values())))
        old, new, same = ([by[s][r] for r in rounds] for s in SIDES)
        if kind == "failed":
            rows.append(judge_failed(old, new, same, len(rounds) * count.get(name, 1)))
        elif kind.startswith("n:") and len(rounds) >= 5 and len(set(old + same)) == len(set(new)) == 1 and min(old[0], new[0]) <= 0:  # no percent from zero, but the same each time
            worse = new[0] < old[0] if kind in HIGHER else new[0] > old[0]
            label, unit = KINDS[kind][:2]
            rows.append({"kind": kind, "label": label, "unit": unit, "old": old[0], "new": new[0], "change_pct": None, "interval": None, "noise_pct": None, "better": "higher" if kind in HIGHER else "lower",
                         "verdict": "worse" if worse else "the same" if new[0] == old[0] else "better", "state": "bad" if worse else "good"})
        elif len(rounds) < 5 or min(old + new + same) <= 0:
            if any(old + new + same):
                thin.append("%s %s" % (name, KINDS[kind][0]))
            continue
        elif kind in HIGHER:  # judged upside down, shown as it was
            r = judge(kind, *([1 / x for x in v] for v in (old, new, same)), margin)
            was, now = statistics.median(old + same), statistics.median(new)
            rows.append(dict(r, old=float("%.4g" % was), new=float("%.4g" % now), better="higher", change_pct=round((100 / (100 + r["change_pct"]) - 1) * 100, 1),
                             interval=[round((100 / (100 + x) - 1) * 100, 1) for x in r["interval"][::-1]]))
        else:
            rows.append(judge(kind, old, new, same, margin))
        if rows[-1]["state"] == "good" and kind != "failed" and any((data.get((name, "failed")) or {"new": {}})["new"].values()) and not any(by[s][r] for by in [data[(name, "failed")]] for s in ("old", "same") for r in by[s]):
            rows[-1].update(verdict="cannot tell: the new code fails", state="unknown")  # a crash is quick and light
        rows[-1].update(name="%s.%s" % (name, kind), target=name, margin_pct=margin, rounds=len(rounds))
    return rows, thin


def show(rows, old="old", new="new"):
    num = lambda v: "%d" % v if abs(v) >= 1000 else "%.4g" % v
    print("\n%-34s %10s %10s  %-26s %-7s %s" % ("", old, new, "change (95% range)", "noise", "verdict"))
    for r in rows:
        ch = "" if r["change_pct"] is None else "%+.1f%% (%+.1f to %+.1f)" % (r["change_pct"], *r["interval"])
        print("%-34s %10s %10s  %-26s %-7s %s" % ((r["target"] + " " + r["label"])[:34], num(r["old"]), num(r["new"]), ch,
                                                  "" if r["noise_pct"] is None else "%.1f%%" % r["noise_pct"], r["verdict"]))


def keep(d, rows, notes):
    path = os.path.join(d, "compare.json")
    done = {r["target"] for r in rows}  # all rows of a target go, or an old p95 stays when this run had too few requests for one
    old = u.rjson(path, {"rows": []})
    u.wjson(path, {"rows": [r for r in old["rows"] if r["target"] not in done] + rows, "notes": notes})
    with open(os.path.join(d, "metrics.jsonl"), "a+") as f:  # a second compare replaces the first, it does not blend with it
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        stay = [l for l in f if '"by": "compare"' not in l or json.loads(l)["name"].rsplit(".", 1)[0] not in done]
        f.seek(0), f.truncate()
        for r in rows:
            for side, v in (("before", r["old"]), ("after", r["new"])):
                stay.append(json.dumps({"name": r["name"], "value": v, "unit": r["unit"], "better": r.get("better", "lower"), "side": side, "by": "compare"}, sort_keys=True) + "\n")
        f.writelines(stay)


def cmd_compare(a):
    """Old code against new code, side by side: slower, faster, no worse, or cannot tell. Exit 0, 1 slower, 3 cannot tell."""
    if not u.IS_GIT:
        u.die("needs a git repo, to get the old code")
    if bool(a.start) == bool(a.run_cmd) or a.start and not a.url:
        u.die("give --start with --url, or --run")
    a.rounds = a.rounds or (7 if a.start else 10)
    if a.rounds < 5:
        u.die("5 rounds is the least that can show anything")
    d, made = u.run_dir(a), []
    if a.start:
        requests(a)
    with alone(d) as env:
        load = os.getloadavg()[0]
        try:
            folders = make_trees(d, a, env, made)
            t = time.monotonic()
            data, count, miss = (server_rounds if a.start else command_rounds)(d, a, folders, lambda s: env)
        finally:
            drop_trees(made)
    rows, thin = rows_of(data, count, a, a.margin)
    at = {"base": u.git("rev-parse", "--short", a.base, cwd=u.ROOT), "head": a.head or "your folder", "load": round(load, 1), "seconds": round(time.monotonic() - t)}
    for r in rows:
        r.update(at)
    show(rows)
    notes = [LIMITS]
    if a.start:
        notes += ["%s is %s" % (n, x) for (n, _), x in zip(requests(a), a.url) if " #" in n]
        notes.append("Requests ran %d at a time. Trouble that needs a crowd shows only with --parallel or `ut load`." % a.parallel)
        few = [n for n, c in count.items() if c < 200]
        if few:
            notes.append("No p95 for %s: it needs 200 requests per start. Raise --seconds." % ", ".join(few))
    if "instructions" in miss:
        notes.append("CPU instructions not measured in every round: " + ("the command starts other programs." if a.run_cmd and MAC else
                     "a process came or went, or this system hides the counter." if MAC else "`perf` is missing or not allowed here."))
    if thin:
        notes.append("Not enough data for: %s." % ", ".join(thin))
    if "UNSTEADY" in miss and not a.numbers:
        notes.append("The output changes from run to run, so the answers were not compared. Use `ut same` for that.")
    if "DIFFERENT" in miss:
        notes.append("DIFFERENT OUTPUT: the new code prints something else than the old code, each time. Numbers of a wrong answer mean nothing, so check that this is meant. See logs/compare-old.log and compare-new.log in the run folder.")
    print("\n" + "\n".join(notes))
    keep(d, rows, notes)
    bad, open_ = ([r["target"] + " " + r["label"] for r in rows if r["state"] == s] for s in ("bad", "unknown"))
    if bad:
        print("WORSE: " + ", ".join(bad))
    if open_ or thin:
        print("NOT SETTLED, so make no claim about: %s. Use more --rounds on a quiet computer. Do not repeat the same run until it passes." % ", ".join(open_ + thin))
    if not bad and not open_ and not thin:
        print("Everything measured is no worse than the old code, within the limits shown." + (" But the output is different." if "DIFFERENT" in miss else ""))
    sys.exit(1 if bad else 3 if open_ or thin or "DIFFERENT" in miss else 0)


def cmd_cost(a):
    """What our own probe adds to each request of this app."""
    d = u.run_dir(a)
    a.rounds = a.rounds or 5
    if not a.url:
        u.die("give at least one --url")
    folder = os.path.join(u.ROOT, a.cwd)
    if a.rounds < 5:
        u.die("5 rounds is the least that can show anything")
    with alone(d) as env:
        envs = lambda s: u.probe_env(dict(env), a.probe, d, "cost", a.measure, folder) if s == "new" else env
        data, count, _ = server_rounds(d, a, dict.fromkeys(SIDES, folder), envs)
    rows, _ = rows_of(data, count, a, 5)
    for r in rows:
        r["verdict"] = "" if r["change_pct"] is None else "within noise" if r["interval"][0] <= 0 or r["change_pct"] <= r["noise_pct"] else "adds %s %s" % (
            "%d" % (r["new"] - r["old"]) if r["unit"] == "count" else "%.2g" % (r["new"] - r["old"]), r["unit"])
    show(rows, "without", "with probe")
    u.wjson(os.path.join(d, "cost.json"), {"probe": a.probe, "measure": a.measure or [], "rows": rows})
    print("\nTake times without the probe. Counts of queries and calls stay right with it.")


# ---------- who relies on a file

JS = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".mts", ".cts", ".vue", ".svelte")
ASK = {".go": "`go list -deps ./...` and `go list -f '{{.ImportPath}}: {{.Imports}}' ./...`", ".java": "`jdeps -v` on the built classes, or the IDE's find usages",
       ".kt": "`jdeps -v` on the built classes, or the IDE's find usages", ".rs": "`cargo tree -i CRATE` between crates, rust-analyzer inside one",
       ".cs": "the IDE's find usages", ".rb": "a search for the class and method names", ".php": "a search for the class and function names"}
ROUTES = [re.compile(p, re.I) for p in (
    r"""\b(?:app|router|server|api|fastify|bp|blueprint)\.(get|post|put|patch|delete|route|all)\(\s*['"`](/[^'"`]*)""",
    r"""()\b(?:pathname|url|path)\s*={2,3}\s*['"](/[^'"]*)""", r"""()\b(?:re_)?path\(\s*r?['"]\^?([^'"$]*)""",
    r"""()\b(?:pathname|url|path)\.startsWith\(\s*['"](/[^'"]*)""")]
TABLES = re.compile(r"\b(?:from|join|into|update)\s+[\"`]?([a-z_][a-z0-9_.]*)[\"`]?(?=\s*(?:\(|set\b|where\b|order\b|join\b|values\b|limit\b|group\b|as\b|on\b|[\"'`;)]|$))", re.I | re.M)


def python_uses(files):
    """file -> files it imports. A name is matched by its path, so src/ layouts work too."""
    ends = {}
    for f in files:
        parts = re.sub(r"(/__init__)?\.py$", "", f).split("/")
        for i in range(len(parts)):
            ends.setdefault(".".join(parts[i:]), []).append(f)
    out = {}
    for f in files:
        try:
            with open(os.path.join(u.ROOT, f), "rb") as fh:
                code = ast.parse(fh.read())
        except (OSError, SyntaxError, ValueError):
            continue
        out[f] = set()
        here = f.split("/")[:-1]
        for n in ast.walk(code):
            if isinstance(n, ast.Import):
                names = [".".join(x.name.split(".")[:i + 1]) for x in n.names for i in range(x.name.count(".") + 1)]
            elif isinstance(n, ast.ImportFrom):
                up = here[:len(here) - n.level + 1] if n.level else []
                base = ".".join(up + (n.module.split(".") if n.module else []))
                names = [base] + ["%s.%s" % (base, x.name) if base else x.name for x in n.names]
            else:
                continue
            for name in names:
                hits = ends.get(name, [])
                near = [h for h in hits if h.split("/")[:1] == f.split("/")[:1]]
                out[f] |= set(near or hits)
        out[f].discard(f)
    return out


def js_uses(files):
    home = os.path.realpath(os.path.join(os.path.dirname(u.tool_path("dependency-cruiser")[0]), ".."))
    typed = any(re.search(r"\.([mc]?ts|tsx|vue|svelte)$", f) for f in files)
    with tempfile.TemporaryDirectory() as tmp:  # it reads TypeScript only with a compiler beside it, so lend it the project's own
        os.mkdir(os.path.join(tmp, "node_modules"))
        for src in [e.path for e in os.scandir(home) if not e.name.startswith(".")] + [os.path.join(u.ROOT, "node_modules", n) for n in ("typescript", "svelte", "@vue")]:
            dst = os.path.join(tmp, "node_modules", os.path.basename(src))
            if os.path.isdir(src) and not os.path.lexists(dst):
                os.symlink(os.path.realpath(src), dst)
        if typed and not os.path.exists(os.path.join(tmp, "node_modules", "typescript")):
            u.die("TypeScript files need `typescript` in the project's node_modules. Install the project first")
        ts = ["--ts-config", "tsconfig.json"] if os.path.exists(os.path.join(u.ROOT, "tsconfig.json")) else []
        p = subprocess.run(["node", "--preserve-symlinks", "--preserve-symlinks-main", os.path.join(tmp, "node_modules", "dependency-cruiser", "bin", "dependency-cruiser.mjs"),
                            *ts, "--no-config", "--do-not-follow", "node_modules", "--output-type", "json", "--", *files],
                           cwd=u.ROOT, capture_output=True, text=True)
    try:
        mods = json.loads(p.stdout)["modules"]
    except (ValueError, KeyError):
        u.die("dependency-cruiser: " + (p.stderr or p.stdout)[-500:])
    lost = {x["module"] for m in mods for x in m["dependencies"] if x.get("couldNotResolve") and re.match(r"[.@~#]?/|\.\.", x["module"])}
    if lost:
        print("COULD NOT FOLLOW %d imports, so the list below may miss files: %s" % (len(lost), ", ".join(sorted(lost)[:5])))
        js_uses.lost = True
    return {m["source"]: {x["resolved"] for x in m["dependencies"]} for m in mods if m["source"] in files}


def reach(uses, start):
    """Everything that imports the start files, nearest first, with the number of steps."""
    back, far, todo = {}, {f: 0 for f in start}, list(start)
    for f, deps in uses.items():
        for x in deps:
            back.setdefault(x, []).append(f)
    for f in todo:
        for x in sorted(back.get(f, [])):
            if x not in far:
                far[x] = far[f] + 1
                todo.append(x)
    return {f: n for f, n in far.items() if n}


def read(f):
    try:
        with open(os.path.join(u.ROOT, f), errors="replace") as fh:
            return fh.read(1_000_000)
    except OSError:
        return ""


def routes_in(f):
    m = re.search(r"(?:^|/)(?:app/(.*?)/?route|pages/(api/.*?)(?:/index)?)\.[jt]sx?$", f)  # Next.js names routes by folder
    out = {("GET", "/" + re.sub(r"\([^)]*\)/", "", m.group(1) or m.group(2) or ""))} if m else set()
    for i, rx in enumerate(ROUTES):
        if i == 2 and not f.endswith("urls.py"):
            continue
        for how, path in rx.findall(read(f)):
            out.add((how.upper() if how.lower() not in ("", "route", "all") else "ANY", "/" + path.lstrip("/")))
    return out


def repo_files():
    if not u.IS_GIT:
        u.die("needs a git repo")
    return [f for f in sorted(set(u.git("ls-files", "-co", "--exclude-standard", "-z", cwd=u.ROOT).decode().split("\0")) - {""})
            if os.path.isfile(os.path.join(u.ROOT, f)) and "node_modules/" not in f]


WORD = re.compile(r"[^\W\d][\w-]*\w")
COMPOUND = re.compile(r"[a-z\d][A-Z]|\w[_-]\w")


def cmd_leftovers(a):
    """Finds words that disappeared from the changed files but still appear elsewhere in the repo. Works for any language, text or settings."""
    import recall
    d = u.run_dir(a)
    base = a.base or recall.base_of(d)
    gone = {}
    for f in u.git("diff", "--no-renames", "--name-only", "--diff-filter=DM", "-z", base, cwd=u.ROOT).decode().split("\0"):
        if f:
            was = u.git("show", "%s:%s" % (base, f), cwd=u.ROOT)
            old = set(WORD.findall(was)) if "\0" not in was else set()
            if not os.path.exists(os.path.join(u.ROOT, f)):
                old.add(os.path.splitext(os.path.basename(f))[0])
            for n in old - set(WORD.findall(read(f))):
                gone.setdefault(n, f)
    uses = {}
    for f in repo_files() if gone else []:
        text = read(f)
        here = gone.keys() & set(WORD.findall(text)) if "\0" not in text else ()
        for i, line in enumerate(text.split("\n"), 1) if here else ():
            for n in here & set(WORD.findall(line)):
                uses.setdefault(n, {}).setdefault(f, []).append((i, line.strip()[:120]))
    chosen = lambda n: len(uses[n]) <= 20 if COMPOUND.search(n) else len(uses[n]) <= 5 and any(
        re.search(r"[.\"'`/$@#]%s\b|\b%s[(:=.\[\"'`]" % (n, n), line) for x in uses[n].values() for _, line in x)
    names = sorted(filter(chosen, uses), key=lambda n: (not COMPOUND.search(n), len(uses[n]), n))
    for n in names[:40]:
        spots = ["  %s:%d  %s" % (f, i, line) for f, x in uses[n].items() for i, line in x[:1]]
        print("%s  (gone from %s)\n%s" % (n, gone[n], "\n".join(spots[:4])) + ("\n  and %d more files" % (len(spots) - 4) if len(spots) > 4 else ""))
    print("%d names to read%s. %d words that are common in this repo were left out. Open each place: it can be another thing with the same name." % (
        min(len(names), 40), " and %d more not shown" % (len(names) - 40) if len(names) > 40 else "", len(uses) - len(names)))


def cmd_neighbours(a):
    """Who relies on these files: importers, shared tables, flows, routes, and what to add to `ut compare`."""
    start = [u.rel_to_repo(f) for f in a.files]
    for f in start:
        if not os.path.isfile(os.path.join(u.ROOT, f)):
            u.die("no such file: " + f)
    known = repo_files()
    far, blind = {}, []
    for ext, look in ((JS, js_uses), ((".py",), python_uses)):
        mine = [f for f in start if f.endswith(ext)]
        if mine:
            try:
                uses = look([f for f in known if f.endswith(ext)])
                far.update(reach(uses, mine))
                blind += [f for f in mine if f not in uses]
            except SystemExit:
                blind += mine
    blind += [f for f in start if not f.endswith(JS + (".py",))]
    tables = {t.lower() for f in start for t in TABLES.findall(read(f))}
    share = [f for f in known if f not in start and f not in far and f.endswith(JS + (".py", ".go", ".java", ".kt", ".rb", ".php", ".rs", ".cs", ".sql"))
             and tables & {t.lower() for t in TABLES.findall(read(f))}] if tables else []
    print("IMPORTED BY (steps away)" if far else "IMPORTED BY: not known, see NOT TRACED" if blind else "IMPORTED BY: no file found")
    for f, n in list(far.items())[:30]:
        print("  %d  %s" % (n, f))
    if len(far) > 30:
        print("  and %d more" % (len(far) - 30))
    if share:
        print("USE THE SAME TABLES (%s)\n  %s" % (", ".join(sorted(tables)), "\n  ".join(share[:20])))
    all_ = start + list(far) + share
    fl = u.hit_flows(all_)
    print("FLOWS\n  " + "\n  ".join("%s %s: %s" % (f["priority"], f["id"], f["name"]) for f in fl) if fl else "FLOWS: none lists these files in flows.json")
    seen, reads, writes = set(), [], []
    for f in all_:
        for r in sorted(routes_in(f) - seen):
            seen.add(r)
            (reads if r[0] in ("GET", "ANY") else writes).append((r, f))
    if seen:
        print("ROUTES in those files")
        for (how, path), f in (reads + writes)[:20]:
            print("  %-6s %s  (%s)" % (how, path, f))
    if reads:
        plain = [r[1] for r, _ in reads]
        print("ADD TO ut compare, five at most, those of main flows first:\n  " + " ".join('--url "%s"' % p for p in plain[:5]))
        if len(plain) > 5:
            print("  %d more routes are listed above. These five are only the first found, so pick the ones that reach the changed code." % (len(plain) - 5))
        if any(re.search(r"[:{<\[*]", p) for p in plain[:5]):
            print("  Put real values in place of the names in the paths.")
    if any(r[0] == "ANY" for r, _ in reads):
        print("  ANY: the code does not show the method here, so look it up. For a POST write --url 'POST /path {json}'.")
    if writes:
        print("  Routes that write need --prepare to reset the test data.")
    for f in dict.fromkeys(blind):  # no import list for this language: the files that say its name
        stem = os.path.splitext(os.path.basename(f))[0]
        word = re.compile(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % r"[_-]?".join(map(re.escape, re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+", stem) or [stem])), re.I)
        by = [x for x in known if x not in start and not re.search(r"\.(md|txt|lock|json|svg|png|jpe?g|pdf|csv)$", x) and word.search(read(x))] if len(stem) > 2 else []
        if by:
            print("SAY THE NAME `%s`, so read these too\n  %s" % (stem, "\n  ".join(by[:20])) + ("\n  and %d more" % (len(by) - 20) if len(by) > 20 else ""))
            named = u.hit_flows(by)
            if named:
                print("  flows of those files: " + ", ".join(x["id"] for x in named))
        print("NOT TRACED: %s. Use %s." % (f, ASK.get(os.path.splitext(f)[1], "the language's own import list, or search for the names it exports")))
    print("LOOK YOURSELF: names built at run time, ORM models, cache keys, queues, other repos, settings files.")
    sys.exit(3 if blind or getattr(js_uses, "lost", False) else 0)


def register(add):
    common = (("--cwd", {"default": "", "help": "folder inside the repo to run in"}), ("--prepare", {"help": "runs before every start, to reset test data"}),
              ("--rounds", {"type": int, "help": "fresh starts of each side"}), ("--timeout", {"type": float, "default": 60}))
    server = (("--ready", {"default": "/", "help": "path that answers once the app is up"}),
              ("--url", {"action": "append", "help": '"/path" or "POST /path {json}", repeat for more'}), ("--header", {"action": "append", "help": '"Name: value"'}),
              ("--seconds", {"type": float, "default": 8, "help": "measuring time per round, all sides together"}), ("--parallel", {"type": int, "default": 1}))
    add("compare", cmd_compare, ("--base", {"required": True, "help": "commit with the old code"}), ("--head", {"help": "commit with the new code. Without it: your folder, with uncommitted work"}),
        ("--start", {"help": "command that starts the app. {port}, {side} and {dir} are filled in"}), ("--run", {"dest": "run_cmd", "help": "a command to compare, when there is no server"}),
        ("--numbers", {"action": "store_true", "help": "also judge the numbers --run prints, one `name value unit` on each line. Add `higher` when more is better"}), ("--name", {"help": "name for --run"}), ("--margin", {"type": float, "default": 5, "help": "percent worse that would still be fine"}),
        ("--install", {"help": "installs packages in a copy that needs its own"}), ("--build", {"help": "runs once in each copy"}),
        ("--link", {"action": "append", "help": "ignored file the app needs, such as .env.test"}), *server, *common)
    add("cost", cmd_cost, ("--probe", {"required": True, "choices": ["node", "python"]}), ("--measure", {"action": "append", "choices": ["cpu", "cover", "leak"]}),
        ("--start", {"required": True}), *server, *common)
    add("leftovers", cmd_leftovers, ("--base", {"help": "commit with the old code. Default: where this change began"}))
    add("neighbours", cmd_neighbours, ("files", {"nargs": "+"}))
