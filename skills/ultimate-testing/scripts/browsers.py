"""The same flow in Firefox and in WebKit, the engine of Safari. Only in the browsers the user chose. Chromium is always the reference."""
import os

import ut as u

NAME = {"chromium": "Chromium", "firefox": "Firefox", "webkit": "WebKit (Safari's engine)"}


def chosen(d):
    return u.rjson(os.path.join(d, "run.json"), {}).get("browsers") or []


def allowed(d, name):
    if name not in chosen(d):
        u.die("the user did not choose %s for this run, so only Chromium is tested. Ask first, then: ut browsers --choose %s" % (NAME.get(name, name), name))


def cmd_browsers(a):
    """Play a flow in the browsers the user chose, and show what differs from Chromium."""
    d = u.run_dir(a)
    path = os.path.join(d, "run.json")
    if a.choose:
        u.wjson(path, dict(u.rjson(path), browsers=[] if "none" in a.choose else sorted(set(a.choose))))
    mine = chosen(d)
    if not a.flow:
        print("browsers: " + ", ".join(NAME[b] for b in ["chromium"] + mine))
        if not mine and not a.choose:
            print("Chromium is the default. To add Firefox or Safari's engine, ask the user, then: ut browsers --choose firefox webkit")
        return
    if not mine:
        u.die("the user chose no other browser, so Chromium is the only one. `ut exec -- node browser.mjs` covers it. To add one, ask the user, then: ut browsers --choose firefox webkit")
    if a.fetch and u.free_gb() < u.MIN_FREE_GB:
        u.die("under %d GB free, so nothing is downloaded" % u.MIN_FREE_GB)
    flow = u.rjson(a.flow) or u.die("cannot read " + a.flow)
    name = u.slug(a.name or os.path.splitext(os.path.basename(a.flow))[0])
    out = os.path.join(d, "dashboard", "browsers", name)
    os.makedirs(out, exist_ok=True)
    cmd = ["node", os.path.join(u.HERE, "browsers.mjs"), os.path.abspath(a.flow), "--out", out, "--with", ",".join(mine)]
    cmd += (["--phone"] if a.phone else []) + (["--url", a.url] if a.url else []) + (["--reset", a.reset] if a.reset else []) + (["--fetch"] if a.fetch else [])
    result = os.path.join(out, "result.json")
    if os.path.exists(result):
        os.remove(result)
    code = u.run_ut(cmd, cwd=u.ROOT, env=u.base_env(d)).returncode
    if code == 4:
        raise SystemExit(4)
    r = u.rjson(result) or u.die("the browsers could not be started, so nothing is known about them")
    rows = [x for x in u.rjson(os.path.join(d, "browsers.json"), []) if x["name"] != name]
    u.wjson(os.path.join(d, "browsers.json"), rows + [dict(r, name=name, phone=a.phone, flow=flow.get("url"))])
    raise SystemExit(code)


def view(d):
    """For the dashboard: one row for each flow and browser."""
    return [{"name": r["name"], "phone": r["phone"], "browser": b["browser"], "title": NAME[b["browser"]], "status": b["status"], "what": b["what"],
             "shot": "browsers/%s/%s.png" % (r["name"], b["browser"])} for r in u.rjson(os.path.join(d, "browsers.json"), []) for b in r["browsers"]]


def register(add):
    add("browsers", cmd_browsers, ("flow", {"nargs": "?", "help": "the same flow file as browser.mjs"}),
        ("--choose", {"nargs": "+", "choices": ["firefox", "webkit", "none"], "help": "what the user picked"}), ("--phone", {"action": "store_true"}),
        ("--fetch", {"action": "store_true", "help": "download a missing browser, about 300 MB each. Only after the user said yes"}), ("--url", {}), ("--name", {}), ("--reset", {"help": "command that restores the data before each browser"}))
