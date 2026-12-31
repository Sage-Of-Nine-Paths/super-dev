#!/usr/bin/env python3
"""ultimate-testing runner. Python 3.9+, standard library only. macOS, Linux, WSL.

State lives in <repo>/.ultimate-testing/ (hidden from git through .git/info/exclude).
App source is never edited. Every command and finding is logged.
Run `ut.py help` for commands.
"""
import argparse, dis, errno, fcntl, glob, hashlib, importlib, io, json, os, platform, re, shutil, signal, socket, statistics
import subprocess, sys, tarfile, time, unicodedata, urllib.error, urllib.request, uuid, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
SEV = ["critical", "high", "medium", "low"]
KINDS = ["flow", "bug", "security", "performance", "memory", "dead-code", "incomplete", "simplify", "prompt", "ux", "hardening"]
STALE_HOURS = 6
MIN_FREE_GB = 2
NODE = (22, 19)  # the lowest Node that every pinned tool runs on. Lighthouse asks for the most


def die(msg, code=2):
    print("error: " + msg, file=sys.stderr)
    sys.exit(code)


def git(*a, cwd=None, check=True, env=None, data=None):
    plain = [x for k in ("diff.noprefix", "diff.mnemonicPrefix", "color.diff") for x in ("-c", k + "=false")]  # the user's settings must not change what we read
    try:
        p = subprocess.run(["git", *plain, *a], cwd=cwd, input=data, capture_output=True, env=env)
    except FileNotFoundError:
        die("git is not installed, and this command needs it")
    if check and p.returncode:
        die("git %s: %s" % (a[0], p.stderr.decode(errors="replace").strip()))
    return p.stdout if data is not None or "--binary" in a or "-z" in a else p.stdout.decode(errors="replace").strip()


def find_root():
    """Main checkout root, also when called from inside one of our worktrees."""
    if os.environ.get("UT_ROOT"):
        return os.environ["UT_ROOT"]
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):  # no repo, or no git at all
        top = os.getcwd()
    return top.split(os.sep + ".ultimate-testing" + os.sep)[0]


ROOT = os.path.realpath(find_root())
HOME = os.path.join(ROOT, ".ultimate-testing")
IS_GIT = os.path.exists(os.path.join(ROOT, ".git"))


def rjson(p, default=None):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def wjson(p, d):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = "%s.%s.tmp" % (p, uuid.uuid4().hex[:6])
    with open(tmp, "w") as f:
        json.dump(d, f, indent=2, sort_keys=True)
    os.replace(tmp, p)


def append(p, d):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "ab+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        put(f, d)


def put(f, d):
    """One record at the end of a file that is open as ab+ and locked."""
    cut = f.seek(0, 2) and (f.seek(-1, 2), f.read(1))[1] != b"\n"  # a writer that was killed left half a line: do not join it
    f.write(("\n" if cut else "").encode() + (json.dumps(d, sort_keys=True) + "\n").encode())
    f.flush()


def lines(p):
    out = []
    try:
        with open(p) as f:
            for l in f:
                try:
                    out.append(json.loads(l))
                except ValueError:
                    pass  # a probe killed mid-write leaves one partial line
    except OSError:
        pass
    return out


checked = False


def not_shipped():
    """The state names commands that ut runs, so it must be written on this computer. icase: macOS and Windows open .Ultimate-Testing too."""
    shipped = IS_GIT and git("ls-files", "--", ":(icase).ultimate-testing", cwd=ROOT, check=False)
    if shipped:
        die("git tracks files in .ultimate-testing/, so they came with the code:\n  %s\nTell the user. Do not use them. "
            "Take them out with `git rm -r --cached .ultimate-testing`, delete them, then start again." % "\n  ".join(shipped.split("\n")[:10]))


def run_dir(a=None):
    global checked
    checked = checked or not_shipped() or True
    rid = (getattr(a, "run", None) if a else None) or os.environ.get("UT_RUN")
    if not rid:
        try:
            with open(os.path.join(HOME, "current")) as f:
                rid = f.read().strip()
        except OSError:
            die("no run yet. Start with: ut.py init --feature NAME")
    d = os.path.join(HOME, "runs", rid)
    if not os.path.isdir(d):
        die("unknown run " + rid)
    for sub in ("logs", "raw"):  # cleanup takes these away
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    return d


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40] or "x"


def free_gb():
    return shutil.disk_usage(ROOT).free / 1e9


def total_ram_gb():
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9
    except (ValueError, OSError):
        return 8


# ---------- run lifecycle

def make_home():
    """The state folder, hidden from git."""
    os.makedirs(HOME, exist_ok=True)
    os.chmod(HOME, 0o700)  # logs hold what the app printed, so other users of this computer stay out
    if IS_GIT:
        ex = git("rev-parse", "--path-format=absolute", "--git-path", "info/exclude", cwd=ROOT)
        os.makedirs(os.path.dirname(ex), exist_ok=True)
        have = open(ex).read() if os.path.exists(ex) else ""
        if ".ultimate-testing/" not in have.split("\n"):
            with open(ex, "a") as f:
                f.write(("" if not have or have.endswith("\n") else "\n") + ".ultimate-testing/\n")


def cmd_init(a):
    not_shipped()
    make_home()
    base = a.base and git("rev-parse", "--verify", "-q", a.base + "^{commit}", cwd=ROOT, check=False)
    if a.base and not base:
        die("no such commit: " + a.base)
    clean(all_runs=False)
    rid = time.strftime("%Y%m%d-%H%M%S-") + slug(a.feature) + "-" + uuid.uuid4().hex[:4]
    d = os.path.join(HOME, "runs", rid)
    os.makedirs(os.path.join(d, "logs"))
    os.makedirs(os.path.join(d, "raw"))
    cores = os.cpu_count() or 2
    slots = max(1, min(6, cores - 2, int(total_ram_gb() // 2.5)))
    machine = hashlib.sha256(("%s|%s|%s" % (platform.node(), platform.machine(), cores)).encode()).hexdigest()[:8]
    wjson(os.path.join(d, "run.json"), {
        "id": rid, "feature": a.feature, "goal": a.goal, "mode": a.mode, "started": time.time(), "status": "active",
        "commit": git("rev-parse", "--short", "HEAD", cwd=ROOT, check=False) if IS_GIT else None,
        "dirty": bool(git("status", "--porcelain", cwd=ROOT)) if IS_GIT else None,
        "base": base, "machine": machine, "slots": slots, "browsers": sorted(set(a.browsers or []))})
    with open(os.path.join(HOME, "current"), "w") as f:
        f.write(rid)
    begin_telemetry(d, a)
    print("run %s\n%s(%d cores, %.0f GB RAM)\ndisk free: %.1f GB" %
          (rid, "" if a.mode == "quick" else "parallel experts: %d " % slots, cores, total_ram_gb(), free_gb()))
    import guard
    far = guard.scan()
    if far:
        print(guard.tell(far))
    if not os.path.exists(os.path.join(HOME, "flows.json")):
        print("next: write map.md and flows.json in %s" % HOME)


# ---------- telemetry: how the run itself went, in a folder outside the repo

PHASES = ["start", "before and change", "measure", "after the change", "experts", "verify", "targets", "fix", "report"]
LEAD = ("verify", "targets", "report")  # only the lead begins these. A mark that an expert sees would make it look like the lead


def quietly(fn):
    """Telemetry never breaks a run."""
    def safe(*a):
        if os.environ.get("UT_TELEMETRY") == "off":
            return None
        try:
            return fn(*a)
        except Exception as e:
            print("telemetry not saved: %s: %s" % (type(e).__name__, e), file=sys.stderr)
    return safe


@quietly
def begin_telemetry(d, a):
    import telemetry
    was = os.getcwd()
    os.chdir(ROOT)
    try:
        t = os.path.join(telemetry.repo_home(), "testing", os.path.basename(d))
    finally:
        os.chdir(was)
    print("telemetry %s\n%s" % (t, telemetry.event(t, "start", step=PHASES[0], feature=a.feature, size=a.mode, version=telemetry.version())))
    with open(os.path.join(d, "telemetry.txt"), "w") as f:
        f.write(t)


def telemetry_dirs(a):
    """The run, its folder outside the repo, and the folders of fixes that were made after its end."""
    try:
        rid = a.run or os.environ.get("UT_RUN")
        if not rid:
            with open(os.path.join(HOME, "current")) as f:
                rid = f.read().strip()
        d = os.path.join(HOME, "runs", rid)
        with open(os.path.join(d, "telemetry.txt")) as f:
            t = f.read()
    except OSError:
        return None, None, []
    return d, t, sorted(glob.glob(glob.escape(t) + "-fix*"))


def ended(t):
    return any(e["kind"] == "finish" for e in lines(os.path.join(t, "events.jsonl")))


@quietly
def log_phase(a, t, began, ran):
    import live
    import telemetry
    if ended(t):
        return
    steps = [e for e in lines(os.path.join(t, "events.jsonl")) if e.get("step")]
    now = steps[-1]["step"]
    new = {"verdict": "verify", "target": "targets", "remember": "report"}.get(a.c)
    if a.c == "gate":
        new = {"before": "before and change", "after": "after the change"}.get(a.label)
    elif a.c == "step" and a.id.endswith("-review") and a.status == "running":
        new = "targets" if live.role(a.id[:-7]) == "product" else "experts"
    elif a.c == "fix" and a.do != "list":
        new = "fix"
    if not new and now == PHASES[0] and ran:
        new = "measure"
    if new and PHASES.index(new) > PHASES.index(now):
        mark = telemetry.event(t, "step", at=max(began, steps[-1]["at"]), step=new)
        if new in LEAD and a.c != "step":
            print("phase %s, %s" % (new, mark))


@quietly
def log_command(a, began, code):
    import telemetry
    d, t, fixes = telemetry_dirs(a)
    if not t or a.c == "stats":
        return
    done = ended(t)
    if a.c == "fix" and done and a.do != "list":
        if a.do == "start" and (not fixes or ended(fixes[-1])):
            fixes.append("%s-fix%02d" % (t, len(fixes) + 1))
            telemetry.event(fixes[-1], "start", at=began, step="fix", version=telemetry.version())
        t = fixes[-1] if fixes else t
    ok = code in (0, 1, 3)  # 1 is a bad result and 3 is "cannot tell". Both are answers
    telemetry.event(t, "command", name=a.c, ok=ok, code=code, ms=round((time.time() - began) * 1000))
    if not ok:
        return
    if not done:
        log_phase(a, t, began, any(os.path.exists(os.path.join(d, x + ".jsonl")) for x in ("commands", "metrics", "tests")))
        if a.c == "finish":
            end_telemetry(d, t)
    elif t in fixes and not ended(t):
        if a.do == "apply":
            print("phase apply and final check, " + telemetry.event(t, "step", step="apply and final check"))
        elif a.do == "final" and code == 0:
            end_telemetry(d, t)


def telemetry_info(d, t):
    r = rjson(os.path.join(d, "run.json"))
    return {"name": r["feature"] + ("" if os.path.basename(t) == r["id"] else " (fix)"), "kind": "test", "size": r["mode"]}


def end_telemetry(d, t):
    """What became of each finding, the numbers, and the summary."""
    import fix
    import live
    import telemetry
    fixes, after = fix.states(d), os.path.basename(t) != os.path.basename(d)
    since = lines(os.path.join(t, "events.jsonl"))[0]["at"]
    for f in tally(d):
        x = fixes.get(f["id"], {})
        fixed = x.get("state") == "fixed"
        if after and not (fixed and x["done"] >= since):
            continue
        what = "fixed" if fixed else {"verified": "reported", "duplicate": "refused", "rejected": "wrong"}.get(f["verdict"], "wrong" if f["consensus"] == "dropped" else None)
        if what:
            telemetry.finding(t, live.role(f["expert"]), f["severity"], what, f["title"])
    if not after:
        for n, m in metrics(d).items():
            if not m.get("busy"):
                telemetry.measure(t, n, m["value"], m["unit"], "before" if m.get("side") == "before" else "after")
            if "before" in m:
                telemetry.measure(t, n, m["before"], m["unit"], "before")
        tests = [x["status"] for x in live.view(d) if x["layer"] != "review"]
        for n, k in (("passed", "pass"), ("failed", "fail"), ("unsteady", "flaky")):
            telemetry.measure(t, "tests " + n, tests.count(k), "count")
        telemetry.measure(t, "tests not run", sum(x not in ("pass", "fail", "flaky") for x in tests), "count")
        gate = {(g["label"] == "before", g["flow"]): g["ok"] for g in lines(os.path.join(d, "gate.jsonl"))}
        for before in {b for b, _ in gate}:
            telemetry.measure(t, "flows that work", sum(ok for (b, _), ok in gate.items() if b == before), "count", "before" if before else "after")
    print("telemetry %s\n%s" % (t, telemetry.event(t, "finish")))
    sys.stdout.flush()
    telemetry.summary(t, telemetry_info(d, t))


def cmd_stats(a):
    """Time, tokens and cost of this run, per phase and agent, and what became of the findings. --all: every run of both skills."""
    import telemetry
    if a.all:
        return print(telemetry.compare())
    d, t, fixes = telemetry_dirs(a)
    if not t:
        die("no telemetry for this run")
    for x in [t, *fixes]:
        print("%ssaved in %s\n" % (telemetry.page(telemetry.summary(x, telemetry_info(d, x))), x))


def link_deps(src, dst, tree):
    """Links a dependency folder into a copy. Workspace packages in it lead back into the repo, so those must point into the copy."""
    top, home = os.path.join(ROOT, "node_modules") + os.sep, {}
    entries = list(os.scandir(src)) if (src + os.sep).startswith(top) else []
    for e in entries:
        real = os.path.realpath(e.path)
        if e.is_symlink() and real.startswith(ROOT + os.sep) and not real.startswith(top):
            home[e.name] = os.path.join(tree, os.path.relpath(real, ROOT))
    scopes = [e.name for e in entries if e.name[0] == "@" and e.is_dir() and not e.is_symlink()]
    if not home and not scopes:
        return os.symlink(src, dst)
    os.makedirs(dst)
    for e in entries:
        if e.name in scopes:
            link_deps(e.path, os.path.join(dst, e.name), tree)
        else:
            os.symlink(home.get(e.name, e.path), os.path.join(dst, e.name))


def cmd_worktree(a):
    """A private copy that includes uncommitted work. Dependency folders are linked, not copied."""
    if not IS_GIT:
        die("not a git repo: run this expert read-only in the main folder")
    size = sum(os.path.getsize(p) for f in git("ls-files", "-z", cwd=ROOT).decode(errors="replace").split("\0") if f for p in [os.path.join(ROOT, f)] if os.path.isfile(p)) / 1e9
    need = min(MIN_FREE_GB, 0.5 + 3 * size)  # a small repo needs little, and half a GB always stays free
    if free_gb() < need:
        die("under %.1f GB free: run this expert read-only in the main folder" % need)
    d = run_dir(a)
    path = os.path.join(HOME, "worktrees", os.path.basename(d), slug(a.name))
    ref = getattr(a, "merge", None)
    if ref:
        git("rev-parse", "--verify", "-q", ref + "^{commit}", cwd=ROOT)
        if git("rev-list", "--count", "HEAD.." + ref, cwd=ROOT) == "0":
            print("nothing to merge: your code already has all of " + ref)
            return
        if os.path.exists(path):
            die("a copy named %s exists. Give another name" % a.name)
    if os.path.exists(path):
        print(path)
        return
    git("worktree", "add", "--detach", "-q", path, "HEAD", cwd=ROOT)
    diff = git("diff", "HEAD", "--binary", "--no-ext-diff", "--no-textconv", cwd=ROOT)
    if diff:
        try:
            git("apply", "--whitespace=nowarn", "-", cwd=path, data=diff)
        except SystemExit:  # a copy without the user's edits must not be handed out by the next call
            git("worktree", "remove", "--force", path, cwd=ROOT, check=False)
            raise
    for f in git("ls-files", "--others", "--exclude-standard", "-z", cwd=ROOT).decode().split("\0"):
        if f and os.path.isfile(os.path.join(ROOT, f)):
            dst = os.path.join(path, f)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, f), dst)
    if ref:
        merge_into(path, ref)
    if os.path.isdir(os.path.join(HOME, "checks")):  # so `ut gate --cwd COPY` works there
        shutil.copytree(os.path.join(HOME, "checks"), os.path.join(path, ".ultimate-testing", "checks"))
    for m in re.findall(r"^160000 \S+ \d\t(.+)$", git("ls-files", "-s", cwd=path), re.M):
        print("NOTE: the submodule %s is empty in this copy. Fill it with: git -C '%s' submodule update --init '%s'" % (m, path, m), file=sys.stderr)
    linked = []
    for name in a.link or ["node_modules", ".venv", "venv", "vendor"]:
        src, dst = os.path.join(ROOT, name), os.path.join(path, name)
        if os.path.isdir(src) and not os.path.exists(dst):
            link_deps(src, dst, path)
            linked.append(name)
    append(os.path.join(d, "worktrees.jsonl"),
           {"name": slug(a.name), "path": path, "linked": linked, "tree": snapshot(path, linked)})
    print(path)


def merge_into(path, ref):
    """The user's work and `ref` together, in the copy only."""
    own = ["-c", "user.name=ut", "-c", "user.email=ut@localhost", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=" + os.devnull]
    git("add", "-A", cwd=path)
    git(*own, "commit", "-q", "--allow-empty", "-m", "work in progress", cwd=path)
    p = subprocess.run(["git", *own, "merge", "-q", "--no-edit", ref], cwd=path, capture_output=True, text=True)
    if p.returncode:
        clash = git("diff", "--name-only", "--diff-filter=U", cwd=path)
        git("worktree", "remove", "--force", path, cwd=ROOT, check=False)
        die("MERGE CONFLICT with %s in:\n  %s" % (ref, clash.replace("\n", "\n  ")) if clash else "git merge: " + (p.stderr or p.stdout).strip())


def snapshot(path, linked):
    skip = git("check-ignore", "--", *linked, cwd=path, check=False).split("\n") if linked else []  # git refuses to exclude what it already ignores
    git("add", "-A", "--", ".", *[":(exclude)" + l for l in linked if l not in skip], cwd=path)
    return git("write-tree", cwd=path)


def drop_worktree(d, w):
    """Save whatever the expert changed as a patch, then remove the copy."""
    if not os.path.realpath(w["path"]).startswith(os.path.join(HOME, "worktrees") + os.sep):
        return False
    if os.path.isdir(w["path"]):
        snapshot(w["path"], w["linked"])
        patch = git("diff", "--cached", "--binary", "--no-ext-diff", "--no-textconv", w["tree"], cwd=w["path"])
        if patch:
            os.makedirs(os.path.join(d, "patches"), exist_ok=True)
            name, n = w["name"], 1
            while os.path.exists(os.path.join(d, "patches", name + ".patch")):  # an earlier copy had the same name
                n += 1
                name = "%s-%d" % (w["name"], n)
            with open(os.path.join(d, "patches", name + ".patch"), "wb") as f:
                f.write(patch)
        for l in w["linked"]:
            p = os.path.join(w["path"], l)
            if os.path.islink(p):
                os.unlink(p)
        git("worktree", "remove", "--force", w["path"], cwd=ROOT)
        return True
    git("worktree", "remove", "--force", w["path"], cwd=ROOT, check=False)  # its folder is gone. Never `prune`: that also forgets the user's own worktrees on a disk that is not connected
    return False


def proc_sig(pid):
    p = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True)
    return p.stdout.strip()


def end(p, grace=5):
    """Stop a command we started and everything below it. Nested `ut` commands start their own groups, so one kill does not reach them."""
    rows = [l.split() for l in subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True).stdout.splitlines()]
    below, todo = set(), {str(p.pid)}
    while todo:
        below |= todo
        todo = {r[0] for r in rows if r[1] in todo} - below
    sigs = {int(x): proc_sig(x) for x in below}
    for sg, wait in ((signal.SIGTERM, grace), (signal.SIGKILL, 1)):  # the first lets them remove their copies and apps
        try:
            os.killpg(p.pid, sg)
        except OSError:
            pass
        until = time.time() + wait
        while time.time() < until:
            p.poll()
            try:
                os.killpg(p.pid, 0)
            except OSError:
                break
            time.sleep(0.05)
    for x, sig in sigs.items():
        if x != p.pid and sig and proc_sig(x) == sig:
            try:
                os.kill(x, signal.SIGKILL)
            except OSError:
                pass
    p.wait()


def stop_procs(d, name=None):
    n = 0
    for s in lines(os.path.join(d, "procs.jsonl")):
        if (name is None or s["name"] == name) and s["sig"] and proc_sig(s["pid"]) == s["sig"]:  # same pid AND same start time: ours
            for sg, wait in ((signal.SIGTERM, 3), (signal.SIGKILL, 1)):
                try:
                    os.killpg(s["pid"], sg)
                except OSError:
                    break
                end = time.time() + wait
                while time.time() < end and proc_sig(s["pid"]) == s["sig"]:
                    time.sleep(0.05)
            n += 1
    return n


def clean(all_runs=False, only=None):
    freed = before = free_gb()
    trees = procs = 0
    for d in sorted(glob.glob(os.path.join(HOME, "runs", "*"))):
        meta = rjson(os.path.join(d, "run.json"), {})
        stale = time.time() - meta.get("started", 0) > STALE_HOURS * 3600
        if only and d != only or not (only or all_runs or stale or meta.get("status") == "done"):
            continue
        procs += stop_procs(d)
        for w in lines(os.path.join(d, "worktrees.jsonl")):
            trees += drop_worktree(d, w)
        parent = os.path.join(HOME, "worktrees", os.path.basename(d))
        if os.path.isdir(parent) and not os.listdir(parent):
            os.rmdir(parent)
        keep_evidence(d)
        if meta.get("status") == "active":
            meta["status"] = "abandoned"
            wjson(os.path.join(d, "run.json"), meta)
    freed = free_gb() - before
    if trees or procs:
        print("cleaned: %d worktrees, %d processes, %.2f GB freed" % (trees, procs, max(freed, 0)))
    return trees


def keep_evidence(d):
    """Keep small files that findings cite, without passwords and tokens. Delete the other raw output."""
    import recall
    plan = os.path.join(d, "plan.json")  # its commands are not run again once the run is over
    text = open(plan).read() if os.path.exists(plan) else ""
    if recall.hide(text) != text:
        with open(plan, "w") as f:
            f.write(recall.hide(text))
    if not (os.path.isdir(os.path.join(d, "raw")) or os.path.isdir(os.path.join(d, "logs"))):
        return
    ev = os.path.join(d, "evidence")
    said = [str(e) for f in lines(os.path.join(d, "findings.jsonl")) for e in f.get("evidence", [])] + [str(v.get("proof")) for v in lines(os.path.join(d, "verdicts.jsonl"))]
    cited = {os.path.basename(x.rstrip(".")) for x in re.findall(r"[\w./@-]+", "\n".join(said))}  # a log named inside a sentence counts too
    for frames in glob.glob(os.path.join(d, "raw", "**", "frames"), recursive=True):
        pics = glob.glob(os.path.join(frames, "*.jpg"))
        if pics and sum(map(os.path.getsize, pics)) < 5e7:
            os.makedirs(ev, exist_ok=True)
            name = os.path.relpath(os.path.dirname(frames), os.path.join(d, "raw")).replace(os.sep, "__")
            with zipfile.ZipFile(os.path.join(ev, "screens-%s.zip" % name), "w") as z:
                for f in sorted(pics) + [os.path.join(os.path.dirname(frames), "frames.json")]:
                    if os.path.exists(f):
                        z.write(f, os.path.basename(f))
    for sub in ("logs", "raw"):
        for p in glob.glob(os.path.join(d, sub, "**"), recursive=True):
            rel = os.path.relpath(p, d)
            if os.path.isfile(p) and (os.path.basename(p) in cited or "contact-sheet" in p):
                if os.path.getsize(p) < 5e6:
                    os.makedirs(ev, exist_ok=True)
                    try:
                        with open(p, encoding="utf-8") as f, open(os.path.join(ev, rel.replace(os.sep, "__")), "w") as out:
                            out.write(recall.hide(f.read()))
                    except UnicodeDecodeError:  # a picture or an archive
                        shutil.copy2(p, os.path.join(ev, rel.replace(os.sep, "__")))
        shutil.rmtree(os.path.join(d, sub), ignore_errors=True)


def cmd_clean(a):
    if not clean(all_runs=a.all or a.purge):  # its folders go, so its programs and copies must go first
        print("no worktrees to clean")
    if a.all:
        print("--all also closed the current run. Start again with ut init before you test more.")
    if a.tools:
        shutil.rmtree(CACHE, ignore_errors=True)
        print("removed " + CACHE)
    if a.purge:
        for p in os.listdir(HOME) if os.path.isdir(HOME) else []:
            if p != "memory":  # the bug memory of a folder without git
                p = os.path.join(HOME, p)
                shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
        if os.path.isdir(HOME) and not os.listdir(HOME):
            os.rmdir(HOME)
        import recall
        print("removed %s. The bug memory stays in %s. Ask the user before you delete that too." % (HOME, recall.store()))


# ---------- running things

def probe_env(env, probe, d, name, measure=(), cwd=None):
    out = os.path.join(d, "raw", "probe-" + slug(name))
    shutil.rmtree(out, ignore_errors=True)  # a reused name starts fresh
    os.makedirs(out)
    env["UT_OUT"] = out
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=cwd, capture_output=True, text=True).stdout.strip()
    env["UT_APP"] = os.path.realpath(top or cwd or ".")
    for m in measure or ():
        env[{"cpu": "UT_CPU", "cover": "UT_COVER", "leak": "UT_FORCE_GC"}[m]] = "1"
    p = os.path.join(HERE, "probes")
    if probe == "node":
        env["NODE_OPTIONS"] = (env.get("NODE_OPTIONS", "") + ' --require "%s"' % os.path.join(p, "node.cjs")).strip()
    elif probe == "python":
        env["PYTHONPATH"] = os.pathsep.join(x for x in (os.path.join(p, "py"), env.get("PYTHONPATH")) if x)
    return env


def base_env(d):
    return dict(os.environ, UT_ROOT=ROOT, UT_RUN=os.path.basename(d), UT_RAW=os.path.join(d, "raw"))


def cmd_exec(a):
    """Run, log and time one command. --exclusive waits until no other logged command runs."""
    if not a.cmd:
        die("usage: ut.py exec --name N -- command")
    d = run_dir(a)
    env = base_env(d)
    if a.probe:
        env = probe_env(env, a.probe, d, a.name, a.measure, a.cwd)
    log = os.path.join("logs", "%s-%s.log" % (slug(a.name), uuid.uuid4().hex[:4]))
    lock = open(os.path.join(HOME, "bench.lock"), "a")
    t = time.monotonic()
    if not os.environ.get("UT_LOCKED"):  # a nested exec would wait for itself
        fcntl.flock(lock, fcntl.LOCK_EX if a.exclusive else fcntl.LOCK_SH)
    env["UT_LOCKED"] = "1"
    waited = time.monotonic() - t
    t = time.monotonic()
    with open(os.path.join(d, log), "wb") as f:
        p = subprocess.Popen(a.cmd, stdout=f, stderr=subprocess.STDOUT, env=env, cwd=a.cwd, start_new_session=True)
        try:
            code = p.wait(a.timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt, SystemExit):  # SystemExit: a stop sent to this command
            for sg in (signal.SIGTERM, signal.SIGINT):
                signal.signal(sg, signal.SIG_IGN)  # a second stop must not cut the clean-up short
            end(p)
            code = 124
    lock.close()
    took = time.monotonic() - t
    import recall
    append(os.path.join(d, "commands.jsonl"), {"name": a.name, "cmd": recall.hide_cmd(a.cmd), "exit": code, "seconds": round(took, 3),
                                               "waited": round(waited, 3), "log": log, "exclusive": a.exclusive, "cwd": os.path.realpath(a.cwd or "."), "t": time.time()})
    with open(os.path.join(d, log), errors="replace") as f:
        tail = f.read()[-a.tail:]
    print(tail.rstrip())
    print("[exit %d, %.2fs, log %s]" % (code, took, log))
    sys.exit(code)


def run_ut(cmd, **kw):
    """subprocess.run for another ut command. On a stop, run() would kill it at once. This lets it end what it started first."""
    p = subprocess.Popen(cmd, **kw)
    try:
        out, err = p.communicate()
    except BaseException:
        p.terminate()
        try:
            p.wait(30)  # its own stop takes 6 s and one look at each process below it
        except subprocess.TimeoutExpired:
            p.kill()
        raise
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)


def run_group(cmd, timeout=None, data=None, **kw):
    """subprocess.run with output kept, in a process group of its own. A stop or a timeout ends all that the command started."""
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True, **kw)
    try:
        out, err = p.communicate(data, timeout=timeout)
    except BaseException:
        end(p, 1)
        raise
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)


def cmd_serve(a):
    """Start an app in the background, wait until it answers, and remember it for cleanup."""
    import sample
    d = run_dir(a)
    if a.ready:
        sample.check_local(a.ready)  # the app starts here, so it answers here
    if a.ready and sample.port_open(a.ready):
        die("something already listens at %s, so this would test the wrong app. Stop it, or pick a port with: ut port" % a.ready)
    env = base_env(d)
    if a.probe:
        env = probe_env(env, a.probe, d, a.name, a.measure, a.cwd)
    log = os.path.join(d, "logs", slug(a.name) + "-serve.log")
    began = time.monotonic()
    with open(log, "ab") as f:
        p = subprocess.Popen(a.cmd, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             env=env, cwd=a.cwd, start_new_session=True)
    append(os.path.join(d, "procs.jsonl"), {"name": a.name, "pid": p.pid, "sig": proc_sig(p.pid), "probed": bool(a.probe) and (urllib.parse.urlsplit(a.ready or "").port or "unknown")})
    if not a.ready:
        stop, ok = time.monotonic() + (a.timeout if a.ready_cmd else 1), False
        while time.monotonic() < stop and not ok and not (p.poll() if a.ready_cmd else p.poll() is not None):  # ending with 0 can mean that it went to the background
            time.sleep(0.2)
            ok = bool(a.ready_cmd) and subprocess.run(a.ready_cmd, shell=True, cwd=a.cwd, env=base_env(d), capture_output=True).returncode == 0
        code = p.poll()
        if code or not ok and (a.ready_cmd or code == 0):
            end(p)
            print(open(log, errors="replace").read()[-1500:])
            die("it stopped at once, with exit %d" % code if code else "--ready-cmd never ended with 0, so it was stopped" if a.ready_cmd else "it ended with 0 at once. If it went to the background, give --ready-cmd")
        print("%s pid %d, log %s" % ("ready" if ok else "started", p.pid, os.path.relpath(log, d)))
        if code == 0:
            print("It went to the background by itself, so `ut stop` cannot end it. Stop it with its own command when you are done.")
        return
    try:
        r = sample.wait_ready(a.ready, p, began, a.timeout)
    except BaseException:  # stopped while it waits
        end(p)
        raise
    if not r:
        end(p)  # else it lives on, and may take the port later
        print(open(log, errors="replace").read()[-1500:])
        die("app did not become ready, so it was stopped")
    print("ready pid %d status %d, port open after %.2f s, first answer after %.2f s, log %s" % (p.pid, r[2], r[0], r[1], os.path.relpath(log, d)))
    if not a.probe and r[2] < 500:  # the probe slows the start
        save_metric(d, a.name + ".start_port", round(r[0], 3), "s")
        save_metric(d, a.name + ".start_answer", round(r[1], 3), "s")


def cmd_stop(a):
    """Stop one app started with serve. Other experts' apps keep running."""
    print("stopped %d" % stop_procs(run_dir(a), a.name))


def cmd_port(a):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        print(s.getsockname()[1])


# ---------- measuring

def pct(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, max(0, int(-(-len(v) * p // 100)) - 1))]


def cmd_load(a):
    """k6 at a fixed rate, alone on the machine. Prints latency and saves it as metrics."""
    import sample
    d = run_dir(a)
    sample.check_local(a.url, a.allow_host)  # before the first request
    try:
        sample.ask(urllib.request.Request(a.url, method="HEAD"), timeout=5).close()
    except urllib.error.HTTPError:
        pass  # it answered
    except OSError as e:
        die("%s does not answer: %s" % (a.url, e))
    out = os.path.join(d, "raw", "load-%s.json" % slug(a.name))
    if os.path.exists(out):
        os.remove(out)  # a failed run must not hand back the last numbers
    env = {"URL": a.url, "RATE": a.rate, "SECONDS": a.seconds, "METHOD": a.method, "OUT": out, "FROM": a.first}
    env.update({k: v for k, v in (("BODY", a.body), ("HEADERS", a.headers), ("ALLOW_HOST", a.allow_host)) if v})
    cmd = [sys.executable, os.path.abspath(__file__), "tool", "k6", "--", "run", "-q"]
    for k, v in env.items():
        cmd += ["-e", "%s=%s" % (k, v)]
    p = run_ut([sys.executable, os.path.abspath(__file__), "--run", os.path.basename(d), "exec", "--exclusive", "--name",
                        "load-" + a.name, "--timeout", str(a.seconds + 90), "--", *cmd, os.path.join(HERE, "load.k6.js")])
    r = rjson(out)
    if r and not r.get("samples"):
        die("no request was sent, so nothing was measured. See the log above")
    none = r and r["failed"] + r.get("redirects", 0) > r["samples"] * 0.01  # as in ut limits. Failed answers are often fast, so they pull the time down
    port = urllib.parse.urlsplit(a.url).port
    probed = any(s.get("probed") and s["probed"] in (port, "unknown") and s["sig"] and proc_sig(s["pid"]) == s["sig"] for s in lines(os.path.join(d, "procs.jsonl")))
    if r and probed:
        print("the app runs with a probe, which slows it, so these times are not saved. Start it without --probe to measure time.")
    elif r:
        for k in ("p50", "p95", "p99"):
            if isinstance(r["latency_ms"].get(k), (int, float)) and not none:
                save_metric(d, "%s.%s" % (a.name, k), r["latency_ms"][k], "ms")
        save_metric(d, a.name + ".failed", r["failed"], "count")
        save_metric(d, a.name + ".not_sent", r.get("not_sent", 0), "count")
    if none:
        die("%d of %d answers failed and %d were redirects, so no latency was saved" % (r["failed"], r["samples"], r.get("redirects", 0)), 1)
    sys.exit(p.returncode)


LOAD = os.getloadavg()[0]  # when this command began, so before its own work


def crowded():
    """Other programs fill the CPU. A load test raises the load by itself, so the limit after the start is higher."""
    cores = os.cpu_count() or 1
    return LOAD > cores or os.getloadavg()[0] > 2 * cores


def save_metric(d, name, value, unit, better="lower", col=None, state=None):
    """A time taken while other programs fill the CPU says little about the app, so it is marked and never compared."""
    m = {"name": name, "value": value, "unit": unit, "better": better, "side": rjson(os.path.join(d, "side.json"), "now")}
    if col:
        m["col"] = col
    if state:
        m["state"] = state  # "bad" shows as a problem in the table
    if unit in ("ms", "s") and crowded():
        m["busy"] = True
        print("%s: this computer was busy, so do not trust this time. Measure again when it is quiet." % name)
    append(os.path.join(d, "metrics.jsonl"), m)


def metrics(d):
    """One entry per name: the middle of its quiet values, and the value from before the change when this run has one."""
    by = {}
    for m in lines(os.path.join(d, "metrics.jsonl")):
        by.setdefault(m["name"], []).append(m)
    out = {}
    for n, ms in by.items():
        def side(want):
            mine = [m for m in ms if (m.get("side") == "before") == want]
            return [m for m in mine if not m.get("busy")] or mine
        now, was = side(False), side(True)
        if not now:
            now, was = was, []
        out[n] = dict(now[-1], value=round(statistics.median(m["value"] for m in now), 4), n=len(now))
        if was and not was[-1].get("busy"):
            out[n]["before"] = round(statistics.median(m["value"] for m in was), 4)
    return out


def change_text(m, old):
    """In words, and never blank when a number moved away from zero."""
    if m.get("busy"):
        return "computer was busy, measure again"
    if old is None:
        return "no earlier number"
    if old == m["value"]:
        return "same"
    how = "worse" if (m["value"] > old) == (m["better"] == "lower") else "better"
    if not old:
        return "was 0, " + how
    pct = (m["value"] - old) / abs(old) * 100
    if abs(pct) < 10 and m["unit"] != "count":  # two single runs differ this much by chance. The dashboard says it the same way
        return "about the same (%+.1f%%)" % pct
    return "%+.1f%%, %s" % (pct, how)


def cmd_metric(a):
    if a.value != a.value or abs(a.value) == float("inf"):
        die("the value must be a real number. A measurement that failed has none: leave it out and say why")
    save_metric(run_dir(a), a.name, a.value, a.unit, a.better, a.col)
    print("saved %s = %s %s" % (a.name, a.value, a.unit))


LOOP_TIMER_MS = 11  # the Node probe asks for a 10 ms timer, so an idle loop already reads about 11


def cmd_probe(a):
    """Summarise what the node or python probe saw."""
    from sample import growth
    d = run_dir(a)
    files = glob.glob(os.path.join(d, "raw", "probe-" + slug(a.name), "*.ndjson"))
    if not files:
        die("no probe output for " + a.name)
    out, seen, routes = [], [], {}
    for f in files:
        ev = lines(f)
        of = {}
        for e in ev:
            of.setdefault(e["k"], []).append(e)
        mem, reqs, db, http = (of.get(k, []) for k in ("mem", "req", "db", "http"))
        if not (mem or reqs or db):
            continue
        blind = sorted({e["name"] for e in of.get("unwatched", [])})
        counted = not blind and bool(db or "watched" in of)  # else 0 would only mean "did not look"
        head = of.get("start", [{}])[0]
        forced = [(e["t"], e["heap"]) for e in of.get("fgc", [])]
        span = max(e["t"] for e in ev) - min(e["t"] for e in ev) or 1
        r = {"process": head.get("argv", os.path.basename(f)), "seconds": round(span, 1), "requests_in": len(reqs)}
        # idle time before and after the load would hide a climb
        lo, hi = (min(e["t"] for e in reqs), max(e["t"] for e in reqs)) if reqs else (0, float("inf"))
        busy = lambda pts: [x for x in pts if lo <= x[0] <= hi]
        for name, key, floor in (("heap_mb", "heap", 5), ("rss_mb", "rss", 8), ("external_mb", "ext", 5)):
            if any(key in e for e in mem):
                r[name] = growth(busy([(e["t"], e[key]) for e in mem if key in e]), floor)
        if any("threads" in e for e in mem):
            r["threads_first_last"] = [mem[0]["threads"], mem[-1]["threads"]]
        if forced:
            r["heap_after_gc_mb"] = growth(busy(forced), 0.5)
        kinds = {}
        for e in of.get("gc", []):
            x = kinds.setdefault(e["kind"], {"count": 0, "ms": 0.0, "max_ms": 0.0})
            x["count"] += e.get("n", 1)
            x["ms"] = round(x["ms"] + e["ms"], 2)
            x["max_ms"] = round(max(x["max_ms"], e.get("max", e["ms"])), 2)
        r["gc"] = kinds
        pause = sum(x["ms"] for x in kinds.values())
        r["gc_share_pct"] = round(pause / (span * 1000) * 100, 2)
        r["gc_per_min"] = round(sum(x["count"] for x in kinds.values()) / span * 60, 1)
        lag = [max(0, e["lag"] - LOOP_TIMER_MS) for e in mem if e.get("lag") is not None and lo <= e["t"] <= hi]
        if lag:
            r["loop_delay_ms"] = {"usual": round(pct(lag, 50), 1), "slowest_5_pct": round(pct(lag, 95), 1), "worst": round(max(lag), 1)}
        r["db"] = {k + "s" if k != "other" else k: sum(e["op"] == k for e in db) for k in ("read", "write", "other")} if db or counted else {}
        if not counted:
            r["db_not_counted"] = "loaded, but not watched: " + ", ".join(blind) if blind else "no known database library was loaded"
        r["http_out"] = len(http)
        if a.requests:
            r["per_request"] = {k: round(v / a.requests, 2) for k, v in (
                ("db_reads", r["db"].get("reads")), ("db_writes", r["db"].get("writes")), ("http_out", len(http))) if v is not None}
            count = {}
            for e in db:
                count[e["sql"]] = count.get(e["sql"], 0) + 1
            r["repeated_queries"] = {q: round(n / a.requests, 1) for q, n in count.items() if n / a.requests >= 5}
        for q in reqs:
            routes.setdefault(q["route"], []).append((f, q))
        out.append(r)
        seen.append({"file": f, "counted": counted, "db": db, "http": http, "forced": bool(forced), "span": span, "pause": pause, "lag": lag, "slowed": "cpu" in of or "cover" in of})
    if not out:
        die("the probe wrote nothing useful for " + a.name)
    # one app, however many workers it runs: request ids count from 1 in each worker, so the file is part of the id
    calls = {}
    for s in seen:
        for kind in ("db", "http"):
            for e in s[kind]:
                calls.setdefault((s["file"], e.get("req")), []).append((kind, e))
    by_route = {}
    for route, qs in sorted(routes.items()):
        reads = writes = sent = most = 0
        worst = (0, "")
        for f, q in qs:
            mine = calls.get((f, q["id"]), [])
            sql = [e["sql"] for kind, e in mine if kind == "db"]
            reads += sum(kind == "db" and e["op"] == "read" for kind, e in mine)
            writes += sum(kind == "db" and e["op"] == "write" for kind, e in mine)
            sent += len(mine) - len(sql)
            most = max(most, len(sql))
            worst = max([worst] + [(sql.count(x), x) for x in set(sql)])
        ms, n = [q["ms"] for _, q in qs], len(qs)
        row = {"n": n, "p50_ms": round(pct(ms, 50), 2), "p95_ms": round(pct(ms, 95), 2), "db_reads_per_req": round(reads / n, 2),
               "db_writes_per_req": round(writes / n, 2), "db_max_per_req": most, "http_out_per_req": round(sent / n, 2),
               "errors_5xx": sum(q["status"] >= 500 for _, q in qs)}
        if worst[0] >= 5:
            row["repeated_query"] = {"times_in_one_request": worst[0], "sql": worst[1]}
        if not all(s["counted"] for s in seen if s["file"] in {f for f, _ in qs}):
            row = {k: v for k, v in row.items() if not k.startswith("db_")}
        by_route[route] = row
        if n >= 20:  # a few stray requests are not a measurement
            for k in ("db_reads_per_req", "db_writes_per_req", "http_out_per_req", "errors_5xx"):  # not the times: recording slows the app
                if k in row:
                    save_metric(d, "%s %s.%s" % (a.name, route, k), row[k], "count")
    # helpers such as npm answer nothing: count the workers that do, or the only process there is
    work = [i for i, r in enumerate(out) if r["requests_in"]] or list(range(len(out)))
    if len(work) == 1 or any(out[i]["requests_in"] for i in work):
        rs, ss = [out[i] for i in work], [seen[i] for i in work]
        if not any(s["forced"] for s in ss):  # leak mode cleans up all the time, so its counts say nothing about the app
            gcs = [x for r in rs for x in r["gc"].values()]
            save_metric(d, a.name + ".gc_share", round(statistics.mean(r["gc_share_pct"] for r in rs), 2), "%")
            save_gc(d, a.name, sum(x["count"] for x in gcs), sum(s["pause"] for s in ss), max((x["max_ms"] for x in gcs), default=0), max(s["span"] for s in ss))
            lag = [v for s in ss for v in s["lag"]]
            if lag and not any(s["slowed"] for s in ss):
                save_metric(d, a.name + ".loop_delay", round(pct(lag, 95), 1), "ms")
        climb = lambda k: sum(r[k]["per_minute"] for r in rs if r.get(k, {}).get("verdict") == "growing")
        for k in ("heap_after_gc_mb" if any("per_minute" in r.get("heap_after_gc_mb", {}) for r in rs) else "heap_mb", "external_mb"):
            if any("per_minute" in r.get(k, {}) for r in rs):
                save_metric(d, "%s.%s_growth" % (a.name, k), round(climb(k), 3), "MB/min")
    print(json.dumps({"processes": [out[i] for i in work], "routes": by_route}, indent=2))


def save_gc(d, name, count, total_ms, longest_ms, seconds):
    """How often the garbage collector ran, and how long the app stood still for it."""
    if seconds >= 1:
        save_metric(d, name + ".gc_per_min", round(count / seconds * 60, 1), "runs/min")
    save_metric(d, name + ".gc_count", count, "count")
    save_metric(d, name + ".gc_pause_total", round(total_ms, 2), "ms")
    save_metric(d, name + ".gc_pause_max", round(longest_ms, 2), "ms")


def probe_events(a):
    files = glob.glob(os.path.join(run_dir(a), "raw", "probe-" + slug(a.name), "*.ndjson"))
    if not files:
        die("no probe output for " + a.name)
    return [e for f in files for e in lines(f)]


def src_line(path, n):
    try:
        with open(os.path.join(ROOT, path), errors="replace") as f:
            return f.read().split("\n")[n - 1].strip()[:110]
    except (OSError, IndexError):
        return ""


def cmd_hot(a):
    """Which functions and lines take the time. Needs --measure cpu."""
    ev = [e for e in probe_events(a) if e["k"] == "cpu"]
    if not ev:
        die("no CPU data. Start it with --probe node|python --measure cpu")
    busy, fns, lns = sum(e["busy"] for e in ev), {}, {}
    for e in ev:
        for k, v in e["fns"].items():
            x = fns.setdefault(k, {"self": 0, "total": 0, "via": {}})
            x["self"] += v["self"]
            x["total"] += v["total"]
            for n, c in v["via"].items():
                x["via"][n] = x["via"].get(n, 0) + c
        for k, c in e["lines"].items():
            lns[k] = lns.get(k, 0) + c
    if busy < 100:
        die("only %d busy samples. Send more traffic or repeat the work." % busy)
    pc = lambda n: round(n / busy * 100, 1)
    top = lambda d, key: sorted(d.items(), key=key, reverse=True)[:a.top]
    print("%d busy samples\n\nFUNCTIONS  own%% = its own lines plus library calls it makes; all%% also counts your functions it calls" % busy)
    for k, v in top(fns, lambda x: x[1]["self"]):
        via = ", ".join("%s %s%%" % (n, pc(c)) for n, c in sorted(v["via"].items(), key=lambda x: -x[1])[:3] if pc(c) >= 1)
        print("%5.1f%% own %5.1f%% all  %s%s" % (pc(v["self"]), pc(v["total"]), k, "   in " + via if via else ""))
    print("\nLINES" + ("" if sum(lns.values()) >= 0.8 * busy else "  only %d%% of the busy time has a line. The rest is inside library calls, and Node does not say which line made them: see `in` above" % pc(sum(lns.values()))))
    for k, c in top(lns, lambda x: x[1]):
        f, n = k.rsplit(":", 1)
        print("%5.1f%%  %s  %s" % (pc(c), k, src_line(f, int(n))))


def py_lines(path):
    """Lines Python can run, and the first line of every function."""
    try:
        code = compile(open(path, "rb").read(), path, "exec")
    except (SyntaxError, ValueError):
        return set(), {}
    runs, fns, todo = set(), {}, [code]
    while todo:
        c = todo.pop()
        own = {l for _, l in dis.findlinestarts(c) if l}
        runs |= own
        if c.co_name[0] != "<":
            fns[c.co_firstlineno] = (c.co_name, own - {c.co_firstlineno})
        todo += [x for x in c.co_consts if hasattr(x, "co_code")]
    return runs, fns


def cmd_cover(a):
    """Which lines and functions never ran. Needs --measure cover."""
    ev = [e for e in probe_events(a) if e["k"] == "cover"]
    if not ev:
        die("no coverage data. Start it with --probe node|python --measure cover. In Python it needs 3.12 or newer")
    hit, code, fns, looks = {}, {}, {}, {}
    for e in ev:
        looks.setdefault(e["file"], []).append((set(e["hit"]), {tuple(h) for h in e.get("half", [])}))
        hit.setdefault(e["file"], set()).update(e["hit"])
        if "code" in e:
            code[e["file"]] = set(e["code"])
            for n, l, ran in e["fns"]:
                fns.setdefault(e["file"], {}).setdefault((n, l), False)
                fns[e["file"]][(n, l)] |= ran
    exts = {os.path.splitext(f)[1] for f in hit}
    if IS_GIT:
        known = git("ls-files", "--cached", "--others", "--exclude-standard", cwd=ROOT).split("\n")
    else:
        known = list(hit)
    seen = total = 0
    skip = re.compile(r"(^|/)(tests?|__tests__|spec|node_modules)/|[._-](test|spec)\.|(^|/)test_")
    for f in sorted(set(known) | set(hit)):
        if os.path.splitext(f)[1] not in exts or skip.search(f) or not os.path.isfile(os.path.join(ROOT, f)):
            continue
        if f not in hit:
            print("never loaded  " + f)
            continue
        if f.endswith(".py"):
            code[f], pf = py_lines(os.path.join(ROOT, f))
            fns[f] = {(n, l): bool(own & hit[f]) if own else None for l, (n, own) in pf.items()}
        miss = sorted(code[f] - hit[f])
        # half a line is missing until some process ran that line with nothing left out. A missing next line already says it.
        half = sorted(h for h in set().union(*(x for _, x in looks[f])) if h[0] + 1 not in miss and not any(h[0] in lines_run and h not in x for lines_run, x in looks[f]))
        seen, total = seen + len(code[f]) - len(miss), total + len(code[f])
        spans = []
        for l in miss:
            if spans and l <= spans[-1][1] + 1:
                spans[-1][1] = l
            else:
                spans.append([l, l])
        print("%5.0f%%  %s%s" % (100 * (1 - (len(miss) + len({l for l, _ in half}) / 2) / max(1, len(code[f]))), f,
                                "   never ran: " + ", ".join("%d-%d" % (x, y) if x != y else str(x) for x, y in spans[:12]) if spans else ""))
        for l, text in half[:12]:
            print("         half of line %d: %s" % (l, text))
        if len(half) > 12:
            print("         and %d more half lines" % (len(half) - 12))
        for (n, l), ran in sorted(fns.get(f, {}).items(), key=lambda x: x[0][1]):
            if not ran:
                print("         function %s at line %d %s" % (n, l, "never ran" if ran is False or l not in hit[f] else "is all on one line, so coverage cannot tell if it ran"))
    if total:
        save_metric(run_dir(a), a.name + ".lines_run", round(100 * seen / total, 1), "% of loaded files", "higher")


def debugger(cmd):
    """The debugger to start for this command, and the command it gets. Python's own flags, such as -u or -X dev, must reach the interpreter."""
    if re.match("node", os.path.basename(cmd[0])):
        return ["node", os.path.join(HERE, "debug.mjs")], cmd
    i = 1
    while i < len(cmd) and cmd[i].startswith("-") and cmd[i] not in ("-m", "-c"):
        i += 2 if cmd[i] in ("-X", "-W") else 1
    if cmd[i:i + 1] in ([], ["-c"]):
        die("give a script file or -m MODULE after python. `python -c` cannot be followed")
    return [cmd[0], *cmd[1:i], os.path.join(HERE, "debug_py.py")], cmd[:1] + cmd[i:]


def cmd_debug(a):
    """Stop at a line or a crash, print variables and the call stack, carry on. Node and Python."""
    if not a.at and not a.throws:
        die("give --at FILE:LINE or --throws uncaught")
    if a.at and not re.match(r".+:\d+$", a.at):
        die("--at needs FILE:LINE")
    kind = re.match(r"node|python", os.path.basename(a.cmd[0]) if a.cmd else "")
    if not kind:
        die("the command must start with node or python. For others see references/stacks.md")
    opts = json.dumps({"at": a.at, "when": a.when, "show": a.show or [], "throws": a.throws, "trigger": a.trigger,
                       "after": a.after, "max": a.max, "timeout": a.timeout})
    run, cmd = debugger(a.cmd)
    d = run_dir(a)
    p = run_group(run + [opts] + cmd, cwd=a.cwd, env=base_env(d), text=True)
    import recall
    text = recall.hide(p.stdout + p.stderr)  # the debugger hides by variable name; this also takes keys and logins inside other values
    log = os.path.join("logs", "debug-%s.log" % uuid.uuid4().hex[:4])
    with open(os.path.join(d, log), "w") as f:
        f.write(text)
    append(os.path.join(d, "commands.jsonl"), {"name": "debug", "cmd": recall.hide_cmd(a.cmd), "at": a.at, "exit": p.returncode, "log": log})
    print(text[-6000:].rstrip() + "\n[log %s]" % log)
    sys.exit(p.returncode)


def parses(path):
    """False when a file is no longer valid code. None when we cannot tell, so --build must."""
    ext = os.path.splitext(path)[1]
    if ext == ".py":
        return bool(py_lines(path)[0])
    how = {".js": ["node", "--check"], ".mjs": ["node", "--check"], ".cjs": ["node", "--check"], ".rb": ["ruby", "-c"], ".php": ["php", "-l"], ".sh": ["sh", "-n"], ".bash": ["bash", "-n"]}.get(ext)
    if how and shutil.which(how[0]):
        return subprocess.run([*how, path], capture_output=True).returncode == 0
    return None


def cmd_mutate(a):
    """Break code on purpose and see if the tests notice. Reads [{file, old, new, why}] on stdin."""
    cwd = os.path.realpath(a.cwd)
    if not cwd.startswith(os.path.join(HOME, "worktrees") + os.sep):
        die("--cwd must be a copy made with `ut worktree`, never the user's folder. Run this from the user's repo.")
    try:
        muts = json.load(sys.stdin)
    except ValueError as e:
        die("stdin is not JSON: %s" % e)

    if not muts:
        die("no breaks given, so the tests were not checked")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # so a stop still puts the code back
    env = dict(base_env(run_dir(a)), PYTHONDONTWRITEBYTECODE="1")  # Python reuses old bytecode when size and second match

    def test():
        p = subprocess.Popen(a.test, shell=True, cwd=cwd, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, start_new_session=True)
        try:
            out = p.communicate(timeout=a.timeout)[0]
            return p.returncode, out.decode(errors="replace")
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            return 124, "timed out"
    for i in (1, 2):
        code, out = test()
        if code:
            print(out[-1500:])
            die("tests fail before any change (run %d of 2). Fix them, or report the bug they found." % i)
    build = a.build if a.build != "none" else None
    if build and subprocess.run(build, shell=True, cwd=cwd, capture_output=True).returncode:
        die("--build fails before any change")
    d, weak, bad, dead, slow = run_dir(a), 0, 0, 0, 0
    for m in muts:
        path = os.path.realpath(os.path.join(cwd, m["file"]))
        if not path.startswith(cwd + os.sep) or not os.path.isfile(path):
            die("not a file in the copy: " + m["file"])
        if not a.build and parses(path) is None:
            die("%s: give --build with the command that compiles or loads this language. Without it, a typing mistake would count as a caught bug. If it has no such command: --build none, and read each failure yourself" % m["file"])
        with open(path, "rb") as f:
            orig = f.read()
        old = m["old"].encode()
        if orig.count(old) != 1 or m["old"] == m["new"]:
            bad += 1
            print("SKIPPED   %s: `old` must appear exactly once and differ from `new`: %s" % (m["file"], m["old"][:60]))
            continue
        try:
            with open(path, "wb") as f:
                f.write(orig.replace(old, m["new"].encode()))
            broken = parses(path) is False or build and subprocess.run(build, shell=True, cwd=cwd, capture_output=True).returncode
            code, _ = (0, "") if broken else test()
        finally:
            with open(path, "wb") as f:
                f.write(orig)
        if broken or code == 124:  # proves nothing about the tests
            dead += bool(broken)
            slow += not broken
            print("%s  %s: %s" % ("INVALID " if broken else "TIMEOUT ", m["file"], "the changed code does not even build, so any test would fail" if broken else "the tests never finished. Try another break"))
            continue
        weak += code == 0
        line = orig[:orig.index(old)].count(b"\n") + 1
        append(os.path.join(d, "mutations.jsonl"), {"file": m["file"], "line": line, "old": m["old"], "new": m["new"], "caught": code != 0})
        print("%s  %s:%d  %s -> %s" % ("caught  " if code else "MISSED  ", m["file"], line, m["old"].strip()[:50], m["new"].strip()[:50]))
    n = len(muts) - bad - dead - slow
    print("%d of %d caught%s" % (n - weak, n, ", %d did not count" % (bad + dead + slow) if bad + dead + slow else ""))
    if n:
        save_metric(d, a.name + ".breaks_caught", round((n - weak) / n * 100), "%", "higher")
    sys.exit(1 if weak or bad or dead or slow else 0)


def cmd_bisect(a):
    """Find the commit that broke something. CHECK exits 0 when the code is good."""
    if not IS_GIT:
        die("needs git history")
    tree = os.path.join(HOME, "worktrees", os.path.basename(run_dir(a)), "bisect")
    a.good, a.bad = (git("rev-parse", "--verify", r + "^{commit}", cwd=ROOT) for r in (a.good, a.bad))
    git("worktree", "add", "--detach", "-q", tree, a.bad, cwd=ROOT)
    try:
        if os.path.isdir(os.path.join(HOME, "checks")):
            shutil.copytree(os.path.join(HOME, "checks"), os.path.join(tree, ".ultimate-testing", "checks"))
        for name in ("node_modules", ".venv", "venv", "vendor"):
            if os.path.isdir(os.path.join(ROOT, name)) and not os.path.exists(os.path.join(tree, name)):
                link_deps(os.path.join(ROOT, name), os.path.join(tree, name), tree)
        run = lambda: run_group(a.check, shell=True, cwd=tree, timeout=a.timeout).returncode
        if run() == 0:
            die("the check passes on %s, so there is nothing to find" % a.bad)
        git("checkout", "-q", a.good, cwd=tree)
        if run() != 0:
            die("the check also fails on %s. Pick an older good commit." % a.good)
        git("bisect", "start", a.bad, a.good, cwd=tree)
        p = run_group(["git", "bisect", "run", "sh", "-c", "(%s\n)\ncase $? in 0) exit 0;; 125) exit 125;; *) exit 1;; esac" % a.check], cwd=tree, text=True)
        if p.returncode:  # git gives up on codes from 128, such as a crash, so those became 1 above
            die("cannot tell which commit: " + (p.stdout + p.stderr).strip()[-300:])
        sha = git("rev-parse", "refs/bisect/bad", cwd=tree)
        print(git("show", "--stat", "--format=first bad commit %h%n%an, %ad%n%s", sha, cwd=tree))
        git("bisect", "reset", cwd=tree, check=False)
    finally:
        for name in ("node_modules", ".venv", "venv", "vendor"):
            if os.path.islink(os.path.join(tree, name)):
                os.unlink(os.path.join(tree, name))
        git("worktree", "remove", "--force", tree, cwd=ROOT, check=False)


GC_LOG = {
    "go": re.compile(r"^gc \d+ @([\d.]+)s \d+%: ([\d.+/]+) ms clock.*?(\d+)->(\d+)->(\d+) MB", re.M),
    "java": re.compile(r"\[([\d.]+)s\].*?(Pause \w+[^\d]*?).*?(\d+)M->(\d+)M\(\d+M\) ([\d.]+)ms"),
    "node": re.compile(r"(\d+) ms: (Scavenge|(?:Incremental )?Mark-Compact[^\d]*|Mark-sweep[^\d]*) *([\d.]+) \([\d.]+\) -> ([\d.]+) \([\d.]+\) MB, (?:pooled: [\d.]+ MB, )?([\d.]+)"),
}


def cmd_gclog(a):
    """Read GC logs: Go (GODEBUG=gctrace=1), Java (-Xlog:gc), Node (--trace-gc)."""
    from sample import growth
    text = open(a.file, errors="replace").read()
    pts, ms = [], []
    for m in GC_LOG[a.format].finditer(text):
        if a.format == "go":  # clock = sweep-termination + concurrent + mark-termination; only the ends stop the world
            part = [float(x) for x in m.group(2).split("+")]
            pts.append((float(m.group(1)), float(m.group(5))))
            ms.append(part[0] + part[-1])
        elif a.format == "java":
            pts.append((float(m.group(1)), float(m.group(4))))
            ms.append(float(m.group(5)))
        else:
            pts.append((float(m.group(1)) / 1000, float(m.group(4))))
            ms.append(float(m.group(5)))
    if not pts:
        die("no GC lines found in " + a.file)
    span = pts[-1][0] - pts[0][0]
    print(json.dumps({"collections": len(pts), "per_minute": round(len(pts) / span * 60, 1) if span >= 1 else None, "pause_total_ms": round(sum(ms), 2), "pause_max_ms": max(ms),
                      "live_heap_mb": growth(pts, 1)}, indent=2))
    save_gc(run_dir(a), a.name, len(pts), sum(ms), max(ms), span)


# ---------- flows

def read_flows():
    """The flows, and what is wrong with the file."""
    path = os.path.join(HOME, "flows.json")
    import guard
    fl = rjson(path, {"flows": []} if not os.path.exists(path) else None)
    fl = fl.get("flows") if isinstance(fl, dict) else None
    if not isinstance(fl, list) or not all(isinstance(f, dict) and f.get("id") and f.get("name") for f in fl):  # read as "no flows", the main checks would be skipped in silence
        return [], '%s is not valid. It needs {"flows": [{"id": ..., "name": ..., "priority": ...}]}' % path
    for f in fl:
        if f.get("priority") not in ("P0", "P1", "P2"):
            return [], "flows.json: %s needs a priority of P0, P1 or P2" % f["id"]
        files = f.get("files") or []
        if not all(isinstance(f.get(k) or "", str) for k in ("id", "name", "check")) or not isinstance(files, list) or not all(isinstance(x, str) for x in files):
            return [], "flows.json: %s has a wrong type. id, name and check are text, files is a list of text" % f["id"]
        far = guard.command(f.get("check"))
        if far:
            return [], "flows.json: the check of %s uses %s, which is not on this computer. Tests never write to a live store" % (f["id"], far[0]["host"])
    twice = [f["id"] for i, f in enumerate(fl) if f["id"] in [x["id"] for x in fl[:i]]]
    if twice:  # results are kept by id, so one would hide the other
        return [], "flows.json: two flows have the id %s" % twice[0]
    return fl, None


def flows():
    fl, wrong = read_flows()
    return die(wrong) if wrong else fl


def cmd_gate(a):
    """Run each flow's check. P0 first; a broken P0 stops the gate. Numbers saved from here on belong to --label."""
    from concurrent.futures import ThreadPoolExecutor
    import recall
    d = run_dir(a)
    fl = flows()
    if not fl:
        die("no flows in %s/flows.json" % HOME)
    if a.cwd and not os.path.isdir(a.cwd):
        die("no such folder: " + a.cwd)
    trial = bool(a.cwd and not a.label)  # an expert's copy, maybe with a planted bug: it says nothing about the user's code
    save = (lambda name, e: None) if trial else lambda name, e: append(os.path.join(d, name), e)
    a.label = a.label or "run"
    if a.label == "after":  # a pass from before the change says nothing now, also for flows this gate does not reach
        for f in fl:
            if f.get("check"):
                append(os.path.join(d, "tests.jsonl"), {"id": "flow-" + f["id"], "status": "waiting", "t": time.time()})
    if a.label != "run":
        wjson(os.path.join(d, "side.json"), a.label)
    was = {g["flow"]: g for g in lines(os.path.join(d, "gate.jsonl")) if g.get("label") == "before"} if a.label == "after" else {}
    bad, unchecked = 0, []
    for pr in ("P0", "P1", "P2"):
        group = [f for f in fl if f["priority"] == pr]

        def one(f):
            if not f.get("check"):
                return f, None, ""
            t = time.monotonic()
            try:
                p = subprocess.run(f["check"], shell=True, cwd=a.cwd or ROOT, env=base_env(d), capture_output=True,
                                   text=True, timeout=a.timeout)
                code, text = p.returncode, p.stdout + p.stderr
            except subprocess.TimeoutExpired:
                code, text = 124, "timed out"
            append(os.path.join(d, "commands.jsonl"), {"name": "gate:" + f["id"], "cmd": recall.hide(f["check"]), "exit": code,
                                                       "seconds": round(time.monotonic() - t, 3)})
            save("gate.jsonl", {"flow": f["id"], "priority": pr, "ok": code == 0, "label": a.label, "seconds": round(time.monotonic() - t, 2)})
            old = was.get(f["id"], {})
            if old and old["ok"] != (code == 0):
                f = dict(f, change="  WORKED BEFORE THE CHANGE" if old["ok"] else "  fixed: it failed before the change")
            elif old.get("seconds") and time.monotonic() - t > max(2 * old["seconds"], old["seconds"] + 0.5):
                f = dict(f, change="  took %.1fs, was %.1fs before the change. Measure it with `ut compare`" % (time.monotonic() - t, old["seconds"]))
            save("tests.jsonl", {"id": "flow-" + f["id"], "status": "fail" if code else "pass", "t": time.time(),
                                 "seconds": round(time.monotonic() - t, 2), "note": text.strip()[-600:] if code else ""})
            return f, code, text
        with ThreadPoolExecutor(1 if a.serial else 4) as ex:
            for f, code, text in ex.map(one, group):
                print("%s %-28s %s%s" % (pr, f["id"], "NO CHECK, so nobody knows if it works" if code is None else "pass" if code == 0 else "FAIL", f.get("change", "")))
                if code is None and pr == "P0":
                    unchecked.append(f["id"])
                if code:
                    bad += 1
                    print("   " + text.strip()[-600:].replace("\n", "\n   "))
        if bad and pr == "P0":
            print("P0 flow broken in this copy. Not saved." if trial else "P0 flow broken. Report this now, before anything else.")
            break
    if unchecked:
        print("Add a check to " + ", ".join(unchecked) + ". The gate cannot pass without it.")
    sys.exit(1 if bad or unchecked else 0)


def hit_flows(files):
    out = []
    for f in flows():
        for pat in f.get("files", []):
            rx = re.compile(re.escape(pat).replace(r"\*\*", ".*").replace(r"\*", "[^/]*") + r"(/.*)?$")
            if any(rx.match(x) for x in files):
                out.append(f)
                break
    return sorted(out, key=lambda f: f["priority"])


def cmd_impact(a):
    """Which flows use these files. A file no flow lists is unknown, never safe."""
    files = [rel_to_repo(x) for x in a.files]
    h, unknown = hit_flows(files), [f for f in files if not hit_flows([f])]
    for f in h:
        print("%s %s: %s" % (f["priority"], f["id"], f["name"]))
    if any(f["priority"] in ("P0", "P1") for f in h):
        print("ASK THE USER FIRST: a P0 or P1 flow uses these files. A change to them needs the user's yes, unless the user asked for this change.")
    if unknown:
        print("UNKNOWN, no flow lists: %s\nFind out who uses them, then add them to `files` in flows.json." % ", ".join(unknown))
    elif not any(f["priority"] in ("P0", "P1") for f in h):
        print("only P2 flows use these files")


# ---------- findings and consensus

def rel_to_repo(p):
    m = re.search(r"\.ultimate-testing/worktrees/[^/]+/[^/]+/(.+)$", p)
    p = m.group(1) if m else p
    return os.path.relpath(os.path.join(ROOT, p), ROOT)


def quoted(path, quote, line):
    """(first, last) line of this code in the file, the place nearest to `line`. None when it is not there."""
    want = ["".join(x.split()) for x in str(quote or "").splitlines() if x.strip()]
    short = len(re.findall(r"\w", "".join(want))) < 3
    with open(path, errors="replace") as f:
        have = [(i, "".join(x.split())) for i, x in enumerate(f, 1) if x.strip()]
    hits = [(have[i][0], have[i + len(want) - 1][0]) for i in range(len(have) - len(want) + 1) if want and all(w == h if short else w in h for w, (_, h) in zip(want, have[i:]))]
    return min(hits, key=lambda h: max(h[0] - line, line - h[1], 0), default=None)


def cmd_finding(a):
    """One JSON object, or a list, on stdin. Bad citations are refused."""
    d = run_dir(a)
    try:
        data = json.load(sys.stdin)
    except ValueError as e:
        die("stdin is not JSON: %s" % e)
    path = os.path.join(d, "findings.jsonl")
    failed = 0
    held = open(path, "ab+")  # experts file at the same moment. Without this, two of them save one finding twice
    fcntl.flock(held, fcntl.LOCK_EX)
    for f in data if isinstance(data, list) else [data]:
        if not isinstance(f, dict):
            failed += 1
            print("REFUSED %r: a finding is a JSON object" % (f,))
            continue
        err = [k for k in ("expert", "title", "kind", "severity", "claim", "evidence") if not f.get(k)]
        if err:
            err = ["missing " + ", ".join(err)]
        if not all(isinstance(f.get(k) or "", str) for k in ("expert", "title", "claim", "file")):
            err.append("expert, title, claim and file must be text")
            f["file"] = f["file"] if isinstance(f.get("file"), str) else None
        if f.get("kind") not in KINDS:
            err.append("kind must be one of " + "|".join(KINDS))
        if f.get("severity") not in SEV:
            err.append("severity must be one of " + "|".join(SEV))
        if f.get("file"):
            f["file"] = rel_to_repo(f["file"])
            full = os.path.join(ROOT, f["file"])
            if f["file"].startswith("..") or not os.path.isfile(full):
                err.append("file not found: " + f["file"])
            elif f.get("line"):
                n = sum(1 for _ in open(full, "rb"))
                if not str(f["line"]).isdigit() or not 1 <= int(f["line"]) <= n:
                    err.append("line %s is outside %s (%d lines)" % (f["line"], f["file"], n))
                else:
                    at = quoted(full, f.get("quote"), int(f["line"]))
                    if not at:
                        err.append("`quote` must be code copied from %s, and this is not in it: %r" % (f["file"], str(f.get("quote") or "")[:80]))
                    elif not at[0] - 3 <= int(f["line"]) <= at[1] + 3:
                        print("line %s corrected to %d, where the quoted code is" % (f["line"], at[0]))
                        f["line"] = at[0]
        elif f.get("kind") not in ("flow", "ux", "performance", "memory"):
            err.append("this kind needs file and line")
        if err:
            failed += 1
            print("REFUSED %r: %s" % (f.get("title"), "; ".join(err)))
            continue
        import recall
        f["evidence"] = [recall.hide(str(e)) for e in (f["evidence"] if isinstance(f["evidence"], list) else [f["evidence"]])]  # the report and result.json are built from this text
        f.update({k: recall.hide(str(f[k])) for k in ("title", "claim", "quote", "fix", "error", "cause", "expected") if f.get(k)})
        key = "|".join([f["kind"], f.get("file") or "", re.sub(r"\W+", " ", f["title"].lower()).strip()])
        f["id"] = hashlib.sha256(key.encode()).hexdigest()[:8]
        seen = lines(path)
        same = next((x for x in seen if x["id"] == f["id"]), None)
        twin = same if same and same.get("line") and f.get("line") and abs(int(same["line"]) - int(f["line"])) > 3 else None
        if twin:  # the same mistake in another place of the file
            f["id"] = hashlib.sha256(("%s|%s" % (key, f["line"])).encode()).hexdigest()[:8]
            same = next((x for x in seen if x["id"] == f["id"]), None)
        if same:
            if same["expert"] != f["expert"]:
                append(os.path.join(d, "votes.jsonl"), {"id": f["id"], "expert": f["expert"], "verdict": "confirm",
                                                        "reason": "found it independently"})
            print("%s already reported" % f["id"])
            continue
        near = [x["id"] for x in seen if f.get("file") and x.get("file") == f["file"]
                and (x is twin or abs(int(x.get("line") or 0) - int(f.get("line") or 0)) <= 1)]
        hits = hit_flows([rel_to_repo(x) for x in f.get("fix_files") or []] or ([f["file"]] if f.get("file") else []))
        f["affects"] = [{"id": h["id"], "priority": h["priority"]} for h in hits]
        if f.get("file"):
            import learn
            f["snippet"] = learn.snippet(f)
        f["ask_first"] = any(h["priority"] in ("P0", "P1") for h in hits)
        put(held, f)
        print("%s saved%s%s%s" % (f["id"], recall.hint(f), "  ASK FIRST: fix touches " + ", ".join(h["id"] for h in hits) if f["ask_first"] else "",
                                "  may repeat " + ",".join(near) if near else ""))
    sys.exit(1 if failed else 0)


def cmd_vote(a):
    d = run_dir(a)
    f = next((x for x in lines(os.path.join(d, "findings.jsonl")) if x["id"] == a.id), None)
    if not f:
        die("unknown finding " + a.id)
    if f["expert"] == a.expert:
        die("the finder cannot vote on its own finding")
    if a.verdict == "refute" and not (a.ran and a.ran in {c["name"] for c in lines(os.path.join(d, "commands.jsonl"))}):
        name, _, line = (a.at or "").rpartition(":")
        full = os.path.join(ROOT, rel_to_repo(name)) if name else ""
        if not os.path.isfile(full) or not line.isdigit() or not quoted(full, a.quote, int(line)):
            die('to refute, show the code that proves it wrong: --at FILE:LINE --quote "the code there". Or a run: --ran NAME, from `ut exec --name NAME`. With neither, vote unsure')
        a.reason += " (%s: %s)" % (a.at, a.quote)
    import recall
    append(os.path.join(d, "votes.jsonl"), {"id": a.id, "expert": a.expert, "verdict": a.verdict, "reason": recall.hide(a.reason)})
    print("saved")


def tally(d):
    votes = {}
    for v in lines(os.path.join(d, "votes.jsonl")):
        votes.setdefault(v["id"], {})[v["expert"]] = v  # last vote per expert counts
    verdicts = {v["id"]: v for v in lines(os.path.join(d, "verdicts.jsonl"))}
    decided = {i: x for x in lines(os.path.join(d, "decisions.jsonl")) for i in x["ids"]}
    out = []
    for f in lines(os.path.join(d, "findings.jsonl")):
        f["decided"] = decided.get(f["id"])
        if f["decided"]:
            f["fix"] = f["decided"]["fix"]
        vs = list(votes.get(f["id"], {}).values())
        yes, no = (sum(v["verdict"] == k for v in vs) for k in ("confirm", "refute"))
        f["votes"] = vs
        f["consensus"] = "agreed" if yes > no else "dropped" if no > yes and f["severity"] not in ("critical", "high") else "disputed"
        f["verdict"] = verdicts.get(f["id"], {}).get("status")
        f["proof"] = verdicts.get(f["id"], {}).get("proof")
        f["cause"], f["expected"] = (verdicts.get(f["id"], {}).get(k) or f.get(k) or "" for k in ("cause", "expected"))
        out.append(f)
    return sorted(out, key=lambda f: (SEV.index(f["severity"]), not f["ask_first"]))


def show_fixes(d):
    fs = [f for f in tally(d) if f["verdict"] == "verified" and f.get("fix")]
    spots = {f["id"]: {rel_to_repo(x) for x in f.get("fix_files") or [f.get("file")] if x} | {"flow " + x for x in f.get("flows") or []} for f in fs}
    for f in fs:
        print("%s %s (%s)\n   fix: %s%s" % (f["id"], f["title"], f["expert"], f["fix"], "\n   decided by %s: %s" % (f["decided"]["by"], f["decided"]["why"]) if f["decided"] else ""))
        for o in fs:
            same = spots[f["id"]] & spots[o["id"]]
            if o is not f and same:
                print("   SAME PLACE as %s: %s" % (o["id"], ", ".join(sorted(same))))
    print("%d fixes. Read them all: two can clash without sharing a place." % len(fs))


def cmd_decide(a):
    """One fix in place of suggestions that contradict each other."""
    d = run_dir(a)
    lost = set(a.ids) - {f["id"] for f in tally(d) if f["verdict"] == "verified"}
    if lost:
        die("not a proven finding: " + ", ".join(sorted(lost)))
    import recall
    append(os.path.join(d, "decisions.jsonl"), {"ids": a.ids, "fix": recall.hide(a.fix), "why": recall.hide(a.why), "by": a.by, "t": time.time()})
    print("saved")


def cmd_board(a):
    """Shared board. --todo EXPERT lists only what that expert still has to vote on. --fixes puts the suggested fixes side by side."""
    d = run_dir(a)
    if a.fixes:
        return show_fixes(d)
    for f in tally(d):
        if a.todo and (f["expert"] == a.todo or any(v["expert"] == a.todo for v in f["votes"])):
            continue
        if a.pending and (f["consensus"] == "dropped" or f["verdict"]):
            continue
        print("%s [%s/%s] %s:%s %s (%s, %s)" % (f["id"], f["severity"], f["kind"], f.get("file") or "-", f.get("line") or "-",
                                               f["title"], f["expert"], f["verdict"] or f["consensus"]))
        print("   claim: %s\n   evidence: %s" % (f["claim"], "; ".join(f["evidence"])))
        if f.get("quote"):
            print("   code: " + f["quote"].replace("\n", "\n         "))
        for v in f["votes"]:
            print("   %s by %s: %s" % (v["verdict"], v["expert"], v["reason"]))


def cmd_verdict(a):
    d = run_dir(a)
    if not any(f["id"] == a.id for f in lines(os.path.join(d, "findings.jsonl"))):
        die("unknown finding " + a.id)
    import recall
    append(os.path.join(d, "verdicts.jsonl"), {"id": a.id, "status": a.status, "proof": recall.hide(a.proof), "cause": recall.hide(a.cause or ""), "expected": recall.hide(a.expected or "")})
    r = rjson(os.path.join(d, "dashboard", "bugs", a.id, "result.json"))
    print("saved" + ("\nNOTE: no replay of %s has shown the bug yet. It is kept as open, to check by hand. Repair the replay until it shows the bug." % a.id
                     if a.status == "verified" and r and not r.get("seen") and not r.get("shown") else ""))


# ---------- prompts

def norm_prompt(text):
    return unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n")).rstrip("\n")


def prompt_hash(text, model=None, params=None):
    """Same input, same hash, on every machine and every day. No clock, no path, no random value."""
    p = hashlib.sha256(norm_prompt(text).encode()).hexdigest()[:16]
    cfg = json.dumps({"prompt": p, "model": model or "", "params": params or {}}, sort_keys=True,
                     separators=(",", ":"), ensure_ascii=False)
    return p, hashlib.sha256(cfg.encode()).hexdigest()[:16]


def cmd_prompt(a):
    text = sys.stdin.read() if a.file == "-" else open(a.file, encoding="utf-8", newline="").read()
    p, c = prompt_hash(text, a.model, json.loads(a.params))
    store = os.path.join(HOME, "prompts")
    if a.log:
        os.makedirs(store, exist_ok=True)
        with open(os.path.join(store, p + ".txt"), "w", encoding="utf-8") as f:
            f.write(norm_prompt(text))
        rid = os.path.basename(run_dir(a))
        append(os.path.join(store, "benchmarks.jsonl"),
               {"name": a.name, "prompt_hash": p, "config_hash": c, "model": a.model, "params": json.loads(a.params),
                "metrics": json.loads(a.log), "run": rid})
    if a.history:
        for r in lines(os.path.join(store, "benchmarks.jsonl")):
            if r["name"] == a.name:
                print("%s %s %s %s" % (r["prompt_hash"], r["config_hash"], r["run"], json.dumps(r["metrics"], sort_keys=True)))
        return
    print("prompt_hash %s\nconfig_hash %s" % (p, c))


# ---------- report

def cmd_finish(a):
    d = run_dir(a)
    meta = rjson(os.path.join(d, "run.json"))
    fs = tally(d)
    open_ = [f for f in fs if f["consensus"] != "dropped" and not f["verdict"]]
    if open_ and not a.force:
        die("main agent has not checked: " + ", ".join(f["id"] for f in open_))
    import recall
    import fix
    import live
    half = {v["key"] for v in fix.states(d).values() if v["state"] == "applied"}
    if half and not a.force:
        die("a fix is in the user's code and not proven there: %s. Run `ut fix final`, or `ut fix undo`" % ", ".join(sorted(half)))
    first = [f["id"] for f in flows() if f["priority"] == "P0"]
    if not first and not a.force:
        die("flows.json names no P0 flow, so nobody said what must work. Add it with a `check`, then `ut gate`")
    empty = recall.blanks(d)
    if empty and not a.force:
        die("nobody said if these were measured. `ut gate` runs the flow checks and fills `works`. Fill the rest with `ut covered`, as measured only for what you ran or read:\n  " + "\n  ".join(empty[:20]))
    lost = [] if a.force else recall.never_ran(d, first)
    if lost:
        die("a P0 flow never ran:\n  " + "\n  ".join(lost) + "\nRun it by any means the stack has, see references/parts.md. If only the user or missing hardware can unblock it, say so with --because")
    told = {"flow-" + r["name"] for r in recall.table(d)["rows"] if r["cells"]["works"]["status"] in ("not-run", "na")}  # a reason is on record
    idle = [t["id"] for t in live.view(d) if t["status"] in ("waiting", "running") and t.get("cmd") and t["id"] not in told]
    if idle and not a.force:
        die("planned tests have no result: %s. `ut run` runs them. If one cannot run: ut step ID skipped --note \"why\"" % ", ".join(idle[:10]))
    for r in recall.table(d)["rows"]:
        if r["name"] in first and r["cells"]["works"]["status"] in ("not-run", "na"):
            print("NEVER RUN, so tell the user first: %s. Reason given: %s" % (r["name"], r["cells"]["works"]["why"]))
    good, fixes = [f for f in fs if f["verdict"] == "verified"], fix.states(d)
    nums = {n: m for n, m in metrics(d).items() if m.get("by") != "compare"}
    prev = next((h for h in reversed(history())
                 if h["feature"] == meta["feature"] and h["machine"] == meta["machine"] and h["run"] != meta["id"]), None)
    o = ["# Test report: " + meta["feature"], "",
         "Run `%s`, commit `%s`%s, %s mode, %.0f minutes." % (
             meta["id"], meta["commit"], " plus uncommitted work" if meta["dirty"] else "", meta["mode"],
             (time.time() - meta["started"]) / 60), "", "## Main flows", ""]
    rows = lines(os.path.join(d, "gate.jsonl"))
    if rjson(os.path.join(d, "side.json")) == "after":
        rows = rows[max([i for i, g in enumerate(rows) if g["label"] == "before"], default=-1) + 1:]
    gate = {g["flow"]: g for g in rows}
    hurt = live.hurt(d)
    o += ["| Priority | Flow | Result |", "|---|---|---|"]
    for f in sorted(flows(), key=lambda f: f["priority"]):
        g = gate.get(f["id"])
        sick = hurt.get(f["id"], 0)
        o.append("| %s | %s | %s |" % (f["priority"], f["name"], "not run" if not g else "**FAIL**" if not g["ok"] else "its check passes, but **%d serious bug%s** proven in it" % (sick, " is" if sick == 1 else "s are") if sick else "pass"))
    tests, experts, t = live.view(d), live.looked(d), recall.table(d)
    p0, sev = [f for f in flows() if f["priority"] == "P0"], [f["severity"] for f in good]
    sick = sum(f["id"] in hurt for f in p0)
    unseen = [c["name"].lower() for c in t["columns"] if t["rows"] and all(r["cells"][c["key"]]["status"] in ("not-run", "blank", "na") for r in t["rows"]) and any(r["cells"][c["key"]]["status"] != "na" for r in t["rows"])]
    o[4:4] = ["In short: the check of %d of %d main flows passes%s. %d of %d tests failed.%s%s%s%s" % (
        sum(bool(gate.get(f["id"], {}).get("ok")) for f in p0), len(p0), ", but %d of them ha%s proven serious bugs" % (sick, "s" if sick == 1 else "ve") if sick else "",
        sum(x["status"] == "fail" for x in tests), len(tests), "".join(" %d never ran." % n for n in [sum(x["status"] not in ("pass", "fail", "flaky") for x in tests)] if n),
        " %d bug%s proven (%s)%s." % (len(good), " is" if len(good) == 1 else "s are", ", ".join("%d %s" % (sev.count(s), s) for s in SEV if s in sev),
                                      ", %d of them fixed" % sum(fixes.get(f["id"], {}).get("state") == "fixed" for f in good) if fixes else "") if good else
        " %d expert%s searched and no bug was proven." % (len(experts), "" if len(experts) == 1 else "s") if experts else "",
        "" if experts else " **%s**" % live.NOBODY, " Not looked at: %s." % ", ".join(unseen) if unseen else ""), ""]
    o += ["", "## What was measured", ""] + recall.table_md(d, t)
    o += ["", "## Tests by layer", "", "| Layer | Passed | Failed | Unsteady | Not run |", "|---|---|---|---|---|"]
    for l in live.LAYERS:
        c = [t["status"] for t in tests if t["layer"] == l]
        if c:
            o.append("| %s | %d | %d | %d | %d |" % (l, c.count("pass"), c.count("fail"), c.count("flaky"), len(c) - sum(map(c.count, ("pass", "fail", "flaky")))))
    o += ["", "## Findings", "", "%d verified, %d repeats, %d rejected by the main agent, %d dropped by the experts." % (
        len(good), sum(f["verdict"] == "duplicate" for f in fs), sum(f["verdict"] == "rejected" for f in fs), sum(f["consensus"] == "dropped" and not f["verdict"] for f in fs)), ""]
    for f in good:
        where = " `%s:%s`" % (f["file"], f.get("line") or 1) if f.get("file") else ""
        o += ["### [%s] %s%s" % (f["severity"], f["title"], where), "", f["claim"], "", "- Proof: %s" % f["proof"]]
        rp = rjson(os.path.join(d, "dashboard", "bugs", f["id"], "result.json"))
        if rp:
            o.append("- Replay: seen %d of %d times. Run it again with `ut replay %s`.%s" % (rp["seen"], rp["times"], f["id"],
                     " [Screenshot](dashboard/bugs/%s/marked.png), [video](dashboard/bugs/%s/replay.webm)" % (f["id"], f["id"]) if "url" in rp else ""))
        if f["cause"]:
            o.append("- Cause: " + f["cause"])
        if fixes.get(f["id"], {}).get("state") == "fixed":
            o.append("- **Fixed** in your code, not committed. The same replay no longer shows it. Change: `patches/fix-%s.patch`" % fixes[f["id"]]["key"])
        elif f.get("fix"):
            o.append("- Suggested fix: %s To have it done, say \"fix %s\"." % (f["fix"].rstrip(".") + ".", f["id"]))
        if f["decided"]:
            o.append("- Decided by %s: %s" % (f["decided"]["by"], f["decided"]["why"]))
        if f["affects"]:
            o.append("- Flows using this code: " + ", ".join("%s %s" % (x["priority"], x["id"]) for x in f["affects"]))
        if f["ask_first"] and fixes.get(f["id"], {}).get("state") != "fixed":
            o.append("- **Ask first:** this fix can change a main flow.")
        o.append("")
    import target, guard
    o += target.report(d) + guard.report(d)
    import network
    tried = rjson(os.path.join(d, "network.json"), [])
    if tried:
        o += ["## Weak networks", ""] + [x for r in tried for x in ["### " + r["name"], ""] + network.show(r)[:1] + [""] + network.show(r)[1:] + [""]]
    versus = rjson(os.path.join(d, "compare.json"), {}).get("rows", [])
    if versus:
        o += ["## Old code against new code", "", "| What | Old | New | Change | Verdict |", "|---|---|---|---|---|"]
        o += ["| %s, %s | %s %s | %s %s | %s | %s |" % (r["target"], r["label"], r["old"], r["unit"], r["new"], r["unit"], "" if r["change_pct"] is None else "%+.1f%%" % r["change_pct"], r["verdict"]) for r in versus] + [""]
    o += ["## Numbers", "", "| Metric | Now | Before | From | Change |", "|---|---|---|---|---|"]
    for n, m in sorted(nums.items()):
        old, src = (m["before"], "before the change") if "before" in m else ((prev or {}).get("metrics", {}).get(n), "last run")
        o.append("| %s | %s %s | %s | %s | %s |" % (n, m["value"], m["unit"], "" if old is None else old, "" if old is None else src, change_text(m, old)))
    o += ["", "These are single measurements on one machine, so a small change in time can be noise. Only `ut compare` can show that nothing got slower."]
    left = [t for t in tests if t["status"] not in live.OVER or t["status"] == "skipped"]
    if left:
        o += ["", "## Not done", ""] + ["- %s (%s): %s" % (t["name"], t["layer"], t["note"] or t["status"]) for t in left]
    wjson(os.path.join(d, "result.json"), {"findings": fs, "metrics": nums})
    with open(os.path.join(d, "REPORT.md"), "w") as f:
        f.write("\n".join(o) + "\n")
    append(os.path.join(HOME, "history.jsonl"), {
        "run": meta["id"], "feature": meta["feature"], "machine": meta["machine"], "commit": meta["commit"],
        "metrics": {n: m["value"] for n, m in nums.items() if not m.get("busy")},
        "experts": {e: {"found": sum(f["expert"] == e for f in fs), "verified": sum(f["expert"] == e and f["verdict"] in ("verified", "duplicate") for f in fs)}
                    for e in {f["expert"] for f in fs}}})
    recall.sync(d)
    meta["status"] = "done"
    meta["ended"] = meta.get("ended") or time.time()
    wjson(os.path.join(d, "run.json"), meta)
    live.show_upload(d, live.build(d))
    clean(only=d)
    print(o[4] + "\n" + os.path.join(d, "REPORT.md"))


def history():
    """One entry for each run, the newest. `ut finish` can run twice on a run."""
    return list({h["run"]: h for h in lines(os.path.join(HOME, "history.jsonl"))}.values())


def cmd_history(a):
    """How each expert performed over time, and how one feature's numbers moved."""
    score = {}
    for h in history():
        for e, s in h["experts"].items():
            x = score.setdefault(e, [0, 0])
            x[0] += s["found"]
            x[1] += s["verified"]
        if a.metric:
            for n, v in h["metrics"].items():
                if a.metric in n:
                    print(h["run"], n, v)
    for e, (n, v) in sorted(score.items()):
        print("%-14s %d of %d findings verified" % (e, v, n))


# ---------- trusted tools, pinned in tools.json

CACHE = os.path.expanduser("~/.cache/ultimate-testing")


def catalog():
    return rjson(os.path.join(HERE, "tools.json"))


def tool_path(name):
    """Fetch a pinned tool into the cache once. Nothing is installed in the project or system-wide."""
    cat = catalog()
    t = cat["tools"].get(name) or die("not in tools.json: " + name)
    home = os.path.join(CACHE, "%s-%s" % (name, t["version"]))
    if "pypi" in t:
        if not shutil.which("uvx"):
            die("needs uv: https://docs.astral.sh/uv/")
        pin = ["uvx", "--exclude-newer", cat["cutoff"], "--from", "%s==%s" % (t["pypi"], t["version"])]
        return pin + ([] if t.get("library") else [name])
    exe = os.path.join(home, t.get("exe", name)) if "binary" in t else os.path.join(home, "node_modules", ".bin", name)
    if not os.path.isdir(home):
        if free_gb() < MIN_FREE_GB:
            die("under %d GB free, not fetching %s" % (MIN_FREE_GB, name))
        tmp = home + "." + uuid.uuid4().hex[:6]
        os.makedirs(tmp)
        try:
            if "binary" in t:
                key = "%s-%s" % (sys.platform, "arm64" if platform.machine() in ("arm64", "aarch64") else "x64")
                b = t["binary"].get(key) or die("no %s build for %s" % (name, key))
                data = urllib.request.urlopen(b["url"], timeout=120).read()
                got = hashlib.sha256(data).hexdigest()
                if got != b["sha256"]:
                    die("CHECKSUM MISMATCH for %s: got %s. Do not use it. Tell the user." % (name, got))
                if "exe" in t:  # the tool needs its whole folder
                    with zipfile.ZipFile(io.BytesIO(data)) as z:
                        z.extractall(tmp)
                    for f in glob.glob(os.path.join(tmp, os.path.dirname(t["exe"]), "*")):
                        os.chmod(f, 0o755)
                    data = None
                elif b["url"].endswith(".zip"):
                    z = zipfile.ZipFile(io.BytesIO(data))
                    data = z.read(next(n for n in z.namelist() if os.path.basename(n) == name))
                elif b["url"].endswith(".tar.gz"):
                    z = tarfile.open(fileobj=io.BytesIO(data))
                    data = z.extractfile(next(m for m in z.getmembers() if os.path.basename(m.name) == name)).read()
                if data is not None:
                    with open(os.path.join(tmp, name), "wb") as f:
                        f.write(data)
                    os.chmod(os.path.join(tmp, name), 0o755)
            else:
                p = subprocess.run(["npm", "install", "--prefix", tmp, "--ignore-scripts", "--no-audit", "--no-fund",
                                    "--before", cat["cutoff"], "%s@%s" % (t["npm"], t["version"])],
                                   capture_output=True, text=True, cwd=tmp)
                if p.returncode:
                    die("npm: " + p.stderr[-800:])
            os.rename(tmp, home)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return [os.path.join(home, "node_modules", t["npm"]) if t.get("library") else exe]


def cmd_tool(a):
    """Run a pinned tool, or print where a pinned library is."""
    t = catalog()["tools"].get(a.name, {})
    path = tool_path(a.name)
    if t.get("library") and not a.cmd:
        print(" ".join(path))
        return
    env = dict(os.environ, SEMGREP_SEND_METRICS="off", K6_NO_USAGE_REPORT="true", DO_NOT_TRACK="1")
    sys.exit(subprocess.run(path + (a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd), env=env).returncode)


def cmd_skill(a):
    """Fetch a pinned expert skill at its exact commit and print its folder. Read it; do not run its scripts."""
    s = catalog()["skills"].get(a.name) or die("not in tools.json: " + a.name)
    home = os.path.join(CACHE, "skill-%s-%s" % (a.name, s["commit"][:12]))
    if not os.path.isdir(home):
        tmp = home + "." + uuid.uuid4().hex[:6]
        os.makedirs(tmp)
        try:
            git("init", "-q", cwd=tmp)
            git("fetch", "-q", "--depth", "1", "--filter=blob:none", s["repo"], s["commit"], cwd=tmp)
            git("config", "remote.origin.url", s["repo"], cwd=tmp)
            git("config", "remote.origin.promisor", "true", cwd=tmp)
            git("sparse-checkout", "set", "--no-cone", *["/" + p for p in s["paths"]], cwd=tmp)
            git("checkout", "-q", s["commit"], cwd=tmp)  # with the paths given here instead, git asks for the files one by one
            shutil.rmtree(os.path.join(tmp, ".git"))
            os.rename(tmp, home)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    print("%s\nby %s, %s, %s" % (os.path.join(home, s["paths"][0]), s["by"], s["license"], s["repo"]))


def cmd_doctor(a):
    """What this machine has, and which pinned tools are cached."""
    for t in "git node npm python3 uvx docker".split():
        print("%-16s %s" % (t, shutil.which(t) or "missing"))
    node = subprocess.run(["node", "-v"], capture_output=True, text=True).stdout.strip() if shutil.which("node") else ""
    old = bool(node) and tuple(int(x) for x in re.findall(r"\d+", node)[:2]) < NODE
    print("versions         Python %s, Node %s%s" % (platform.python_version(), node or "missing", ". TOO OLD: ut page, ut trace and made inputs need Node %d.%d or newer" % NODE if old else ""))
    for n, t in catalog()["tools"].items():
        cached = os.path.isdir(os.path.join(CACHE, "%s-%s" % (n, t["version"])))
        print("%-16s %-9s %-13s %s" % (n, t["version"], "cached" if cached else "uvx" if "pypi" in t else "on first use", t["why"]))
    print("disk free %.1f GB\nstate %s\ntool cache %s" % (free_gb(), HOME, CACHE))


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # a stop then cleans up as Ctrl-C does: what was started ends, copies go
    ap = argparse.ArgumentParser(prog="ut.py")
    ap.add_argument("--run")
    s = ap.add_subparsers(dest="c", required=True)

    def add(name, fn, *args):
        p = s.add_parser(name, help=(fn.__doc__ or "").split("\n")[0])
        p.set_defaults(fn=fn)
        for names, kw in args:
            p.add_argument(*names.split(), **kw)
        return p
    rest = ("cmd", {"nargs": argparse.REMAINDER})
    add("init", cmd_init, ("--base", {"help": "the old code, when the change is already committed"}), ("--feature", {"required": True}), ("--goal", {"default": "", "help": "one or two sentences: what must be true for the user"}), ("--mode", {"choices": ["quick", "standard", "deep"], "default": "standard"}),
        ("--browsers", {"nargs": "+", "choices": ["firefox", "webkit"], "help": "only those the user chose. Chromium always runs. webkit is the engine of Safari"}))
    add("doctor", cmd_doctor)
    add("tool", cmd_tool, ("name", {}), rest)
    add("skill", cmd_skill, ("name", {}))
    add("worktree", cmd_worktree, ("name", {}), ("--link", {"action": "append"}), ("--merge", {"help": "also merge this branch into the copy, such as origin/main"}))
    add("port", cmd_port)
    probe = ("--probe", {"choices": ["node", "python"]})
    measure = ("--measure", {"action": "append", "choices": ["cpu", "cover", "leak"], "help": "extra data from the probe"})
    add("exec", cmd_exec, ("--name", {"required": True}), ("--exclusive", {"action": "store_true"}), ("--cwd", {}), probe, measure,
        ("--timeout", {"type": float, "default": 300}), ("--tail", {"type": int, "default": 3000}), rest)
    add("serve", cmd_serve, ("--name", {"required": True}), ("--ready", {"help": "web address that answers once it is up"}), ("--ready-cmd", {"help": "for anything else, such as a worker or a TCP server: a command that ends with 0 once it is up"}), ("--cwd", {}), probe, measure,
        ("--timeout", {"type": float, "default": 60}), rest)
    add("stop", cmd_stop, ("name", {}))
    add("load", cmd_load, ("url", {}), ("--name", {"required": True}), ("--rate", {"type": int, "default": 100}),
        ("--seconds", {"type": int, "default": 20}), ("--method", {"default": "GET"}), ("--body", {"help": "{n} here or in the address becomes a new number in each request, for things that work only once"}), ("--from", {"dest": "first", "type": int, "default": 1, "help": "first number for {n}"}),
        ("--headers", {"help": "JSON"}), ("--allow-host", {"help": "only after the user said yes to this host"}))
    add("probe", cmd_probe, ("name", {}), ("--requests", {"type": int, "help": "requests you sent, for servers the probe cannot split by route"}))
    add("hot", cmd_hot, ("name", {}), ("--top", {"type": int, "default": 8}))
    add("cover", cmd_cover, ("name", {}))
    add("debug", cmd_debug, ("--at", {"help": "FILE:LINE"}), ("--when", {"help": "stop only if this is true"}),
        ("--show", {"action": "append", "help": "expression to print at each stop"}), ("--throws", {"choices": ["uncaught", "all"]}),
        ("--trigger", {"help": "shell command to run once the app is up, such as a curl"}), ("--after", {"type": float, "default": 1}),
        ("--max", {"type": int, "default": 3}), ("--timeout", {"type": float, "default": 20}), ("--cwd", {}), rest)
    add("mutate", cmd_mutate, ("--cwd", {"required": True}), ("--test", {"required": True}), ("--name", {"default": "tests"}),
        ("--build", {"help": "command that fails when the code does not compile, for languages other than Python and JavaScript"}), ("--timeout", {"type": float, "default": 60}))
    add("bisect", cmd_bisect, ("--good", {"required": True}), ("--bad", {"default": "HEAD"}), ("--check", {"required": True}),
        ("--timeout", {"type": float, "default": 120}))
    add("gclog", cmd_gclog, ("file", {}), ("--format", {"choices": list(GC_LOG), "required": True}), ("--name", {"default": "app"}))
    add("metric", cmd_metric, ("name", {}), ("value", {"type": float}), ("unit", {}), ("--better", {"choices": ["lower", "higher"], "default": "lower"}), ("--col", {"choices": ["speed", "network", "memory", "database", "screen"], "help": "column of `ut covered` this number fills"}))
    add("gate", cmd_gate, ("--cwd", {}), ("--timeout", {"type": float, "default": 120}), ("--label", {"help": "before or after a change. With --cwd and no label, nothing is saved"}),
        ("--serial", {"action": "store_true"}))
    add("impact", cmd_impact, ("files", {"nargs": "+"}))
    add("finding", cmd_finding)
    add("board", cmd_board, ("--todo", {}), ("--pending", {"action": "store_true"}), ("--fixes", {"action": "store_true"}))
    add("decide", cmd_decide, ("ids", {"nargs": "+"}), ("--fix", {"required": True}), ("--why", {"required": True}),
        ("--by", {"required": True, "choices": ["experts", "main agent", "user"], "help": "who settled it"}))
    add("vote", cmd_vote, ("id", {}), ("verdict", {"choices": ["confirm", "refute", "unsure"]}), ("--expert", {"required": True}), ("--reason", {"required": True}),
        ("--at", {"help": "FILE:LINE of the code that refutes it"}), ("--quote", {"help": "that code, copied"}), ("--ran", {"help": "or the name of the run that refutes it"}))
    add("verdict", cmd_verdict, ("id", {}), ("status", {"choices": ["verified", "rejected", "duplicate"]}), ("--proof", {"required": True}),
        ("--cause", {"help": "why it happens, at the line that is wrong. `ut fix` and `ut learn` need it"}), ("--expected", {"help": "what should have happened"}))
    add("prompt", cmd_prompt, ("file", {}), ("--name", {"default": "prompt"}), ("--model", {}), ("--params", {"default": "{}"}),
        ("--log", {"help": "metrics as JSON"}), ("--history", {"action": "store_true"}))
    add("finish", cmd_finish, ("--force", {"action": "store_true"}))
    add("clean", cmd_clean, ("--tools", {"action": "store_true", "help": "also delete the tool cache"}), ("--all", {"action": "store_true"}), ("--purge", {"action": "store_true", "help": "also delete reports and history"}))
    add("stats", cmd_stats, ("--all", {"action": "store_true"}))
    add("history", cmd_history, ("--metric", {}))
    if not sys.flags.dont_write_bytecode:  # compiled parts go to our cache, never into the skill's folder
        sys.dont_write_bytecode, sys.pycache_prefix = False, os.path.join(CACHE, "pyc")
    sys.modules.setdefault("ut", sys.modules[__name__])  # the parts import ut: without this the whole file is read and compiled a second time
    for part in ("live", "android", "compare", "guard", "follow", "effect", "sample", "page", "browsers", "keep", "contract", "attack", "fix", "learn", "network", "func", "recall", "target"):
        if os.path.exists(os.path.join(HERE, part + ".py")):
            importlib.import_module(part).register(add)
    s.add_parser("help").set_defaults(fn=lambda a: ap.print_help())
    a = ap.parse_args()
    if getattr(a, "cmd", None) and a.cmd[0] == "--":
        a.cmd = a.cmd[1:]
    began, code, inside = time.time(), 2, os.environ.get("UT_INSIDE")
    os.environ["UT_INSIDE"] = "1"  # ut calls itself. Those calls are part of this one
    if a.c == "run" and not inside:
        t = telemetry_dirs(a)[1]
        if t:
            log_phase(a, t, began, True)
    try:
        sys.modules["guard"].door(a)  # no program of the project starts while a setting leads to a live database
        a.fn(a)
        code = 0
    except SystemExit as e:
        code = 0 if e.code is None else e.code if isinstance(e.code, int) else 2
        raise
    except OSError as e:
        if e.errno not in (errno.ENOSPC, errno.EROFS, errno.EACCES, errno.EDQUOT):
            raise
        die("%s: %s" % (e.strerror, e.filename or "a file that ut reads or writes"))
    finally:
        if not inside:
            log_command(a, began, code)


if __name__ == "__main__":
    main()
