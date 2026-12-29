"""Targets from the product expert: is a measured number good, compared with what strong companies do? Commands are registered by ut.py."""
import datetime, fcntl, json, os, re, sys, time, urllib.parse

import ut as u

MOST, OLD_DAYS = 6, 180
SIDES = ["local", "lab", "field"]  # plain run on this computer, a simulated phone or network, real users
SIZES = ("KB", "MB", "bytes")  # the same on every computer
INSIDE = re.compile(r"call_\w+|cpu|instructions|\w+_calls|breaks_caught|trace_problems|gc_\w+|js_heap|heap_\w+|\w+_per_req(uest)?|\w+_per_loop|dom_nodes|detached_nodes|listeners|(unneeded_)?renders|unused_js|blocked")
IDEAS_ONLY = re.compile(r"(^|\.)(x\.com|twitter\.com|reddit\.com|stackoverflow\.com|stackexchange\.com|quora\.com|dev\.to|news\.ycombinator\.com|linkedin\.com|facebook\.com)$")
SCALES = (1, 1000, 1 / 1000, 1024, 1 / 1024, 60, 60000)


def num(v):
    return "{:,.0f}".format(v) if abs(v) >= 100 else "%.3g" % v


def says(v, unit):
    return num(v) + ("" if unit == "count" else unit if unit == "%" else " " + unit)


def judge(ours, target, better, unit):
    """The verdict, and how far off in words."""
    if better == "lower":
        r = ours / target if target else (1 if ours <= 0 else 99)
    else:
        r = target / ours if ours > 0 else 99
    verdict = "beats" if r <= 0.8 else "meets" if r <= 1 else "close" if r <= 1.2 else "behind"
    gap, over = abs(ours - target), ours > target
    if not gap:
        return verdict, "exactly the target of " + says(target, unit)
    text = "%s %s the target of %s" % (num(gap) + " points" if unit == "%" else says(gap, unit), "over" if over else "under", says(target, unit))
    big = max(ours, target) / min(ours, target) if min(ours, target) > 0 else 0
    if r > 1 and big:
        text += ", %.1f times %s" % (big, "as much" if over else "too low") if big >= 2 else ", %d%% %s" % (round(gap / target * 100), "more" if over else "less")
    return verdict, text


def user_level(name):
    return not INSIDE.fullmatch(name.split(".")[-1])


def unfinished(d):
    """Everything that could still change the numbers. This expert's own step does not count."""
    import live
    tests = [t for t in live.view(d) if t["id"] != "product-review"]
    left = [t["id"] for t in tests if t["status"] in ("waiting", "running", "asking")]
    if left:
        return "not yet. Still waiting or running: " + ", ".join(left)
    if not any(t["layer"] == "review" and t["status"] in ("pass", "fail") for t in tests):
        return "not yet. No expert has finished, so there is nothing to judge"
    open_ = [f["id"] for f in u.tally(d) if f["consensus"] != "dropped" and not f["verdict"]]
    if open_:
        return "not yet. Findings without your verdict: " + ", ".join(open_)


def months_old(date):
    if date == "undated":
        return None
    y, m = int(date[:4]), int(date[5:7] or 1)
    now = datetime.date.today()
    return (now.year - y) * 12 + now.month - m


def bad_source(t):
    s = t.get("source") or {}
    gone = [k for k in ("title", "url", "publisher", "date", "quote") if not s.get(k)]
    if gone:
        return "the source needs " + ", ".join(gone)
    url = urllib.parse.urlparse(s["url"])
    if url.scheme != "https" or "." not in (url.hostname or ""):
        return "the source needs a public https link"
    if IDEAS_ONLY.search(url.hostname):
        return "%s gives ideas, never targets. Find the company's own page, a standard or a known measurement project" % url.hostname
    if s["date"] != "undated" and (not re.fullmatch(r"(19|20)\d\d(-(0[1-9]|1[0-2])(-\d\d)?)?", s["date"]) or months_old(s["date"]) < 0):
        return "the date is YYYY, YYYY-MM or YYYY-MM-DD, and not in the future. Write \"undated\" if the page shows none"
    if len(s["quote"].split()) >= 15:
        return "the quote must be under 15 words"
    if t["kind"] != "reasoned":  # the figure must come off the page, not out of memory
        seen = [float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", s["quote"])]
        seen = [x * k for x in seen for k in SCALES] + ([100 - x for x in seen] if t["unit"] == "%" else [])
        if not any(abs(x - t["target"]) <= abs(t["target"]) * 0.001 for x in seen):
            return "the quote does not show the figure %s. Copy the words that hold it" % says(t["target"], t["unit"])


def problem(t, nums):
    """Why this target is refused, or None."""
    gone = [k for k in ("metric", "name", "why", "target", "unit", "kind", "ours_from", "idea", "effort") if t.get(k) in (None, "")]
    if gone:
        return "missing " + ", ".join(gone)
    m = nums.get(t["metric"])
    if not m:
        return "never measured in this run. `ut target --ready` lists the numbers"
    if not user_level(t["metric"]):
        return "users do not feel this one. Pick what they see or wait for"
    if m.get("busy"):
        return "the computer was busy when this was measured. Measure it again first"
    if t["unit"] != m["unit"]:
        return "the unit is %s, but we measured %s" % (t["unit"], m["unit"])
    if t.get("better", m["better"]) != m["better"]:
        return "for this number %s is better" % m["better"]
    if isinstance(t["target"], bool) or not isinstance(t["target"], (int, float)) or t["target"] < 0:
        return "target must be a number"
    if t["kind"] not in ("published", "standard", "reasoned") or t["effort"] not in ("quick", "big") or t["ours_from"] not in SIDES:
        return "kind is published|standard|reasoned; effort quick|big; ours_from " + "|".join(SIDES)
    if t["kind"] == "reasoned":
        return "a reasoned target needs `reason`" if not t.get("reason") else bad_source(t) if t.get("source") else None
    if t.get("theirs_from") not in SIDES or not t.get("how_alike") or not t.get("differences"):
        return "say how_alike, differences, and theirs_from " + "|".join(SIDES)
    if t["unit"] in ("ms", "s") and t["ours_from"] == "local" and t["theirs_from"] != "local":
        n = t.get("network_ms")
        if isinstance(n, bool) or not isinstance(n, (int, float)) or n < 0:
            return "our run had no real network. Give network_ms, the time real users lose there (0 if none), or use a reasoned target"
        if t["target"] <= n / (1000 if t["unit"] == "s" else 1):
            return "network_ms leaves no time for the app"
    return bad_source(t)


KEEP = ("metric", "name", "why", "target", "unit", "kind", "source", "reason", "ours_from", "theirs_from", "network_ms", "how_alike", "differences", "idea", "effort", "others")


def fill(t, m):
    """Our side comes from the run's own records, never from the agent."""
    t = dict(t, ours=m["value"], better=m["better"])
    cut = t.get("network_ms") or 0
    if t["kind"] == "reasoned" or t["ours_from"] != "local" or t["unit"] not in ("ms", "s"):
        cut = 0
    t["goal"] = round(t["target"] - cut / (1000 if t["unit"] == "s" else 1), 4)
    t["verdict"], t["off"] = judge(t["ours"], t["goal"], t["better"], t["unit"])
    t.pop("before", None), t.pop("before_verdict", None)
    if "before" in m:
        t["before"], t["before_verdict"] = m["before"], judge(m["before"], t["goal"], t["better"], t["unit"])[0]
    t["real_users"] = t["ours_from"] == "field" or t["unit"] in SIZES
    if t.get("source"):
        t["months_old"] = months_old(t["source"]["date"])
    return t


def view(d):
    """Saved targets against the newest numbers. For the report and the dashboard."""
    nums = u.metrics(d)
    return [fill(t, nums[t["metric"]]) if t["metric"] in nums else t for t in u.rjson(os.path.join(d, "targets.json"), [])]


def standing(ts):
    final = [t for t in ts if t.get("check", {}).get("ok")]
    short = [t for t in final if t["verdict"] in ("close", "behind")]
    todo = sum("check" not in t for t in ts)
    o = "%d of %d checked targets hold." % (len(final) - len(short), len(final))
    if final and not short:
        o += " A very good result." if len(final) >= 5 else " Judge more numbers before you call the app good: 5 or 6 in all."
    if any(not t["real_users"] and t not in short for t in final):
        o += " Some hold on this computer only. Real users are not measured."
    return o + (" %d wait for the main agent's check." % todo if todo else "")


def show(ts):
    for t in ts:
        c = t.get("check")
        print("%s %-7s %s: %s. Ours %s.%s" % (t["id"], t["verdict"], t["name"], t["off"], says(t["ours"], t["unit"]),
              " Before: %s, %s." % (says(t["before"], t["unit"]), t["before_verdict"]) if "before" in t else ""))
        if not t["real_users"] and t["verdict"] in ("beats", "meets"):
            print("   holds on this computer. Not proven for real users")
        s = t.get("source")
        print("   %s%s. %s" % (t["kind"], ", %s, %s%s %s" % (s["publisher"], s["date"], "" if s["date"] == "undated" else " (%d months old)" % t["months_old"], s["url"]) if s else "",
                               "checked: " + c["why"] if c and c["ok"] else "REJECTED: " + c["why"] if c else "not checked yet"))
        print("   %s: %s" % ("quick fix" if t["effort"] == "quick" else "big change, only mention it", t["idea"]))
    print(standing(ts))


def report(d):
    """Lines for REPORT.md. Only targets that the main agent accepted."""
    ts = [t for t in view(d) if t.get("check", {}).get("ok")]
    if not ts:
        return []
    cell = lambda s: str(s).replace("|", "/").replace("\n", " ")
    o = ["## Are these numbers good?", "", standing(ts), "", "| What users feel | Ours | Target | Result | Where the target comes from | Next step |", "|---|---|---|---|---|---|"]
    for t in ts:
        s = t.get("source")
        o.append("| %s | %s | %s | %s, %s | %s | %s: %s |" % (cell(t["name"]), says(t["ours"], t["unit"]), says(t["goal"], t["unit"]), t["verdict"], t["off"],
                 "[%s](%s), %s" % (cell(s["publisher"]), s["url"], s["date"]) if s else cell(t["reason"]), "Quick" if t["effort"] == "quick" else "Big", cell(t["idea"])))
    return o + [""]


def age(k):
    return (time.time() - k["saved"]) / 86400


def cmd_target(a):
    """Say if measured numbers are good. JSON on stdin saves targets, --show lists them."""
    d = u.run_dir(a)
    path, home = os.path.join(d, "targets.json"), os.path.join(u.HOME, "targets.json")
    if a.show:
        ts = view(d)
        return show(ts) if ts else print("no targets yet")
    if a.known:
        for k in u.rjson(home, {}).values():
            print("%s: %s. %s, checked %s%s" % (k["metric"], says(k["target"], k["unit"]), (k.get("source") or {}).get("url") or "reasoned",
                  time.strftime("%Y-%m-%d", time.localtime(k["saved"])), ". OLD: read the page again" if age(k) > OLD_DAYS else ""))
        return
    nums = u.metrics(d)
    if not a.check:
        late = unfinished(d)
        if late:
            u.die(late)
    if a.ready:
        for n, m in sorted(nums.items()):
            if user_level(n):
                print("%s = %s%s%s" % (n, says(m["value"], m["unit"]), ", was " + says(m["before"], m["unit"]) if "before" in m else "", "  BUSY COMPUTER, measure again" if m.get("busy") else ""))
        return
    new, refused = [], False
    if a.reuse:
        k = u.rjson(home, {}).get(a.reuse) or u.die("no saved target for " + a.reuse)
        if age(k) > OLD_DAYS:
            print("OLD: saved %d days ago. Read the source again before you accept it." % age(k))
        new = [k]
    elif not a.check:
        try:
            new = json.load(sys.stdin)
        except ValueError as e:
            u.die("stdin is not JSON: %s" % e)
        new = new if isinstance(new, list) else [new]
    with open(os.path.join(d, "targets.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        ts = view(d)
        if a.check:
            tid, ok = a.check
            t = next((t for t in ts if t["id"] == tid), None) or u.die("unknown target " + tid)
            if ok not in ("yes", "no") or not a.why:
                u.die("use: ut target --check ID yes|no --why \"what you checked\"")
            t["check"] = {"ok": ok == "yes", "why": a.why}
            known = u.rjson(home, {})
            if ok == "yes":
                known[t["metric"]] = dict({k: t[k] for k in KEEP if k in t}, saved=time.time())
            else:
                known.pop(t["metric"], None)
            u.wjson(home, known)
        for t in new:
            why = problem(t, nums) if isinstance(t, dict) else "not an object"
            same = next((x for x in ts if not why and x["metric"] == t["metric"]), None)
            if not why and not same and sum(x.get("check", {}).get("ok", True) for x in ts) >= MOST:
                why = "%d targets is the most. Keep those that users feel most" % MOST
            if why:
                refused = True
                print("REFUSED %s: %s" % (t.get("metric") if isinstance(t, dict) else t, why))
                continue
            tid = same["id"] if same else "T%d" % (max([int(x["id"][1:]) for x in ts] or [0]) + 1)
            row = fill(dict({k: t[k] for k in KEEP if k in t}, id=tid), nums[t["metric"]])
            if a.reuse and age(t) <= OLD_DAYS:
                row["check"] = {"ok": True, "why": "accepted on " + time.strftime("%Y-%m-%d", time.localtime(t["saved"]))}
            ts = [x for x in ts if x is not same] + [row]
        u.wjson(path, ts)
    show(ts)
    sys.exit(1 if refused else 0)


def register(add):
    add("target", cmd_target, ("--ready", {"action": "store_true", "help": "is everyone done? Then list the numbers to choose from"}), ("--show", {"action": "store_true"}),
        ("--check", {"nargs": 2, "metavar": ("ID", "yes|no"), "help": "the main agent's answer"}), ("--why", {}),
        ("--known", {"action": "store_true", "help": "targets accepted in earlier runs"}), ("--reuse", {"metavar": "METRIC", "help": "use an earlier target again"}))
