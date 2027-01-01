#!/usr/bin/env python3
"""ub: files, routing and checks for the ultimate-build skill. Everything it writes stays outside the user's repo."""
import argparse
import collections
import datetime
import fcntl
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import telemetry  # noqa: E402
from hide import clean  # noqa: E402
from telemetry import repo_home, rows, slug  # noqa: E402

STEPS = ["understand", "views", "design", "debate", "cut", "decisions", "plan", "build", "check", "tidy", "report"]
ROUNDS = 2


def die(msg):
    print("error: " + msg, file=sys.stderr)
    sys.exit(2)


def git(*a, cwd=None, check=False):
    p = subprocess.run(["git", "-c", "color.ui=false", "-c", "core.quotepath=false", *a], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
    if check and p.returncode:
        die("git %s: %s" % (a[0], p.stderr.strip()))
    return p.stdout.rstrip("\n") if not p.returncode else ""


def rjson(p, default=None):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = "%s.%d.tmp" % (p, os.getpid())
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, p)


class locked:
    """One writer at a time for a run folder."""
    def __init__(self, d):
        self.path = os.path.join(d, ".lock")

    def __enter__(self):
        self.f = open(self.path, "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)

    def __exit__(self, *_):
        self.f.close()


def append(p, rec):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "a") as f:
        f.write(json.dumps(clean(rec), sort_keys=True) + "\n")


def tree():
    return git("rev-parse", "--show-toplevel") or os.getcwd()


RUN = []  # the run folder of this command, for its telemetry


def run_dir(a):
    RUN[:] = [find_run(a)]
    return RUN[0]


def find_run(a):
    home = repo_home()
    if a.run:
        d = os.path.join(home, slug(a.run))
        return d if os.path.exists(os.path.join(d, "run.json")) else die("no feature %s in %s" % (a.run, home))
    here, branch, found, early, old = os.path.realpath(tree()), git("branch", "--show-current"), [], [], []
    for name in sorted(os.listdir(home)) if os.path.isdir(home) else []:
        d = os.path.join(home, name)
        r = rjson(os.path.join(d, "run.json"))
        if not r:
            continue
        if here.startswith(os.path.realpath(d) + os.sep):
            return d
        if r["tree"] == here and r["step"] != "finished":
            if r["branch"] == branch:
                found.append(d)
            elif r["main"] in (r["branch"], "origin/" + r["branch"], "origin/HEAD"):
                early.append(d)
        elif r["tree"] == here and r["branch"] == branch:
            old.append(name)
    if not found and len(early) == 1:  # started on the main branch, before the feature had its own
        change(early[0], branch=branch)
        return early[0]
    if len(found) == 1:
        return found[0]
    die("%s Name it: ub --run FEATURE ..." % ("several features are open here: %s." % ", ".join(map(os.path.basename, found)) if found else "%s is finished." % old[-1] if old else "no open feature for this branch. Start with: ub start FEATURE. All are listed by: ub list."))


def change(d, **new):
    with locked(d):
        p = os.path.join(d, "run.json")
        r = rjson(p)
        for k, v in new.items():
            if isinstance(v, dict):
                r[k] = {**r.get(k, {}), **v}
            else:
                r[k] = v
        r["saved"] = time.strftime("%Y-%m-%d %H:%M:%S")
        r["personas"] = clean(r["personas"])
        save(p, json.dumps(r, indent=2, sort_keys=True) + "\n")


def main_branch(cwd=None):
    for b in ("origin/HEAD", "origin/main", "origin/master", "main", "master"):
        if git("rev-parse", "-q", "--verify", b + "^{commit}", cwd=cwd):
            return b
    return None


def cmd_start(a):
    """Open the notes of a new feature. Make the feature branch first."""
    d = os.path.join(repo_home(), slug(a.feature))
    if os.path.exists(os.path.join(d, "run.json")):
        die("%s exists. Continue it with: ub --run %s resume. Or choose another name" % (d, slug(a.feature)))
    os.makedirs(os.path.join(d, "agents"))
    main = main_branch()
    save(os.path.join(d, "run.json"), json.dumps({
        "feature": a.feature, "size": a.size, "step": STEPS[0], "tree": os.path.realpath(tree()), "branch": git("branch", "--show-current"), "base": git("rev-parse", "HEAD"),
        "main": main, "main_at": git("rev-parse", main) if main else "", "theirs": git("ls-files", "-o", "--exclude-standard").split("\n"), "personas": {}, "route": [[a.size, a.why]], "saved": time.strftime("%Y-%m-%d %H:%M:%S")}, indent=2) + "\n")
    dirty = git("status", "--porcelain")
    print("%s\n%s" % (d, telemetry.event(d, "start", step=STEPS[0], feature=a.feature, size=a.size, version=telemetry.version())) + ("\nnote: the user has %d changed files that are not yours. Do not commit them." % len(dirty.split("\n")) if dirty else ""))
    if not a.why:
        print("note: say why it is %s, with --why" % a.size)
    known = os.path.join(repo_home(), "repo.md")
    if os.path.exists(known):
        print("read first, and check what changed since: " + known)


def cmd_list(a):
    """All features of this repo."""
    home = repo_home()
    for name in sorted(os.listdir(home)) if os.path.isdir(home) else []:
        r = rjson(os.path.join(home, name, "run.json"))
        if r:
            print("%-40s %-10s %-10s %s  %s" % (name, r["size"], r["step"], r["saved"], r["branch"] or "-"))


def cmd_dir(a):
    """The run folder of this feature."""
    print(run_dir(a))


def cmd_set(a):
    """Save the step you are on now, or a new size."""
    d = run_dir(a)
    if a.step and a.step != "finished" and STEPS.index(a.step) > STEPS.index("check"):
        lost = [n for n, p in rjson(os.path.join(d, "run.json"))["personas"].items() if p.get("woken") and not p.get("after")]
        if lost:
            die("no result after the build from: %s. Use: ub done NAME answered|nothing|not-run --after" % ", ".join(lost))
    log = rows(os.path.join(d, "events.jsonl"))
    if a.unmeasured:
        telemetry.event(d, "unmeasured", why=a.unmeasured)
    elif a.step and (a.step == "finished" or STEPS.index(a.step) > STEPS.index("check")) and not any(e["kind"] == "unmeasured" for e in log):
        r = rjson(os.path.join(d, "run.json"))
        got = [e["name"].lower() for e in log if e["kind"] == "measure" and e["when"] == "after"]
        lost = [] if r["size"] == "small" else [x for x, no in (('ub measure "tests passed" NUMBER', not got), ('ub measure "lighthouse accessibility phone" NUMBER', r["personas"].get("ui", {}).get("woken") and not any("lighthouse" in n for n in got))) if no]
        if lost:
            die('nothing was measured. Use: %s. It could not run? Then: ub set --step %s --unmeasured "why"' % (" and ".join(lost), a.step))
    new = {k: v for k, v in (("step", a.step), ("size", a.size)) if v}
    if a.step:
        new["commit"] = git("rev-parse", "HEAD")
    if os.path.realpath(tree()) == rjson(os.path.join(d, "run.json"))["tree"]:
        new["branch"] = git("branch", "--show-current")
    if a.size:
        new["route"] = rjson(os.path.join(d, "run.json")).get("route", []) + [[a.size, a.why]]
    change(d, **new)
    if not a.step:
        print("saved")
        return
    base = rjson(os.path.join(d, "run.json"))["base"]
    gone = [x.split("\t") for x in git("diff", "--numstat", base).split("\n") if x and not x.startswith("-")] if base else []
    os.chdir(tree())
    new_lines = added(base, rjson(os.path.join(d, "run.json")).get("theirs", ())) if base else {}
    more = {"commit": new["commit"], "added": sum(len(v) for f, v in new_lines.items() if not MADE.search(f)), "removed": sum(int(x[1]) for x in gone if not MADE.search(x[2]))}
    print("saved " + telemetry.event(d, "finish" if a.step == "finished" else "step", step=a.step, **more))
    last = [e["at"] for e in log if e["kind"] in ("start", "step")]
    if last and time.time() - last[-1] < 3 and a.step != "finished":
        print("note: the step before lasted no time. Set each step when it begins")
    if a.step == "finished":
        show(d)


def cmd_stats(a):
    """Time, tokens and cost per phase and agent, measured values, and what became of the findings. --all compares all runs."""
    if getattr(a, "all", False):
        print(telemetry.compare())
        return
    show(run_dir(a))


def show(d):
    r = rjson(os.path.join(d, "run.json"))
    said = [{"by": s["by"], "result": s["ruling"]["say"] if s["ruling"] else "open"} for s in board(d).values()]
    t = telemetry.summary(d, {"name": r["feature"], "kind": "build", "size": r["size"], "route": r.get("route", [])}, said)
    print(telemetry.page(t) if t else "this run started before telemetry was there")
    print("saved in %s/telemetry.md and telemetry.json" % d)


def cmd_measure(a):
    """Save a number that a tool gave: a Lighthouse score, tests passed, a time in ms. The same name for before and after."""
    telemetry.measure(run_dir(a), a.name, a.value, a.unit, a.when)
    print("saved")


def cmd_found(a):
    """What became of an expert's findings after the build. On stdin: [{"what", "weight": "must fix", "should fix" or "small", "result": "fixed", "reported", "refused" or "wrong"}]"""
    d = run_dir(a)
    try:
        got = json.load(sys.stdin)
    except ValueError as e:
        die("stdin must be JSON: %s" % e)
    got = got if isinstance(got, list) else [got]
    for x in got:
        if x.get("result") not in telemetry.RESULTS or not x.get("what") or not x.get("weight"):
            die("each finding needs what, weight, and result: " + ", ".join(telemetry.RESULTS))
    for x in got:
        telemetry.finding(d, a.name, x["weight"], x["result"], x["what"])
    print("%d saved" % len(got))


def cmd_wake(a):
    """Log that an expert is needed (wake) or not (skip), and why."""
    d = run_dir(a)
    was = rjson(os.path.join(d, "run.json"))["personas"].get(slug(a.name), {})
    change(d, personas={slug(a.name): {**was, "woken": a.do == "wake", "why": a.why}})
    print("saved")


def cmd_done(a):
    """Save that experts answered, before the build or --after it. Several names with commas."""
    d = run_dir(a)
    known, new = rjson(os.path.join(d, "run.json"))["personas"], {}
    for n in map(slug, a.name.split(",")):
        new[n] = {**(known.get(n) or (a.after and {"woken": True, "why": "fresh check after the build"}) or die("%s was not woken" % n)), "after" if a.after else "before": a.state}
    change(d, personas=new)
    print("saved")


FIELDS = {"decision": ("what", "why"), "source": ("link", "gives")}


def cmd_note(a):
    """Log a decision or a source. On stdin: {"what", "why", and if known "refused": [], "where", "if_wrong", "would_change_it", "replaces": "NAME-1"} or {"link", "gives"}"""
    d = run_dir(a)
    try:
        got = json.load(sys.stdin)
    except ValueError as e:
        die("stdin must be JSON: %s" % e)
    who = os.path.join(d, "agents", slug(a.name))
    for x in got if isinstance(got, list) else [got]:
        kind = "source" if "link" in x else "decision"
        lost = [k for k in FIELDS[kind] if not str(x.get(k) or "").strip()]
        if lost:
            die("%s needs: %s" % (kind, ", ".join(lost)))
        with locked(d):
            p = os.path.join(who, kind + "s.jsonl")
            old = rows(p)
            x["id"] = "%s-%d" % (slug(a.name), len(old) + 1) if kind == "decision" else str(len(old) + 1)
            if x.get("replaces") and x["replaces"] not in {o["id"] for o in old}:
                die("unknown decision " + str(x["replaces"]))
            append(p, {**x, "at": time.strftime("%Y-%m-%d %H:%M")})
            render(who, kind, rows(p))
        print(x["id"])


def render(who, kind, recs):
    out = ["# %ss of %s" % (kind.capitalize(), os.path.basename(who)), ""]
    gone = {r.get("replaces"): r["id"] for r in recs if r.get("replaces")}
    for r in recs:
        if kind == "source":
            out.append("%s. %s: %s" % (r["id"], r["link"], r["gives"]))
            continue
        out += ["## %s %s%s" % (r["id"], r["what"], " (replaced by %s)" % gone[r["id"]] if r["id"] in gone else "")]
        out += ["- %s: %s" % (k.replace("_", " "), "; ".join(map(str, r[k])) if isinstance(r[k], list) else r[k]) for k in sorted(r, key=lambda k: (k != "why", k)) if k not in ("id", "what", "at")]
        out += ["- at: " + r["at"], ""]
    save(os.path.join(who, kind + "s.md"), "\n".join(out).rstrip() + "\n")


def contract(d):
    """Rows of contract.md: | C1 | what | made by | used by |"""
    out = {}
    if os.path.exists(os.path.join(d, "contract.md")):
        with open(os.path.join(d, "contract.md")) as f:
            for line in f:
                c = [x.strip() for x in re.sub(r"^\||\|$", "", line.strip()).split("|")]
                name = c[0].strip("*` ")
                if len(c) >= 4 and re.fullmatch(r"C\d+", name):
                    out[name] = {"what": " | ".join(c[1:-2]), "who": {slug(x) for x in re.split(r"[,;]", c[-2] + "," + c[-1]) if x.strip()}}
    return out


def proof(text, d):
    """None when the evidence is a web source, a finished run, a sentence of the requirement, or code that is really there."""
    flat = lambda x: " ".join(x.split()).lower()
    said = re.search(r"\brequirement:\s*\"(.{8,}?)\"", text, re.S)
    if said and os.path.exists(os.path.join(d, "requirement.md")):
        with open(os.path.join(d, "requirement.md")) as f:
            if flat(said[1]) in flat(f.read()):
                return None
    if re.search(r"https?://\S+\.\S+", text) or re.search(r"\bran:\s*\S.{8,}", text, re.S):
        return None
    for path, line in re.findall(r"([^\s`'\"]+):(\d+)", text):
        p = next((q for root in (tree(), d) for x in (path, path.lstrip("([")) if os.path.isfile(q := os.path.join(root, x))), None)
        if p:
            with open(p, errors="replace") as f:
                if 0 < int(line) <= sum(1 for _ in f):
                    return None
    return "evidence must hold FILE:LINE that exists, a web address you opened, `ran: COMMAND, and what it showed`, or `requirement: \"its words\"`. Without one, ask it as a question to the lead"


def board(d):
    out = {}
    for r in rows(os.path.join(d, "board.jsonl")):
        if r["kind"] == "suggestion":
            out[r["id"]] = {**r, "answers": [], "ruling": None}
        elif r["id"] in out and r["kind"] == "answer":
            out[r["id"]]["answers"].append(r)
        elif r["id"] in out:
            out[r["id"]]["ruling"] = r
    return out


def waiting(s):
    """Who still has to answer in the current round."""
    if s["ruling"]:
        return []
    last = {a["by"]: a["round"] for a in s["answers"]}
    return [n for n in s["to"] if last.get(n, 0) < s_round(s)]


def s_round(s):
    return max([a.get("next", 1) for a in s["answers"]], default=1)


def cmd_suggest(a):
    """Send a suggestion to the experts it touches. On stdin: {"line": "C1", "claim", "evidence", "change": the smallest one, "cost": what happens if ignored, "to": ["NAME"] only for something outside the contract}"""
    d = run_dir(a)
    try:
        s = json.load(sys.stdin)
    except ValueError as e:
        die("stdin must be JSON: %s" % e)
    lost = [k for k in ("claim", "evidence", "change", "cost") if not str(s.get(k) or "").strip()]
    if lost:
        die("a suggestion needs: %s (cost is what happens if nobody acts on it)" % ", ".join(lost))
    bad = proof(str(s["evidence"]), d)
    if bad:
        die(bad)
    me, known = slug(a.name), contract(d)
    names = [x for x in re.split(r"[,\s]+", str(s.get("line") or "")) if x]
    if set(names) - set(known):
        die("not in contract.md: %s. It has: %s" % (", ".join(sorted(set(names) - set(known))), ", ".join(known) or "no lines"))
    awake = {n for n, p in rjson(os.path.join(d, "run.json"))["personas"].items() if p.get("woken")}
    to = {n for x in names for n in known[x]["who"]} | {slug(x) for x in ([s["to"]] if isinstance(s.get("to"), str) else s.get("to") or [])}
    to = sorted((to & awake) - {me}) or ["lead"]
    with locked(d):
        sid = "S%d" % (len(board(d)) + 1)
        append(os.path.join(d, "board.jsonl"), {"kind": "suggestion", "id": sid, "by": me, "to": to, "line": names, **{k: s[k] for k in ("claim", "evidence", "change", "cost")}})
    print("%s sent to: %s" % (sid, ", ".join(to)))


def cmd_inbox(a):
    """Suggestions that wait for this expert."""
    me, d = slug(a.name), run_dir(a)
    known, mine = contract(d), [s for s in board(d).values() if me in waiting(s)]
    for s in mine:
        print("%s %s\n  claim: %s\n  evidence: %s\n  smallest change: %s\n  if ignored: %s" % (s["id"], " ".join("%s (%s)" % (x, known.get(x, {}).get("what", "")) for x in s["line"]), s["claim"], s["evidence"], s["change"], s["cost"]))
        for r in s["answers"]:
            print("  already said: %s: %s" % (r["say"], r["why"]))
    print("%d to answer" % len(mine))


def cmd_answer(a):
    """Answer a suggestion."""
    d, me = run_dir(a), slug(a.name)
    with locked(d):
        s = board(d).get(a.id) or die("unknown suggestion " + a.id)
        if me not in waiting(s):
            die("%s has nothing to answer on %s" % (me, a.id))
        append(os.path.join(d, "board.jsonl"), {"kind": "answer", "id": a.id, "by": me, "say": a.say, "why": a.why, "round": s_round(s)})
    print("saved")


def cmd_again(a):
    """Open the second and last round, for a new fact."""
    d = run_dir(a)
    with locked(d):
        s = board(d).get(a.id) or die("unknown suggestion " + a.id)
        n = s_round(s)
        if waiting(s):
            die("round %d is still open: %s" % (n, ", ".join(waiting(s))))
        if s["ruling"] or n >= ROUNDS:
            die("%s. There is no round %d: rule on it, or ask the user" % ("it is settled" if s["ruling"] else "two rounds are over", n + 1))
        append(os.path.join(d, "board.jsonl"), {"kind": "answer", "id": a.id, "by": "lead", "say": "new facts", "why": a.new, "round": n, "next": n + 1})
    print("round %d is open for %s" % (n + 1, ", ".join(s["to"])))


def cmd_rule(a):
    """Settle a suggestion."""
    d = run_dir(a)
    with locked(d):
        s = board(d).get(a.id) or die("unknown suggestion " + a.id)
        if waiting(s) and "lead" not in s["to"] and a.by != "user" and a.say != "accepted":
            die("not answered yet by: %s. If one cannot be reached: ub answer %s --name NAME refuse --why \"not run\"" % (", ".join(waiting(s)), a.id))
        append(os.path.join(d, "board.jsonl"), {"kind": "ruling", "id": a.id, "by": a.by, "say": a.say, "why": a.why})
    print("saved")


def cmd_board(a):
    """All suggestions and where they stand."""
    d = run_dir(a)
    all_ = board(d)
    for s in all_.values():
        if a.open and s["ruling"]:
            continue
        state = "%s by %s: %s" % (s["ruling"]["say"], s["ruling"]["by"], s["ruling"]["why"]) if s["ruling"] else "waits for " + ", ".join(waiting(s)) if waiting(s) else "answered, needs a ruling"
        print("%s %s -> %s  [%s]\n  %s\n  change: %s" % (s["id"], s["by"], ", ".join(s["to"]), state, s["claim"], s["change"]))
        for r in s["answers"]:
            print("  round %d, %s: %s, %s" % (r["round"], r["by"], r["say"], r["why"]))
    print("%d suggestions, %d without a ruling" % (len(all_), sum(not s["ruling"] for s in all_.values())))


def cmd_resume(a):
    """Where this feature stands. For a new session."""
    d = run_dir(a)
    r = rjson(os.path.join(d, "run.json"))
    print("%s\nfeature: %s, size %s, step: %s, saved %s" % (d, r["feature"], r["size"], r["step"], r["saved"]))
    if git("branch", "--show-current") != r["branch"] or os.path.realpath(tree()) != r["tree"]:
        print("WARNING: it belongs to branch %s in %s" % (r["branch"] or "-", r["tree"]))
    print("state before the feature: %s" % (r["base"] or "empty repo"))
    at = r.get("commit") or r["base"]
    if at and git("rev-parse", "HEAD") != at:
        print("commits since the last saved step:\n  " + (git("log", "--oneline", "-20", at + "..HEAD").replace("\n", "\n  ") or "none, but HEAD is not where it was: %s" % at[:9]))
    if r.get("main") and git("rev-parse", r["main"]) != r["main_at"]:
        ours = set(git("diff", "--name-only", r["base"]).split("\n")) - {""}
        both = sorted(ours & set(git("diff", "--name-only", r["main_at"], r["main"]).split("\n")))
        print("%s moved. Files that changed there and here: %s" % (r["main"], ", ".join(both) or "none"))
    for n, p in sorted(r["personas"].items()):
        print("%-14s %s  (%s)" % (n, "before: %s, after: %s" % (p.get("before") or "OPEN", p.get("after") or "-") if p["woken"] else "not woken", p["why"]))
    for f in ("requirement.md", "conventions.md", "design.md", "contract.md", "user-decisions.md", *(["plan.md"] if r["size"] == "large" else [])):
        print("%-20s %s" % (f, "there" if os.path.exists(os.path.join(d, f)) else "missing"))
    print("views: " + (", ".join(n for n in sorted(r["personas"]) if os.path.exists(os.path.join(d, "agents", n, "view.md"))) or "none") + ", in agents/NAME/view.md")
    left = [s["id"] for s in board(d).values() if not s["ruling"]]
    print("suggestions without a ruling: " + (", ".join(left) or "none"))


def cmd_copy(a):
    """A copy of the repo for a builder, outside the repo. With --at, a copy of an older state: `base` is the state before the feature."""
    d = run_dir(a)
    path, branch = os.path.join(d, "copies", slug(a.name)), "ub/%s/%s" % (os.path.basename(d), slug(a.name))
    if a.remove:
        dirty = os.path.isdir(path) and git("status", "--porcelain", cwd=path)
        if dirty and not a.force:
            die("%s has work that is not committed:\n%s\nCommit it there, or use --force to lose it" % (path, dirty))
        git("worktree", "remove", "--force", path, check=True)
        git("branch", "-d", branch)
        print("removed" + (". Its branch %s stays, since it holds work that is not merged" % branch if git("rev-parse", "-q", "--verify", branch) else ""))
        return
    at = rjson(os.path.join(d, "run.json"))["base"] if a.at == "base" else a.at
    git("worktree", "add", "-q", *(["--detach", path, at] if a.at else ["-b", branch, path]), check=True)
    print(path)


# ---------- after the build

WORD = re.compile(r"[^\W\d]\w*")
KEYWORD = r"(?:def|func|function|fn|fun|sub|class|struct|interface|trait|enum|type|record|object|module|const|let|var|val|static|public|private|protected|internal|export|async)"
DEFINES = r"\b%s\b[^=(]*\b%s\b|^\s*%s\s*(?::[^=]+)?:?=(?!=)|^(?!\s*(?:if|elif|else|while|for|switch|return|with|catch|until|unless|match|await)\b)[\w\s*&<>,\[\]]*\b%s\s*\([^;]*[{:]\s*$"
STYLES = (("snake_case", re.compile(r"[a-z][a-z0-9]*(_[a-z0-9]+)+")), ("UPPER_CASE", re.compile(r"[A-Z][A-Z0-9]*(_[A-Z0-9]+)+")),
          ("camelCase", re.compile(r"[a-z][a-z0-9]*([A-Z][a-z0-9]*)+")), ("PascalCase", re.compile(r"([A-Z][a-z0-9]+){2,}")))
UNFINISHED = re.compile(r"\b(TODO|FIXME|XXX|HACK|TBD)\b|\b(not (yet )?implemented|unimplemented|placeholder(?!\s*=)|dummy|lorem ipsum|for now|stub(bed)?|coming soon|in a real (app|implementation))\b|NotImplemented", re.I)
STRINGS = re.compile(r"\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'")


def style(w):
    w = w.strip("_")
    return next((n for n, rx in STYLES if rx.fullmatch(w)), None)


MADE = re.compile(r"(^|/)(package-lock\.json|[^/]*\.lock|[^/]*-lock\.\w+|go\.sum|[^/]*\.(min\.\w+|svg|snap|csv|map))$")  # by a tool, not by hand


def added(base, theirs=()):
    """{file: [(line number, text)]} of what this feature added, with new files and uncommitted work."""
    out, f, n = {}, None, 0
    for line in git("diff", "-U0", "--no-ext-diff", "--no-renames", "--src-prefix=a/", "--dst-prefix=b/", base).split("\n"):
        if line.startswith("+++ "):
            f = line[6:].rstrip("\t") if line.startswith("+++ b/") else None
        elif line.startswith("@@"):
            n = int(re.search(r"\+(\d+)", line)[1])
        elif line.startswith("+") and f:
            out.setdefault(f, []).append((n, line[1:]))
            n += 1
    for f in filter(None, git("ls-files", "-o", "--exclude-standard").split("\n")):
        text = read(f)
        if text and f not in theirs:
            out[f] = list(enumerate(text.split("\n"), 1))
    return out


def read(f):
    p = os.path.join(tree(), f)
    if not os.path.isfile(p) or os.path.getsize(p) > 1_000_000:
        return ""
    with open(p, errors="replace") as fh:
        s = fh.read()
    return "" if "\0" in s else s


def cmd_leads(a):
    """Places to look at after the build: unfinished code, names used once, copied code, another naming style. For any language."""
    d = run_dir(a)
    os.chdir(tree())
    r = rjson(os.path.join(d, "run.json"))
    base = a.base or r["base"] or git("hash-object", "-t", "tree", "--stdin")  # nothing yet: the empty tree
    new = {f: ls for f, ls in added(base, r.get("theirs", ())).items() if not MADE.search(f)}
    files = [f for f in git("ls-files", "-co", "--exclude-standard").split("\n") if f and "node_modules/" not in f]
    texts = {f: read(f) for f in files}
    count, styles, blocks = collections.Counter(), {}, {}
    for f, t in texts.items():
        mine = {n for n, _ in new.get(f, [])}
        ext, seen = os.path.splitext(f)[1], []
        for n, line in enumerate(t.split("\n"), 1):
            count.update(WORD.findall(line))
            if n not in mine:
                styles.setdefault(ext, collections.Counter()).update({s for w in WORD.findall(STRINGS.sub("", line)) if (s := style(w))})
            flat = "".join(line.split())
            if len(flat) > 3:
                seen.append((n, flat))
        for i in range(len(seen) - 3):
            blocks.setdefault("\n".join(x for _, x in seen[i:i + 4]), []).append((f, seen[i][0]))
    say = collections.OrderedDict((k, []) for k in ("UNFINISHED", "USED ONCE (dead, not connected yet, or used from outside)", "COPIED from elsewhere in the repo", "OTHER NAMING STYLE than this kind of file has"))
    keys, told = list(say), set()
    for f, ls in new.items():
        ext, mine = os.path.splitext(f)[1], {n for n, _ in ls}
        doc = ext.lower() in (".md", ".txt", ".rst", ".json", ".yml", ".yaml", ".toml", "")
        total = sum(styles.get(ext, {}).values())
        for n, line in ls:
            if UNFINISHED.search(line) and not doc:
                say[keys[0]].append("%s:%d  %s" % (f, n, line.strip()[:120]))
            for w in dict.fromkeys(WORD.findall(STRINGS.sub("", line)) if not doc else []):
                s = style(w)
                if not s or not re.search(DEFINES % (KEYWORD, w, w, w), line):
                    continue
                if count[w] == 1:
                    say[keys[1]].append("%s:%d  %s" % (f, n, w))
                if w not in told and total >= 30 and styles[ext][s] < 0.03 * total:
                    told.add(w)
                    say[keys[3]].append("%s:%d  %s is %s, and %s files here have %s" % (f, n, w, s, ext, styles[ext].most_common(1)[0][0]))
        last = -9
        seen = [(n, "".join(x.split())) for n, x in enumerate(texts.get(f, "").split("\n"), 1) if len("".join(x.split())) > 3]
        for i in range(len(seen) - 3):
            if all(n in mine for n, _ in seen[i:i + 4]) and seen[i][0] > last + 4:
                other = [x for x in blocks["\n".join(t for _, t in seen[i:i + 4])] if x[0] != f or abs(x[1] - seen[i][0]) > 3]
                if other and len("".join(t for _, t in seen[i:i + 4])) > 60:
                    say[keys[2]].append("%s:%d  same 4 lines as %s:%d" % (f, seen[i][0], *other[0]))
                    last = seen[i][0]
    for k, v in say.items():
        print("%s: %d" % (k, len(v)) + "".join("\n  " + x for x in v[:25]) + ("\n  and %d more" % (len(v) - 25) if len(v) > 25 else ""))
    size = sum(len(x) for x in new.values())
    print("%d added lines in %d files. These are places to read, not verdicts. The owner of the part says if code is unfinished or dead." % (size, len(new)))


# ---------- packages

SITES = {"registry": {"npm": "https://registry.npmjs.org/%s", "pypi": "https://pypi.org/pypi/%s/json"}, "deps": "https://api.deps.dev/v3", "osv": "https://api.osv.dev/v1/query"}
OSV = {"npm": "npm", "pypi": "PyPI", "go": "Go", "maven": "Maven", "cargo": "crates.io", "nuget": "NuGet", "rubygems": "RubyGems"}


def fetch(url, data=None):
    """(json, None), (None, "missing") or (None, "no answer")."""
    if os.environ.get("UB_NET"):
        url = os.environ["UB_NET"] + "/" + url.split("://", 1)[1]
    try:
        q = urllib.request.Request(url, data=json.dumps(data).encode() if data else None, headers={"Content-Type": "application/json", "User-Agent": "ub-package-check"})
        with urllib.request.urlopen(q, timeout=20) as r:
            return json.load(r), None
    except urllib.error.HTTPError as e:
        return None, "missing" if e.code == 404 else "no answer (%d)" % e.code
    except (OSError, ValueError):
        return None, "no answer"


def days(stamp):
    try:
        t = datetime.datetime.fromisoformat(re.sub(r"\.\d+", "", stamp).replace("Z", "+00:00"))
        return (datetime.datetime.now(datetime.timezone.utc) - (t if t.tzinfo else t.replace(tzinfo=datetime.timezone.utc))).days
    except (ValueError, TypeError):
        return None


def cmd_package(a):
    """Facts about a package from public registries. Installs nothing."""
    eco, name = a.system, a.name
    q = lambda s: urllib.parse.quote(s, safe="")
    info, err = fetch("%s/systems/%s/packages/%s" % (SITES["deps"], eco, q(name)))
    reg = None
    if eco in SITES["registry"]:
        reg, rerr = fetch(SITES["registry"][eco] % q(name).replace("%40", "@"))
        if rerr == "missing":
            print("STOP: %s has no package named %s. Names from a model's memory are often invented. Take the name from the project's own page." % (eco, name))
            sys.exit(3)
    if err == "missing" and not reg:
        print("STOP: no package named %s in %s. Take the name from the project's own page." % (name, eco))
        sys.exit(3)
    if err and not reg:
        print("UNKNOWN: %s. Nothing was checked, so do not install it yet." % err)
        sys.exit(4)
    all_ = [v for v in (info or {}).get("versions", [])]
    version = a.version or next((v["versionKey"]["version"] for v in all_ if v.get("isDefault")), None) or (reg or {}).get("dist-tags", {}).get("latest") or (reg or {}).get("info", {}).get("version")
    stop, ask, note = [], [], []
    v, verr = fetch("%s/systems/%s/packages/%s/versions/%s" % (SITES["deps"], eco, q(name), q(version or "")))
    if verr == "missing":
        ask.append("version %s is not known to deps.dev yet" % version)
    age = days((v or {}).get("publishedAt"))
    if age is None and eco == "npm" and reg:
        age = days(reg.get("time", {}).get(version))
    if age is None:
        ask.append("the age of version %s is unknown" % version)
    elif age < 7:
        old = [x for x in all_ if (days(x.get("publishedAt")) or 0) >= 7 and not re.search(r"[a-z]", x["versionKey"]["version"].lstrip("v"), re.I)]
        best = max(old, key=lambda x: x["publishedAt"], default=None)
        ask.append("version %s is %d days old. Wait until it is 7 days old%s" % (version, age, ", or take %s" % best["versionKey"]["version"] if best else ""))
    vul, oerr = fetch(SITES["osv"], {"package": {"name": name, "ecosystem": OSV[eco]}, "version": version})
    holes = (vul or {}).get("vulns", [])
    if any(h["id"].startswith("MAL-") for h in holes):
        stop.append("version %s is recorded as MALICIOUS (%s). If it was ever installed, tell the user now" % (version, ", ".join(h["id"] for h in holes if h["id"].startswith("MAL-"))))
    elif holes:
        ask.append("known holes in %s: %s" % (version, ", ".join(h["id"] for h in holes[:5])))
    if oerr:
        ask.append("the list of known holes gave %s" % oerr)
    lic = (v or {}).get("licenses") or []
    note.append("license: " + (", ".join(lic) or "not found"))
    if not lic:
        ask.append("no license found")
    if eco == "npm" and reg:
        meta = reg.get("versions", {}).get(version, {})
        hooks = [k for k in ("preinstall", "install", "postinstall") if k in meta.get("scripts", {})]
        if hooks:
            ask.append("runs code when it is installed: " + ", ".join(hooks))
        note.append("maintainers: %d, size on disk: %s kB" % (len(reg.get("maintainers", [])), round(meta.get("dist", {}).get("unpackedSize", 0) / 1000) or "?"))
    deps, _ = fetch("%s/systems/%s/packages/%s/versions/%s:dependencies" % (SITES["deps"], eco, q(name), q(version or "")))
    if deps and deps.get("nodes"):
        n = len(deps.get("nodes", [])) - 1
        note.append("brings %d other packages" % n)
        if n > 20:
            ask.append("brings %d other packages" % n)
    repo = next((p["projectKey"]["id"] for p in (v or {}).get("relatedProjects", []) if p.get("relationType") == "SOURCE_REPO"), "")
    stars = None
    if repo.startswith("github.com/"):
        pr, perr = fetch("%s/projects/%s" % (SITES["deps"], q(repo)))
        stars = (pr or {}).get("starsCount")
        card = {c["name"]: c["score"] for c in (pr or {}).get("scorecard", {}).get("checks", [])}
        note.append("repo: %s, %s stars, kept up: %s of 10" % (repo, perr or stars, card.get("Maintained", "?")))
        if card.get("Maintained") == 0:
            ask.append("its repo had almost no activity in 90 days, or is archived. A small finished library can be fine")
    if stars is None:
        ask.append("no source repo with a star count was found")
    elif stars < 5000:
        ask.append("%d stars, below 5,000. Fine only if big tech, a foundation or the language team stands behind it" % stars)
    print("%s %s %s" % (eco, name, version) + "".join("\n  " + x for x in note))
    for x in stop:
        print("STOP: " + x)
    for x in ask:
        print("CHECK: " + x)
    print("result: " + ("STOP" if stop else "CHECK. The table in references/packages.md says who decides" if ask else "light check passed. List it in the plan, and pin the version"))
    print("Stars and downloads can be bought. The name must come from the project's own page, and the repo's own library stays the default.")
    sys.exit(3 if stop else 0)


def main():
    p = argparse.ArgumentParser(prog="ub", description=__doc__)
    p.add_argument("--run", help="name of the feature. Default: the open one of this branch")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, *args):
        c = sub.add_parser(name, help=fn.__doc__, description=fn.__doc__)
        for flag, kw in args:
            c.add_argument(flag, **kw)
        c.set_defaults(fn=fn)

    sizes, need = ["small", "medium", "large"], {"required": True}
    add("start", cmd_start, ("feature", {}), ("--size", {"choices": sizes, "required": True}), ("--why", {"default": "", "help": "one sentence: the signals, or none"}))
    add("list", cmd_list)
    add("dir", cmd_dir)
    add("set", cmd_set, ("--step", {"choices": STEPS + ["finished"]}), ("--size", {"choices": sizes}), ("--why", {"default": "", "help": "one sentence: the signals, or none"}), ("--unmeasured", {"help": "why no number could be taken"}))
    add("wake", cmd_wake, ("name", {}), ("--why", need))
    add("skip", cmd_wake, ("name", {}), ("--why", need))
    add("done", cmd_done, ("name", {}), ("state", {"choices": ["answered", "nothing", "not-run"]}), ("--after", {"action": "store_true"}))
    add("note", cmd_note, ("name", {}))
    add("suggest", cmd_suggest, ("name", {}))
    add("inbox", cmd_inbox, ("name", {}))
    add("answer", cmd_answer, ("id", {}), ("say", {"choices": ["accept", "adapt", "refuse"]}), ("--name", need), ("--why", need))
    add("again", cmd_again, ("id", {}), ("--new", {"required": True, "help": "the new fact or the changed line"}))
    add("rule", cmd_rule, ("id", {}), ("say", {"choices": ["accepted", "adapted", "refused"]}), ("--why", need), ("--by", {"choices": ["lead", "user"], "default": "lead"}))
    add("board", cmd_board, ("--open", {"action": "store_true"}))
    add("resume", cmd_resume)
    add("measure", cmd_measure, ("name", {}), ("value", {"type": float}), ("--unit", {"default": ""}), ("--when", {"choices": telemetry.WHEN, "default": "after"}))
    add("found", cmd_found, ("name", {}))
    add("stats", cmd_stats, ("--all", {"action": "store_true"}))
    add("copy", cmd_copy, ("name", {}), ("--at", {"help": "a commit, or `base`"}), ("--remove", {"action": "store_true"}), ("--force", {"action": "store_true"}))
    add("leads", cmd_leads, ("--base", {}))
    add("package", cmd_package, ("system", {"choices": sorted(OSV)}), ("name", {}), ("version", {"nargs": "?"}))
    a = p.parse_args()
    a.do = a.cmd
    began, code = time.time(), 0
    try:
        a.fn(a)
    except SystemExit as e:
        code = e.code
        raise
    finally:
        if RUN and a.cmd not in ("stats", "dir", "resume"):
            telemetry.event(RUN[0], "command", name=a.cmd, ok=code != 2, ms=round((time.time() - began) * 1000))


if __name__ == "__main__":
    main()
