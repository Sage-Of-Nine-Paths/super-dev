"""Short lessons from this run, for the person who owns the code. Facts come from the run's records. An agent writes only the few lines a script cannot know,
and a second agent checks them. See references/learn.md."""
import fcntl, json, os, re, sys
from urllib.parse import urlsplit

import ut as u

MOST, WORDS = 3, 130  # cards in one run, and words an agent may write on one card
TEXTS = ("how", "question", "why", "usual", "ours")
FORM = """[{"bug": "ID", "how": "how this part of the feature works, in two short sentences",
  "question": "what would you ask the reader before the answer, such as: two people press Pay at once. What can go wrong?",
  "why": "why people make this mistake", "usual": "what teams usually do here", "source": "https://official-docs/page",
  "ours": "what we do here, and why that fits this code",
  "quiz": {"ask": "one question on a similar case, not this one", "options": ["...", "...", "..."], "right": 0, "because": "one sentence"}}]"""


def path_of(d):
    return os.path.join(d, "learn.json")


def worth(d):
    """Proven bugs, those that teach most first: serious, seen by script, and of different kinds."""
    out, kinds = [], set()
    fs = [f for f in u.tally(d) if f["verdict"] == "verified" and f.get("file")]
    for f in sorted(fs, key=lambda f: (u.SEV.index(f["severity"]), not u.rjson(os.path.join(d, "dashboard", "bugs", f["id"], "result.json")))):
        if f["kind"] not in kinds:
            kinds.add(f["kind"])
            out.append(f)
    return (out + [f for f in fs if f not in out])[:MOST]


def count(c):
    q = c.get("quiz") or {}
    return sum(len(str(x).split()) for x in [*[c.get(k, "") for k in TEXTS], q.get("ask", ""), *(q.get("options") or []), q.get("because", "")])


def problems(d, c, fs):
    f, q, out = fs.get(c.get("bug")), c.get("quiz") or {}, []
    if not f or f["verdict"] != "verified":
        return ["`bug` must be the id of a proven bug"]
    if not f["cause"] or not f["expected"]:
        out.append('the bug has no written cause: ut verdict %s verified --proof "..." --cause "..." --expected "..."' % f["id"])
    out += ["`%s` is missing" % k for k in ("how", "question", "why", "usual") if not str(c.get(k) or "").strip()]
    if c.get("source") and (urlsplit(c["source"]).scheme != "https" or not urlsplit(c["source"]).netloc):
        out.append("`source` must be an https address that you opened. Leave it out if you have none, and the card says that this is our own view")
    o = q.get("options") or []
    if not q.get("ask") or not 2 <= len(o) <= 4 or not isinstance(q.get("right"), int) or not 0 <= q["right"] < len(o) or not q.get("because"):
        out.append("`quiz` needs ask, two to four options, right (counted from 0) and because")
    if len(set(map(str, o))) != len(o):
        out.append("two quiz options are the same")
    if count(c) > WORDS:
        out.append("%d words. At most %d, or nobody reads it" % (count(c), WORDS))
    return out


def cmd_learn(a):
    """Short lessons from the bugs of this run, for the dashboard. --add reads cards, --check is for a second agent."""
    d = u.run_dir(a)
    fs = {f["id"]: f for f in u.tally(d)}
    with open(os.path.join(d, "learn.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cards = u.rjson(path_of(d), [])
        if a.add:
            try:
                new = json.load(sys.stdin)
            except ValueError as e:
                u.die("stdin is not JSON: %s" % e)
            bad = 0
            for c in new if isinstance(new, list) else [new]:
                why = problems(d, c, fs) if isinstance(c, dict) else ["a card is a JSON object"]
                others = [x for x in cards if x["bug"] != (c.get("bug") if isinstance(c, dict) else None)]
                if not why and len(others) >= MOST:
                    why = ["there are %d cards already. Keep the best %d" % (len(others), MOST)]
                if why:
                    bad += 1
                    print("REFUSED: " + "; ".join(why))
                    continue
                import recall
                keep = {k: recall.hide(str(c.get(k) or "")) for k in TEXTS}
                cards = others + [dict(keep, bug=c["bug"], source=c.get("source") or "", quiz=c["quiz"], by=a.by or "main", checked=None)]
                print("saved %s, %d words. Another agent checks it next: ut learn --check %s yes|no --by NAME --why \"...\"" % (c["bug"], count(c), c["bug"]))
            u.wjson(path_of(d), cards)
            sys.exit(1 if bad else 0)
        if a.check:
            i, says = a.check
            c = next((x for x in cards if x["bug"] == i), None) or u.die("no card for " + i)
            if says not in ("yes", "no") or not a.by or not a.why:
                u.die('--check ID yes|no --by NAME --why "what you read or opened"')
            if a.by == c["by"]:
                u.die("%s wrote this card, so another agent must check it" % a.by)
            c["checked"] = {"by": a.by, "ok": says == "yes", "why": a.why}
            u.wjson(path_of(d), cards)
            print("shown on the dashboard" if says == "yes" else "not shown. Its author repairs it and adds it again")
            return
    have = {c["bug"]: c for c in cards}
    picks = worth(d)
    if not picks:
        print("no proven bug with a file, so there is nothing to teach from yet")
        return
    print("Worth a card, best first:")
    for f in picks:
        c = have.get(f["id"])
        print("%s [%s] %s\n   %s" % (f["id"], f["severity"], f["title"], "no card yet" if not c else "waits for a second agent" if not c["checked"] else "shown" if c["checked"]["ok"] else "refused: " + c["checked"]["why"]))
        if not f["cause"]:
            print("   write its cause first: ut verdict %s verified --proof \"...\" --cause \"...\" --expected \"...\"" % f["id"])
    print("Then: ut learn --add <<'JSON'\n%s\nJSON" % FORM)


def snippet(f):
    """The lines around the mistake. `ut finding` keeps them, so a later fix does not change the lesson."""
    import recall
    try:
        with open(os.path.join(u.ROOT, f["file"]), errors="replace") as h:
            rows = h.read().split("\n")
    except OSError:
        return []
    n = int(f.get("line") or 1)
    return [{"n": i + 1, "text": recall.hide(rows[i])[:160], "hit": i + 1 == n} for i in range(max(0, n - 4), min(len(rows), n + 3))]


def way(d, f):
    """The steps from the screen to the database, from the click trace of a flow that uses this code."""
    import live
    names = {x["id"] for x in f["affects"]}
    for t in live.traces(d):
        if t["name"] in names:
            out = []
            for s in t["steps"]:
                for c in s["calls"]:
                    if not out or (out[-1]["kind"], out[-1]["name"]) != (c["kind"], c["name"]):
                        out.append({"kind": c["kind"], "name": c["name"], "n": c["n"]})
            return out[:7]
    return []


def view(d):
    """Cards that a second agent agreed to, with the facts a script knows."""
    import fix
    fs, done, out = {f["id"]: f for f in u.tally(d)}, fix.states(d), []
    for c in u.rjson(path_of(d), []):
        f = fs.get(c["bug"])
        if not f or not (c["checked"] or {}).get("ok"):
            continue
        r = u.rjson(os.path.join(d, "dashboard", "bugs", f["id"], "before.json")) or u.rjson(os.path.join(d, "dashboard", "bugs", f["id"], "result.json")) or {}
        s = done.get(f["id"], {})
        patch = os.path.join(d, "patches", "fix-%s.patch" % s.get("key"))
        out.append({k: c[k] for k in ("bug", *TEXTS, "source", "quiz")} | {
            "title": f["title"], "claim": f["claim"], "cause": f["cause"], "expected": f["expected"], "file": f["file"], "line": f.get("line"),
            "code": f.get("snippet") or snippet(f), "way": way(d, f), "seen": r.get("seen"), "times": r.get("times"), "fixed": s.get("state") == "fixed",
            "patch": diff_lines(patch, f["file"]) if s.get("state") in ("applied", "fixed") else []})
    return out


def diff_lines(path, name):
    """The part of a patch that changes this file, 24 lines at most."""
    import recall
    try:
        with open(path, errors="replace") as h:
            parts = re.split(r"(?m)^(?=diff --git )", h.read())
    except OSError:
        return []
    mine = next((p for p in parts if p.split("\n")[0].endswith(" b/" + name)), "")
    body = mine.split("\n@@", 1)[-1].split("\n")[1:] if "\n@@" in mine else []
    return [recall.hide(l)[:160] for l in body if not l.startswith(("@@", "\\"))][:24]


def register(add):
    add("learn", cmd_learn, ("--add", {"action": "store_true", "help": "read cards as JSON on stdin"}), ("--check", {"nargs": 2, "metavar": ("ID", "yes|no")}), ("--by", {"default": "", "help": "your name"}), ("--why", {}))
