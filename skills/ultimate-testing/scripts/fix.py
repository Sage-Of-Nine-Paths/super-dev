"""Fix proven bugs, one group at a time, in a copy of the code. A fix counts only after the same replay fails on it and still shows the bug on the old code.
See references/fix.md."""
import argparse, contextlib, fcntl, hashlib, io, json, os, re, shutil, subprocess, sys, time
from urllib.parse import urlsplit

import ut as u

TEST = re.compile(r"(^|/)(tests?|specs?|__tests__|__snapshots__|e2e|cypress|testdata)/|(^|/)test_[^/]+$|[._-](test|tests|spec)\.[^/]+$|(Test|Tests|Spec|IT)\.(java|kt|cs|swift|scala|php)$|\.(snap|feature)$", re.I)
SETUP = re.compile(r"(^|/)(jest|vitest|playwright|karma|cypress|babel|tsconfig|\.mocharc|\.eslintrc|eslint|ruff|pytest|tox|\.rspec|phpunit|\.golangci|codecov|\.coveragerc)[\w.-]*\.?(config\.\w+|json|ini|toml|ya?ml|xml|js|cjs|mjs|ts)?$", re.I)
RUNNER = re.compile(r"pytest|addopts|testpaths|collect_ignore|deselect|--ignore|\bruff\b|flake8|mypy|coverage|^\s*\"?(test|lint|check)[\w:-]*\"?\s*:", re.I)  # lines of a mixed file that steer the tests
MIXED = re.compile(r"(^|/)(pyproject\.toml|setup\.(cfg|py)|package\.json|Makefile|conftest\.py|Rakefile|build\.gradle(\.kts)?|pom\.xml)$")
SKIP = re.compile(r"\.(skip|only|todo|fixme)\b\s*[.(]|\b(xit|xdescribe|xtest|fdescribe|fit)\s*\(|pytest\.(mark\.)?(skip|xfail|importorskip)|@(skip|xfail|skipif|Ignore|Disabled)\b|@unittest\.skip|\bskipTest\b|SkipTest|\bt\.Skip"
                  r"|#\[ignore|\[(Ignore|Skip)\b|\bSkip\s*=|:skip\b|XCTSkip|\bpending\b\s*['\"(]|markTestSkipped|\bassume(True|False|That)\b")
LEAVE = re.compile(r"\b(sys\.exit|os\._exit|process\.exit|os\.Exit|System\.exit|quit|exit)\s*\(|^\s*return\s*;?\s*$")
LOADS = re.compile(r"^\s*(import\b|from\s+\S+\s+import\b|use\b|using\b|#include|package\b|(const|let|var)\b.*\brequire\(|[})\];,]*\s*$)")
DATA = re.compile(r"(\.(db|sqlite3?|log|pid|rdb|aof|mdb|dump|bak|tmp|pyc)|[.-](wal|shm|journal))$", re.I)
PLAIN = re.compile(r"(^|/)[^/.]+$|\.(txt|json|jsonl|ndjson|csv|tsv|xml|ya?ml|dat|bin|parquet)$", re.I)
NOT_THERE = re.compile(r"ImportError|ModuleNotFoundError|NameError|has no attribute|Cannot find (module|name)|is not (defined|a function|exported)|does not provide an export|undefined:|undefined (method|function|local)|cannot find (symbol|function|value)|unresolved (import|reference)|SyntaxError|error CS0|has no member", re.I)
HUSH = re.compile(r"eslint-disable|@ts-(ignore|nocheck|expect-error)|#\s*noqa|type:\s*ignore|pylint:\s*disable|\bnolint\b|@SuppressWarnings|rubocop:disable|istanbul ignore|c8 ignore|pragma:\s*no cover|#\[allow\(")
RISKY = re.compile(r"pay(ment|out|s)?\b|charg|refund|invoice|billing|price|currency|auth|login|logout|session|password|passwd|token|secret|permission|\brole|admin|crypt|"
                   r"\b(insert\s+into|update\s+\w+\s+set|delete\s+from|alter\s+table|create\s+(table|index)|drop\s+)|migrat|schema", re.I)
SETTINGS = re.compile(r"(^|/)(package\.json|.*lock(\.json|\.yaml)?|requirements[\w-]*\.txt|pyproject\.toml|go\.(mod|sum)|Cargo\.toml|Gemfile|pom\.xml|build\.gradle(\.kts)?|composer\.json|Dockerfile|docker-compose[\w.-]*|\.env[\w.]*|.*\.(tf|sql|prisma))$|(^|/)(migrations?|config|settings|\.github)(/|\.)", re.I)
LEVEL = {1: "narrow: the bug, main flows, old bugs near it, the project's tests", 2: "shared: also every flow, and old against new code for the parts that rely on it", 3: "wide: also a second review, for security"}
TRIES = 2


# ---------- what we remember about each fix

def path_of(d):
    return os.path.join(d, "fix.json")


@contextlib.contextmanager
def held(d):
    """Several agents fix at the same time, so one writes at a time."""
    with open(os.path.join(d, "fix.lock"), "w") as l:
        fcntl.flock(l, fcntl.LOCK_EX)
        all_ = u.rjson(path_of(d), {})
        yield all_
        u.wjson(path_of(d), all_)


def note(d, key, **more):
    with held(d) as f:
        f[key] = dict(f.get(key, {}), **more)
        return f[key]


def group(d, bug):
    """(key, record) of the fix that holds this bug."""
    for k, v in u.rjson(path_of(d), {}).items():
        if bug == k or bug in v["ids"]:
            return k, v
    u.die("no fix was started for %s. Start with: ut fix start %s" % (bug, bug))


def states(d):
    return {i: dict(v, key=k) for k, v in u.rjson(path_of(d), {}).items() for i in v["ids"]}


def copies(d, name):
    return next((w for w in reversed(u.lines(os.path.join(d, "worktrees.jsonl"))) if w["name"] == name and os.path.isdir(w["path"])), None)


def copy_code(a, name):
    """A copy of the code as it is now, with uncommitted work."""
    with contextlib.redirect_stdout(io.StringIO()):
        u.cmd_worktree(argparse.Namespace(run=a.run, name=name, link=None))
    return copies(u.run_dir(a), u.slug(name))


def discard(w):
    for l in w["linked"]:
        p = os.path.join(w["path"], l)
        if os.path.islink(p):
            os.unlink(p)
    u.git("worktree", "remove", "--force", w["path"], cwd=u.ROOT, check=False)


def left_out(w):
    """Files the app wrote while it ran in the copy. They are data, and must never go into the user's folder."""
    names = [f for f in u.git("diff", "--cached", "--no-renames", "--name-only", "-z", w["tree"], cwd=w["path"]).decode(errors="replace").split("\0") if f]
    own = set(u.git("ls-files", "-z", cwd=u.ROOT).decode(errors="replace").split("\0"))
    return [f for f in names if DATA.search(f) or f not in own and os.path.exists(os.path.join(u.ROOT, f)) and PLAIN.search(f)]


def only_code(w):
    return ["--", ".", *[":(exclude,literal,top)" + f for f in left_out(w)]]


def patch_of(w):
    u.snapshot(w["path"], w["linked"])
    return u.git("diff", "--cached", "--binary", "--no-ext-diff", "--no-textconv", w["tree"], *only_code(w), cwd=w["path"])


def touched(w):
    """[(file, added lines, removed lines, status)]"""
    out = []
    names = u.git("diff", "--cached", "--no-renames", "--name-status", "-z", w["tree"], *only_code(w), cwd=w["path"]).decode(errors="replace").split("\0")
    for how, f in zip(names[::2], names[1::2]):
        text = u.git("diff", "--cached", "--no-renames", "--no-ext-diff", "--no-textconv", "-U0", w["tree"], "--", f, cwd=w["path"]).split("\n")
        body = text[next((i for i, l in enumerate(text) if l.startswith("@@")), len(text)):]
        out.append((f, [l[1:] for l in body if l[:1] == "+"], [l[1:] for l in body if l[:1] == "-"], how))
    return out


def weakened(files):
    """Ways to make a red test green without a fix."""
    out = []
    for f, plus, minus, how in files:
        test, bare = bool(TEST.search(f)), lambda l: re.sub(r"[\s,;]+", "", l)
        lost = [l for l in minus if bare(l) and not LOADS.search(l) and bare(l) not in set(map(bare, plus))]  # any line: an expected value often stands in a table, far from its check
        if test and how == "D":
            out.append("%s: a test file was deleted" % f)
        elif test and how != "A" and lost:
            out.append("%s: a line in an old test was changed or removed: %s" % (f, lost[0].strip()[:100]))
        for l in plus:
            if test and SKIP.search(l):
                out.append("%s: a test is skipped: %s" % (f, l.strip()[:100]))
            elif test and how != "A" and LEAVE.search(l):
                out.append("%s: an old test may now end early: %s" % (f, l.strip()[:100]))
            if HUSH.search(l):
                out.append("%s: a warning is silenced: %s" % (f, l.strip()[:100]))
        if SETUP.search(f) and (how != "A" or not test) or MIXED.search(f) and any(RUNNER.search(l) for l in plus + minus):
            out.append("%s: the setup of the tests or the linter was changed" % f)
    return list(dict.fromkeys(out))


def how_wide(files):
    """How much to test again: (level, why). The widest reason wins."""
    names = [f for f, *_ in files if not TEST.search(f)]
    if not names:
        return 3, "it changes no code of the app"
    for f, plus, minus, _ in files:
        if TEST.search(f):
            continue
        if SETTINGS.search(f):
            return 3, "%s holds dependencies, settings or the shape of the data" % f
        hit = RISKY.search(f) or next(filter(None, map(RISKY.search, plus + minus)), None)
        if hit:
            return 3, "%s touches money, login, access or stored data (\"%s\")" % (f, hit.group().strip()[:30])
    alive = [f for f in names if os.path.isfile(os.path.join(u.ROOT, f))]
    if alive:
        p = subprocess.run([sys.executable, os.path.join(u.HERE, "ut.py"), "neighbours", *alive], cwd=u.ROOT, capture_output=True, text=True)
        if p.returncode:
            return 3, "nobody can tell what relies on %s" % ", ".join(alive[:3])
        if "IMPORTED BY (steps away)" in p.stdout or "USE THE SAME TABLES" in p.stdout:
            return 2, "other files rely on %s" % ", ".join(alive[:3])
    hit = [h["id"] for h in u.hit_flows(names) if h["priority"] in ("P0", "P1")]
    return (2, "the flow %s uses it" % ", ".join(hit)) if hit else (1, "nothing else relies on it")


# ---------- run something on the old and the new code

def bring(text, copy):
    """Scripts of this skill that a command names, put into the copy, so that they are the same for old and new code."""
    for rel in set(re.findall(r"\.ultimate-testing/([\w./-]+)", text)):
        src, dst = os.path.join(u.HOME, rel), os.path.join(copy, ".ultimate-testing", rel)
        if os.path.isfile(src) and os.path.realpath(src).startswith(u.HOME + os.sep) and os.path.realpath(copy) != os.path.realpath(u.ROOT):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)


def stuck_address(cmd, cwd):
    """A script that always opens one address would test the old app, whatever --url says."""
    import recall
    for word in re.findall(r"[\w./-]+", cmd):
        f = os.path.join(cwd, word)
        if os.path.isfile(f) and os.path.getsize(f) < 200_000:
            text = open(f, errors="replace").read()
            if re.search(r"https?://" + recall.LOCAL + r":\d+", text) and "UT_URL" not in text:
                return word
    return None


def shell(d, cmd, cwd, url, timeout):
    import recall
    env = dict(u.base_env(d), UT_ROOT=cwd, **({"UT_URL": url} if url else {}))
    try:
        p = u.run_group(["sh", "-c", recall.aim(cmd, url)], cwd=cwd, env=env, text=True, errors="replace", stdin=subprocess.DEVNULL, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()[-600:]
    except subprocess.TimeoutExpired:
        return 124, "still running after %g s" % timeout


def look(d, spec, cwd, url, out):
    """seen, gone, unsteady or could-not-run, for one replay on one copy of the code."""
    import live, recall
    text = recall.aim(json.dumps(spec), url)
    bring(text, cwd)
    spec = json.loads(text)
    if "shows" in spec and url and stuck_address(spec["shows"], cwd):
        return "could-not-run", "%s always opens the same address. Let it read UT_URL" % stuck_address(spec["shows"], cwd), {}
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    u.wjson(os.path.join(out, "replay.json"), spec)
    with open(os.path.join(out, "log.txt"), "w") as log, contextlib.redirect_stdout(log):
        r = live.play(d, spec, out, 3 if "shows" in spec else 2, cwd=cwd, extra={"UT_URL": url} if url else None)
    if not r:
        return "could-not-run", "the replay itself broke", {}
    return live.outcome(r), str(r.get("stopped") or next((t.get("error") for t in r.get("tries", []) if t.get("failed_step")), "") or ""), r


def answers(url):
    import contract
    return contract.ask(url, {"path": "/"}, 8)[0] > 0


def silent(text):
    """An address this command opens, if no app answers on any of them. A check that fails for this reason says nothing about the code."""
    import recall
    texts = [text] + [open(f, errors="replace").read() for f in {os.path.join(u.ROOT, w) for w in re.findall(r"[\w./-]+", text)} if os.path.isfile(f) and os.path.getsize(f) < 200_000]
    urls = sorted({"http://" + m.group() for t in texts for m in re.finditer(recall.LOCAL + r":\d+", t)})
    return urls[0] if urls and not any(map(answers, urls)) else None


def runs_from(url, copy):
    """Does the app on this address run from the copy? None when this computer does not say, as for Docker."""
    port = urlsplit(url).port
    ask = lambda *a: subprocess.run(["lsof", "-n", "-P", *a], capture_output=True, text=True).stdout
    try:
        pids = {l[1:] for l in ask("-iTCP:%s" % port, "-sTCP:LISTEN", "-Fp").split("\n") if l[:1] == "p"} if port else set()
        homes = [l[1:] for p in pids for l in ask("-a", "-p", p, "-d", "cwd", "-Fn").split("\n") if l[:1] == "n"]
    except OSError:
        return None
    homes = [os.path.realpath(h) for h in homes if h not in ("/", "")]
    inside = lambda h, top: h == top or h.startswith(top + os.sep)
    if any(inside(h, copy) for h in homes):
        return True
    return False if any(inside(h, os.path.realpath(u.ROOT)) for h in homes) else None  # outside the repo: Docker, or a service


def has_address(text):
    """Does this command, or a script it names, open a running app?"""
    import recall
    rx = re.compile(r"(?<![\w/@.])" + recall.LOCAL + r":\d+|https?://" + recall.LOCAL + "|UT_URL")
    if rx.search(text):
        return True
    files = {os.path.join(u.ROOT, w) for w in re.findall(r"[\w./-]+", text)}
    return any(rx.search(open(f, errors="replace").read()) for f in files if os.path.isfile(f) and os.path.getsize(f) < 200_000)


class Card:
    """Lines of one check: pass, FAIL or cannot tell."""

    def __init__(self):
        self.bad, self.dark = [], []

    def __call__(self, state, what, why=""):
        (self.bad if state == "FAIL" else self.dark if state == "CANNOT TELL" else []).append(what)
        print("%-12s %s%s" % (state, what, ": " + why.strip().replace("\n", "\n             ") if why else ""))


def flow_checks(d, card, level, cwd, url, red, timeout, save=False):
    """Main flows always. With a wider change, every flow. `red`: flows known to fail on the old code."""
    for f in u.flows():
        if f["priority"] != "P0" and level < 2:
            continue
        if not f.get("check"):
            if f["priority"] == "P0":
                card("CANNOT TELL", "main flow " + f["id"], "it has no check in flows.json")
            continue
        bring(f["check"], cwd)
        stuck = url and stuck_address(f["check"], cwd)
        if stuck:
            card("CANNOT TELL", "flow " + f["id"], "%s always opens the same address, so it would test the old app. Let it read UT_URL" % stuck)
            continue
        t = time.monotonic()
        code, text = shell(d, f["check"], cwd, url, timeout)
        took = round(time.monotonic() - t, 2)
        if save:
            u.append(os.path.join(d, "gate.jsonl"), {"flow": f["id"], "priority": f["priority"], "ok": code == 0, "label": "run", "seconds": took})
            u.append(os.path.join(d, "tests.jsonl"), {"id": "flow-" + f["id"], "status": "fail" if code else "pass", "t": time.time(), "seconds": took, "note": text if code else ""})
        if not code:
            card("pass", "flow " + f["id"])
        elif f["id"] not in red and not save and silent(f["check"]):
            card("CANNOT TELL", "flow %s fails here, and no app answers on %s, so nobody knows if it worked before" % (f["id"], silent(f["check"])), "start the old app too")
        elif f["id"] in red or not save and shell(d, f["check"], u.ROOT, None, timeout)[0]:
            red.append(f["id"])
            card("as before", "flow %s fails on the old code too, so this fix did not break it" % f["id"])
        else:
            card("FAIL", "flow " + f["id"], text)


def old_bugs(d, card, files, cwd, url, skip):
    """Fixed bugs near these files must stay fixed."""
    import recall
    flows = {h["id"] for h in u.hit_flows(files)}
    for e in recall.memory().values():
        if e["kind"] != "bug" or e["status"] != "fixed" or e["id"] in skip or not (set(e["files"]) & set(files) or set(e["flows"]) & flows or e["priority"] == "P0"):
            continue
        spec = u.rjson(recall.store("bugs", e["id"], "replay.json"))
        if not spec:
            card("CANNOT TELL", "old bug " + e["title"], "it has no replay. Look by hand")
            continue
        for rel, body in u.rjson(recall.store("bugs", e["id"], "files.json"), {}).items():
            p = os.path.join(u.HOME, rel)
            if not os.path.exists(p):
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w") as f:
                    f.write(body)
        state, why, _ = look(d, spec, cwd, url, os.path.join(d, "raw", "fix", "old-" + e["id"]))
        card({"gone": "pass", "could-not-run": "CANNOT TELL"}.get(state, "FAIL"), "old bug stays fixed: " + e["title"], why if state == "could-not-run" else "")


def suite(d, card, a, cwd, url):
    if a.suite:
        code, text = shell(d, a.suite, cwd, url, a.timeout)
        if not code:
            return card("pass", "the project's tests")
        if cwd != u.ROOT and shell(d, a.suite, u.ROOT, None, a.timeout)[0]:
            return card("CANNOT TELL", "the project's tests fail on the old code too", "run only those that pass on the old code, so a new failure shows\n" + text)
        return card("FAIL", "the project's tests", text)
    card("pass" if a.no_suite else "CANNOT TELL", "the project's tests did not run", a.no_suite or "give --suite COMMAND, or --no-suite WHY")


# ---------- the steps

def spec_of(d, i):
    return u.rjson(os.path.join(d, "dashboard", "bugs", i, "replay.json"))


def missing(d, f):
    r = u.rjson(os.path.join(d, "dashboard", "bugs", f["id"], "result.json"), {})
    out = []
    if f["verdict"] != "verified":
        out.append("it is not proven. Verify it first")
    if not f["cause"] or not f["expected"]:
        out.append('its cause is not written: ut verdict %s verified --proof "..." --cause "..." --expected "..."' % f["id"])
    if not spec_of(d, f["id"]) or not r.get("seen"):
        out.append("no replay shows it: ut replay %s, see references/replay.md" % f["id"])
    elif r["seen"] < r["times"]:
        out.append("its replay shows it only %d of %d times, so a fix could not be proven. Make the replay steady" % (r["seen"], r["times"]))
    return out


def cmd_list(a, d):
    mine, n = states(d), 0
    for f in u.tally(d):
        if f["verdict"] == "verified":
            n += 1
            s, todo = mine.get(f["id"], {}).get("state"), missing(d, f)
            print("%s [%s] %s\n   %s" % (f["id"], f["severity"], f["title"], s or ("NOT READY: " + "; ".join(todo) if todo else "ready to fix" + (", ask the user first: it touches a main flow" if f["ask_first"] else ""))))
    if n:
        return print("Ask the user which ones to fix. Then: ut fix start ID")
    print("no proven bug in this run")
    runs = os.path.join(u.HOME, "runs")
    for x in sorted((x for x in os.listdir(runs) if os.path.join(runs, x) != d), reverse=True):
        left = [f["id"] for f in u.tally(os.path.join(runs, x)) if f["verdict"] == "verified" and states(os.path.join(runs, x)).get(f["id"], {}).get("state") != "fixed"]
        if left:
            print("An earlier run proved %s: ut --run %s fix list" % (", ".join(left[:8]), x))


def cmd_start(a, d):
    fs = {f["id"]: f for f in u.tally(d)}
    for i in a.ids:
        f = fs.get(i) or u.die("unknown finding " + i)
        if i in states(d) and states(d)[i]["state"] not in ("undone", "conflict"):
            u.die("%s is already in a fix: %s" % (i, states(d)[i]["state"]))
        todo = missing(d, f)
        if todo:
            u.die("%s cannot be fixed safely yet: %s" % (i, "; ".join(todo)))
        if f["ask_first"] and not a.approved:
            u.die("%s touches %s. Ask the user, then pass their words: --approved \"...\"" % (i, ", ".join(x["id"] for x in f["affects"])))
    key = a.ids[0]
    was = u.rjson(path_of(d), {}).get(key, {})
    refused = [] if a.again else was.get("refused", [])
    if was.get("tries", 0) >= TRIES and not a.again:
        u.die("%d tries failed. Tell the user what was tried. After their yes: --again \"their words\"" % was["tries"])
    old = copies(d, u.slug("fix-" + key))
    if old:
        discard(old)
    w = copy_code(a, "fix-" + key)
    for i in a.ids:
        b = os.path.join(d, "dashboard", "bugs", i)
        shutil.copy2(os.path.join(b, "result.json"), os.path.join(b, "before.json"))
    rec = note(d, key, ids=a.ids, state="fixing", by=a.by, path=w["path"], tries=0 if a.again else was.get("tries", 0), refused=refused, reviews=[], approved=a.approved or "", started=time.time())
    print("copy: %s" % w["path"])
    for i in a.ids:
        print("%s %s\n   cause: %s\n   expected: %s" % (i, fs[i]["title"], fs[i]["cause"], fs[i]["expected"]))
    busy = [k for k, v in u.rjson(path_of(d), {}).items() if k != key and v["state"] in ("fixing", "checked") and {fs[x]["file"] for x in v["ids"] if x in fs} & {fs[x]["file"] for x in a.ids}]
    if busy:
        print("WAIT: %s is being fixed in the same file. Apply that one first, then start this again" % ", ".join(busy))
    if w["linked"]:
        print("%s is shared with your real folder, so do not edit or install anything in it" % ", ".join(w["linked"]))
    print("Edit only in the copy. Fix the cause, with the smallest change. Add a test that fails without it. Do not touch old tests. Try %d of %d." % (rec["tries"] + 1, TRIES))


def cmd_check(a, d):
    key, rec = group(d, a.ids[0])
    if rec["state"] not in ("fixing", "checked", "refused"):
        u.die("this fix is %s" % rec["state"])
    if rec["tries"] >= TRIES:
        u.die("%d tries failed, so stop here. Tell the user what was tried. After their yes: ut fix start %s --again \"their words\"" % (rec["tries"], " ".join(rec["ids"])))
    w = copies(d, u.slug("fix-" + key)) or u.die("the copy is gone. Start again")
    patch = patch_of(w)
    files = touched(w)
    if not files:
        u.die("nothing was changed in %s" % w["path"])
    if hashlib.sha256(patch).hexdigest() in rec.get("refused", []):
        u.die("a reviewer said no to exactly this change. Change it first")
    if left_out(w):
        print("left out, since the app writes them: %s" % ", ".join(left_out(w)[:8]))
    url, specs = a.url.rstrip("/") if a.url else None, {i: spec_of(d, i) for i in rec["ids"]}
    web = has_address(json.dumps(specs)) or any(has_address(f.get("check") or "") for f in u.flows())
    copy = os.path.realpath(w["path"])
    if web and not url:
        u.die("the replay opens a running app. Start the fixed one from the copy on a free port, then pass --url:\n  ut serve --name fix-%s-app --cwd %s --ready http://localhost:PORT -- COMMAND" % (key, w["path"]))
    if url:
        import contract
        contract.near(url)
        if not answers(url):
            u.die("%s does not answer" % url)
        if runs_from(url, copy) is False:
            u.die("the app on %s does not run from the copy, so it is not the fixed code. Start it with --cwd %s" % (url, w["path"]))
    card = Card()
    level, why = how_wide(files)
    print("changed: %s\nretest %s\n  because %s" % (", ".join(f for f, *_ in files[:8]), LEVEL[level], why))
    if url and runs_from(url, copy) is None:
        print("NOTE: this computer does not say where the app on %s runs from. Make sure that it is the copy" % url)
    size = sum(len(p) + len(m) for _, p, m, _ in files)
    if len(files) > 10 or size > 300:
        print("NOTE: %d files and %d lines is a lot for one fix. Is all of it needed?" % (len(files), size))
    soft = weakened(files)
    for s in soft:
        card("pass" if a.ok_test else "FAIL", "tests may be weaker", s + (". The user said: " + a.ok_test if a.ok_test else ""))
    raw = os.path.join(d, "raw", "fix")
    for i, spec in specs.items():
        state, why_, _ = look(d, spec, copy, url, os.path.join(raw, i + "-new"))
        if state in ("seen", "unsteady"):
            card("FAIL", "bug %s still shows on the new code" % i)
        elif state == "could-not-run":
            card("CANNOT TELL", "bug " + i, why_)
        else:
            state, why_, _ = look(d, spec, u.ROOT, None, os.path.join(raw, i + "-old"))  # the same replay, now, on the old code. Without it a broken replay looks like a fix
            card("pass" if state == "seen" else "CANNOT TELL", "bug %s is gone on the new code%s" % (i, " and still shows on the old" if state == "seen" else ", but it does not show on the old code now either"),
                 "" if state == "seen" else (why_ or "start the old app, or reset its data") + ". So the replay proves nothing")
    if a.test:
        code, text = shell(d, a.test, copy, url, a.timeout)
        if code:
            card("FAIL", "the new test does not pass on the new code", text)
        else:
            old = copy_code(a, "old-" + key)
            try:
                for f, _, _, how in files:
                    if TEST.search(f) and how != "D":
                        os.makedirs(os.path.dirname(os.path.join(old["path"], f)), exist_ok=True)
                        shutil.copy2(os.path.join(w["path"], f), os.path.join(old["path"], f))
                bring(a.test, old["path"])
                code, text = shell(d, a.test, old["path"], None, a.timeout)
            finally:
                discard(old)
            if not code:
                card("FAIL", "the new test passes on the old code too, so it does not test this bug")
            elif NOT_THERE.search(text):
                card("CANNOT TELL", "the new test fails on the old code only because a name is missing there", "test what the user sees, through code that both versions have\n" + text[-300:])
            elif code in (124, 126, 127):
                card("CANNOT TELL", "the new test did not run on the old code", text)
            else:
                card("pass", "the new test fails on the old code and passes on the new", "on the old code it said: " + text[-200:])
    else:
        card("pass" if a.no_test else "CANNOT TELL", "there is no new test", a.no_test or "give --test COMMAND, or --no-test WHY")
    red = []
    names = [f for f, *_ in files]
    flow_checks(d, card, level, copy, url, red, a.timeout)
    old_bugs(d, card, names, copy, url, set(rec["ids"]))
    suite(d, card, a, copy, url)
    if hashlib.sha256(patch_of(w)).hexdigest() != hashlib.sha256(patch).hexdigest():
        card("CANNOT TELL", "the code in the copy changed during the check", "do not edit it while this runs")
    tries = rec["tries"] + bool(card.bad)
    note(d, key, state="checked" if not card.bad and not card.dark else "fixing", tries=tries, level=level, why=why, sha=hashlib.sha256(patch).hexdigest(), files=names, red=red, reviews=[], checked=time.time(), tests=a.test or "", no_test=a.no_test or "")
    if card.bad:
        print("NOT FIXED. Try %d of %d failed.%s" % (tries, TRIES, " Look at the cause again before you edit. It may be the wrong one." if tries < TRIES else " Stop, and tell the user what was tried."))
        sys.exit(1)
    if card.dark:
        print("CANNOT TELL yet. Clear the lines above, then check again. This does not count as a try.")
        sys.exit(3)
    print("The scripts agree. Now another agent reads the change%s: ut fix review %s --by NAME --says yes|no --ran LOG --why \"...\"" % (", and a second one named security" if level == 3 else "", key))


def cmd_review(a, d):
    key, rec = group(d, a.ids[0])
    if not (a.by and a.says and a.why):
        u.die("review needs --by, --says and --why")
    if rec["state"] != "checked":
        u.die("this fix is %s. `ut fix check` comes first" % rec["state"])
    if a.by == rec["by"]:
        u.die("%s wrote the fix, so another agent must review it" % a.by)
    if a.says == "yes":
        copy = os.path.realpath(rec["path"])
        ran = {c["name"] for c in u.lines(os.path.join(d, "commands.jsonl")) if c.get("t", 0) > rec["checked"] and (c.get("cwd", "") + os.sep).startswith(copy + os.sep)}
        if not a.ran or a.ran not in ran:
            u.die("a yes needs --ran NAME: an input of your own, tried on the copy, after the check, with `ut exec --name NAME --cwd %s -- ...`. A fix can pass its own test and still be wrong" % rec["path"])
    import recall
    w = copies(d, u.slug("fix-" + key)) or u.die("the copy is gone. Start again")
    if hashlib.sha256(patch_of(w)).hexdigest() != rec["sha"]:
        u.die("the code changed after the check. Run `ut fix check` again")
    with held(d) as f:
        f[key]["reviews"] = [r for r in f[key]["reviews"] if r["by"] != a.by] + [{"by": a.by, "says": a.says, "why": recall.hide(a.why), "ran": a.ran}]
        if a.says == "no":
            f[key].update(state="refused", tries=rec["tries"] + 1, refused=rec.get("refused", []) + [rec["sha"]])
    print("saved" if a.says == "yes" else "saved. The fix goes back to its author")


def ready(d, key, rec):
    yes = {r["by"] for r in rec["reviews"] if r["says"] == "yes"}
    if rec["state"] != "checked":
        u.die("%s is %s, not checked" % (key, rec["state"]))
    if not yes or rec["level"] == 3 and ("security" not in yes or len(yes) < 2):
        u.die("%s still needs a review%s" % (key, ": this change is wide, so two agents, one named security" if rec["level"] == 3 else " by another agent"))


def digest(f):
    try:
        with open(os.path.join(u.ROOT, f), "rb") as h:
            return hashlib.sha256(h.read()).hexdigest()
    except OSError:
        return "gone"


def cmd_apply(a, d):
    for i in a.ids:
        key, rec = group(d, i)
        ready(d, key, rec)
        w = copies(d, u.slug("fix-" + key)) or u.die("the copy is gone. Start again")
        patch = patch_of(w)
        if hashlib.sha256(patch).hexdigest() != rec["sha"]:
            u.die("the code in the copy changed after the check. Run `ut fix check` again")
        saved = os.path.join(d, "patches", "fix-%s.patch" % key)
        os.makedirs(os.path.dirname(saved), exist_ok=True)
        with open(saved, "wb") as f:
            f.write(patch)
        if subprocess.run(["git", "apply", "--check", "--whitespace=nowarn", "-"], cwd=u.ROOT, input=patch, capture_output=True).returncode:
            note(d, key, state="conflict")
            discard(w)
            u.die("your code changed in the same place since this fix began. Nothing was applied. The fix is kept in %s. Start again, and use it as a guide: ut fix start %s" % (saved, " ".join(rec["ids"])))
        u.git("apply", "--whitespace=nowarn", "-", cwd=u.ROOT, data=patch)
        note(d, key, state="applied", applied=time.time(), after={f: digest(f) for f in rec["files"]})
        discard(w)
        print("applied %s to your code, not committed" % key)
    print("Restart the app, then prove it on the real code: ut fix final --url URL --suite COMMAND")


def cmd_final(a, d):
    """Every applied fix together, on the user's own code."""
    todo = {k: v for k, v in u.rjson(path_of(d), {}).items() if v["state"] == "applied"} or u.die("no fix is applied and waiting")
    level, card, url = max(v["level"] for v in todo.values()), Card(), a.url.rstrip("/") if a.url else None
    files = sorted({f for v in todo.values() for f in v["files"]})
    print("%d fixes together, retest %s" % (len(todo), LEVEL[level]))
    if url:
        import contract
        contract.near(url)
        if not answers(url):
            u.die("%s does not answer" % url)
        if runs_from(url, os.path.join(os.path.realpath(u.HOME), "worktrees")):
            u.die("the app on %s does not run from your folder. It is an old copy. Stop that one, and restart the real app" % url)
        if runs_from(url, os.path.realpath(u.ROOT)) is None:
            print("NOTE: this computer does not say where the app on %s runs from. Make sure that it has the fix" % url)
    elif any(has_address(json.dumps(spec_of(d, i))) for v in todo.values() for i in v["ids"]) or any(has_address(f.get("check") or "") for f in u.flows()):
        u.die("give --url: where the user's own app runs")
    last = {f: (v["applied"], h) for v in sorted(todo.values(), key=lambda v: v["applied"]) for f, h in v.get("after", {}).items()}
    for f, (_, h) in last.items():
        if digest(f) != h:
            print("NOTE: %s was edited after the fix went in. Nobody reviewed that part" % f)
    after, bugs = {}, [i for v in todo.values() for i in v["ids"]]
    for i in bugs:
        state, why, after[i] = look(d, spec_of(d, i), u.ROOT, url, os.path.join(d, "raw", "fix", i + "-final"))
        card({"gone": "pass", "could-not-run": "CANNOT TELL"}.get(state, "FAIL"), "bug %s is gone" % i if state == "gone" else "bug " + i, why if state == "could-not-run" else "" if state == "gone" else "it still shows. Was the app restarted?")
    for k, v in todo.items():
        if v["tests"]:
            code, text = shell(d, v["tests"], u.ROOT, url, a.timeout)
            card("FAIL" if code else "pass", "the new test of " + k, text if code else "")
    flow_checks(d, card, level, u.ROOT, url, [r for v in todo.values() for r in v["red"]], a.timeout, save=True)
    old_bugs(d, card, files, u.ROOT, url, set(bugs))
    suite(d, card, a, u.ROOT, url)
    if level > 1:
        p = os.path.join(d, "compare.json")
        fresh = os.path.exists(p) and os.path.getmtime(p) > max(v["applied"] for v in todo.values())
        worse = [r for r in u.rjson(p, {}).get("rows", []) if r["state"] == "bad"] if fresh else []
        if worse:
            card("FAIL", "the new code is worse", ", ".join("%s %s" % (r["target"], r["label"]) for r in worse[:4]))
        elif fresh or a.no_compare:
            card("pass", "old against new code", "" if fresh else "not run: " + a.no_compare)
        else:
            card("CANNOT TELL", "old against new code was not compared", "`ut compare --base HEAD ...` for the parts that rely on the change, or --no-compare WHY")
    if card.bad:
        print("NOT DONE. To take one fix out again: ut fix undo ID")
        sys.exit(1)
    if card.dark:
        print("CANNOT TELL yet. Clear the lines above and run this again.")
        sys.exit(3)
    for i in bugs:
        r = {k: v for k, v in after[i].items() if k not in ("steps", "box")}
        u.wjson(os.path.join(d, "dashboard", "bugs", i, "result.json"), dict(r, shown=True))  # the bug memory reads "fixed" from this
    for k in todo:
        note(d, k, state="fixed", done=time.time())
    print("FIXED and proven on your code: " + ", ".join(bugs) + ". Nothing is committed. Ask the user before a commit.")


def cmd_undo(a, d):
    for i in a.ids:
        key, rec = group(d, i)
        if rec["state"] not in ("applied", "fixed"):
            u.die("%s is %s, so there is nothing to take out" % (key, rec["state"]))
        patch = open(os.path.join(d, "patches", "fix-%s.patch" % key), "rb").read()
        if subprocess.run(["git", "apply", "-R", "--check", "--whitespace=nowarn", "-"], cwd=u.ROOT, input=patch, capture_output=True).returncode:
            u.die("the code changed since, so the fix cannot be taken out by itself. The change is in patches/fix-%s.patch" % key)
        u.git("apply", "-R", "--whitespace=nowarn", "-", cwd=u.ROOT, data=patch)
        for b in rec["ids"]:
            f = os.path.join(d, "dashboard", "bugs", b)
            shutil.copy2(os.path.join(f, "before.json"), os.path.join(f, "result.json"))
        note(d, key, state="undone", tries=rec["tries"] + 1)
        print("took %s out of your code" % key)


STEPS = {"list": cmd_list, "start": cmd_start, "check": cmd_check, "review": cmd_review, "apply": cmd_apply, "final": cmd_final, "undo": cmd_undo}


def cmd_fix(a):
    """Fix the proven bugs that the user picked, in a copy, with proof. Steps: list, start, check, review, apply, final, undo."""
    if not u.IS_GIT:
        u.die("needs a git repo, so that a fix can be tried in a copy and taken out again")
    d = u.run_dir(a)
    if a.do not in ("list", "final") and not a.ids:
        u.die("name the bug: ut fix %s ID" % a.do)
    STEPS[a.do](a, d)


def register(add):
    words = {"metavar": "WORDS"}
    add("fix", cmd_fix, ("do", {"choices": list(STEPS)}), ("ids", {"nargs": "*", "help": "ids of findings. `start` takes several when they share one cause"}),
        ("--url", {"help": "check: where the app from the copy runs. final: where the user's app runs"}), ("--test", {"help": "command that runs the new test"}), ("--no-test", dict(words, help="why no test can be written")),
        ("--suite", {"help": "command that runs the project's own tests"}), ("--no-suite", dict(words, help="why they cannot run")), ("--no-compare", dict(words, help="why old and new code need no comparison")),
        ("--approved", dict(words, help="what the user said, for a fix that touches a main flow")), ("--again", dict(words, help="what the user said, after two failed tries")), ("--ok-test", dict(words, help="what the user said about a changed old test")),
        ("--by", {"default": "", "help": "your name: who fixes, or who reviews"}), ("--says", {"choices": ["yes", "no"]}), ("--why", {}), ("--ran", {"metavar": "LOG", "help": "name of the `ut exec` run with your own input"}),
        ("--timeout", {"type": float, "default": 600}))
