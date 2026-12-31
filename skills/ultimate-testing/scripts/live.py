"""Test queue, progress updates, optional CI, bug replays and the dashboard. Commands are registered by ut.py."""
import fcntl, glob, hashlib, json, os, re, shutil, signal, statistics, subprocess, sys, threading, time

import guard
import ut as u
from recall import hide as redact, saved_choice, save_choice, table

AREAS = [("flows", "Main flows"), ("functions", "Functions"), ("integration", "Fits the app"), ("speed", "Speed"), ("database", "Data"), ("network", "Network"), ("memory", "Memory"),
         ("security", "Security"), ("screens", "Screens"), ("code", "Code health"), ("prompts", "AI prompts"), ("ci", "CI")]
LAYERS = ["smoke", "isolated", "integration", "e2e", "review", "ci"]
ASK = {"integration": "Run the integration tests now?", "ci": "Run the CI tests on this machine now?"}
BY_EXPERT = {"flows": "flows", "promises": "functions", "data": "database", "performance": "speed", "network": "network", "memory": "memory", "security": "security",
             "ui": "screens", "personas": "screens", "production": "code", "architect": "code", "cleaner": "code", "ai": "prompts", "integration": "integration", "product": "speed"}
BY_KIND = {"flow": "flows", "security": "security", "performance": "speed", "memory": "memory", "prompt": "prompts", "ux": "screens"}
OVER = ("pass", "fail", "flaky", "skipped")

# ---------- plan and state

def plan(d):
    """The queue. Main flows with a check are always in it."""
    items = u.rjson(os.path.join(d, "plan.json"), [])
    have = {t["id"] for t in items}
    return [{"id": "flow-" + f["id"], "name": f["name"], "area": "flows", "layer": "e2e", "priority": f["priority"], "cmd": f["check"]}
            for f in u.flows() if f.get("check") and "flow-" + f["id"] not in have] + items


def results(d):
    out = {}
    for e in u.lines(os.path.join(d, "tests.jsonl")):
        out[e["id"]] = e
    return out


def record(d, tid, status, **more):
    u.append(os.path.join(d, "tests.jsonl"), dict(more, id=tid, status=status, t=time.time()))


def choice(d, layer):
    return u.rjson(os.path.join(d, "choices.json"), {}).get(layer) or saved_choice(layer)


def view(d):
    """Every test with its status. Optional layers wait for the user's answer."""
    res, out = results(d), []
    for t in plan(d):
        r = res.get(t["id"], {})
        st = r.get("status", "waiting")
        if st == "waiting" and t["layer"] in ASK and choice(d, t["layer"]) != "yes":
            st = "skipped" if choice(d, t["layer"]) == "no" else "asking"
        out.append(dict(t, status=st, seconds=r.get("seconds"), note=r.get("note", ""), t=r.get("t")))
    return out


def order(t):
    return (t["priority"], bool(t.get("alone")), LAYERS.index(t["layer"]))


def cmd_plan(a):
    """Add tests to the queue: a JSON list on stdin. Same id replaces."""
    d = u.run_dir(a)
    if a.show:
        for t in sorted(view(d), key=order):
            print("%s %-11s %-9s %-24s %s" % (t["priority"], t["layer"], t["status"], t["id"], t["name"]))
        return
    try:
        new = json.load(sys.stdin)
    except ValueError as e:
        u.die("stdin is not JSON: %s" % e)
    areas = [k for k, _ in AREAS]
    new = [new] if isinstance(new, dict) else new
    if not isinstance(new, list) or not all(isinstance(t, dict) for t in new):
        u.die("stdin must be a JSON list of tests")
    for t in new:
        bad = [k for k in ("id", "name", "area", "layer", "priority") if not t.get(k)]
        if bad:
            u.die("%s: missing %s" % (t.get("id"), ", ".join(bad)))
        bad = [k for k, kind in (("id", str), ("name", str), ("cmd", str), ("cwd", str), ("after", list), ("covers", list), ("timeout", (int, float)))
               if t.get(k) is not None and not (isinstance(t[k], kind) and (kind is not list or all(isinstance(x, str) for x in t[k])))]
        if bad:  # the queue would crash on these later, in the middle of the other tests
            u.die("%s: wrong type for %s" % (t["id"], ", ".join(bad)))
        if t["area"] not in areas or t["layer"] not in LAYERS or t["priority"] not in ("P0", "P1", "P2"):
            u.die("%s: area is one of %s; layer one of %s; priority P0 to P2" % (t["id"], "|".join(areas), "|".join(LAYERS)))
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", t["id"]):
            u.die("id uses a-z, 0-9 and -: " + t["id"])
        far = guard.command(t.get("cmd"))
        if far:
            u.die("%s: its command uses %s, which is not on this computer. Tests never write to a live store" % (t["id"], far[0]["host"]))
        if t.get("cwd") and not os.path.isdir(os.path.join(u.ROOT, t["cwd"])):
            u.die("%s: no folder %s" % (t["id"], t["cwd"]))
    with open(os.path.join(d, "plan.lock"), "w") as lock:  # experts add tests at the same time
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = os.path.join(d, "plan.json")
        ids, was = {t["id"] for t in new}, {t["id"]: t for t in plan(d)}
        after = {t["id"]: t.get("after", []) for t in [*was.values(), *new]}
        for t in new:
            lost = [x for x in t.get("after", []) if x not in after]
            if lost:
                u.die("%s: waits for %s, which is not in the plan" % (t["id"], ", ".join(lost)))
            seen, todo = set(), list(t.get("after", []))
            while todo:
                x = todo.pop()
                if x == t["id"]:
                    u.die("%s waits for itself through its `after` list, so it would never run" % x)
                if x not in seen:
                    seen.add(x)
                    todo += after.get(x, [])
        u.wjson(path, [t for t in u.rjson(path, []) if t["id"] not in ids] + new)
        old = results(d)
        for t in new:  # a changed test, or one that did not pass, runs again
            st = old.get(t["id"], {}).get("status")
            if st in ("fail", "flaky", "skipped") or st == "pass" and t != was.get(t["id"]):
                record(d, t["id"], "waiting")
    print("%d tests in the queue" % len(plan(d)))
    asks = sorted({t["layer"] for t in view(d) if t["status"] == "asking"})
    if asks:
        print("ASK THE USER: " + " ".join(ASK[x] for x in asks) + " Then: ut choose LAYER yes|no")


def cmd_choose(a):
    """Save the user's yes or no for an optional layer."""
    path = os.path.join(u.run_dir(a), "choices.json")
    c = u.rjson(path, {})
    c[a.layer] = save_choice(a.layer, a.answer)
    u.wjson(path, c)
    print("saved for this repo" + (". Next: ut ci-file" if a.answer in ("github", "both") else ""))


def role(name):
    """security-2 is the second agent with the job of `security`."""
    return re.sub(r"-\d+$", "", name)


def cmd_step(a):
    """Progress of work an agent does by hand, for planned items without a command."""
    d = u.run_dir(a)
    if a.id not in {t["id"] for t in plan(d)}:
        expert = role(a.id[:-7]) if a.id.endswith("-review") else ""
        if expert not in BY_EXPERT:
            u.die("not in the plan: " + a.id)
        with open(os.path.join(d, "plan.lock"), "w") as lock:  # an expert that starts is always counted, also when nobody planned it
            fcntl.flock(lock, fcntl.LOCK_EX)
            path = os.path.join(d, "plan.json")
            if a.id not in {t["id"] for t in u.rjson(path, [])}:  # a second agent of this expert may have added it a moment ago
                u.wjson(path, u.rjson(path, []) + [{"id": a.id, "name": expert.capitalize() + " expert", "area": BY_EXPERT[expert], "layer": "review", "priority": "P2" if expert == "product" else "P1"}])
    began = results(d).get(a.id, {})
    more = {"seconds": round(time.time() - began["t"], 1)} if a.status in ("pass", "fail") and began.get("status") == "running" else {}
    record(d, a.id, a.status, note=a.note, **more)
    print("saved")


# ---------- machine

def cpu_busy():
    """Percent of the whole CPU in use over one second, by any program."""
    try:
        if sys.platform == "darwin":
            p = subprocess.run(["iostat", "-n", "0", "-w", "1", "-c", "2"], capture_output=True, text=True, timeout=10)
            return 100 - int(p.stdout.split("\n")[-2].split()[2])

        def read():
            with open("/proc/stat") as f:
                v = [int(x) for x in f.readline().split()[1:]]
            return sum(v), v[3] + v[4]
        a = read()
        time.sleep(1)
        b = read()
        return round(100 - (b[1] - a[1]) / max(1, b[0] - a[0]) * 100)
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return 50


def memory_state():
    """ok, low or critical, as the system sees it."""
    try:
        if sys.platform == "darwin":
            v = int(subprocess.run(["sysctl", "-n", "kern.memorystatus_vm_pressure_level"], capture_output=True, text=True).stdout)
            return "ok" if v < 2 else "low" if v < 4 else "critical"
        with open("/proc/meminfo") as f:
            m = {l.split(":")[0]: int(l.split()[1]) for l in f}
        free = m["MemAvailable"] / m["MemTotal"]
        return "ok" if free > 0.12 else "low" if free > 0.05 else "critical"
    except (OSError, ValueError, KeyError):
        return "ok"


def next_slots(slots, cap, busy, mem, disk, full):
    """Grow by one when there is room and it is needed. Shrink fast when the machine struggles."""
    if mem == "critical" or disk < 1:
        return 1, "memory is nearly full" if mem == "critical" else "disk is nearly full"
    if mem == "low":
        return max(1, slots // 2), "memory is low"
    if busy >= 92:
        return max(1, slots * 3 // 4), "CPU is %d%% busy" % busy
    if busy < 75 and full and slots < cap:
        return slots + 1, "room to spare"
    return slots, ""


def cmd_pace(a):
    """How many agents or heavy jobs this machine can take now."""
    busy, mem = cpu_busy(), memory_state()
    cap = u.rjson(os.path.join(u.run_dir(a), "run.json"))["slots"]
    n = 1 if mem != "ok" else max(1, round(cap * (100 - busy) / 100)) if busy > 50 else cap
    print("start up to %d more. CPU %d%% busy, memory %s, disk %.0f GB free" % (n, busy, mem, u.free_gb()))


# ---------- queue

def cmd_run(a):
    """Run the queue: main flows first, as many at once as the machine can take."""
    d = u.run_dir(a)
    os.makedirs(os.path.join(d, "logs"), exist_ok=True)
    one = open(os.path.join(d, "run.lock"), "w")
    for final in (False, False, True):  # `ut status` holds it for a moment to see if a queue is alive
        try:
            fcntl.flock(one, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            if final:
                u.die("the queue is already running. It picks up new tests by itself.")
            time.sleep(0.1)
    last = [u.flows(), None]

    def flows():
        """The file may be half written while the queue runs, so the last good one stays in use."""
        fl, wrong = u.read_flows()
        if wrong and not last[1]:
            print("%s\nThe queue goes on with the flows it had." % wrong, flush=True)
        last[:] = [last[0] if wrong else fl, wrong]
        return last[0]
    u.flows = flows
    cap = a.max or os.cpu_count() or 2
    m = {"busy": cpu_busy(), "mem": memory_state(), "disk": u.free_gb(), "n": 1}
    stop = threading.Event()

    def sample():
        while not stop.wait(1):
            m.update(busy=cpu_busy(), mem=memory_state(), disk=u.free_gb(), n=m["n"] + 1)
    threading.Thread(target=sample, daemon=True).start()
    slots = min(cap, max(1, round(cap / 2 * (1.2 - m["busy"] / 100))))
    if m["mem"] != "ok":
        slots = 1
    run, tries, seen, logged, held = {}, {}, 1, 0, None
    env, solo = dict(u.base_env(d), UT_LOCKED="1", UT_QUEUE="shared"), set()  # solo: tests whose second try runs with nothing else next to it
    times_path = os.path.join(u.HOME, "timings.json")
    times = u.rjson(times_path, {})

    def halt(*_):
        for r in run.values():
            u.end(r["p"], 2)
            record(d, r["t"]["id"], "waiting", note="stopped")
        os._exit(130)
    signal.signal(signal.SIGTERM, halt)
    signal.signal(signal.SIGINT, halt)

    for tid, r in results(d).items():  # a queue that died left these behind, and their programs may still run
        u.stop_procs(d, "test:" + tid)
        if r["status"] == "running" and next((t.get("cmd") for t in plan(d) if t["id"] == tid), None):
            record(d, tid, "waiting")

    def single(t):
        return bool(t.get("alone")) or t["id"] in solo

    def start(t, note=""):
        lock = open(os.path.join(u.HOME, "bench.lock"), "a")
        try:
            fcntl.flock(lock, (fcntl.LOCK_EX if single(t) else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except OSError:
            if not note:
                lock.close()
                return False
        log = os.path.join("logs", "test-%s-%d.log" % (t["id"], tries.get(t["id"], 0) + 1))
        os.makedirs(os.path.join(d, "logs"), exist_ok=True)
        with open(os.path.join(d, log), "wb") as f:
            cmd = ([] if single(t) else ["nice", "-n", "5"]) + ["sh", "-c", t["cmd"]]
            p = subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=dict(env, UT_QUEUE="alone") if single(t) else env,
                                 cwd=os.path.join(u.ROOT, t.get("cwd") or ""), start_new_session=True)
        if t.get("alone") and m["busy"] > 60:  # not for a second try: it takes no times
            note = "other programs kept the CPU %d%% busy, so numbers may be worse than normal" % m["busy"]
        u.append(os.path.join(d, "procs.jsonl"), {"name": "test:" + t["id"], "pid": p.pid, "sig": u.proc_sig(p.pid)})
        run[t["id"]] = {"p": p, "t": t, "at": time.time(), "log": log, "lock": lock, "note": note}
        record(d, t["id"], "running")
        return True

    while True:
        if u.rjson(os.path.join(d, "run.json"), {}).get("status") != "active":  # `ut finish` or `ut clean` closed the run and took its logs
            print("This run was closed by `ut finish` or `ut clean`, so the queue stops. %d tests were running and did not finish." % len(run))
            sys.stdout.flush()
            halt()
        for tid, r in list(run.items()):
            code, took = r["p"].poll(), time.time() - r["at"]
            if code is None and took > r["t"].get("timeout", 300):
                u.end(r["p"])
                code = 124
            if code is None:
                continue
            r["lock"].close()
            del run[tid]
            tries[tid] = tries.get(tid, 0) + 1
            try:
                with open(os.path.join(d, r["log"]), errors="replace") as f:
                    tail = redact(f.read()[-600:].strip())
            except OSError:  # cleanup took the log a moment ago
                tail = ""
            u.append(os.path.join(d, "commands.jsonl"), {"name": "test:" + tid, "cmd": redact(r["t"]["cmd"]), "exit": code,
                                                         "seconds": round(took, 3), "log": r["log"]})
            if code and tries[tid] < 2:  # run it again before calling it broken
                if r["t"].get("confirm_alone"):
                    solo.add(tid)
                start(r["t"], "second try") if not single(r["t"]) else record(d, tid, "waiting")
                continue
            clear = tid in solo and not code  # it failed only next to other tests, and its own steps say that all is well
            st = "fail" if code else "pass" if clear else "flaky" if tries[tid] > 1 else "pass"
            record(d, tid, st, seconds=round(took, 2), log=r["log"],
                   note=("timed out. " if code == 124 else "") + tail if code else "it failed next to other tests and passed alone, so those tests disturb each other" if clear else "failed once, passed on the second try" if st == "flaky" else r["note"])
            if tid.startswith("flow-"):
                u.append(os.path.join(d, "gate.jsonl"), {"flow": tid[5:], "priority": r["t"]["priority"], "ok": not code, "label": "run"})
            times[tid] = (times.get(tid, []) + [round(took, 2)])[-5:]
            u.wjson(times_path, times)
            print("%-6s %s %s (%.1fs)" % (st, r["t"]["priority"], r["t"]["name"], took))
            if code:
                print("   " + tail.replace("\n", "\n   "))
                if r["t"]["priority"] == "P0":
                    print("   P0 TEST FAILED. Tell the user now. The queue keeps going.")
            sys.stdout.flush()

        if m["n"] != seen:  # one decision per fresh reading
            seen = m["n"]
            now, why = next_slots(slots, cap, m["busy"], m["mem"], m["disk"], len(run) >= slots)
            if now != slots or time.time() - logged > 10:
                logged = time.time()
                u.append(os.path.join(d, "pace.jsonl"), {"t": logged, "busy": m["busy"], "mem": m["mem"], "slots": now,
                                                         "running": len(run), "why": why})
            slots = now

        todo, tests = [], view(d)
        by = {t["id"]: t for t in tests}
        for t in sorted(tests, key=order):
            if t["status"] != "waiting" or not t.get("cmd"):
                continue
            deps = [by[x]["status"] for x in t.get("after", []) if x in by]
            if any(s in ("fail", "skipped") for s in deps):
                record(d, t["id"], "skipped", note="a test it depends on did not pass")
            elif all(s in ("pass", "flaky") for s in deps):
                todo.append(t)
        if not todo and not run:
            break
        for t in todo:
            if any(single(r["t"]) for r in run.values()):
                break
            if single(t):
                if not run:
                    held = held or time.time()
                    if start(t, "other test work was running, so numbers may be worse than normal" if time.time() - held > 300 else ""):
                        held = None
                break
            if len(run) >= slots:
                break
            if not start(t):
                break
        time.sleep(0.1)
    stop.set()
    tests = view(d)
    left, stuck = ([t for t in tests if t["status"] == s and t.get("cmd")] for s in ("asking", "waiting"))
    print(status_text(d))
    if left:
        print("%d tests wait for the user's yes or no." % len(left))
    if stuck:
        print("NOT RUN, they wait for a test that is not done: " + ", ".join(t["name"] for t in stuck))
    sys.exit(1 if any(t["status"] == "fail" for t in tests) else 0)  # also a failure from an earlier `ut run`


# ---------- updates

def left_seconds(d, tests):
    """From past runs of the same test, else the average here, spread over what runs at once."""
    times = u.rjson(os.path.join(u.HOME, "timings.json"), {})
    done = [t["seconds"] for t in tests if t["seconds"] and t.get("cmd")]
    todo = [t for t in tests if t["status"] in ("waiting", "running") and t.get("cmd")]
    if not todo or not (done or any(t["id"] in times for t in todo)):
        return None
    avg = statistics.mean(done) if done else 10
    need = [statistics.median(times[t["id"]]) if times.get(t["id"]) else avg for t in todo]
    pace = u.lines(os.path.join(d, "pace.jsonl"))
    return max(max(need), sum(need) / max(1, pace[-1]["slots"] if pace else 2))


def summary(d):
    tests = view(d)
    n = lambda *s: [t for t in tests if t["status"] in s]
    return tests, {"total": len(tests), "done": len(n(*OVER)), "pass": len(n("pass")), "fail": len(n("fail")), "flaky": len(n("flaky")),
                   "skipped": len(n("skipped")), "running": len(n("running")), "waiting": len(n("waiting")), "asking": len(n("asking")),
                   "left": left_seconds(d, tests)}


def queue_alive(d):
    """True while a `ut run` of this run holds its lock."""
    try:
        with open(os.path.join(d, "run.lock"), "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except OSError:
        return True


def looked(d):
    """Experts that finished a search for bugs. The product expert only judges numbers."""
    return [t["id"][:-7] for t in view(d) if t["id"].endswith("-review") and t["id"] != "product-review" and t["status"] == "pass"]


def hurt(d):
    """{flow: how many proven, serious and not fixed bugs}. The check of such a flow can still pass."""
    import fix
    done, out = fix.states(d), {}
    for f in u.tally(d):
        if f["verdict"] == "verified" and f["severity"] in ("critical", "high") and done.get(f["id"], {}).get("state") != "fixed":
            for x in f["affects"]:
                out[x["id"]] = out.get(x["id"], 0) + 1
    return out


NOBODY = "Nobody searched for new bugs in this run, so there can be bugs that this does not show."


def status_text(d):
    tests, s = summary(d)
    meta = u.rjson(os.path.join(d, "run.json"))
    def names(st):
        mine = [t["name"] for t in tests if t["status"] == st]
        return ", ".join(mine[:6]) + (" and %d more" % (len(mine) - 6) if len(mine) > 6 else "")
    o = ["%s: %d of %d tests done, %d to go%s." % (meta["feature"], s["done"], s["total"], s["total"] - s["done"], "" if s["left"] is None
         else ", about %d min left" % round(s["left"] / 60) if s["left"] > 90 else ", under 2 min left")]
    p0, bad = [t for t in tests if t["priority"] == "P0" and t["id"].startswith("flow-")], hurt(d)  # the same count as the dashboard
    if p0:
        sick = sum(t["id"][5:] in bad for t in p0)
        o.append("Main flows: %d of %d pass%s." % (sum(t["status"] in ("pass", "flaky") for t in p0), len(p0), " their check, but %d of them ha%s proven serious bugs" % (sick, "s" if sick == 1 else "ve") if sick else ""))
    o.append("Passed %d, failed %d, unsteady %d, skipped %d." % (s["pass"], s["fail"], s["flaky"], s["skipped"]))
    for st, label in (("fail", "Failed"), ("running", "Running now")):
        if names(st):
            o.append("%s: %s." % (label, names(st)))
    idle = [t for t in tests if t["status"] in ("waiting", "running") and t.get("cmd")]
    if idle and not queue_alive(d) and u.rjson(os.path.join(d, "run.json"), {}).get("status") == "active":
        o.append("NO QUEUE IS RUNNING, so %d tests will not start or finish. Start it: ut run" % len(idle))
    fs = [f for f in u.tally(d) if f["consensus"] != "dropped"]
    if fs:
        o.append("Bugs: %d proven, %d still being checked." % (sum(f["verdict"] == "verified" for f in fs), sum(not f["verdict"] for f in fs)))
    if not looked(d):
        o.append(NOBODY if meta["mode"] == "quick" or meta["status"] == "done" else "No expert has finished a search for new bugs yet.")
    pace = u.lines(os.path.join(d, "pace.jsonl"))
    if pace and s["running"]:
        slow = next((p["why"] for p in reversed(pace[-6:]) if p["why"] and p["why"] != "room to spare"), "")
        o.append("Running up to %d at once%s." % (pace[-1]["slots"], ", slowed down because " + slow if slow else ""))
    for layer in sorted({t["layer"] for t in tests if t["status"] == "asking"}):
        o.append("Waiting for you: %s (%d tests)" % (ASK[layer], sum(t["layer"] == layer for t in tests)))
    return "\n".join(o)


def cmd_status(a):
    """Progress in a few lines."""
    print(status_text(u.run_dir(a)))


def cmd_update(a):
    """Wait, then print progress and refresh the dashboard. Returns early when a P0 test fails or all is done."""
    d = u.run_dir(a)
    broken = lambda: {t["id"] for t in view(d) if t["status"] == "fail" and t["priority"] == "P0"}
    busy = lambda: any(t["status"] in ("waiting", "running") for t in view(d))
    was, moving, end = broken(), busy(), time.time() + a.minutes * 60
    while time.time() < end and broken() <= was and (busy() or not moving):
        time.sleep(min(2, max(0.05, end - time.time())))
    text = status_text(d)
    u.append(os.path.join(d, "updates.jsonl"), {"t": time.time(), "text": text})
    print(text + "\n")
    show_upload(d, build(d))


# ---------- project commands and CI

NEVER = re.compile(r"deploy|publish|release|push|upload|migrate|seed|watch|start|serve|dev\b|clean|prepare|postinstall", re.I)


def cmd_ci(a):
    """List this project's own tests and what CI already runs on push. Runs nothing."""
    j = lambda *p: os.path.join(u.ROOT, *p)
    found = []
    pkg = u.rjson(j("package.json"), {})
    pm = "pnpm" if os.path.exists(j("pnpm-lock.yaml")) else "yarn" if os.path.exists(j("yarn.lock")) else "bun" if glob.glob(j("bun.lock*")) else "npm"
    for k, v in pkg.get("scripts", {}).items():
        if re.search(r"test|lint|type|check|build|e2e|integration|smoke|unit", k, re.I) and not NEVER.search(k) and "no test specified" not in v:
            found.append((pm + " run " + k, v))
    for f, c in (("pyproject.toml", "python3 -m pytest"), ("go.mod", "go test ./..."), ("Cargo.toml", "cargo test"),
                 ("pom.xml", "mvn -q verify"), ("build.gradle", "./gradlew check"), ("build.gradle.kts", "./gradlew check"),
                 ("Gemfile", "bundle exec rake"), ("composer.json", "composer test"), ("Package.swift", "swift test")):
        if os.path.exists(j(f)):
            found.append((c, "from " + f))
    if os.path.exists(j("Makefile")):
        for k in re.findall(r"^([\w-]+):", open(j("Makefile"), errors="replace").read(), re.M):
            if re.search(r"test|lint|check", k) and not NEVER.search(k):
                found.append(("make " + k, "from Makefile"))
    print("THIS PROJECT'S OWN CHECKS")
    for c, why in found:
        print("  %-32s %s" % (c, why[:80]))
    if not found:
        print("  none found")
    files = [f for p in (".github/workflows/*.y*ml", ".gitlab-ci.yml", ".circleci/config.yml", "azure-pipelines.yml", "Jenkinsfile",
                         "bitbucket-pipelines.yml", ".buildkite/*.y*ml") for f in sorted(glob.glob(j(p)))]
    print("CI FILES")
    for f in files:
        text = open(f, errors="replace").read()
        rel = os.path.relpath(f, u.ROOT)
        when = [w for w in ("push", "pull_request", "schedule", "workflow_dispatch") if re.search(r"^\s*(on:.*)?\b%s\b" % w, text, re.M)]
        print("  %s%s" % (rel, "  runs on " + ", ".join(when) if ".github" in rel else ""))
        for line in re.findall(r"^\s*-?\s*run:\s*([^|>\n].*)$", text, re.M)[:12]:
            print("      " + line.strip()[:100])
    if not files:
        print("  none. Nothing tests this project on push.")


# ---------- bug replay

CRASH = re.compile(r"^Traceback \(most recent|^Node\.js v\d|command not found|No such file", re.M)


def outcome(r):
    """seen, unsteady, gone or could-not-run. `gone` needs every step to have run, or a broken script would look like a fix."""
    if r["seen"]:
        return "seen" if r["seen"] == r["times"] else "unsteady"
    step = next((t["failed_step"] for t in r.get("tries", []) if t.get("failed_step")), None)
    r["stopped"] = r.get("stopped") or ("step \"%s\" failed" % step if step else "")
    return "could-not-run" if r["stopped"] else "gone"


def play(d, spec, out, times=2, cwd=None, extra=None, allow=None, device=None, allow_device=False):
    """Run a replay and return what it saw, or None if the replay itself broke. `ut fix` plays it on a copy of the code too."""
    env, cwd = dict(u.base_env(d), **(extra or {})), cwd or u.ROOT
    if spec.get("flow", {}).get("app"):
        import android
        env.update(android.with_maestro(android.env()))
        env["UT_DEVICE"] = android.pick(env["UT_ADB"], device, allow_device)
    if "flow" in spec:
        subprocess.run(["node", os.path.join(u.HERE, "replay.mjs"), os.path.join(out, "replay.json"), "--out", out, "--times", str(times), "--cwd", cwd]
                       + (["--allow-host", allow] if allow else []), env=env, cwd=cwd)
        return u.rjson(os.path.join(out, "result.json"))
    seen, text, failed = 0, "", ""
    for _ in range(times):
        try:
            if spec.get("reset"):
                p = u.run_group(spec["reset"], shell=True, cwd=cwd, env=env, text=True, timeout=120)
                if p.returncode:
                    failed = "the reset ended with code %d: %s" % (p.returncode, p.stderr.strip().split("\n")[-1][:200])
                    continue
            p = u.run_group(spec["shows"], shell=True, cwd=cwd, env=env, text=True, timeout=120)
        except subprocess.TimeoutExpired:
            failed = "it took over 2 minutes"
            continue
        seen += p.returncode == 0
        if p.returncode > 1 or p.returncode < 0 or p.returncode and CRASH.search(p.stderr):
            failed = "it ended with code %d: %s" % (p.returncode, p.stderr.strip().split("\n")[-1][:200])
        text = (p.stdout + p.stderr).strip()[-1500:] if p.returncode == 0 or not text else text
    return {"seen": seen, "times": times, "output": redact(text), "command": redact(spec["shows"]), "stopped": redact(failed)}


def cmd_replay(a):
    """Reproduce a bug by script, twice or more. For screens it saves a marked screenshot and a video."""
    d = u.run_dir(a)
    if a.times < 1:
        u.die("--times must be 1 or more")
    f = next((x for x in u.tally(d) if x["id"] == a.id), None)
    old = next((p for p in sorted(glob.glob(os.path.join(u.HOME, "runs", "*", "dashboard", "bugs", a.id, "replay.json")), reverse=True)), None)
    out = os.path.join(d, "dashboard", "bugs", a.id)
    spec = u.rjson(old, {}) if old and not (a.flow or a.shows) else {}
    import recall
    if not f and not old and not os.path.isdir(recall.store("bugs", a.id)):
        u.die("unknown finding " + a.id)
    if a.flow:
        spec = {"flow": u.rjson(a.flow) or u.die("cannot read " + a.flow)}
        if not spec["flow"].get("bug"):
            u.die('the flow needs "bug": {"see": {...}, "note": "..."}. See references/replay.md')
        if spec["flow"].get("app") and not spec["flow"]["bug"].get("see"):
            u.die('on Android the bug needs "see": a text or id on the screen. See references/android.md')
    if a.shows:
        spec = {"shows": a.shows}
    if not spec:
        u.die("give --flow FILE for a screen bug or --shows COMMAND for the rest" if f else "unknown finding " + a.id)
    if a.reset:
        spec["reset"] = a.reset
    if a.url and spec.get("flow"):
        spec["flow"]["url"] = a.url
    if a.browser and spec.get("flow"):
        spec["flow"]["browser"] = a.browser
    if spec.get("flow", {}).get("browser", "chromium") != "chromium":  # also from a file or an old replay
        import browsers
        browsers.allowed(d, spec["flow"]["browser"])
    spec["title"] = f["title"] if f else spec.get("title", a.id)
    os.makedirs(out, exist_ok=True)
    u.wjson(os.path.join(out, "replay.json"), spec)
    result = os.path.join(out, "result.json")
    shown = any((u.rjson(result) or {}).get(k) for k in ("seen", "shown"))  # an earlier replay of this run showed the bug
    if os.path.exists(result):
        os.remove(result)  # a crash must never be read as the last answer
    r = play(d, spec, out, a.times, allow=a.allow_host, device=a.device, allow_device=a.allow_device) or u.die("the replay itself failed, so this says nothing about the bug")
    if "flow" not in spec:
        print(r["output"])
    u.wjson(result, dict(r, shown=bool(shown or r["seen"])))  # "gone" counts as fixed only after the bug has shown once
    state = outcome(r)
    print("bug seen %d of %d times. %s" % (r["seen"], r["times"], {
        "seen": "Reproduced.", "unsteady": "It comes and goes: say so in the finding.",
        "gone": "Not reproduced. Every step ran and the bug did not show.",
        "could-not-run": "COULD NOT RUN, so this says nothing about the bug: " + str(r.get("stopped"))}[state]))
    sys.exit({"seen": 0, "gone": 1, "could-not-run": 2, "unsteady": 3}[state])


# ---------- dashboard

def area_of(f):
    return BY_EXPERT[role(f["expert"])] if role(f["expert"]) in ("network", "data") else BY_KIND.get(f["kind"]) or BY_EXPERT.get(role(f["expert"])) or "code"


def metric_area(m):
    import network
    if network.is_mine(m["name"]):
        return "network"
    n = m["name"].split(".")[-1]
    if n in ("contract_breaks", "attacks_through"):
        return "integration" if n == "contract_breaks" else "prompts"
    if m["unit"].startswith("MB") or "gc" in n or n in ("files", "sockets", "threads", "leak_per_request", "live_memory", "dom_nodes", "detached_nodes", "listeners", "nodes_per_loop", "listeners_per_loop"):
        return "memory"
    if n in ("accessibility", "seo", "crashes", "freezes"):
        return "screens"
    if n == "breaks_caught" or n.startswith("call_"):
        return "functions"
    return "speed" if m["unit"] in ("ms", "s", "count", "KB", "bytes", "runs/min", "req/s") or n in ("cpu", "limit", "recovery", "failed") else "code"


def actions(d, tests, bugs):
    """What to do next, most useful first. `who` is the user or Claude."""
    out = [{"who": "You", "do": ASK[k].replace(" now?", "?"), "why": "%d waiting for your yes or no" % n} for k in ASK
           for n in [sum(t["layer"] == k and t["status"] == "asking" for t in tests)] if n]
    out += [{"who": "You", "do": p.get("question") or p["promise"], "why": "only you can decide this"}
            for p in u.rjson(os.path.join(u.HOME, "promises.json"), []) if p.get("status") == "question"]
    for b in bugs:
        if b["state"] == "proven" and b["severity"] in ("critical", "high"):
            out.append({"who": "You", "do": "Approve the fix: " + b["title"] if b["ask_first"] else "Fix: " + b["title"], "bug": b["id"],
                        "why": ("%s. " % b["severity"]) + {"fixing": "being fixed now", "checked": "fixed in a copy, waits for a second reader", "applied": "in your code, final proof is missing"}.get(b["fixing"], "say \"fix %s\"" % b["id"])})
    worse = {}
    for r in versus(d):
        if r["state"] == "bad":
            worse.setdefault(r["target"], []).append(r)
    out += [{"who": "Claude", "do": "Find out why %s got worse" % t, "why": ", ".join(dict.fromkeys(r["verdict"] for r in rs)), "area": "versus"} for t, rs in worse.items()]
    n = sum(b["state"] == "checking" for b in bugs)
    if n:
        out.append({"who": "Claude", "do": "Check %d reported bug%s in the code" % (n, "" if n == 1 else "s"), "why": "not proven yet"})
    out += [{"who": "Claude", "do": "Find out why this fails: " + t["name"], "why": "main flow" if t["priority"] == "P0" else "part of the feature" if t["priority"] == "P1" else "less urgent", "area": t["area"]}
            for t in tests if t["status"] == "fail" and not any(b["area"] == t["area"] for b in bugs)]
    have = {t["id"] for t in tests}
    out += [{"who": "Claude", "do": "Add a test: " + f["name"], "why": "main flow, not tested yet" if f["priority"] == "P0" else "not tested yet", "area": "flows"}
            for f in u.flows() if "flow-" + f["id"] not in have]
    small = sum(b["state"] == "proven" and b["severity"] in ("medium", "low") for b in bugs)
    if small:
        out.append({"who": "You", "do": "Pick which of %d smaller bug%s to fix" % (small, "" if small == 1 else "s"), "why": "none blocks a user"})
    import target
    out += [{"who": "You", "do": "Quick win: " + t["idea"], "why": "to reach the target", "area": "good"} for t in target.view(d)
            if t.get("check", {}).get("ok") and t["effort"] == "quick" and t["verdict"] in ("close", "behind")]
    n = sum(len(f["problems"]) for f in traces(d))
    if n:
        out.append({"who": "Claude", "do": "Look at %d problem%s seen while following clicks" % (n, "" if n == 1 else "s"), "why": "click traces", "area": "trace"})
    n = sum(c["status"] == "bad" for r in u.rjson(os.path.join(d, "network.json"), []) for c in r["cases"])
    if n and not any(b["area"] == "network" for b in bugs):
        out.append({"who": "Claude", "do": "Prove what broke in %d network test%s" % (n, "" if n == 1 else "s"), "why": "not proven yet", "area": "network"})
    n = table(d)["blank"]
    if n:
        out.append({"who": "Claude", "do": "Measure %d empty part%s, or say why not" % (n, "" if n == 1 else "s"), "why": "before the end", "area": "covered"})
    return out


def versus(d):
    return u.rjson(os.path.join(d, "compare.json"), {}).get("rows", [])


def traces(d):
    """The newest recording of each flow. After a change, that is the new code."""
    flows = u.rjson(os.path.join(d, "trace.json"), {}).get("flows", [])
    return [f for f in flows if not (f["side"] == "before" and any(x["name"] == f["name"] and x["side"] != "before" for x in flows))]


def data(d):
    import browsers, fix, learn, target
    fixes = fix.states(d)
    tests, s = summary(d)
    meta = u.rjson(os.path.join(d, "run.json"))
    past = [h["metrics"] for h in u.history()
            if h["feature"] == meta["feature"] and h["machine"] == meta["machine"] and h["run"] != meta["id"]][-9:]
    metrics = {n: m for n, m in u.metrics(d).items() if m.get("by") != "compare"}  # those have their own page, with a verdict
    bugs = []
    for f in u.tally(d):
        if f["consensus"] == "dropped" and not f["verdict"] or f["verdict"] in ("rejected", "duplicate"):
            continue
        folder = os.path.join(d, "dashboard", "bugs", f["id"])
        done = fixes.get(f["id"], {}).get("state")
        r = done == "fixed" and u.rjson(os.path.join(folder, "before.json")) or u.rjson(os.path.join(folder, "result.json"))  # the video shows the bug, so its steps come from before the fix
        b = {k: f.get(k) for k in ("id", "title", "severity", "claim", "file", "line", "fix", "proof", "ask_first", "evidence", "cause", "expected")}
        b.update(area=area_of(f), state="fixed" if done == "fixed" else "proven" if f["verdict"] == "verified" else "checking", fixing=done, affects=[x["id"] for x in f["affects"]])
        if r:
            b["replay"] = dict(r, media={k: "bugs/%s/%s" % (f["id"], n) for k, n in (("marked", "marked.png"), ("shot", "shot.png"), ("video", "replay.webm"), ("video", "replay.mp4"))
                                      if os.path.exists(os.path.join(folder, n))})
        bugs.append(b)
    areas = []
    for key, name in AREAS:
        ts, bs = [t for t in tests if t["area"] == key], [b for b in bugs if b["area"] == key]
        proven = [b for b in bs if b["state"] == "proven"]
        c = {k: sum(t["status"] == k for t in ts) for k in ("pass", "fail", "flaky", "running", "waiting", "asking", "skipped")}
        state = ("bad" if c["fail"] or any(b["severity"] in ("critical", "high") for b in proven) else
                 "warn" if c["flaky"] or proven or key == "screens" and any(b["status"] in ("bad", "warn") for b in browsers.view(d)) else "running" if c["running"] else "asking" if c["asking"] else
                 "waiting" if c["waiting"] else "checking" if bs else "good" if c["pass"] else "none")
        areas.append({"key": key, "name": name, "state": state, "tests": c, "total": len(ts), "bugs": len(proven), "checking": sum(b["state"] == "checking" for b in bs)})
    return {"feature": meta["feature"], "mode": meta["mode"], "commit": meta["commit"], "dirty": meta["dirty"], "started": meta["started"],
            "updated": meta.get("ended") or time.time(), "status": meta["status"], "sum": s, "looked": looked(d), "hurt": hurt(d), "areas": areas, "bugs": bugs,
            "tests": [{k: t.get(k) for k in ("id", "name", "area", "layer", "priority", "status", "seconds", "note")} for t in sorted(tests, key=order)],
            "flows": [{"id": f["id"], "name": f["name"], "priority": f["priority"], "status": next((t["status"] for t in tests if t["id"] == "flow-" + f["id"]), "none")}
                      for f in sorted(u.flows(), key=lambda f: f["priority"])],
            "metrics": [dict(m, area=metric_area(m), past=[h[n] for h in past if n in h]) for n, m in sorted(metrics.items())],
            "pace": u.lines(os.path.join(d, "pace.jsonl"))[-240:], "cores": os.cpu_count(),
            "covered": table(d), "targets": target.view(d), "versus": versus(d), "trace": traces(d), "network": u.rjson(os.path.join(d, "network.json"), []), "learn": learn.view(d), "browsers": browsers.view(d), "contract": u.rjson(os.path.join(d, "contract.json"), []), "attacks": u.rjson(os.path.join(d, "attack.json"), []), "goal": meta.get("goal"), "actions": actions(d, tests, bugs),
            "updates": u.lines(os.path.join(d, "updates.jsonl"))[-30:]}


def build(d):
    """Write the page, its data and media. The same folder works as a local page and as an artifact."""
    out = os.path.join(d, "dashboard")
    os.makedirs(out, exist_ok=True)
    shutil.copy2(os.path.join(u.HERE, "dashboard.html"), os.path.join(out, "index.html"))
    text = redact(json.dumps(data(d), sort_keys=True)).replace("<", "\\u003c")
    tmp = os.path.join(out, ".data.tmp")
    with open(tmp, "w") as f:
        f.write("window.UT=" + text + ";\n")
    os.replace(tmp, os.path.join(out, "data.js"))
    return out


def served(out):
    keep = [os.path.join(out, n) for n in ("index.html", "data.js")]
    keep += [p for n in ("marked.png", "shot.png", "replay.webm", "replay.mp4") for p in glob.glob(os.path.join(out, "bugs", "*", n))] + glob.glob(os.path.join(out, "network", "*", "*.png")) + glob.glob(os.path.join(out, "browsers", "*", "*.png"))
    return {os.path.relpath(p, out): hashlib.sha256(open(p, "rb").read()).hexdigest() for p in keep if os.path.exists(p)}


def show_upload(d, out):
    """Name exactly the files that changed since the last upload."""
    sent = u.rjson(os.path.join(d, "sent.json"), {})
    now = served(out)
    files = [{"as": k, "path": os.path.join(out, k)} for k, h in sorted(now.items()) if sent.get("files", {}).get(k) != h]
    u.wjson(os.path.join(d, "sending.json"), now)
    print("dashboard: " + os.path.join(out, "index.html"))
    print("upload: " + json.dumps({"slug": sent.get("slug"), "base_version": sent.get("version"), "files": files}))


def cmd_dashboard(a):
    """Refresh the dashboard and list the files to upload. --sent SLUG VERSION records an upload."""
    d = u.run_dir(a)
    if a.sent:
        u.wjson(os.path.join(d, "sent.json"), {"slug": a.sent[0], "version": a.sent[1], "files": u.rjson(os.path.join(d, "sending.json"), {})})
        print("saved")
        return
    show_upload(d, build(d))


def register(add):
    add("plan", cmd_plan, ("--show", {"action": "store_true"}))
    add("choose", cmd_choose, ("layer", {"choices": list(ASK)}), ("answer", {"choices": ["yes", "no", "here", "github", "both", "neither"]}))
    add("step", cmd_step, ("id", {}), ("status", {"choices": ["running", "pass", "fail", "skipped"]}), ("--note", {"default": ""}))
    add("pace", cmd_pace)
    add("run", cmd_run, ("--max", {"type": int, "help": "never more than this at once"}))
    add("status", cmd_status)
    add("update", cmd_update, ("--minutes", {"type": float, "default": 7}))
    add("ci", cmd_ci)
    add("replay", cmd_replay, ("id", {}), ("--flow", {"help": "browser steps, see references/replay.md"}),
        ("--shows", {"help": "command that exits 0 when the bug shows"}), ("--reset", {"help": "command that restores the data before each try"}),
        ("--times", {"type": int, "default": 2}), ("--url", {}), ("--allow-host", {}), ("--browser", {"choices": ["firefox", "webkit"], "help": "for a bug that shows only there. The user must have chosen it"}),
        ("--device", {"help": "Android device, when several are connected"}), ("--allow-device", {"help": "a real phone, only after the user said yes"}))
    add("dashboard", cmd_dashboard, ("--sent", {"nargs": 2, "metavar": ("SLUG", "VERSION")}))
