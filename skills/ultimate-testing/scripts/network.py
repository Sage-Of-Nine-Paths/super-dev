"""One flow on slow 4G, slow 3G, a lost connection and an unstable line. See references/experts/network.md."""
import fcntl, os, re, shutil, sys, uuid

import ut as u

NAMES = {"slow-4g": "Slow 4G", "slow-3g": "Slow 3G", "cut": "Connection lost in the middle", "offline": "Offline, then back", "unstable": "Unstable, losing data"}
SLOW = ["slow-4g", "slow-3g"]
# What each kind of feature needs: the tests, and what goes wrong without them. The two slow lines are for all.
KINDS = {"payment": (["cut", "offline", "unstable"], "Money moves. A lost answer can charge twice."),
         "form": (["cut", "offline"], "The user typed something that must not be lost or saved twice."),
         "upload": (["cut", "offline", "unstable"], "Big files take long, so the line often breaks before the end."),
         "live": (["offline", "unstable"], "Messages must arrive once and in order after a break."),
         "media": (["offline", "unstable"], "Playback must go on when the line drops for a moment."),
         "search": (["unstable"], "Answers can arrive in the wrong order."),
         "read": ([], "The page only shows things, so speed is what counts.")}
WORD = {"good": "fine", "warn": "weak", "bad": "BROKEN", "none": "not tested"}
BACK = {"itself": "came back by itself", "again": "worked when tried again", "reload": "worked after loading the page again", "no": "never worked again"}


def sec(ms):
    return "-" if ms is None else "%d ms" % ms if ms < 1000 else "%.1f s" % (ms / 1000)


def show(r):
    """The result as text, for the agent and for REPORT.md."""
    o = ["%s (%s). %s" % (r["name"], r["kind"], r["why"])]
    if r["request"]:
        o.append("The step that matters: %s, %s" % (r["step"], r["request"]))
    slow = [c for c in r["cases"] if c.get("rows")]
    if slow:
        o += ["", "| Step | Normal | %s |" % " | ".join(NAMES[c["case"]] for c in slow), "|---" * (len(slow) + 2) + "|"]
        o += ["| %s | %s |" % (x["name"], " | ".join(sec(rs[x["i"]]["ms"]) if x["i"] < len(rs) else "not reached" for rs in [r["normal"]] + [c["rows"] for c in slow])) for x in r["rows"]]
    o.append("")
    for c in r["cases"]:
        said = " Said: %s." % "; ".join('"%s"' % x[:90] for x in c["said"]) if c.get("said") else ""
        back = " It %s." % BACK[c["back"]] if c.get("back") else ""
        o.append("- %s: %s.%s%s%s" % (NAMES[c["case"]], WORD[c["status"]], said, back, "".join(" " + w for w in c["what"])))
    if r["left_out"]:
        o.append("- Left out: %s" % ", ".join(NAMES[c] for c in r["left_out"]))
    return o


def cmd_network(a):
    """Play a flow on slow and broken networks. --kind picks the tests that fit the feature."""
    d = u.run_dir(a)
    flow = u.rjson(a.flow) or u.die("cannot read " + a.flow)
    name = u.slug(a.name or os.path.splitext(os.path.basename(a.flow))[0])
    more, why = KINDS[a.kind]
    cases = a.cases.split(",") if a.cases else SLOW + more
    if set(cases) - set(NAMES):
        u.die("--cases takes: " + ",".join(NAMES))
    if not a.cases and "cut" in cases and not any(s.get("important") for s in flow.get("steps", [])):
        u.die('put "important": true on the step that saves, pays or sends. The connection is broken there')
    out = os.path.join(d, "raw", "network-" + uuid.uuid4().hex[:6])
    os.makedirs(out)
    cmd = ["node", os.path.join(u.HERE, "network.mjs"), os.path.abspath(a.flow), "--cases", ",".join(cases), "--out", out, "--seed", str(a.seed), "--viewport", a.viewport]
    cmd += ["--storage", os.path.abspath(a.storage)] if a.storage else []
    cmd += ["--allow-host", a.allow_host] if a.allow_host else []
    p = u.run_ut([sys.executable, os.path.join(u.HERE, "ut.py"), "--run", os.path.basename(d), "exec", "--name", "network-" + name, "--timeout", "1500", "--"] + cmd, stdout=-1, text=True)
    r = u.rjson(os.path.join(out, "result.json"))
    if not r:
        print(p.stdout[-1500:])
        sys.exit(2)
    r.update(name=name, kind=a.kind, why=why, left_out=[c for c in NAMES if c not in cases], side=u.rjson(os.path.join(d, "side.json"), "now"))
    pics = os.path.join(d, "dashboard", "network", name)  # the pictures stay after cleanup
    os.makedirs(pics, exist_ok=True)
    for c in r["cases"]:
        if c.get("shot") and os.path.exists(os.path.join(out, c["shot"])):
            shutil.copy2(os.path.join(out, c["shot"]), pics)
            c["shot"] = "network/%s/%s" % (name, c["shot"])
        else:
            c.pop("shot", None)
        if c.get("rows") and c["status"] != "none" and c.get("finished") and not r["dev"]:
            u.save_metric(d, "%s-%s.load" % (name, c["case"]), c["rows"][0]["ms"], "ms")
            u.save_metric(d, "%s-%s.whole_flow" % (name, c["case"]), sum(x["ms"] for x in c["rows"]), "ms")
    path = os.path.join(d, "network.json")
    lock = open(path + ".lock", "w")  # two flows can end at the same moment
    fcntl.flock(lock, fcntl.LOCK_EX)
    old = [x for x in u.rjson(path, []) if x["name"] != name]
    was = next((x for x in u.rjson(path, []) if x["name"] == name), None)
    if was and a.cases:  # a second look at some cases keeps the others
        mine = {c["case"]: c for c in r["cases"]}
        r["cases"] = [mine.pop(c["case"], c) for c in was["cases"]] + list(mine.values())
        r["left_out"] = [c for c in NAMES if c not in [x["case"] for x in r["cases"]]]
    u.wjson(path, old + [r])
    lock.close()
    print("\n".join(show(r)))
    if r["dev"]:
        print("\nDevelopment build: the times do not count and were not saved. What broke still counts.")
    if any(c["what"] and c["status"] == "bad" for c in r["cases"]):
        print("\nLook at the pictures in %s, then file what is real with ut finding." % pics)
    mine = [c["status"] for c in r["cases"] if c["case"] in cases]
    sys.exit(1 if "bad" in mine else 3 if "none" in mine else 0)


def column(d):
    """For `ut covered`: each flow that was tried, its state and why."""
    for r in u.rjson(os.path.join(d, "network.json"), []):
        ran = [c for c in r["cases"] if c["status"] != "none"]
        if ran:
            yield u.slug(r["name"]), "failed" if any(c["status"] == "bad" for c in ran) else "measured", ", ".join(NAMES[c["case"]] for c in ran)


def is_mine(metric):
    return bool(re.search(r"-slow-[34]g\.", metric))


def register(add):
    add("network", cmd_network, ("flow", {"help": "the same flow file browser.mjs uses, see references/experts/network.md"}), ("--kind", {"choices": list(KINDS), "required": True, "help": "what the feature does. It picks the tests"}),
        ("--cases", {"help": "only these: " + ",".join(NAMES)}), ("--name", {"help": "the flow's id. Default: the file name"}), ("--seed", {"type": int, "default": 1}),
        ("--viewport", {"default": "1280x800"}), ("--storage", {"help": "Playwright storage file, for pages behind a login"}), ("--allow-host", {"help": "only after the user said yes to this host"}))
