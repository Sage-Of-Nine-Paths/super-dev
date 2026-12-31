#!/usr/bin/env python3
"""Checks bug memory, replays of old bugs, the table, recipes, the secret filter and the CI file. Run: python3 tests/recalltest.py"""
import json, os, re, shutil, subprocess, sys, tempfile, time

os.environ.setdefault("UT_TELEMETRY", "off")

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
UT = os.path.join(SCRIPTS, "ut.py")
sys.path.insert(0, SCRIPTS)
sys.dont_write_bytecode = True
import recall  # noqa: E402

# ---------- the filter hides real secrets, leaves normal text alone, and keeps JSON valid
KEY = "-----BEGIN RSA " + "PRIVATE KEY-----\nMIIabc+/=\nZZZ\n-----END RSA " + "PRIVATE KEY-----"
SECRETS = {"password=hunter22": "hunter22", "Authorization: Bearer abc.def": "abc.def", "authorization: Basic dXNlcjpwYXNz": "dXNl", "postgres://app:s3cr3tpw@db/x": "s3cr3t",
           "redis://:onlypass@localhost:6379": "onlypass", "eyJhbGciOi.eyJzdWIiOi.c2ln": "c2ln", KEY: "MIIabc", "mail jo.do@corp-mail.co.uk now": "jo.do", "/Users/jodo/work/a.js:3": "jodo",
           "/home/jodo/x": "jodo", "C:\\Users\\jodo\\x": "jodo", "Cookie: a=b1; sid=zz9": "zz9", "DB_PASSWORD: 'two words'": "two words", "ghp_" + "a1B2" * 9: "a1B2", "AKIA" + "ABCD1234" * 2: "ABCD",
           "curl -s -u jodo:hunter22 http://localhost:3000/x": "hunter22", "app --password hunter22 --port 3": "hunter22", "app --token=abcdef123456": "abcdef", "mysql -u root -phunter22 shop": "hunter22", ":password => 'hunter22'": "hunter22", "secret => hunter22": "hunter22", '{"pass": "hunter22"}': "hunter22",
           "SECRET_KEY='django-insecure-abc'": "django", "session_id=abcdef123456": "abcdef",
           "passcode = hunter22": "hunter22", "jwt = abc123def456": "abc123", "otp=493021": "493021", '{"pin": "4931"}': "4931", "app --passcode hunter22": "hunter22", "credential=abc123xyz": "abc123", "Authorization: ApiKey 9f8e7d6c5b4a": "9f8e7d"}
for text, bad in SECRETS.items():
    assert bad not in recall.hide(text), (text, recall.hide(text))
    nasty = json.dumps({"a": text, "b": [text + '"\n' + text], "token": 5, "password": None, "n": {"secret": True}})
    assert bad not in recall.hide(nasty) and set(json.loads(recall.hide(nasty))) == {"a", "b", "token", "password", "n"}, recall.hide(nasty)
for text in ("p95 41.2 ms at 50 req/s", "input_tokens: 1840", "http://localhost:3000/cart?x=1", "react@18.2.0 and icon@2x.png", "buyer@example.com", "src/a.js:41", "max_token=1024", "the token expired",
             "bypass=true", "pass: 3 of 4", "session_id: 42", "curl -u jodo http://localhost", "python -u script.py:12", "sort -u a:b", "mysql -u root -p shop", "mysqldump --port 3306 shop", "token => null", "ping = 4", "spin: 40", "pin = 3", "credentials: include", "jwt = decode(x)"):
    assert recall.hide(text) == text, (text, recall.hide(text))

assert [bool(re.fullmatch(recall.LOCAL, h)) for h in ("localhost", "api.shop.test", "a.b.localhost", "localhost.evil.com", "a.test.evil.com")] == [True, True, True, False, False]
refused = lambda why: bool(recall.NO_SCRIPT.search(recall.THE_APP.sub("", why)))
assert not refused("the app does not support offline use") and refused("ut does not support Lua") and refused("Flutter is not supported") and refused("no script for this database")

# the forms people write. P is the secret
P = "hunter2Zq9"
for form in ("curl -u 'bob:P' http://localhost", 'curl --user "bob:P" x', "app --password 'P'", "mysql -u root -p'P' db", "app --auth-token P", "app --client-secret=P", "app --api_key P", "user=bob&pass=P&x=1",
             "DB_PASS=P", "SECRET_KEY_BASE=P", "session=" + "a" * 12 + "P", "curl -b sid=P http://localhost", "curl --cookie 'sid=P' x", "password=ab,P", "password='P'", 'token: "P"', "secret => 'P'",
             "authorization: Bearer P", "Authorization: Basic P", "password=$P", "password=P, user=bob", '{"password": "ab\\"P"}', '{\\"password\\": \\"P\\"}', "{'pwd': 'P'}", "PGPASSWORD=P psql", "sk-live-P123456", "session: '" + "a" * 12 + "P'"):
    said = recall.hide(form.replace("P", P) if "PASS" not in form and "PG" not in form else re.sub(r"(?<==)P", P, form))
    assert P not in said and "hidden" in said, (form, said)
# names for a secret, and plain code. A replay may hold these, and findings quote them
for text in ("password=$TEST_PASSWORD", 'password = os.environ["TEST_PASSWORD"]', 'curl -H "Authorization: Bearer $TOKEN" x', "token=$(curl -s localhost)", "curl -u bob:$TEST_PASSWORD x", "mytool --token $TOKEN",
             "password: process.env.PW", "secret_key: Optional[str] = None", "token => next(token)", 'session_id = request.cookies.get("sid")', "mysql -h 127.0.0.1 -port 3306", "pwd: /repo/src", "PWD=/private/tmp/x",
             "sk-learn-pipeline-version", "credentials: 'include'", "pass=3 fail=0", "app --max-token 1024", "session = Session()", "session = 'db'", 'the password: ", "b'):
    assert recall.hide(text) == text, (text, recall.hide(text))
rnd = __import__("random").Random(3)
for _ in range(3000):  # JSON must stay JSON, whatever the text holds
    word = "".join(rnd.choice(["password", "token", ": ", "=", '"', "'", "\\", ",", " ", "x9", "{", "}", "\n", "--secret ", "curl -u a:", "$A", "=> "]) for _ in range(9))
    kept = json.loads(recall.hide(json.dumps({"a": word, "password": word, "b": [word, 5]})))
    assert set(kept) == {"a", "password", "b"} and kept["b"][1] == 5, word

assert recall.hide_cmd(["app", "--password", "hunter22", "-v"]) == ["app", "--password", "(hidden)", "-v"], "a flag and its secret can be two items"
assert "hunter22" not in str(recall.hide_cmd(["curl", "-u", "jodo:hunter22", "http://localhost"])) and recall.hide_cmd(["node", "a.js", "3000"]) == ["node", "a.js", "3000"]

began = time.monotonic()
recall.hide(KEY.split("\n")[0].join(["\nabc!\n"] * 8000))
assert time.monotonic() - began < 3, "many key headers with no end must not hang the filter"

OLD = {"id": "o", "kind": "bug", "files": ["src/cart.js"], "function": "total", "error": "", "title": "Cart total shows NaN"}
NEW = {"id": "n", "files": ["src/cart.js"], "function": "", "error": ""}
assert recall.twin(dict(NEW, title="Cart button is pale"), {"o": OLD}) == (None, None), "one shared word in the same file is no twin"
assert recall.twin(dict(NEW, title="NaN total in the cart"), {"o": OLD})[1] is OLD
assert recall.stale({"files": ["/nowhere/gone.js"]}) and not recall.stale({"files": ["/nowhere/gone.js", os.path.abspath(__file__)]}), "a note is old only when all its files are gone"
real, recall.tree_now = recall.tree_now, lambda: "same-code"
assert recall.settle({"status": "open", "seen_on": "same-code"}, "gone")["status"] == "unsteady", "a bug that stops showing on unchanged code was not fixed"
assert recall.settle({"status": "open", "seen_on": "older-code"}, "gone")["status"] == "fixed"
recall.tree_now = real
assert recall.error_key("x\nTypeError: Cannot read 'total' of undefined at 0x7f at /a/b.js:12") == recall.error_key("TypeError: Cannot read 'sum' of undefined at 0x11 at /c/b.js:99")


def ut(*a, data=None, code=0, cwd=None, **env):
    e = {k: v for k, v in os.environ.items() if k not in ("UT_ROOT", "UT_RUN", "UT_URL")}
    p = subprocess.run([sys.executable, UT, *a], input=data, capture_output=True, text=True, cwd=cwd or repo, env=dict(e, UT_SHARED=far, **env))
    assert p.returncode == code, (a, p.returncode, p.stdout, p.stderr)
    return p.stdout + p.stderr


def inside(expr):
    """What finish will call, before and after it is wired in."""
    e = dict(os.environ, UT_ROOT=repo, UT_SHARED=far, PYTHONPATH=SCRIPTS)
    e.pop("UT_RUN", None)  # this test may itself run inside the queue
    p = subprocess.run([sys.executable, "-B", "-c", "import json, os, recall, shutil, ut\nu, d = ut, ut.run_dir()\n" + expr], capture_output=True, text=True, cwd=repo, env=e)
    assert p.returncode == 0, p.stderr
    return p.stdout


def bug(title, line=2, **k):
    f = dict({"expert": "flows", "title": title, "kind": "bug", "severity": "high", "file": "src/cart.js", "line": line, "claim": "the sum starts empty", "evidence": ["ran it"]}, **k)
    f["quote"] = open(repo + "/" + f["file"]).read().split("\n")[f["line"] - 1]
    fid = ut("finding", data=json.dumps(f))[:8]
    ut("verdict", fid, "verified", "--proof", "ran it, saw NaN")
    return fid


with tempfile.TemporaryDirectory() as tmp:
    tmp = os.path.realpath(tmp)
    repo, far, other = tmp + "/shopping", tmp + "/shared", tmp + "/other"
    os.makedirs(repo + "/src")
    g = lambda *a, cwd=None: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *a], cwd=cwd or repo, check=True, capture_output=True, text=True).stdout
    write = lambda p, s: (os.makedirs(os.path.dirname(repo + "/" + p), exist_ok=True), open(repo + "/" + p, "w").write(s))
    BAD, GOOD = "export function total(items) {\n  return items[0].price * 1\n}\n", "export function total(items) {\n  return items.length ? items[0].price : 0\n}\n"
    write("src/cart.js", BAD), write("src/pay.js", "export const pay = 1\n"), write("README.md", "x\n")
    g("init", "-q", "-b", "main"), g("add", "-A"), g("commit", "-qm", "init")
    SHOW = "! grep -q length src/cart.js"  # exit 0 while the bug is there

    # ---------- a bug is kept, found again, fixed, and noticed when it returns
    ut("init", "--feature", "cart")
    write(".ultimate-testing/flows.json", json.dumps({"flows": [{"id": "checkout", "name": "Pay", "priority": "P0", "files": ["src/cart.js"], "check": "true"}]}))
    write(".ultimate-testing/checks/seen.sh", SHOW + "\n")
    one = bug("Total shows NaN on empty cart", error="TypeError: Cannot read 'price' of undefined at 12", fix="Check the length first.")
    ut("replay", one, "--shows", "sh .ultimate-testing/checks/seen.sh")
    assert "1 new, 1 in all" in inside("recall.sync(d)") and "0 new, 1 in all" in inside("recall.sync(d)")
    never = ut("finding", data=json.dumps({"expert": "flows", "title": "Pay page is slow with many orders", "kind": "performance", "severity": "low", "file": "src/pay.js", "line": 1, "quote": "export const pay = 1", "claim": "it loops twice", "evidence": ["ran it"]}))[:8]
    ut("replay", never, "--shows", "false", code=1)  # a wrong check: it never shows the bug, and the code has not changed
    assert "NOTE: no replay" in ut("verdict", never, "verified", "--proof", "timed it by hand") and "NOTE" not in ut("verdict", one, "verified", "--proof", "ran it")
    inside("recall.sync(d)")
    out = ut("recall", "--files", "src/pay.js")
    assert never + " OPEN" in out and "FIXED" not in out and "never showed" in out, "a replay that never showed the bug cannot call it fixed: " + out
    ut("remember", "--forget", never)
    assert g("status", "--porcelain") == "", "memory is hidden from git"
    out = ut("recall", "--files", "src/cart.js")
    assert one + " OPEN" in out and "src/cart.js total" in out and "ut regress --id" in out, out
    assert one in ut("recall", "--stack", "TypeError: Cannot read 'x' of undefined\n    at total (%s/src/cart.js:9:3)" % repo) and one in ut("recall", "--symptom", "NaN total")
    assert "nothing in memory fits. 1 entries" in ut("recall", "--symptom", "login page is slow") and "nothing" in ut("recall", "--files", "src/pay.js")
    g("worktree", "add", "-q", other)
    assert one in ut("recall", "--files", "src/cart.js", cwd=other), "another worktree shares the memory"

    ut("init", "--feature", "fix")
    assert "still there, known" in ut("regress", "--now", code=1)
    write("src/cart.js", GOOD)
    assert "gone now, fixed" in ut("regress", "--now")
    os.remove(repo + "/.ultimate-testing/checks/seen.sh")
    assert "still fixed" in ut("regress", "--id", one), "the check file is restored from memory"
    write("src/cart.js", BAD)
    out = ut("regress", "--now", code=1)
    assert "BUG IS BACK" in out and "## Came back (1)" in open(repo + "/.ultimate-testing/BUG-REPORT.md").read(), out
    assert "\n  Fix: " in open(repo + "/.ultimate-testing/BUG-REPORT.md").read(), "the report says what to do"
    write("src/cart.js", GOOD), ut("regress", "--now")

    # the queue runs it too, first among the main flows
    assert "1 old bugs are in the queue" in ut("regress", "--url", "http://localhost:4000") and "Old bug stays fixed" in ut("plan", "--show")
    ut("run")
    ut("regress", "--url", "http://shop.example.com", code=2)

    # an old bug that seems to show only next to other tests: no alarm, and nothing wrong is remembered. The script stands in for data that another test changed
    write(".ultimate-testing/checks/seen.sh", "test \"$UT_QUEUE\" = shared || ! grep -q length src/cart.js\n")
    inside("p = recall.store('bugs', '%s', 'files.json'); s = u.rjson(p); s['checks/seen.sh'] = open(u.HOME + '/checks/seen.sh').read(); u.wjson(p, s)" % one)
    status = lambda: inside("print(recall.memory()['%s']['status'])" % one).strip()
    was = status()
    ut("init", "--feature", "noise"), ut("regress")
    out = ut("run")
    assert was == status() == "fixed" and "pass" in out and "BUG IS BACK" not in out and "failed 0, unsteady 0" in ut("status"), out
    note = inside("import live\nprint(next(t for t in live.view(d) if t['id'].startswith('old-bug'))['note'])")
    assert "disturb each other" in note, "the user can see what happened: " + note
    write("src/cart.js", BAD)
    ut("init", "--feature", "real"), ut("regress"), ut("run", code=1)
    assert status() == "returned", "a bug that is really back is still an alarm"
    write("src/cart.js", GOOD), ut("regress", "--now")
    write(".ultimate-testing/checks/seen.sh", "exit 0\n")
    assert "still fixed" in ut("regress", "--id", one) and open(repo + "/.ultimate-testing/checks/seen.sh").read() == "exit 0\n", "a newer script with the same name is neither run nor lost"
    os.remove(repo + "/.ultimate-testing/checks/seen.sh")
    assert recall.aim('curl localhost:3000/a; "http://localhost:3000/b"', "http://127.0.0.1:4555") == 'curl 127.0.0.1:4555/a; "http://127.0.0.1:4555/b"'

    # same bug in other words is offered, never joined by itself. The same error in the same function is joined.
    two = bug("NaN total when the cart has no items", 1)
    assert "LOOKS LIKE OLD BUG " + one in inside("import recall as r\nprint(r.hint(next(f for f in ut.tally(d) if f['id'] == '%s')))" % two)
    three = bug("Crash on open", error="TypeError: Cannot read 'cost' of undefined at 77")
    four = bug("Pay button is grey", 1, file="src/pay.js")
    assert "LOOKS" not in inside("print(recall.hint(next(f for f in ut.tally(d) if f['id'] == '%s')))" % four)
    ut("replay", four, "--shows", "curl -H 'Authorization: Bearer abcdefgh12' localhost:1/x || true")
    ut("replay", two, "--shows", "nosuchprogram-at-all", code=2)
    out = inside("recall.sync(d)")
    assert "2 new, 3 in all" in out and "BUG IS BACK: " + one in out, out
    ut("remember", "--same", two, one)
    assert "2 bugs" in inside("print(sum(e['kind'] == 'bug' for e in recall.memory().values()), 'bugs')")
    assert "holds a password" in ut("recall", "--files", "src/pay.js"), "a replay with a secret is not kept, and says so"
    raw = "".join(open(os.path.join(p, f)).read() for p, _, fs in os.walk(repo + "/.git/ultimate-testing") for f in fs)
    assert "abcdefgh12" not in raw and tmp not in raw
    assert "COULD NOT RUN" in ut("regress", "--id", four, code=2)

    # lessons, stale notes, wrong notes
    lid = ut("remember", "--lesson", "missing", "--text", "Upload flows need a file bigger than the proxy limit", "--files", "src/pay.js", "--edit", "references/experts/flows.md: test a big upload")[:8]
    ut("remember", "--lesson", "missing", "--text", "Upload flows need a file bigger than the proxy limit", "--files", "src/pay.js")
    assert "seen 2 times" in ut("lessons") and "suggested edit" in ut("lessons")
    os.rename(repo + "/src/pay.js", repo + "/src/moved.js")
    assert "OLD: its files are gone" in ut("recall", "--symptom", "upload proxy limit")
    os.rename(repo + "/src/moved.js", repo + "/src/pay.js")
    assert "NOT SHARED YET" in ut("lessons", "--share", lid) and not os.path.exists(far)
    ut("lessons", "--share", lid, "--yes"), ut("remember", "--forget", lid)
    assert "shared: Upload" in ut("recall", "--symptom", "upload proxy limit")
    leak = ut("remember", "--lesson", "worked", "--text", "Run src/cart.js of shopping with an empty list")[:8]
    assert "names from this project" in ut("lessons", "--share", leak, "--yes", code=2)

    # ---------- found when the skill was run on itself
    a, b = (ut("remember", "--lesson", "worked", "--text", x)[:8] for x in ("Run the seed before the login tests", "Do not run the seed after the login tests"))
    assert a != b, "a lesson that says the opposite is another lesson"
    ut("remember", "--forget", a), ut("remember", "--forget", b)
    write("fresh.js", "1\n")
    tree1 = inside("print(recall.tree_now())")
    write("fresh.js", "2\n")
    tree2 = inside("print(recall.tree_now())")
    g("add", "fresh.js"), g("commit", "-qm", "fresh")
    assert tree1 != tree2 and tree2 == inside("print(recall.tree_now())"), "a new file is a change, a commit alone is not"
    was = inside("os.makedirs(recall.store('bugs', 'zz'), exist_ok=True); u.wjson(recall.store('bugs', 'zz', 'replay.json'), {'shows': 'sh .ultimate-testing/checks/zz.sh'}); "
                 "u.wjson(recall.store('bugs', 'zz', 'files.json'), {'checks/zz.sh': 'exit 0'}); os.makedirs(u.HOME + '/checks', exist_ok=True); open(u.HOME + '/checks/zz.sh', 'w').write('exit 1'); "
                 "print(recall.replay_old(d, {'id': 'zz'}, None)); shutil.rmtree(recall.store('bugs', 'zz')); os.remove(u.HOME + '/checks/zz.sh')")
    assert "'seen'" in was, "it runs the script that was saved with the bug, not the newer one: " + was

    # ---------- the table: blanks stay visible, problems cannot be covered up
    ut("init", "--feature", "table"), ut("gate", "--label", "before"), ut("metric", "checkout.p95", "12", "count")
    write("src/new.js", "1\n")
    t = lambda: json.loads(inside("print(json.dumps(recall.table(d)))"))
    row = lambda n: next(r["cells"] for r in t()["rows"] if r["name"] == n)
    assert row("checkout")["works"]["status"] == "measured" and row("checkout")["speed"]["status"] == "blank" and row("src/new.js")["works"]["status"] == "blank"
    assert row("src/cart.js")["works"] == {"status": "measured", "why": "through checkout"} and "README.md" not in [r["name"] for r in t()["rows"]]
    ut("metric", "checkout.peak", "12", "MB")
    assert row("checkout")["memory"]["status"] == "measured"
    ut("gate", "--label", "after")
    assert row("checkout")["memory"]["status"] == "blank", "a number from before the change does not cover the new code"
    ut("metric", "checkout.peak", "12", "MB")
    assert row("checkout")["memory"]["status"] == "measured"
    ut("covered", "src/none.js", "speed", "na", "--why", "x", code=2), ut("covered", "files", "speed", "measured", code=2)
    calls = inside("import types\nn, real = [], recall.table\nrecall.table = lambda d: n.append(1) or real(d)\nrecall.cmd_covered(types.SimpleNamespace(run=None, rows=None))\nprint('TABLES', len(n))")
    assert "TABLES 1" in calls, "ut covered must build the table once: each build asks git for the changed files"
    assert "STILL EMPTY" in ut("covered", "files,flows", "speed,network,memory,database,screen", "not-run", "--why", "no time", "--because", "time")
    assert "no empty cells" in ut("covered", "files,flows", "works,security,functions", "measured", "--why", "read and ran by hand")
    assert json.loads(inside("print(json.dumps(recall.blanks(d)))")) == [] and "Not measured, no time" in inside("print('\\n'.join(recall.table_md(d)))")
    ut("plan", data=json.dumps([{"id": "load", "name": "Load", "area": "speed", "layer": "isolated", "priority": "P1", "covers": ["checkout"], "cmd": "false"}]))
    ut("run", code=1), ut("metric", "checkout.limit", "50", "count")
    assert row("checkout")["speed"]["status"] == "failed", "a later number does not hide a failed test"
    bug("Empty cart breaks pay", 1)
    assert row("src/cart.js")["works"]["status"] == "failed", "a proven bug beats a hand-made yes"
    ut("init", "--feature", "small", "--mode", "quick"), ut("gate")
    assert json.loads(inside("print(json.dumps(recall.blanks(d)))")) == ["src/new.js: works"], "quick mode asks only whether it works"

    # ---------- a quick look never sounds like a clean bill of health
    top = lambda: open(repo + "/.ultimate-testing/runs/" + open(repo + "/.ultimate-testing/current").read() + "/REPORT.md").read()
    ut("covered", "files", "works", "measured", "--why", "ran it")
    assert "Nobody searched for new bugs" in ut("status")
    out = ut("finish")
    line = top().split("\n")[4]
    assert "Nobody searched for new bugs" in line and line in out and "0 bugs" not in top() and "Not looked at: speed, network, memory, data, security, screen, functions" in line, line
    ut("init", "--feature", "deeper"), ut("gate")
    assert "No expert has finished a search" in ut("status")
    ut("step", "flows-review", "running"), ut("step", "flows-review", "pass")
    five = bug("Pay takes the money twice", 1, severity="critical", flows=["checkout"])
    assert "1 of 1 pass their check, but 1 of them has proven serious bugs" in ut("status"), ut("status")
    ut("covered", "files,flows", "all", "na", "--why", "self test"), ut("finish", "--force")
    assert "but 1 of them has proven serious bugs" in top().split("\n")[4] and "its check passes, but **1 serious bug is** proven in it" in top() and "Nobody searched" not in top(), top()
    ut("remember", "--forget", five)

    # ---------- a recipe is saved only when its test can fail
    tree = ut("worktree", "r").strip()
    open(tree + "/check.sh", "w").write("grep -q length src/cart.js\n")
    r = {"name": "shell grep", "language": "Shell", "tool": "grep", "job": "check a text", "command": "sh check.sh", "version": "sh -c 'echo sh 1'", "read": "exit 0 is a pass", "files": ["check.sh"],
         "break": {"file": "src/cart.js", "old": "length", "new": "size", "why": "planted"}}
    assert "not saved" in ut("recipe", "save", "--cwd", tree, data=json.dumps(dict(r, command="true")), code=2)
    assert "caught the break" in ut("recipe", "save", "--cwd", tree, data=json.dumps(r)) and "grep -q length" in ut("recipe", "show", "shell-grep")
    assert "names from this project: src/cart.js" in ut("recipe", "share", "shell-grep", "--yes", code=2) or "cart.js" in ut("recipe", "share", "shell-grep", "--yes", code=2)
    open(tree + "/check.sh", "w").write('grep -q length "$FILE"\n')
    ut("recipe", "save", "--cwd", tree, data=json.dumps(dict(r, command="FILE=$(ls src/c*) sh check.sh"))), ut("recipe", "share", "shell-grep", "--yes")
    new = tmp + "/fresh"
    os.makedirs(new), g("init", "-q", cwd=new)
    assert "shell-grep" in ut("recipe", "list", cwd=new) and "$FILE" in ut("recipe", "show", "shell-grep", cwd=new) and "nothing" in ut("recall", "--symptom", "NaN total cart", cwd=new)

    # ---------- the choice is remembered, and the CI file tells better from worse
    assert inside("print(recall.save_choice('ci', 'both'), recall.saved_choice('ci'), recall.saved_choice('integration'))").split() == ["yes", "yes", "None"]
    assert "NOT WRITTEN" in ut("ci-file", "--bench", "x") and not os.path.exists(repo + "/.github")
    ut("ci-file", "--setup", "true", "--bench", "sh bench.sh", "--write")
    made = open(repo + "/.github/workflows/before-after.yml").read()
    assert 'BENCH: "sh bench.sh"' in made and "pull_request_target" not in made and "secrets." not in made
    code = re.sub(r"^ {10}", "", made.split("<<'PY'\n")[1].split("          PY")[0], flags=re.M)
    for side, n in (("base", 4), ("head", 9)):
        os.makedirs(tmp + "/ci/" + side)
        open(tmp + "/ci/%s/bench.sh" % side, "w").write("echo cart.reads %d count\necho cart.p95 5 ms\n" % n)

    def ci(a, b, **env):
        p = subprocess.run([sys.executable, "-c", code, tmp + "/ci/" + a, tmp + "/ci/" + b], capture_output=True, text=True, env=dict(os.environ, SETUP="true", BENCH="sh bench.sh", ROUNDS="3", **env))
        return p.returncode, p.stdout
    os.environ.pop("GITHUB_STEP_SUMMARY", None)
    assert ci("base", "head", BLOCK="no")[0] == 0 and "higher every time" in ci("base", "head", BLOCK="no")[1] and ci("base", "head", BLOCK="yes")[0] == 1
    assert ci("base", "base", BLOCK="yes")[0] == 0 and "| same |" in ci("base", "base", BLOCK="no")[1]
    os.remove(tmp + "/ci/head/bench.sh")
    assert ci("base", "head", BLOCK="no")[0] == 1 and "could not run" in ci("base", "head", BLOCK="no")[1]
    shutil.rmtree(repo + "/.ultimate-testing")
    assert one in ut("recall", "--files", "src/cart.js"), "deleting the state folder keeps the memory"
print("ok")
