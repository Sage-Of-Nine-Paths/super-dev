"""Checks `ut fix` and `ut learn`: a wrong fix, a cheating fix and a fix nobody could prove must all be refused. Run: python3 tests/fixtest.py"""
import json, os, re, shutil, socket, subprocess, sys, tempfile, time, urllib.request

os.environ.setdefault("UT_TELEMETRY", "off")

for k in ("UT_ROOT", "UT_RUN", "UT_RAW", "UT_URL"):  # this test may itself run inside `ut gate`
    os.environ.pop(k, None)

UT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "ut.py")
home = os.path.realpath(tempfile.mkdtemp(prefix="ut-fix-"))
apps = {}


def ut(*a, code=0, data=None, has=""):
    p = subprocess.run([sys.executable, UT, *map(str, a)], cwd=home, input=data, capture_output=True, text=True)
    out = p.stdout + p.stderr
    assert p.returncode == code and has in out, "%s\nwanted exit %s with %r, got %s\n%s" % (a, code, has, p.returncode, out)
    return out


def write(name, text, at=home):
    os.makedirs(os.path.dirname(os.path.join(at, name)), exist_ok=True)
    with open(os.path.join(at, name), "w") as f:
        f.write(text)


def git(*a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", *a], cwd=home, check=True, capture_output=True, text=True).stdout


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def app(at, p):
    """(Re)start the shop from a folder."""
    stop(p)
    apps[p] = subprocess.Popen([sys.executable, "app.py", str(p)], cwd=at, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:
            return urllib.request.urlopen("http://localhost:%d/" % p, timeout=1).read()
        except OSError:
            time.sleep(0.05)
    raise AssertionError("the app did not start")


def stop(p):
    if p in apps:
        apps.pop(p).kill()


OLD, NEW = port(), port()
CORE = 'def show(n):\n    """How many seats are left, for the page."""\n    return "Left: %d" % (n - 1)\n'
write("core.py", CORE)
write("app.py", """import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import core
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = (core.show(5) if self.path == "/left" else "Shop").encode()
        self.send_response(200); self.send_header("content-length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
""")
old_test = 'import core\nassert core.show(1).startswith("Left"), "label"\n'
write("test_old.py", old_test)
git("init", "-q"), git("add", "."), git("commit", "-qm", "x")
write("orders.txt", "real order\n")
write(".ultimate-testing/checks/home.sh", 'curl -sf "${UT_URL:-http://localhost:%d}/left" | grep -q Left\n' % OLD)
write(".ultimate-testing/checks/left.sh", 'out=$(curl -sf "${UT_URL:-http://localhost:%d}/left") || exit 2\necho "$out"\n[ "$out" = "Left: 4" ]\n' % OLD)
write(".ultimate-testing/flows.json", json.dumps({"flows": [{"id": "home", "name": "See the seats", "priority": "P0", "files": ["app.py"], "check": "sh .ultimate-testing/checks/home.sh"}]}))
ut("init", "--feature", "seats", "--goal", "The page shows the seats that are left")
app(home, OLD)
try:
    out = ut("finding", data=json.dumps({"expert": "flows", "title": "One seat too few", "kind": "bug", "severity": "high", "file": "core.py", "line": 3, "quote": open(home + "/core.py").read().split("\n")[2],
                                        "claim": "The page shows 4 seats when 5 are left.", "evidence": ["ran it"], "fix": "Do not subtract one."}))
    bug = out.split()[0]
    ut("fix", "start", bug, code=2, has="not proven")
    ut("verdict", bug, "verified", "--proof", "ran it")
    ut("fix", "start", bug, code=2, has="its cause is not written")
    ut("verdict", bug, "verified", "--proof", "ran it", "--cause", "show() subtracts one from the count", "--expected", "Left: 5")
    ut("fix", "start", bug, code=2, has="no replay shows it")
    ut("replay", bug, "--shows", "sh .ultimate-testing/checks/left.sh")
    assert "ready to fix" in ut("fix", "list")
    copy = re.search(r"copy: (.+)", ut("fix", "start", bug, "--by", "fixer")).group(1)
    url = "http://localhost:%d" % NEW
    full = ("--url", url, "--test", "%s test_new.py" % sys.executable, "--suite", "%s test_old.py" % sys.executable)

    # nothing changed, no address, the wrong app
    ut("fix", "check", bug, *full, code=2, has="nothing was changed")
    write("core.py", CORE.replace("n - 1", "n - 1 + 0"), copy)
    write("test_new.py", 'import core\nassert core.show(5) == "Left: 5", core.show(5)\n', copy)
    ut("fix", "check", bug, code=2, has="ut serve --name fix-")
    ut("fix", "check", bug, "--url", "http://localhost:%d" % OLD, code=2, has="does not run from the copy")
    # a change that fixes nothing
    app(copy, NEW)
    out = ut("fix", "check", bug, *full, code=1, has="still shows on the new code")
    assert "the new test does not pass" in out and "Try 1 of 2" in out
    # the bug is gone, but the replay cannot be trusted: the old app is off
    write("core.py", CORE.replace("n - 1", "n"), copy)
    app(copy, NEW), stop(OLD)
    ut("fix", "check", bug, *full, code=3, has="does not show on the old code now either")
    app(home, OLD)
    # a test that passes on the old code as well
    write("test_new.py", "import core\nassert core.show(5)\n", copy)
    ut("fix", "check", bug, *full, code=1, has="passes on the old code too")
    ut("fix", "check", bug, *full, code=2, has="2 tries failed, so stop here")
    ut("fix", "start", bug, code=2, has="already in a fix")
    state = os.path.join(home, ".ultimate-testing", "runs", open(os.path.join(home, ".ultimate-testing", "current")).read().strip(), "fix.json")
    rec = json.load(open(state))
    rec[bug]["state"] = "undone"
    json.dump(rec, open(state, "w"))
    ut("fix", "start", bug, code=2, has="After their yes")
    copy = re.search(r"copy: (.+)", ut("fix", "start", bug, "--by", "fixer", "--again", "yes, try once more")).group(1)
    assert "n - 1" in open(os.path.join(copy, "core.py")).read(), "a new start begins from the user's code"
    # cheating: an old check is weakened, a warning is silenced
    write("core.py", CORE.replace("n - 1", "n").replace("% (n)", "% (n)  # noqa"), copy)
    write("test_new.py", 'import core\nassert core.show(5) == "Left: 5", core.show(5)\n', copy)
    write("test_old.py", "import core\n", copy)
    app(copy, NEW)
    out = ut("fix", "check", bug, *full, code=1, has="a line in an old test was changed")
    assert "a warning is silenced" in out
    # a fix that breaks a main flow and the project's test
    git("-C", copy, "checkout", "HEAD", "--", "test_old.py")
    write("core.py", CORE.replace("Left: %d", "%d").replace("n - 1", "n"), copy)
    app(copy, NEW)
    rec = json.load(open(state))
    rec[bug]["tries"] = 0
    json.dump(rec, open(state, "w"))
    out = ut("fix", "check", bug, *full, code=1, has="FAIL         flow home")
    assert "FAIL         the project's tests" in out
    # the fix breaks the main flow, and the old app is off: that is no excuse for it
    stop(OLD)
    ut("fix", "check", bug, *full[:2], "--no-test", "x", "--no-suite", "x", code=3, has="no app answers on")
    app(home, OLD)
    # other ways to weaken an old test, or a new test that only misses a name
    write("core.py", CORE.replace("n - 1", "n") + "def helper():\n    return 1\n", copy)
    app(copy, NEW)
    for text, word in (("import sys\nsys.exit(0)\n" + old_test, "may now end early"), (old_test.replace('"Left"', '"L"'), "a line in an old test"), ("import unittest\nraise unittest.SkipTest\n" + old_test, "a test is skipped")):
        write("test_old.py", text, copy)
        rec = json.load(open(state))
        rec[bug]["tries"] = 0
        json.dump(rec, open(state, "w"))
        ut("fix", "check", bug, *full, code=1, has=word)
    write("test_old.py", old_test, copy)
    rec[bug]["tries"] = 0
    json.dump(rec, open(state, "w"))
    write("test_new.py", 'from core import helper\nassert helper() == 1\n', copy)
    ut("fix", "check", bug, *full, code=3, has="only because a name is missing")
    write("test_new.py", 'import core\nassert core.show(5) == "Left: 5", core.show(5)\n', copy)
    # a reviewer says no: the same change cannot be checked again and shown to somebody else
    ut("fix", "check", bug, *full, has="The scripts agree")
    ut("fix", "review", bug, "--by", "reader", "--says", "no", "--why", "helper is not needed")
    ut("fix", "check", bug, *full, code=2, has="said no to exactly this change")
    # the real fix. The app in the copy also wrote an order into its data file
    write("core.py", CORE.replace("n - 1", "n"), copy)
    write("orders.txt", "real order\nTEST ORDER\n", copy)
    app(copy, NEW)
    out = ut("fix", "check", bug, *full, has="left out, since the app writes them: orders.txt")
    assert "still shows on the old" in out and "fails on the old code and passes on the new" in out and "retest shared" in out, out
    ut("fix", "apply", bug, code=2, has="still needs a review")
    ut("fix", "review", bug, "--by", "fixer", "--says", "yes", "--why", "x", "--ran", "x", code=2, has="wrote the fix")
    ut("fix", "review", bug, "--by", "reader", "--says", "yes", "--why", "x", code=2, has="needs --ran")
    ut("exec", "--name", "elsewhere", "--", "true")
    ut("fix", "review", bug, "--by", "reader", "--says", "yes", "--why", "x", "--ran", "elsewhere", code=2, has="needs --ran")
    ut("exec", "--name", "odd-seats", "--cwd", copy, "--", sys.executable, "-c", "import core; assert core.show(0) == 'Left: 0'")
    ut("fix", "review", bug, "--by", "reader", "--says", "yes", "--why", "tried zero seats", "--ran", "odd-seats")
    write("core.py", CORE.replace("n - 1", "n + 0"), copy)
    ut("fix", "apply", bug, code=2, has="changed after the check")
    write("core.py", CORE.replace("n - 1", "n"), copy)
    ut("fix", "apply", bug, has="not committed")
    assert "% (n)" in open(os.path.join(home, "core.py")).read() and not os.path.exists(copy) and "test_new.py" in git("status", "--short")
    ut("finish", code=2, has="not proven there")
    assert open(os.path.join(home, "orders.txt")).read() == "real order\n", "what the app wrote in the copy stays there"
    # the copy is gone, but its app still answers. It is not the user's code
    ut("fix", "final", code=2, has="give --url")
    ut("fix", "final", "--url", url, code=2, has="does not run from your folder")
    # the user's app still runs the old code, then it is restarted
    done = ("--url", "http://localhost:%d" % OLD, "--suite", "%s test_old.py" % sys.executable)
    ut("fix", "final", *done, code=1, has="Was the app restarted?")
    app(home, OLD)
    ut("fix", "final", *done, code=3, has="was not compared")
    ut("fix", "final", *done, "--no-compare", "one text on the page", has="FIXED and proven")

    # lessons
    card = {"bug": bug, "how": "The page asks the server how many seats are left.", "question": "What if one is taken away twice?", "why": "Counts from zero and from one get mixed.",
            "usual": "Teams test the edges.", "source": "https://docs.python.org/3/tutorial/", "ours": "We show the count as it is stored.",
            "quiz": {"ask": "range(5) ends at?", "options": ["4", "5"], "right": 0, "because": "The end is left out."}}
    assert bug in ut("learn")
    ut("learn", "--add", data=json.dumps(dict(card, why="word " * 200)), code=1, has="nobody reads it")
    ut("learn", "--add", data=json.dumps(dict(card, source="http://x")), code=1, has="https address")
    ut("learn", "--add", "--by", "teacher", data=json.dumps(card), has="Another agent checks it")
    page = lambda: (ut("dashboard"), json.loads(open(os.path.join(os.path.dirname(state), "dashboard", "data.js")).read()[len("window.UT="):].rstrip(";\n")))[1]
    assert page()["learn"] == [], "nobody checked it yet"
    ut("learn", "--check", bug, "yes", "--by", "teacher", "--why", "x", code=2, has="wrote this card")
    ut("learn", "--check", bug, "yes", "--by", "reader", "--why", "read core.py and opened the page")
    u = page()
    c, b = u["learn"][0], u["bugs"][0]
    assert c["fixed"] and any("n - 1" in l["text"] and l["hit"] for l in c["code"]), "the lesson shows the code as it was"
    assert any(l.startswith("-") and "n - 1" in l for l in c["patch"]) and any(l.startswith("+") for l in c["patch"]), c["patch"]
    assert b["state"] == "fixed" and b["replay"]["seen"] == 2 and not any(x.get("bug") == bug for x in u["actions"])
    ut("covered", code=0)
    ut("finish", "--force")
    report = open(os.path.join(os.path.dirname(state), "REPORT.md")).read()
    assert "1 of them fixed" in report and "**Fixed** in your code" in report
    assert '"status": "fixed"' in open(os.path.join(home, ".ultimate-testing", "memory", "bugs.jsonl")).read() if os.path.exists(os.path.join(home, ".ultimate-testing", "memory", "bugs.jsonl")) else True
    ut("fix", "undo", bug, has="took")
    assert "n - 1" in open(os.path.join(home, "core.py")).read() and git("status", "--short").strip() == "?? orders.txt"
    # the user says "fix it" after the report, which is the usual moment
    app(home, OLD)
    assert bug in ut("learn")
    copy = re.search(r"copy: (.+)", ut("fix", "start", bug, "--by", "fixer", "--again", "yes, fix it")).group(1)
    write("core.py", CORE.replace("n - 1", "n"), copy)
    write("test_new.py", 'import core\nassert core.show(5) == "Left: 5", core.show(5)\n', copy)
    app(copy, NEW)
    ut("fix", "check", bug, *full, has="The scripts agree")
    ut("exec", "--name", "again", "--cwd", copy, "--", sys.executable, "test_new.py")
    ut("fix", "review", bug, "--by", "reader", "--says", "yes", "--why", "ran the test", "--ran", "again")
    ut("fix", "apply", bug)
    app(home, OLD)
    ut("fix", "final", *done, "--no-compare", "one text", has="FIXED and proven")
    ut("finish", "--force")
    assert "1 of them fixed" in open(os.path.join(os.path.dirname(state), "REPORT.md")).read()
    print("fix and learn: ok")
finally:
    for p in list(apps):
        stop(p)
    shutil.rmtree(home, ignore_errors=True)
