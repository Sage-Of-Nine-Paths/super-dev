"""Self-test of ub.py and climb.py. No network, no model. Run: python3 buildtest.py"""
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
tmp = os.path.realpath(tempfile.mkdtemp())
repo, home = tmp + "/home/bob/shop", tmp + "/runs"
ENV = dict(os.environ, UB_HOME=home, GIT_CONFIG_GLOBAL=os.devnull, **{"GIT_%s_%s" % (a, b): "t@t.invalid" for a in ("AUTHOR", "COMMITTER") for b in ("NAME", "EMAIL")})


def sh(c, cwd=repo):
    return subprocess.run(["sh", "-ec", c], cwd=cwd, env=ENV, check=True, capture_output=True, text=True).stdout.strip()


def ub(*a, data=None, code=0, cwd=repo, script="ub.py", **env):
    p = subprocess.run([sys.executable, os.path.join(SCRIPTS, script), *a], cwd=cwd, env=dict(ENV, **env), input=json.dumps(data) if data is not None else None, capture_output=True, text=True)
    assert p.returncode == code, (a, p.returncode, p.stdout, p.stderr)
    return p.stdout + p.stderr


def put(p, s):
    os.makedirs(os.path.dirname(os.path.join(repo, p)) or repo, exist_ok=True)
    with open(os.path.join(repo, p), "w") as f:
        f.write(s)


other = os.path.join(HERE, "..", "..", "ultimate-testing", "scripts", "hide.py")
if os.path.exists(other):
    assert open(other).read() == open(os.path.join(SCRIPTS, "hide.py")).read(), "the two secret filters must stay the same"
    for shared in ("telemetry.py", "prices.json"):
        twin = os.path.join(os.path.dirname(other), shared)
        assert not os.path.exists(twin) or open(twin).read() == open(os.path.join(SCRIPTS, shared)).read(), shared + " must stay the same in both skills"

os.makedirs(repo)
old = "".join("def get_item_%d(item_id):\n    row_data = load_row(item_id)\n    return row_data\n\n" % i for i in range(12))
put("shop.py", old), put("cart.py", "def total_price(cart_items):\n    whole_sum = 0\n    for one_item in cart_items:\n        whole_sum += one_item.unit_price * one_item.item_count\n    return whole_sum\n")
sh("git init -qb main; git add .; git commit -qm one; git checkout -qb coupons")

# folders: outside the repo, one per feature, found by branch
assert "no open feature" in ub("dir", code=2)
d = ub("start", "Add coupons!", "--size", "medium").split("\n")[0]
assert d.startswith(home + "/shop-") and d.endswith("/add-coupons") and sh("git status --porcelain") == ""
assert ub("dir").strip() == d and "exists" in ub("start", "add coupons", "--size", "small", code=2)
sh("git remote add origin https://user:pw123456@host.test/Team/Shop.git")
assert ub("dir").strip() == d, "a remote that comes later does not lose the run"
sh("git remote remove origin")


# the same remote in two forms is one repo, also from another clone
sh("git clone -q %s %s/clone; cd %s/clone; git remote set-url origin https://user:pw123456@host.test/Team/Shop.git" % (repo, tmp, tmp))
two = ub("start", "x1", "--size", "small", cwd=tmp + "/clone").split("\n")[0]
sh("git remote set-url origin git@host.test:team/shop.git", cwd=tmp + "/clone")
assert ub("--run", "x1", "dir", cwd=tmp + "/clone").strip() == two

# started on the main branch, and other alphabets
sh("git checkout -q main; git remote remove origin", cwd=tmp + "/clone")
a1, a2 = (ub("start", n, "--size", "small", cwd=tmp + "/clone").split("\n")[0] for n in ("купон", "кошик"))
assert a1 != a2
ub("--run", os.path.basename(a2), "set", "--step", "finished", cwd=tmp + "/clone")
sh("git checkout -qb later", cwd=tmp + "/clone")
assert ub("dir", cwd=tmp + "/clone").strip() == a1
sh("git checkout -qb later2", cwd=tmp + "/clone")
assert "no open feature" in ub("dir", code=2, cwd=tmp + "/clone"), "after that it belongs to its branch"

# personas, decisions, sources
for n in ("database", "frontend", "ponytail"):
    ub("wake", n, "--why", "touches it")
ub("done", "frontend", "nothing"), ub("wake", "frontend", "--why", "touches it")
assert "before: nothing" in ub("resume")
ub("skip", "ml", "--why", "nothing is trained")
assert "needs: why" in ub("note", "database", data={"what": "own table"}, code=2)
assert ub("note", "database", data={"what": "own table", "why": "easy to undo", "refused": ["column on orders"], "note": "password=hunter2pass"}).strip() == "database-1"
ub("note", "database", data=[{"what": "link it", "why": "asked", "replaces": "database-1"}, {"link": "https://example.com/x", "gives": "locks"}])
text = open(d + "/agents/database/decisions.md").read()
assert "replaced by database-2" in text and "hunter2pass" not in text and "example.com/x" in open(d + "/agents/database/sources.md").read(), text
assert "unknown decision" in ub("note", "database", data={"what": "x", "why": "y", "replaces": "database-9"}, code=2)

# a suggestion goes only to those who use the line, needs proof, and ends after two rounds
with open(d + "/contract.md", "w") as f:
    f.write("| id | what | made by | used by |\n|---|---|---|---|\n| C1 | coupon table | database | api |\n| C2 | POST /coupons {code} | architect | frontend, database |\n| **C3** | state: open | used | database | frontend |\n| C4 | x | api ||\n")
with open(d + "/requirement.md", "w") as f:
    f.write("Out: no coupons\nfor guests today.\n")
put("app/(shop)/[id]/page.tsx", "x\n")

s = {"line": "C2", "claim": "no error for an old code", "evidence": "I feel it", "change": "add 410", "cost": "blank page"}
assert "FILE:LINE" in ub("suggest", "frontend", data=s, code=2)
assert "FILE:LINE" in ub("suggest", "frontend", data=dict(s, evidence="shop.py:9999"), code=2)
assert "not in contract" in ub("suggest", "frontend", data=dict(s, evidence="shop.py:2", line="C9"), code=2)
assert "S1 sent to: database" in ub("suggest", "frontend", data=dict(s, evidence="see shop.py:2"))
assert "sent to: lead" in ub("suggest", "ponytail", data=dict(s, evidence="ran: pytest, one failed test", line=""))
for n, (say, who) in enumerate((({"line": "C3", "evidence": "app/(shop)/[id]/page.tsx:1"}, "frontend"), ({"line": "C4", "evidence": "(requirement.md:2)"}, "lead"), ({"line": "", "to": "frontend", "evidence": 'requirement: "no coupons for guests"'}, "frontend")), 3):
    assert "S%d sent to: %s\n" % (n, who) == ub("suggest", "database", data=dict(s, **say))
    ub("rule", "S%d" % n, "refused", "--why", "x", "--by", "user")
assert "FILE:LINE" in ub("suggest", "database", data=dict(s, evidence='requirement: "coupons for everybody"'), code=2)
box = ub("inbox", "database")
assert "S1 C2 (POST /coupons {code})" in box and "frontend" not in box and "0 to answer" in ub("inbox", "ponytail")
assert "not answered yet" in ub("rule", "S1", "refused", "--why", "w", code=2)
ub("answer", "S1", "refuse", "--name", "database", "--why", "the row is kept")
assert "nothing to answer" in ub("answer", "S1", "accept", "--name", "database", "--why", "x", code=2)
ub("again", "S1", "--new", "the page shows nothing")
assert "already said: refuse" in ub("inbox", "database")
ub("answer", "S1", "adapt", "--name", "database", "--why", "return a reason")
assert "two rounds are over" in ub("again", "S1", "--new", "x", code=2) and "needs a ruling" in ub("board", "--open")
ub("rule", "S1", "adapted", "--why", "smallest"), ub("rule", "S2", "refused", "--why", "later", "--by", "user")
assert "0 without a ruling" in ub("board")

# copies for builders, and the run is found from inside one
copy = ub("copy", "api").strip()
assert copy.startswith(d) and ub("dir", cwd=copy).strip() == d
with open(copy + "/new.txt", "w") as f:
    f.write("x")
assert "not committed" in ub("copy", "api", "--remove", code=2)
ub("copy", "api", "--remove", "--force"), ub("copy", "api"), ub("copy", "api", "--remove")
old_state = ub("copy", "before", "--at", "base").strip()
assert not os.path.exists(copy) and "ub/" not in sh("git branch") and os.path.exists(old_state + "/shop.py")
ub("copy", "before", "--remove")

# after the build: unfinished, used once, copied, other style
put("coupon.py", "def apply_coupon(cart_items):\n    # TODO: check the date\n    maxValue = 3\n    return maxValue\n\n\ndef never_called_here(cart_items):\n    cart_items.sortInPlace()\n    clearTimeout(cart_items)\n    if clearTimers(cart_items):\n        pass\n    whole_sum = 0\n    for one_item in cart_items:\n        whole_sum += one_item.unit_price * one_item.item_count\n    return whole_sum\n")
put("shop.py", old + "from coupon import apply_coupon\n")
put("form.html", '<input placeholder="Email">\n')
sh("git config diff.noprefix true")
out = ub("leads")
assert "UNFINISHED: 1\n" in out, out
assert "coupon.py:2" in out and "coupon.py:7  never_called_here" in out and "apply_coupon\n" not in out and "same 4 lines as cart.py:2" in out and "sortInPlace\n" not in out and "clearTime" not in out and "maxValue is camelCase" in out, out

# steps and resume
ub("done", "database", "answered"), ub("set", "--step", "check")
assert "no result after the build from: database, frontend, ponytail" in ub("set", "--step", "tidy", code=2)
ub("done", "database,frontend", "answered", "--after")
ub("done", "ponytail", "not-run", "--after"), ub("set", "--step", "tidy")
sh("git add .; git commit -qm mine; git checkout -q main; echo '#' >> shop.py; git commit -qam theirs; git checkout -q coupons")
out = ub("resume")
assert "mine" in out and "main moved" in out and "shop.py" in out and "after: not-run" in out and "plan.md              missing" in out, out
ub("set", "--step", "finished", CLAUDE_CODE_SESSION_ID="")
assert "add-coupons is finished" in ub("dir", code=2) and ub("--run", "add coupons", "dir").strip() == d

# a folder that is no git repo
os.makedirs(tmp + "/plain"), os.makedirs(tmp + "/new")
sh("git init -qb main; echo mine > notes.py", cwd=tmp + "/new")
ub("start", "first", "--size", "small", cwd=tmp + "/new")
sh("echo 'open_the_shop = 1' > app.py; git add app.py; git commit -qm one", cwd=tmp + "/new")
assert "1 added lines in 1 files" in ub("leads", cwd=tmp + "/new"), "a repo without a commit, and a file that was there before"
assert "/plain-" in ub("start", "first", "--size", "small", cwd=tmp + "/plain") and "step: understand" in ub("--run", "first", "resume", cwd=tmp + "/plain")


# packages, against a pretend registry
class Net(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, x):
        self.send_response(200 if x else 404)
        self.end_headers()
        self.wfile.write(json.dumps(x or {}).encode())

    def do_POST(self):
        name = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["package"]["name"]
        self.reply({"vulns": [{"id": "MAL-1"}] if name == "evil" else [], "ok": 1})

    def do_GET(self):
        p = self.path
        name = next((n for n in ("good", "evil", "fresh", "small") if n in p), None)
        when = "2999-01-01T00:00:00Z" if name == "fresh" else "2020-01-01T00:00:00Z"
        if not name:
            return self.reply(None)
        if ":dependencies" in p:
            return self.reply({"nodes": [{}, {}]})
        if "/projects/" in p:
            return self.reply({"starsCount": 40 if name == "small" else 9000})
        if "/versions/" in p:
            return self.reply({"publishedAt": when, "licenses": ["MIT"], "relatedProjects": [{"relationType": "SOURCE_REPO", "projectKey": {"id": "github.com/x/" + name}}]})
        if "/packages/" in p:
            return self.reply({"versions": [{"versionKey": {"version": "1.0.0"}, "publishedAt": "2020-01-01T00:00:00Z"}, {"versionKey": {"version": "2.0.0"}, "publishedAt": when, "isDefault": True}]})
        self.reply({"time": {}, "versions": {"2.0.0": {"scripts": {"postinstall": "x"} if name == "small" else {}}}, "maintainers": [1]})


net = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Net)
threading.Thread(target=net.serve_forever, daemon=True).start()
url = {"UB_NET": "http://127.0.0.1:%d" % net.server_port}
assert "light check passed" in ub("package", "npm", "good", **url) and "brings 1 other" in ub("package", "npm", "good", **url)
assert "STOP" in ub("package", "npm", "invented", code=3, **url) and "MALICIOUS" in ub("package", "npm", "evil", code=3, **url)
assert "or take 1.0.0" in ub("package", "npm", "fresh", **url)
out = ub("package", "npm", "small", **url)
assert "40 stars" in out and "postinstall" in out and "says who decides" in out
assert "UNKNOWN" in ub("package", "npm", "good", code=4, UB_NET="http://127.0.0.1:9")

# telemetry: a pretend session with a lead, an expert, an agent of the expert, and a stranger
def rec(kind, sec, content, mid=None, **usage):
    m = {"content": content, **({"id": mid, "model": "claude-opus-5-6", "usage": usage} if mid else {})}
    return {"type": kind, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t0 + sec)) + ".000Z", "message": m}


def session(path, recs, **meta):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.writelines(json.dumps(x) + "\n" for x in recs)
    if meta:
        with open(path[:-6] + ".meta.json", "w") as f:
            json.dump(meta, f)


conf, T = tmp + "/claude", {"CLAUDE_CONFIG_DIR": tmp + "/claude", "CLAUDE_CODE_SESSION_ID": "sess-12345678"}
sh("git checkout -qb slow"), sys.path.insert(0, SCRIPTS)
out = ub("start", "slow page", "--size", "medium", **T)
d2, mark, t0 = out.split("\n")[0], out.split("\n")[1], int(time.time())
assert mark.startswith("t-")
time.sleep(3)
ub("set", "--step", "build", **T)
ub("measure", "lighthouse performance", "71", "--when", "before", **T), ub("measure", "lighthouse performance", "93", **T)
assert "result" in ub("found", "security", data={"what": "x", "weight": "small", "result": "maybe"}, code=2, **T)
ub("found", "security", data=[{"what": "no limit", "weight": "must fix", "result": "fixed"}, {"what": "odd", "weight": "small", "result": "wrong"}], **T)
use = {"input_tokens": 1000, "output_tokens": 1000, "cache_read_input_tokens": 100000, "cache_creation_input_tokens": 3000, "cache_creation": {"ephemeral_5m_input_tokens": 1000, "ephemeral_1h_input_tokens": 2000}}
call = lambda i, **x: [{"type": "tool_use", "id": i, "name": "Agent", "input": x}]
back = lambda i, text, bad=False: [{"type": "tool_result", "tool_use_id": i, "content": text, "is_error": bad}]
S = conf + "/projects/p/sess-12345678"
session(S + ".jsonl", [rec("assistant", -500, [], "old", **use), rec("user", 0, back("b0", mark)), rec("assistant", 1, call("a1"), "m1", output_tokens=1), rec("assistant", 1, call("a2"), "m1", **use), rec("user", 2, back("a1", "x", True))])
session(S + "/subagents/agent-1.jsonl", [rec("user", 1, "You are the security expert. Read"), rec("assistant", 2, call("a3"), "m2", **use)], toolUseId="a1", description="look")
session(S + "/subagents/agent-2.jsonl", [rec("user", 1, "Search"), rec("assistant", 2, [], "m3", **use)], toolUseId="a3", description="helper")
session(S + "/subagents/agent-3.jsonl", [rec("user", 1, back("z", mark)), rec("assistant", 2, [], "m4", **use)], toolUseId="zz", description="stranger")
out = ub("set", "--step", "finished", **T)
with open(d2 + "/telemetry.json") as f:
    t = json.load(f)
one = (1000 * 4 + 1000 * 5 + 2000 * 8 + 100000 * 0.2 + 1000 * 20) / 1e6
assert [(a["name"], a["role"]) for a in t["agents"]] == [("lead", "lead"), ("look", "security"), ("helper", "")] and t["agents_started"] == 2, t["agents"]
assert abs(t["cost_usd"] - 3 * one) < 1e-4 and t["tokens"]["output"] == 3000 and t["agents"][0]["model_calls"] == 1 and t["agents"][0]["failed_tools"] == 1, t
assert t["experts"]["security"] == {"findings": 2, "findings_fixed": 1, "findings_wrong": 1} and t["measures"]["lighthouse performance"] == {"unit": "", "before": 71.0, "after": 93.0}
assert set(t["phases"]) == {"understand", "build"} and t["phases"]["understand"]["seconds"] >= 2 and t["commands"]["failed"] == 1 and not t["missing"], t
assert "slow page" in out and "slow page" in ub("stats", "--all") and "Add coupons!" in ub("stats", "--all")
assert "no session record" in ub("--run", "add coupons", "stats")

# climb: a better prompt wins, the same one does not, sealed cases work once, locked files stay
os.makedirs(tmp + "/c")
with open(tmp + "/c/cases.jsonl", "w") as f:
    f.writelines(json.dumps({"input": i, "expected": "even" if i % 2 == 0 else "odd"}) + "\n" for i in range(60))
with open(tmp + "/c/app.py", "w") as f:
    f.write("import json,os,sys\ni=json.load(sys.stdin)['input'];g=open(os.environ['PROMPT_FILE']).read()\nprint(json.dumps({'output':('even' if i%2==0 else 'odd') if 'good' in g else 'even','tokens':5}))\n")
for n, x in (("a", "bad"), ("b", "good")):
    with open(tmp + "/c/" + n, "w") as f:
        f.write(x)
climb = lambda *a, code=0: ub(*a, code=code, cwd=tmp + "/c", script="climb.py")
out = climb("init", "k", "--cases", "cases.jsonl", "--run", "%s %s/c/app.py" % (sys.executable, tmp), "--runs", "1", "--lock", "app.py", "--cap", "215")
assert "train 15, dev 20, sealed 25" in out, out
assert "KEEP" in climb("compare", "k", "a", "b", "--on", "dev", "--parallel", "8")
out = climb("compare", "k", "a", "a", "--on", "dev", "--parallel", "8")
assert "REJECT" in out and "F1" in out and "tokens 5 each" in out, out
climb("compare", "k", "a", "b", "--on", "train", "--parallel", "8")
assert "kept for the final test" in climb("compare", "k", "a", "b", "--on", "dev", code=0) + climb("compare", "k", "a", "b", "--on", "dev", code=4)
out = climb("compare", "k", "a", "b", "--on", "sealed", "--parallel", "8")
assert "GAIN PROVEN" in out and "used once" in climb("compare", "k", "a", "b", "--on", "sealed", code=3), out
with open(tmp + "/c/obj.jsonl", "w") as f:
    f.writelines(json.dumps({"input": {"b": True, "a": i}, "expected": {"a": i, "b": True}}) + "\n" for i in range(60))
climb("init", "o", "--cases", "obj.jsonl", "--run", "%s -c 'import json,sys;print(json.dumps(json.load(sys.stdin)[\"input\"]))'" % sys.executable, "--runs", "1")
assert "old: score 100.0%" in climb("compare", "o", "a", "b", "--on", "dev", "--parallel", "8"), "objects are compared by value"
climb("init", "r", "--cases", "cases.jsonl", "--run", "%s app.py" % sys.executable, "--runs", "1")
for _ in range(2):
    assert "absolute paths" in climb("compare", "r", "a", "b", "--on", "sealed", code=5), "a failed start does not use up the sealed cases"
with open(tmp + "/c/app.py", "a") as f:
    f.write("#\n")
assert "changed since the start" in climb("compare", "k", "a", "b", "--on", "train", code=3)
print("ok")
