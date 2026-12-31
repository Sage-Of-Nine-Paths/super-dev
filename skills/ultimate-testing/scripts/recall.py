"""Bug memory, replays of old bugs, the "not measured" table, recipes, lessons and the secret filter. Commands are registered by ut.py."""
import fnmatch, getpass, glob, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time
from urllib.parse import urlsplit

import ut as u

# ---------- secret filter

EDGE = r"(?:\b|(?<=\\[nrt]))"  # in JSON text a new line is the two characters \n, which glue to the next word
# A name for a secret is not one: $TOKEN, $(cmd), os.environ[...], request.cookies.get(...)
NAME = r"(?!\$\(|(?-i:\$\{?[A-Z_][A-Z0-9_]*\b)|\(hidden|(?:os|process|request)\.\w|[A-Za-z_][\w.]*(?:\(|\[\w+\]))"
KEYS = (r"(?:password|passwd|passphrase|pwd(?!\s*[=:]\s*/)|(?<![a-z])pass(?==\S)|(?<![a-z])session(?==[\w%.-]{16,})|secret(?:[_-]?key(?:_base)?)?|session[_-]?id|token|api[_-]?key"
        r"|access[_-]?key|private[_-]?key|passcode|credentials?(?!\s*[=:]\s*(?:include|omit|same-origin)\b)|(?<![a-z])(?:otp|pin|jwt))")
IS = r"\s*(?:=>|[=:](?!>))\s*"
PLAIN = r"(?:[^\s\"'\\,;&{\[]|,(?![\s\"'\\]|$|[\w-]+\s*[=:]))+"  # a comma belongs to it unless a new name follows
HIDE = [
    # a quote or a backslash ends every match, so JSON text stays valid JSON
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----(?:(?:(?!-----BEGIN)[^\"])*?-----END [A-Z ]*PRIVATE KEY-----|(?:\\n|[\sA-Za-z0-9+/=])*)"), "(hidden key)"),
    (re.compile(EDGE + r"eyJ[\w-]{5,}\.[\w-]{5,}(?:\.[\w-]*)?"), "(hidden token)"),
    (re.compile(r"(\b[a-z][a-z0-9+.-]{1,20}://)[^\s/\"'\\@]*:[^\s/\"'\\]*@", re.I), r"\1(hidden)@"),
    (re.compile(r"(" + EDGE + r"(?:set-)?cookie\\?\"?\s*:\s*\\?\"?)[^\"\\\r\n]+", re.I), r"\1(hidden)"),
    (re.compile(r"(" + EDGE + r"authorization\\?\"?\s*[=:]\s*\\?\"?)(?:(?:bearer|basic|token|digest)\s+|[a-z][\w-]*\s+(?=[^\s\"']*\d)|(?!(?:bearer|basic|token|digest)\s))" + NAME + r"[^\s\"'\\,;&]+", re.I), r"\1(hidden)"),
    (re.compile(r"(" + EDGE + r"bearer\s+)" + NAME + r"[\w.~+/=-]{8,}", re.I), r"\1(hidden)"),
    (re.compile(r"((?:password|passwd|passphrase|pwd|(?<![a-z])pass|(?<![a-z])session(?=\\*[\"']?\s*[=:]\s*\\*[\"'][^\"'\\]{16})|secret(?:[_-]?key(?:_base)?)?|session[_-]?id|token|api[_-]?key|access[_-]?key|private[_-]?key|credentials?|passcode|(?<![a-z])(?:otp|pin|jwt))\\*[\"']?" + IS + r")"
                r"(?:((?<!\\)(?:\\\\)*\\[\"'])" + NAME + r"[^\"'\\\r\n]+|(\")" + NAME + r"(?![\s,}\]])(?:[^\"\\\r\n]|\\.)+|(')" + NAME + r"(?!(?:include|omit|same-origin)')(?:[^'\"\\\r\n]|\\.)+)", re.I), r"\1\2\3\4(hidden)"),
    (re.compile(r"(" + KEYS + IS + r")(?!(?:\d+(?:\.\d+)?|null|true|false|undefined|None|required|Optional|str|string)(?=[\s\"'\\,;&}\])\[]|$))" + NAME + PLAIN, re.I), r"\1(hidden)"),
    (re.compile(r"((?:password|passwd|passphrase|pwd|secret|passcode|(?<![a-z])(?:otp|pin)(?=\s*[=:]\s*\d{4}))" + IS + r")\d" + PLAIN[:-1] + "*", re.I), r"\1(hidden)"),
    (re.compile(r"((?:(?<![\w-])|(?<=\\[nrt]))(?:--(?:\w+[-_]){0,2}(?:password|passwd|passcode|otp|pin|secret|secret[-_]key|private[-_]key)(?:=|\s+)|--(?:(?!max)\w+[-_]){0,2}(?:token|api[-_]key)(?:=|\s+)(?!\d{1,6}\b)"
                r"|curl\b[^\n|;&\"\\]{0,200}?\s(?:(?:-b|--cookie)\s+|(?:-u|--user)\s+(?:\\?[\"'])?[^\s:\"'\\]+:)|(?:mysql|mariadb)(?:dump|admin)?\b[^\n|;&\"\\]{0,200}?\s-p(?!ort\b)))"
                r"(?:(\\?[\"'])(?![\s,}\]:])" + NAME + r"[^\"'\\\r\n]+|" + NAME + r"[^\s\"'\\]+)"), r"\1\2(hidden)"),  # command lines
    (re.compile(EDGE + r"(?:(?:sk|pk|rk)[-_](?=[\w-]*\d)[\w-]{12,}|gh[opusr]_\w{12,}|github_pat_\w{12,}|glpat-[\w-]{12,}|xox[a-z]-[\w-]{10,}|(?:AKIA|ASIA)[A-Z0-9]{12,}"
                r"|AIza[\w-]{20,}|GOCSPX-[\w-]{10,}|npm_\w{20,}|hf_\w{20,})"), "(hidden)"),
    (re.compile(r"(?<![\w.+-])[\w.+-]{1,64}@(?!\d)(?!(?:[\w-]+\.)*(?:example\.(?:com|org|net)|example|test|invalid|localhost)\b)"
                r"(?:[\w-]{1,63}\.){1,6}(?!(?:png|jpe?g|gif|svg|webp|avif|js|ts|css)\b)[a-z]{2,24}\b", re.I), "(email)"),
    (re.compile(r"(?:/Users|/home)/(?!Shared\b)[^/\s\"'\\:]+|(?:\b|(?<=\\[nrt]))[A-Z]:(?:\\{1,2}|/)Users(?:\\{1,2}|/)[^/\s\"'\\:]+", re.I), "~"),
]


def hide(s):
    """Take out passwords, tokens, keys, emails and home folders. JSON is read and cleaned value by value, so it stays JSON."""
    if s[:1] in ("{", "["):
        try:
            v = json.loads(s)
            new = clean(v)
            return s if new == v else json.dumps(new)
        except (ValueError, RecursionError):
            pass
    for rx, to in HIDE:
        s = rx.sub(to, s)
    return s


def clean(v, key=""):
    if isinstance(v, dict):
        return {hide(k): clean(x, k) for k, x in v.items()}
    if isinstance(v, list):
        return [clean(x, key) for x in v]
    if not isinstance(v, str) or not v:
        return v
    new = hide(v)
    if new != v or not re.search("pass|pwd|secret|token|key|auth|cookie|session|credential|(?<![a-z])(?:otp|pin|jwt)(?![a-z])", key, re.I):
        return new
    pair = '"%s": "%s"' % (key, re.sub(r"[\"'\\\s]", "_", v))
    return "(hidden)" if hide(pair) != pair and hide(pair).endswith('(hidden)"') else v


def hide_cmd(cmd):
    """The same for a list of arguments, where a flag and its secret are two items."""
    out = []
    for i, x in enumerate(cmd):
        h = hide(x)
        out.append("(hidden)" if h == x and i and hide(" ".join(cmd[:i + 1])).endswith("(hidden)") else h)
    return out


def tidy(x, limit=300):
    """Text that is fit to keep: repo paths made short, secrets gone, not too long."""
    if isinstance(x, (list, tuple)):
        return [tidy(y, limit) for y in x]
    s = hide(str(x or "").replace(u.ROOT + os.sep, "")).strip()
    return s if len(s) <= limit else s[:limit - 3] + "..."


# ---------- the store: inside git's shared folder, so every worktree sees it and git never lists it

def store(*p):
    base = os.path.join(u.HOME, "memory")
    if u.IS_GIT:
        base = os.path.join(u.git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=u.ROOT), "ultimate-testing")
    return os.path.join(base, *p)


def shared(*p):
    return os.path.join(os.environ.get("UT_SHARED") or os.path.expanduser("~/.ultimate-testing"), *p)


def latest(path):
    """The last line for each id wins."""
    out = {}
    for e in u.lines(path):
        out.pop(e["id"], None)
        out[e["id"]] = e
    return {k: e for k, e in out.items() if e.get("status") != "removed"}


def memory():
    return latest(store("memory.jsonl"))


def keep(e):
    e["t"] = round(time.time(), 1)
    u.append(store("memory.jsonl"), e)
    return e


def day(t):
    return time.strftime("%Y-%m-%d", time.localtime(t))


# ---------- is it the same bug?

STOP = set("the and for with when that this from has have had not are was were its his her their into than then does did can cannot will after before "
           "there where which who bug error fails fail failed wrong show shows".split())
DEF = re.compile(r"(?:\b(?:def|func|fun|fn|function|sub)\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*))|\b(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?(?:\(|function\b|\w+\s*=>)")


def words(s):
    return {re.sub(r"(?<=\w{3})s$", "", w) for w in re.findall(r"[^\W\d_]{3,}", (s or "").lower())} - STOP


def alike(a, b):
    a, b = words(a), words(b)
    return len(a & b) / len(a | b) if a and b else 0


def error_key(s):
    """An error message without the parts that change: numbers, quoted values, paths."""
    ls = [l.strip() for l in (s or "").split("\n") if l.strip()]
    s = next((l for l in ls if re.search(r"error|exception|panic|fatal", l, re.I)), ls[0] if ls else "").lower()
    s = re.sub(r"\"[^\"]*\"|'[^']*'|`[^`]*`|\S*/\S+|0x[0-9a-f]+", " ", s)
    return " ".join(re.sub(r"[^a-z]+", " ", s).split())[:160]


def function_at(path, line):
    """Name of the function around a line, from the text alone, so it works in most languages."""
    try:
        with open(os.path.join(u.ROOT, path), errors="replace") as f:
            ls = f.read().split("\n")[:int(line or 0)]
    except OSError:
        return ""
    if not ls:
        return ""
    depth = lambda l: len(l) - len(l.lstrip())
    for i, l in enumerate(reversed(ls)):
        m = DEF.search(l)
        if m and (i == 0 or depth(l) < depth(ls[-1]) or not ls[-1].strip()):
            return m.group(1) or m.group(2)
    return ""


def twin(e, mem):
    """(sure, maybe). Sure: same file, function and error text. Maybe: close enough for the agent to look."""
    sure = maybe = None
    best = 0
    for o in mem.values():
        if o["kind"] != "bug" or o["id"] == e["id"] or not set(o["files"][:1]) & set(e["files"][:1]):
            continue
        fn = bool(e["function"]) and e["function"] == o["function"]
        if fn and e["error"] and e["error"] == o["error"]:
            sure = o
        score = alike(e["title"], o["title"]) + (0.3 if fn else 0) + (0.5 if e["error"] and e["error"] == o["error"] else 0)
        if score >= 0.5 and score > best:
            best, maybe = score, o
    return sure, maybe


def from_finding(f):
    files = [f["file"]] if f.get("file") else []
    return {"id": f["id"], "kind": "bug", "title": tidy(f["title"], 140), "cause": tidy(f["claim"]), "fix": tidy(f.get("fix")), "sort": f["kind"],
            "severity": f["severity"], "expert": f["expert"], "files": files + [x for x in f.get("fix_files") or [] if x not in files],
            "function": f.get("function") or (function_at(f["file"], f.get("line")) if files else ""), "error": error_key(tidy(f.get("error"))),
            "flows": [x["id"] for x in f.get("affects", [])], "priority": min([x["priority"] for x in f.get("affects", [])] or ["P2"]),
            "how": tidy(f.get("proof"))}


def hint(f):
    """One line for `ut finding` when this looks like an old bug, else nothing."""
    mem = memory()
    o = mem.get(f["id"])
    if not o:
        sure, maybe = twin(from_finding(f), mem)
        o = sure or maybe
    return "" if not o else "  LOOKS LIKE OLD BUG %s (%s, %s): %s. If it is the same: ut remember --same %s %s" % (
        o["id"], o["status"], day(o["t"]), o["title"], f["id"], o["id"]) if o["id"] != f["id"] else "  KNOWN BUG, %s since %s" % (o["status"], day(o["t"]))


# ---------- remember

def tree_now():
    """The exact state of the code. A bug that stops showing on unchanged code is unsteady, and nobody fixed it."""
    if not u.IS_GIT:
        return ""
    with tempfile.TemporaryDirectory() as tmp:  # our own index and object folder, so the user's repo does not change. New files count, a commit alone does not
        env = dict(os.environ, GIT_INDEX_FILE=os.path.join(tmp, "tree.index"), GIT_OBJECT_DIRECTORY=tmp,  # one index each: old bugs are replayed side by side
                   GIT_ALTERNATE_OBJECT_DIRECTORIES=u.git("rev-parse", "--path-format=absolute", "--git-path", "objects", cwd=u.ROOT))
        u.git("add", "-A", cwd=u.ROOT, env=env)
        return u.git("write-tree", "--missing-ok", cwd=u.ROOT, env=env)[:12]


def settle(e, state, why=""):
    """Move a bug on after a replay: open, fixed, returned or unsteady."""
    was, now = e.setdefault("status", "open"), tree_now()
    e["trouble"] = why if state == "could-not-run" else ""
    if state in ("seen", "unsteady"):
        e["status"] = "returned" if was in ("fixed", "returned") else "open"
        e["returned"] = e.get("returned", 0) + (was == "fixed")
        e["seen_on"], e["checked"] = now, time.time()
    elif state == "gone":
        e["checked"] = time.time()
        if was != "fixed":
            e["status"] = "unsteady" if now and e.get("seen_on") == now else "fixed"
            e["fixed_at"] = u.git("rev-parse", "--short", "HEAD", cwd=u.ROOT, check=False) if u.IS_GIT else ""
    return e


CHECK = re.compile(r"\.ultimate-testing/(checks/[\w./-]+)")


def save_replay(d, fid, eid):
    """Copy the replay and the check files it calls. Returns why not, or ''."""
    spec = u.rjson(os.path.join(d, "dashboard", "bugs", fid, "replay.json"))
    if not spec:
        return "" if os.path.exists(store("bugs", eid, "replay.json")) else "no replay was made"
    text = json.dumps(spec).replace(u.ROOT + "/", "")
    if re.search(r"\.ultimate-testing/(worktrees|runs)/", text):
        return "the replay uses a temporary copy. Move its script to .ultimate-testing/checks/"
    if hide(text) != text:
        return "the replay holds a password, email or home folder. Read it from an environment variable"
    files = {}
    for rel in set(CHECK.findall(text)):
        path = os.path.join(u.HOME, rel)
        if ".." in rel or not os.path.isfile(path):
            continue
        with open(path, errors="replace") as f:
            files[rel] = f.read()
        if hide(files[rel]) != files[rel]:
            return "%s holds a password, email or home folder" % rel
    shutil.rmtree(store("bugs", eid), ignore_errors=True)
    u.wjson(store("bugs", eid, "replay.json"), json.loads(text))
    if files:
        u.wjson(store("bugs", eid, "files.json"), files)
    return ""


def sync(d):
    """Called by `ut finish`: keep every verified bug, and the result of every replay in this run."""
    import live
    mem, new, back = memory(), 0, []
    rid = os.path.basename(d)
    result = lambda i: u.rjson(os.path.join(d, "dashboard", "bugs", i, "result.json"))
    for f in u.tally(d):
        if f["verdict"] != "verified":
            continue
        e = from_finding(f)
        old = next((o for o in mem.values() if f["id"] in [o["id"]] + o.get("also", [])), None) or twin(e, mem)[0]
        done = old and f["id"] in [old["id"]] + old.get("also", []) and old.get("run") == rid and old["t"] >= mtime(d, f["id"])  # regress or an earlier sync already counted it
        if old:
            e = dict(old, **{k: v for k, v in e.items() if v and k not in ("id", "title")})
            e["also"] = sorted(set(old.get("also", [])) | ({f["id"]} - {old["id"]}))
        r = result(f["id"])
        never = bool(r) and live.outcome(r) == "gone" and not r.get("shown")  # a replay that never showed the bug cannot show a fix
        if not done:  # verified without a replay is still seen
            settle(e, live.outcome(r) if r and not never else "seen", tidy((r or {}).get("stopped")))
        e["run"], e["noreplay"] = rid, "its replay never showed the bug" if never else save_replay(d, f["id"], e["id"])
        new += not old
        if e["status"] == "returned":
            back.append(e)
        mem[e["id"]] = keep(e)
    for e in list(mem.values()):  # an old bug replayed by hand
        r = result(e["id"]) if e["kind"] == "bug" and e.get("run") != rid else None
        if r:
            keep(dict(settle(e, live.outcome(r), tidy(r.get("stopped"))), run=rid))
    path = write_report()
    print("bug memory: %d new, %d in all. %s" % (new, sum(e["kind"] == "bug" for e in mem.values()), path))
    for e in back:
        print("BUG IS BACK: %s %s" % (e["id"], e["title"]))


def mtime(d, fid):
    try:
        return os.path.getmtime(os.path.join(d, "dashboard", "bugs", fid, "result.json"))
    except OSError:
        return 0


def cmd_remember(a):
    """Save a lesson, join two reports of one bug, or remove something wrong. Finish saves the bugs."""
    mem = memory()
    find = lambda i: mem.get(i) or next((o for o in mem.values() if i in o.get("also", [])), None) or u.die("not in memory: " + i)
    if a.forget:
        keep(dict(find(a.forget), status="removed"))
        shutil.rmtree(store("bugs", find(a.forget)["id"]), ignore_errors=True)
        print("removed " + a.forget)
    elif a.same:
        new, old = a.same
        o, n = find(old), mem.get(new)
        o["also"] = sorted(set(o.get("also", [])) | {new} | set((n or {}).get("also", [])))
        if n:  # both are saved already, so the old one takes over what the new one learned
            if n["status"] in ("open", "returned") and o["status"] == "fixed":
                settle(o, "seen")
            if os.path.isdir(store("bugs", new)):
                shutil.rmtree(store("bugs", o["id"]), ignore_errors=True)
                os.rename(store("bugs", new), store("bugs", o["id"]))
                o["noreplay"] = ""
            keep(dict(n, status="removed"))
        keep(o)
        print("%s is now part of %s, which is %s" % (new, o["id"], o["status"]))
    elif a.lesson:
        if not a.text:
            u.die("give --text: one or two sentences that help the next run")
        text = tidy(a.text)
        lid = a.id or hashlib.sha256(" ".join(text.lower().split()).encode()).hexdigest()[:8]
        old = mem.get(lid, {})
        keep({"id": lid, "kind": "lesson", "status": old.get("status", "open"), "about": a.lesson, "title": text, "files": [u.rel_to_repo(f) for f in a.files] if a.files else old.get("files", []),
              "edit": tidy(a.edit) or old.get("edit", ""), "count": old.get("count", 0) + 1})
        print("%s saved" % lid)
    else:
        u.die("give --lesson, --same or --forget")


# ---------- recall

def stale(e):
    return bool(e.get("files")) and not any(os.path.exists(os.path.join(u.ROOT, f)) for f in e["files"])


def cmd_recall(a):
    """Old bugs and lessons that fit these files, this symptom or this stack. At most five."""
    if not (a.files or a.symptom or a.stack):
        u.die("give --files, --symptom or --stack")
    stack = sys.stdin.read() if a.stack == "-" else open(a.stack, errors="replace").read() if a.stack and os.path.isfile(a.stack) else a.stack or ""
    stack = stack.replace(u.ROOT + os.sep, "")
    files = [u.rel_to_repo(f) for f in a.files or []] + re.findall(r"([\w@./-]+\.\w{1,5})(?::\d+|\", line \d+)", stack)
    q, key = words(a.symptom) | words(error_key(stack)), error_key(stack or a.symptom)
    ends = lambda x, y: x == y or x.endswith("/" + y) or y.endswith("/" + x)
    hits = []
    for e in list(memory().values()) + [dict(e, shared=True) for e in latest(shared("lessons.jsonl")).values()]:
        same = sum(any(ends(x, f) for x in files) for f in e.get("files", []))
        common = len(q & words(" ".join((e["title"], e.get("cause", ""), e.get("error", ""), e.get("function", "")))))
        score = 6 * min(same, 2) + (8 if key and key == e.get("error") else 0) + min(common, 5)
        score += 3 if e.get("function") and re.search(r"\b%s\b" % re.escape(e["function"]), stack) else 0
        if score >= 6 or common >= min(2, len(q) or 9):
            hits.append((score + (e.get("status") in ("open", "returned")) - 3 * stale(e), e["t"], e))
    hits.sort(key=lambda h: h[:2], reverse=True)
    if not hits:
        print("nothing in memory fits. %d entries searched." % len(memory()))
        return
    print("Notes from earlier runs. Check them in the code before you rely on them.")
    for _, _, e in hits[:5]:
        old = "  OLD: its files are gone" if stale(e) else ""
        if e["kind"] == "lesson":
            print("%s lesson, %s%s: %s%s" % (e["id"], e["about"], ", shared" if e.get("shared") else "", e["title"], old))
            continue
        print("%s %s %s: %s  %s%s%s" % (e["id"], e["status"].upper(), day(e["t"]), e["title"], (e["files"] or ["-"])[0], " " + e["function"] if e["function"] else "", old))
        print("   cause: %s%s" % (e["cause"][:200], "\n   fix: " + e["fix"][:160] if e["fix"] else ""))
        print("   found by %s: %s. %s" % (e["expert"], e["how"][:120], "Replay: ut regress --id " + e["id"] if not e.get("noreplay") else "No replay: " + e["noreplay"]))
    if len(hits) > 5:
        print("%d more fit. Give a file or more words." % (len(hits) - 5))


# ---------- replay old bugs

LOCAL = r"(?:localhost|127\.0\.0\.1|\[::1\]|(?:[\w-]+\.)+(?:localhost|test))"


def main_fork():
    """The commit where this branch left the main branch."""
    for b in ("origin/HEAD", "origin/main", "origin/master", "main", "master"):
        sha = u.git("merge-base", "HEAD", b, cwd=u.ROOT, check=False)
        if re.fullmatch(r"[0-9a-f]{40,64}", sha):
            return sha
    return None


def base_of(d):
    """The commit before this change."""
    run, fork = u.rjson(os.path.join(d, "run.json"), {}), main_fork()
    start = run.get("commit") or "HEAD"
    return run.get("base") or fork and u.git("merge-base", start, fork, cwd=u.ROOT, check=False) or start


def changed_files(d):
    """Files that differ from the main branch, or changed since the run began, with uncommitted work."""
    if not u.IS_GIT:
        return []
    ask = lambda *a: [x for x in u.git(*a, "-z", cwd=u.ROOT, check=False).decode(errors="replace").split("\0") if x]
    run = u.rjson(os.path.join(d, "run.json"), {})
    bases = {run.get("commit") or "HEAD", run.get("base") or run.get("commit") or "HEAD"}
    bases |= {main_fork()} - {None}
    out = set(ask("ls-files", "--others", "--exclude-standard"))
    for b in bases:
        out |= set(ask("diff", "--name-only", "--diff-filter=d", b))
    return sorted(out)


def aim(text, url):
    """Point a saved replay at the port in use now."""
    was = re.search(r"(?:(?<=http://)|(?<=https://)|(?<![\w/@.]))" + LOCAL + r":\d+", text)  # the app, not a database in `reset`
    return text.replace(was.group(), urlsplit(url).netloc) if was and url else text


def replay_old(d, e, url):
    """Run one saved replay. Returns (state, why)."""
    import live
    saved = store("bugs", e["id"], "replay.json")
    if not os.path.exists(saved):
        return "could-not-run", e.get("noreplay") or "no replay was saved"
    text = aim(json.dumps(u.rjson(saved)), url)
    far = [h for h in re.findall(r"https?://(\[::1\]|[^\s/:\"'\\]+)", text) if not re.fullmatch(LOCAL, h)]
    if far:
        return "could-not-run", "it uses %s, which is not this computer. Replay it by hand after the user says yes" % far[0]
    files = u.rjson(store("bugs", e["id"], "files.json"), {})
    now = {}
    for rel in files:
        try:
            with open(os.path.join(u.HOME, rel), errors="replace") as f:
                now[rel] = f.read()
        except OSError:
            pass
    own = ""
    if any(now.get(rel, body) != body for rel, body in files.items()):  # another bug or a newer check took the name. This bug gets its own folder, as deep as the old one
        own = "checks-" + e["id"]
        text = text.replace(".ultimate-testing/checks/", ".ultimate-testing/%s/" % own)
    for rel, body in files.items():
        if own or rel not in now:
            path = os.path.join(u.HOME, own + rel[6:] if own else rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = "%s.%d.tmp" % (path, os.getpid())  # another replay may read it at this moment
            with open(tmp, "w") as f:
                f.write(body)
            os.replace(tmp, path)
    out = os.path.join(d, "dashboard", "bugs", e["id"])
    u.wjson(os.path.join(out, "replay.json"), json.loads(text))
    if os.path.exists(os.path.join(out, "result.json")):
        os.remove(os.path.join(out, "result.json"))
    env = dict(os.environ, **({"UT_URL": url} if url else {}))
    p = u.run_ut([sys.executable, os.path.join(u.HERE, "ut.py"), "--run", os.path.basename(d), "replay", e["id"]], cwd=u.ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    r = u.rjson(os.path.join(out, "result.json"))  # the file, since a crash also ends with code 1
    if not r:
        return "could-not-run", tidy((p.stderr or p.stdout).strip().split("\n")[-1])
    u.wjson(os.path.join(out, "result.json"), dict(r, shown=True))  # a bug in the memory has shown before
    return live.outcome(r), tidy(r.get("stopped"))


def cmd_regress(a):
    """Replay old bugs: those that touch the changed files, then the main flows. In the queue, or --now."""
    import live
    d = u.run_dir(a)
    if u.rjson(os.path.join(d, "run.json"), {}).get("status") != "active":
        u.die("no run is active. Start with: ut init --feature NAME")
    if a.url and not re.fullmatch(LOCAL, re.sub(r":\d+$", "", urlsplit(a.url).netloc)):
        u.die("--url must be on this computer, such as http://localhost:3000")
    bugs = [e for e in memory().values() if e["kind"] == "bug"]
    if a.id:
        pick = [e for e in bugs if e["id"] in a.id or set(e.get("also", [])) & set(a.id)] or u.die("not in memory: " + " ".join(a.id))
    else:
        files = [u.rel_to_repo(f) for f in a.files] if a.files else changed_files(d)
        flows = {f["id"] for f in u.hit_flows(files)}
        near = lambda e: bool(set(e["files"]) & set(files)) or bool(set(e["flows"]) & flows)
        pick = sorted((e for e in bugs if a.all or near(e) or e["priority"] == "P0"), key=lambda e: (not near(e), e["priority"], u.SEV.index(e["severity"])))
        if len(pick) < len(bugs):
            print("%d other old bugs are not replayed. --all takes them too." % (len(bugs) - len(pick)))
    if not pick:
        print("no old bug to replay")
        return
    can = [e for e in pick if os.path.exists(store("bugs", e["id"], "replay.json"))]
    if not (a.now or a.id):
        for e in pick:
            if e not in can:
                print("CHECK BY HAND %s %s (%s)" % (e["id"], e["title"], e.get("noreplay")))
        if can:
            me = '"%s" "%s" --run %s regress --id ' % (sys.executable, os.path.join(u.HERE, "ut.py"), os.path.basename(d))
            tests = [{"id": "old-bug-" + e["id"], "name": "Old bug stays fixed: " + e["title"], "area": live.area_of({"kind": e["sort"], "expert": e["expert"]}),
                      "layer": "e2e", "priority": "P0" if e["priority"] == "P0" else "P1", "cmd": me + e["id"] + (" --url " + a.url if a.url else ""),
                      "confirm_alone": True, "alone": "reset" in u.rjson(store("bugs", e["id"], "replay.json"))} for e in can]  # a reset would pull the data from under other tests
            p = subprocess.run([sys.executable, os.path.join(u.HERE, "ut.py"), "--run", os.path.basename(d), "plan"], input=json.dumps(tests), text=True, capture_output=True, cwd=u.ROOT)
            if p.returncode:
                u.die(p.stderr.strip())
            print("%d old bugs are in the queue. Next: ut run" % len(can))
        return
    n = {"seen": 0, "unsteady": 0, "gone": 0, "could-not-run": 0}
    for e in pick:
        was = e["status"]
        state, why = replay_old(d, e, a.url)
        n[state] += 1
        if state != "gone" and os.environ.get("UT_QUEUE") == "shared":  # other tests may have changed the data it reads. The queue runs it again alone, and that answer counts
            print("not clear next to other tests, so it runs again alone: %s %s  %s" % (e["id"], e["title"], why))
            continue
        keep(dict(settle(e, state, why), run=os.path.basename(d)))
        print("%s  %s %s  %s" % ({"gone": "still fixed" if was == "fixed" else "gone now, " + e["status"], "could-not-run": "COULD NOT RUN"}.get(state) or
                                 ("BUG IS BACK" if e["status"] == "returned" else "still there, known") + (", comes and goes" if state == "unsteady" else ""),
                                 e["id"], e["title"], why))
    write_report()
    if n["could-not-run"]:
        print("%d could not run, so nobody knows about those." % n["could-not-run"])
    sys.exit(1 if n["seen"] or n["unsteady"] else 2 if n["could-not-run"] else 0)


def write_report():
    """BUG-REPORT.md, for people. The JSONL stays the source."""
    bugs = sorted((e for e in memory().values() if e["kind"] == "bug"), key=lambda e: (u.SEV.index(e["severity"]), -e["t"]))
    o = ["# Bugs", "", "Written by `ut bugs` on %s. Edits here are lost." % day(time.time())]
    for title, states in (("Came back", ("returned",)), ("Open", ("open",)), ("Come and go", ("unsteady",)), ("Fixed", ("fixed",))):
        mine = [e for e in bugs if e["status"] in states]
        if not mine:
            continue
        o += ["", "## %s (%d)" % (title, len(mine)), ""]
        for e in mine[:20]:
            note = "cannot be replayed: " + (e.get("noreplay") or e["trouble"]) if e.get("noreplay") or e.get("trouble") else "checked " + day(e["checked"])
            o.append("- **%s** [%s] `%s` (%s). %s" % (e["title"], e["severity"], (e["files"] or ["no file"])[0], e["id"], note))
            if states[0] != "fixed":
                o += ["  %s" % e["cause"]] + (["  Fix: %s" % e["fix"]] if e.get("fix") else [])
        if len(mine) > 20:
            o.append("- and %d more" % (len(mine) - 20))
    path = os.path.join(u.HOME, "BUG-REPORT.md")
    u.make_home()
    tmp = "%s.%d.tmp" % (path, os.getpid())  # old bugs are replayed side by side, and each one writes this file
    with open(tmp, "w") as f:
        f.write("\n".join(o + ([] if bugs else ["", "None yet."])) + "\n")
    os.replace(tmp, path)
    return path


def cmd_bugs(a):
    """Write BUG-REPORT.md, the bug list for the user."""
    print(write_report())


# ---------- what was measured and what was not

COLUMNS = [("works", "Works"), ("speed", "Speed"), ("network", "Network"), ("memory", "Memory"), ("database", "Data"), ("security", "Security"), ("screen", "Screen"), ("functions", "Functions")]
KEYS = [k for k, _ in COLUMNS]
STATES = {"measured": "yes", "failed": "**problem**", "not-run": "not run", "na": "-", "blank": "?"}
BY_AREA = {"flows": "works", "integration": "works", "functions": "functions", "speed": "speed", "database": "database", "network": "network", "memory": "memory", "security": "security", "screens": "screen"}
BY_KIND = {"flow": "works", "bug": "works", "security": "security", "performance": "speed", "memory": "memory", "ux": "screen"}
SKIP = re.compile(r"(^|/)(tests?|__tests__|specs?|docs?|\.github|node_modules)/|[._-](test|spec)\.|(^|/)(test_[^/]*|LICENSE|\.[^/]+)$"
                  r"|\.(md|txt|lock|png|jpe?g|gif|svg|ico|webp|pdf|log|snap|map|db|sqlite3?)$|(^|/)(package-lock\.json|pnpm-lock\.yaml|go\.sum)$", re.I)


def metric_column(m):
    import network
    if m.get("col"):
        return m["col"]
    if network.is_mine(m["name"]):
        return "network"
    k = m["name"].split(".")[-1]
    if re.match(r"db_|sql|redis|rows|quer", k):
        return "database"
    if str(m.get("unit")).startswith("MB") or re.match(r"rss|heap|gc|threads|leak", k):
        return "memory"
    return "speed" if m.get("unit") in ("ms", "s") or k == "limit" else None


def merge(cells):
    """One cell for many. A blank anywhere stays visible."""
    for s in ("blank", "failed", "not-run", "measured"):
        hit = next((c for c in cells if c["status"] == s), None)
        if hit:
            return hit
    return cells[0]


def table(d):
    """{"columns": [{key, name}], "rows": [{name, kind, priority, cells: {key: {status, why}}}], "blank": n}"""
    import effect
    import live
    import network
    quick = u.rjson(os.path.join(d, "run.json"), {}).get("mode") == "quick"
    flows, files = u.flows(), [f for f in changed_files(d) if not SKIP.search(f)]
    cells = {}

    def put(row, col, status, why):
        old = cells.get((row, col))
        if old and (old["status"] == "failed" or status == "measured" and old["status"] == "measured"):
            return  # a problem that was found is never covered up
        cells[(row, col)] = {"status": status, "why": tidy(why, 160)}
    for e in u.lines(os.path.join(d, "covered.jsonl")):
        for row in [f["id"] for f in flows] + files:
            isflow = row not in files
            if any(fnmatch.fnmatch(row, p) or p == ("flows" if isflow else "files") for p in e["rows"]):
                for c in e["cols"]:
                    cells.pop((row, c), None)  # the last word counts
                    put(row, c, e["status"], e["why"])
    for t in live.view(d):
        st = {"pass": "measured", "flaky": "measured", "fail": "failed"}.get(t["status"])
        rows = [t["id"][5:]] if t["id"].startswith("flow-") else t.get("covers", [])
        for row in [f["id"] for f in flows] + files if st else []:
            if BY_AREA.get(t["area"]) and any(fnmatch.fnmatch(row, p) for p in rows):
                put(row, BY_AREA[t["area"]], st, t["name"])
    after = u.rjson(os.path.join(d, "side.json")) == "after"  # a number from before the change says nothing about the new code
    nums = [m for m in u.metrics(d).values() if not m.get("busy") and not (after and m.get("side") == "before")]
    for m in nums + u.rjson(os.path.join(d, "compare.json"), {}).get("rows", []):
        for f in flows:
            if metric_column(m) and re.match(re.escape(u.slug(f["id"])) + r"(-|$)", u.slug(m["name"])):
                st = {"bad": "failed", "unknown": "not-run"}.get(m.get("state"), "measured")  # state: the verdict of ut compare
                put(f["id"], metric_column(m), st, m["name"] + (": ut compare cannot tell" if st == "not-run" else ""))
    for flow, st, why in effect.column(d):
        put(flow, "database", st, why)
    for name, st, why in network.column(d):
        for f in flows:
            if re.match(re.escape(u.slug(f["id"])) + r"(-|$)", name):
                put(f["id"], "network", st, why)
    for m in u.lines(os.path.join(d, "mutations.jsonl")):
        if m["file"] in files:
            put(m["file"], "functions", "measured", "tests were checked by breaking the code")
    for p in glob.glob(os.path.join(d, "function-*.json")):
        name = u.rjson(p, {}).get("function", "")
        put(name.rsplit(":", 1)[0], "functions", "measured", "ut function " + name)
    for f in u.tally(d):
        r = u.rjson(os.path.join(d, "dashboard", "bugs", f["id"], "result.json"))
        if f["verdict"] == "verified" and BY_KIND.get(f["kind"]) and not (r and r.get("shown") and live.outcome(r) == "gone"):
            for row in [f.get("file")] + [x["id"] for x in f["affects"] if x["id"] in f.get("flows", [])]:
                put(row, BY_KIND[f["kind"]], "failed", f["title"])
    rows = []
    for f in sorted(flows, key=lambda f: f["priority"]):
        if files and (f["id"], "functions") not in cells:
            put(f["id"], "functions", "na", "see the files")
        rows.append({"name": f["id"], "kind": "flow", "priority": f["priority"], "cells": {c: cells.get((f["id"], c)) for c in KEYS}})
    made = []
    for f in files:
        mine = {c: cells.get((f, c)) for c in KEYS}
        for c in ("works", "speed", "network", "memory", "database", "screen"):  # a file counts as run when a flow that uses it ran
            via = [(x["id"], cells[(x["id"], c)]) for x in u.hit_flows([f]) if cells.get((x["id"], c), {}).get("status") in ("measured", "failed", "not-run")]
            if not mine[c] and via:
                best = merge([v for _, v in via])
                mine[c] = {"status": best["status"], "why": ("not measured in " if best["status"] == "not-run" else "through ") + ", ".join(i for i, _ in via)}
        made.append({"name": f, "kind": "file", "priority": "", "cells": mine})
    for r in rows + made:
        for c in KEYS:
            r["cells"][c] = r["cells"][c] or ({"status": "not-run", "why": "quick mode"} if quick and c != "works" else {"status": "blank", "why": ""})
    if len(made) > 25:  # one row for each folder keeps it readable
        by = {}
        for r in made:
            by.setdefault(os.path.dirname(r["name"]) or ".", []).append(r)
        made = [{"name": "%s/ (%d files)" % (k, len(v)), "kind": "file", "priority": "", "cells": {c: merge([r["cells"][c] for r in v]) for c in KEYS}} for k, v in sorted(by.items())]
    rows += made
    return {"columns": [{"key": k, "name": n} for k, n in COLUMNS], "rows": rows, "blank": sum(c["status"] == "blank" for r in rows for c in r["cells"].values())}


NO_SCRIPT = re.compile(r"\b(?:skill|ut)\b[^.;]{0,30}\b(?:no|nothing|not|cannot|can't|lacks?)\b|\b(no|not|without|lacks?|missing|cannot|can't|does(?:n't| not))\b[^.;]{0,40}\b(scripts?|recipes?|harness|support(?:s|ed)?|orchestration|adapters?|tool for)\b", re.I)
NO_SCRIPT_NA = re.compile(r"\b(?:no|not|without|lacks?|missing)\b[^.;]{0,25}\b(?:scripts?|recipes?|harness|orchestration|adapters?)\b|\b(?:skill|ut)\b[^.;]{0,30}\b(?:no|nothing|not|cannot|lacks?)\b", re.I)
THE_APP = re.compile(r"\b(?:app|page|site|product|feature|screen|server|service|api|program)\s+(?:does(?:n't| not)|cannot|can't)\s+support\b", re.I)  # this says what the app is, not what a script lacks
BECAUSE = {"user": "needs the user's yes", "absent": "needs hardware or an account we lack", "tried": "two ways failed", "time": "no time left"}


def reason(d, a):
    """A missing script is never a reason to skip. Refuse it here, where the cell is filled."""
    if a.status not in ("not-run", "na"):
        return a.why
    if (NO_SCRIPT if a.status == "not-run" else NO_SCRIPT_NA).search(THE_APP.sub("", a.why)):
        u.die("a missing script is no reason to skip. Do the action with the stack's own tool, read the state before and after, and compare: ut effect. See references/parts.md")
    if a.status == "na":
        return a.why
    if not a.because:
        u.die("not-run needs --because: " + "; ".join("%s (%s)" % x for x in BECAUSE.items()))
    if a.because == "tried":
        bad = {c["name"] for c in u.lines(os.path.join(d, "commands.jsonl")) if c["exit"]}
        lost = [n for n in a.tried or [] if n not in bad]
        if lost or len(set(a.tried or [])) < 2:
            u.die("--because tried needs two different ways that failed: --tried NAME --tried NAME, each from `ut exec --name NAME`%s" % (". No failed command is named " + ", ".join(lost) if lost else ""))
        return "%s (tried %s)" % (tidy(a.why, 80), ", ".join(x[:25] for x in a.tried[:2]))
    return "%s (%s)" % (tidy(a.why, 100), BECAUSE[a.because])


def never_ran(d, first):
    """P0 flows whose main path nobody ran, unless only the user or missing hardware could change that."""
    fine = tuple("(%s)" % BECAUSE[k] for k in ("user", "absent"))
    return ["%s: %s" % (r["name"], r["cells"]["works"]["why"] or r["cells"]["works"]["status"]) for r in table(d)["rows"]
            if r["name"] in first and r["cells"]["works"]["status"] in ("not-run", "na") and not r["cells"]["works"]["why"].endswith(fine) and "(tried " not in r["cells"]["works"]["why"]]


def blanks(d, t=None):
    """For `ut finish`: rows with cells nobody filled."""
    return ["%s: %s" % (r["name"], ", ".join(c for c in KEYS if r["cells"][c]["status"] == "blank"))
            for r in (t or table(d))["rows"] if any(c["status"] == "blank" for c in r["cells"].values())]


def table_md(d, t=None):
    """Lines for REPORT.md."""
    t = t or table(d)
    if not t["rows"]:
        return ["No flow is listed and no code file changed, so there is nothing to show."]
    o = ["| Part | " + " | ".join(c["name"] for c in t["columns"]) + " |", "|---" * (len(KEYS) + 1) + "|"]
    o += ["| %s | %s |" % ((r["priority"] + " " + r["name"]).strip(), " | ".join(STATES[r["cells"][c]["status"]] for c in KEYS)) for r in t["rows"]]
    why = {}
    for r in t["rows"]:
        for c in KEYS:
            if r["cells"][c]["status"] in ("not-run", "blank"):
                why.setdefault(r["cells"][c]["why"] or "NOBODY LOOKED", []).append("%s %s" % (r["name"], c))
    return o + [""] + ["- Not measured, %s: %s" % (w, ", ".join(x[:8]) + (" and %d more" % (len(x) - 8) if len(x) > 8 else "")) for w, x in why.items()]


def cmd_covered(a):
    """What was measured for each flow and changed file. Give ROWS COLUMNS STATUS --why to fill cells."""
    d = u.run_dir(a)
    if a.rows:
        cols = KEYS if a.cols == "all" else (a.cols or "").split(",")
        if not a.status or not a.why or set(cols) - set(KEYS):
            u.die('usage: ut covered "src/api/**" speed,memory measured|failed|not-run|na --why "what you ran, or the reason". Columns: %s' % ",".join(KEYS))
        names = [f["id"] for f in u.flows()] + changed_files(d)
        rows = a.rows.split(",")
        lost = [p for p in rows if p not in ("flows", "files") and not any(fnmatch.fnmatch(n, p) for n in names)]
        if lost:
            u.die("no flow or changed file fits: " + ", ".join(lost))
        if a.because == "time" and "works" in cols and any(f["priority"] == "P0" and any(p == "flows" or fnmatch.fnmatch(f["id"], p) for p in rows) for f in u.flows()):
            u.die("a P0 flow must run. Time is no reason to leave it out")
        why = tidy(reason(d, a), 150)
        u.append(os.path.join(d, "covered.jsonl"), {"rows": rows, "cols": cols, "status": a.status, "why": why, "t": time.time()})
    t = table(d)  # once: it asks git seven times for the changed files
    print("\n".join(table_md(d, t)))
    left = blanks(d, t)
    print("\nSTILL EMPTY\n  " + "\n  ".join(left) if left else "\nno empty cells")


# ---------- recipes and lessons

COMMON = {"main.go", "index.js", "index.ts", "main.py", "app.js", "app.py", "server.js", "package.json", "go.mod", "cargo.toml", "main.rs", "makefile", "main.java", "dockerfile",
          "pom.xml", "build.gradle", "gemfile", "readme.md"}


def private(text):
    """Why this text must not leave the repo. Empty when nothing was found."""
    out = [] if hide(text) == text else ["a password, token, email or home folder"]
    names = {os.path.basename(u.ROOT), getpass.getuser()}
    if u.IS_GIT:
        names |= set(re.split(r"[/:\s]+", re.sub(r"\.git\b", "", u.git("config", "--get-regexp", r"^(remote\..*\.url|user\..*)$", cwd=u.ROOT, check=False)))[1:])
        names -= {"https", "http", "ssh", "git", "git@github.com", "github.com", "gitlab.com", "bitbucket.org", "origin", "remote.origin.url", "user.name", "user.email"}
        tracked = u.git("ls-files", "-z", cwd=u.ROOT).decode(errors="replace").split("\0")
        names |= {f for f in tracked if "/" in f} | {b for b in map(os.path.basename, tracked) if b.lower() not in COMMON and "." in b[1:]}
    for f, rx in (("package.json", r'"name"\s*:\s*"([^"]+)"'), ("go.mod", r"^module\s+(\S+)"), ("pyproject.toml", r'^name\s*=\s*"([^"]+)"'), ("Cargo.toml", r'^name\s*=\s*"([^"]+)"')):
        try:
            with open(os.path.join(u.ROOT, f)) as fh:
                names |= set(re.findall(rx, fh.read(), re.M))
        except OSError:
            pass
    hit = sorted(n for n in names if len(n) > 3 and re.search(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(n), text, re.I))
    out += ["names from this project: " + ", ".join(hit[:6])] if hit else []
    host = re.findall(r"\b(?:[\w-]+\.)+(?:internal|corp|local|lan|intranet)\b", text)
    return out + (["an inside address: " + host[0]] if host else [])


def share(e, path, yes):
    """Show the exact text, then save it for every repo after the user's yes."""
    text = json.dumps({k: v for k, v in e.items() if k not in ("t", "files", "count", "status", "run")}, indent=2)
    bad = private(text)
    if bad:
        u.die("not shared. It holds " + "; ".join(bad) + ". Use neutral names and save it again.")
    print(text)
    if not yes:
        print("\nNOT SHARED YET. Show the user this text. After a yes, run it again with --yes. It goes to " + path)
        return
    u.append(path, dict(json.loads(text), t=time.time()))
    print("shared in " + path)


def cmd_recipe(a):
    """How to test with a language or tool the scripts do not cover. save proves it first."""
    mine, all_ = latest(store("recipes.jsonl")), {}
    for src, rs in (("shared", latest(shared("recipes.jsonl"))), ("this repo", mine)):
        all_.update({k: dict(r, where=src) for k, r in rs.items()})
    if a.do == "list":
        for r in all_.values():
            if not a.name or a.name.lower() in (r["language"] + " " + r["tool"] + " " + r["job"]).lower():
                print("%-24s %s, %s: %s (%s, proved %s)" % (r["id"], r["language"], r["tool"], r["job"], r["where"], r["proved"]))
        if not all_:
            print("no recipes yet. See references/recipes.md")
        return
    if a.do == "save":
        try:
            r = json.load(sys.stdin)
        except ValueError as e:
            u.die("stdin is not JSON: %s" % e)
        miss = [k for k in ("name", "language", "tool", "job", "command", "version", "read", "break") if not r.get(k)]
        if miss or not a.cwd:
            u.die("missing " + ", ".join(miss + ([] if a.cwd else ["--cwd WORKTREE"])))
        cwd = os.path.realpath(a.cwd)
        cmd = [sys.executable, os.path.join(u.HERE, "ut.py"), "--run", os.path.basename(u.run_dir(a)), "mutate", "--cwd", cwd, "--name", "recipe", "--test", r["command"], "--timeout", str(a.timeout)]
        p = subprocess.run(cmd + (["--build", r["build"]] if r.get("build") else []), input=json.dumps([r["break"]]), text=True, capture_output=True, cwd=u.ROOT)
        if p.returncode:  # mutate runs it twice clean, then once broken
            u.die("not saved. The recipe must pass twice and then fail on the break.\n" + (p.stdout + p.stderr).strip()[-1200:])
        v = subprocess.run(r["version"], shell=True, cwd=cwd, capture_output=True, text=True)
        if v.returncode:
            u.die("the version command fails: " + (v.stdout + v.stderr).strip()[-300:])
        files = {}
        for f in r.get("files", []):
            path = os.path.realpath(os.path.join(cwd, f))
            if not path.startswith(cwd + os.sep) or not os.path.isfile(path) or os.path.getsize(path) > 20000:
                u.die("not a small file in the copy: " + f)
            with open(path) as fh:
                files[f] = hide(fh.read())
        e = {k: tidy(r[k], 1000) for k in ("name", "language", "tool", "job", "command", "read")}
        e.update(id=u.slug(r["name"]), versions=tidy((v.stdout or v.stderr).strip().split("\n")[0]), files=files, proved=day(time.time()),
                 proof="passed twice, failed when `%s` became `%s`" % (tidy(r["break"]["old"], 80), tidy(r["break"]["new"], 80)), t=time.time())
        u.append(store("recipes.jsonl"), e)
        print("saved %s. It passed twice and caught the break." % e["id"])
        return
    r = all_.get(a.name) or u.die("no recipe: %s. See ut recipe list" % a.name)
    if a.do == "share":
        r = {k: v for k, v in (mine.get(a.name) or u.die("only a recipe from this repo can be shared")).items() if k != "proof"}  # the proof quotes this repo's code
        r["code"] = r.pop("files")
        share(r, shared("recipes.jsonl"), a.yes)
        return
    print("%s: %s with %s\ncommand: %s\nversions: %s\nread the output: %s\nproved %s%s" % (r["language"], r["job"], r["tool"], r["command"], r["versions"], r["read"], r["proved"], ", " + r["proof"] if r.get("proof") else ""))
    for f, body in (r.get("files") or r.get("code") or {}).items():
        print("\n--- %s\n%s" % (f, body.rstrip()))
    print("\nRead the command before you run it. Prove it again in this repo: ut recipe save")


def cmd_lessons(a):
    """Lessons the user can turn into edits of this skill. Changes nothing."""
    mem = memory()
    if a.share or a.done:
        i = a.share or a.done[0]
        e = mem.get(i) or u.die("not in memory: " + i)
        if e["kind"] != "lesson":
            u.die(i + " is a bug. Bugs stay in their repo.")
        if a.share:
            return share(e, shared("lessons.jsonl"), a.yes)
        if a.done[1] not in ("accepted", "declined"):
            u.die("--done ID accepted|declined")
        keep(dict(e, status=a.done[1]))
        print("saved")
        return
    todo = [e for e in mem.values() if e["kind"] == "lesson" and e["status"] == "open"]
    for e in sorted(todo, key=lambda e: -e["count"]):
        print("%s %s, seen %d time%s: %s" % (e["id"], {"worked": "WORKED", "failed": "DID NOT WORK", "missing": "MISSING"}[e["about"]], e["count"], "" if e["count"] == 1 else "s", e["title"]))
        if e["edit"]:
            print("   suggested edit: " + e["edit"])
    print("Show these to the user. Edit the skill only for the ones they accept, run its tests, then: ut lessons --done ID accepted" if todo else "no open lessons")


# ---------- this computer, GitHub, both or neither

def save_choice(layer, answer):
    """Remembered for the repo. Returns yes or no for this run."""
    p = store("choices.json")
    u.wjson(p, dict(u.rjson(p, {}), **{layer: answer}))
    return "yes" if answer in ("yes", "here", "both") else "no"


def saved_choice(layer):
    a = u.rjson(store("choices.json"), {}).get(layer)
    return a and ("yes" if a in ("yes", "here", "both") else "no")


def cmd_ci_file(a):
    """Print the GitHub workflow that compares a pull request with its base. --write only after the user's yes."""
    with open(os.path.join(u.HERE, "ci-compare.yml")) as f:
        text = f.read()
    for key, v in (("SETUP", a.setup), ("BENCH", a.bench)):
        if v:
            text = re.sub(r"^(\s+%s: ).*$" % key, lambda m: m.group(1) + json.dumps(v), text, flags=re.M)
    if not a.write:
        print(text + "\n# NOT WRITTEN. Show the user this file. After a yes: ut ci-file --setup ... --bench ... --write")
        return
    if not (a.setup and a.bench):
        u.die("--write needs --setup and --bench, so the file works on its first run")
    path = os.path.join(u.ROOT, ".github", "workflows", "before-after.yml")
    if os.path.exists(path):
        u.die("already there: " + path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    print("wrote %s. Nothing is committed." % path)


def register(add):
    yes = ("--yes", {"action": "store_true", "help": "only after the user saw the text and agreed"})
    add("remember", cmd_remember, ("--lesson", {"choices": ["worked", "failed", "missing"]}), ("--text", {}), ("--files", {"nargs": "+"}),
        ("--edit", {"help": "the change to this skill: FILE: new text"}), ("--id", {"help": "replace this lesson"}),
        ("--same", {"nargs": 2, "metavar": ("NEW", "OLD")}), ("--forget", {"metavar": "ID"}))
    add("recall", cmd_recall, ("--files", {"nargs": "+"}), ("--symptom", {}), ("--stack", {"help": "text, a file, or - for stdin"}))
    add("regress", cmd_regress, ("--files", {"nargs": "+", "help": "default: the changed files"}), ("--id", {"nargs": "+"}), ("--url", {"help": "where the app runs now"}),
        ("--all", {"action": "store_true"}), ("--now", {"action": "store_true", "help": "run here, not in the queue"}))
    add("bugs", cmd_bugs)
    add("covered", cmd_covered, ("--because", {"choices": list(BECAUSE), "help": "for not-run: " + "; ".join("%s: %s" % x for x in BECAUSE.items())}), ("--tried", {"action": "append", "help": "name of a failed `ut exec` run. Give two"}), ("rows", {"nargs": "?", "help": "flow ids, file patterns, `flows` or `files`, with commas"}), ("cols", {"nargs": "?", "help": "columns with commas, or all"}),
        ("status", {"nargs": "?", "choices": ["measured", "failed", "not-run", "na"]}), ("--why", {}))
    add("recipe", cmd_recipe, ("do", {"choices": ["save", "show", "list", "share"]}), ("name", {"nargs": "?"}), ("--cwd", {"help": "the worktree where it works"}),
        ("--timeout", {"type": float, "default": 120}), yes)
    add("lessons", cmd_lessons, ("--done", {"nargs": 2, "metavar": ("ID", "ANSWER")}), ("--share", {"metavar": "ID"}), yes)
    add("ci-file", cmd_ci_file, ("--setup", {"help": "installs the project"}), ("--bench", {"help": "prints `name value unit` lines"}), ("--write", {"action": "store_true", "help": "only after the user said yes"}))
