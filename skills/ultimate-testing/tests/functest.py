#!/usr/bin/env python3
"""Checks `ut function`, `ut same`, `ut track` and the debuggers on planted faults and healthy code. Run: python3 tests/functest.py"""
import concurrent.futures, json, os, re, shutil, subprocess, sys, tempfile, time, urllib.request

os.environ.setdefault("UT_TELEMETRY", "off")

HERE = os.path.dirname(os.path.abspath(__file__))
UT = os.path.join(HERE, "..", "scripts", "ut.py")
PY = '''import random, re, time
KEEP = []
def unique(items, flip=False):
    seen = list(dict.fromkeys(items))
    return seen[::-1] if flip else seen
def add(items):
    return sum(items)
def leaky(n):
    KEEP.append("x" * 200 + str(n))
def blowup(s):
    return bool(re.match("^(a+)+$", s))
def first(items):
    return items[0]
def lucky(n):
    return n + random.random()
class Cart:
    def __init__(self, xs):
        self.xs = xs
    def total(self, tax):
        return sum(x * tax for x in self.xs)
'''
JS = '''const keep = [];
export function unique(items, flip = false) {
  const seen = [...new Set(items)];
  return flip ? seen.reverse() : seen;
}
export function leaky(n) { keep.push('x'.repeat(200) + n); }
export function first(items) { return items[0] * 2; }
'''


def ut(*a, code=0):
    env = {k: v for k, v in os.environ.items() if k not in ("UT_ROOT", "UT_RUN")}
    p = subprocess.run([sys.executable, UT, *a], capture_output=True, text=True, cwd=repo, env=env, stdin=subprocess.DEVNULL)
    assert p.returncode == code, (a, p.returncode, p.stdout, p.stderr)
    return p.stdout + p.stderr


def write(name, text):
    os.makedirs(os.path.dirname(os.path.join(repo, name)), exist_ok=True)
    with open(os.path.join(repo, name), "w") as f:
        f.write(text)


with tempfile.TemporaryDirectory() as repo:
    repo = os.path.realpath(repo)
    g = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *a], cwd=repo, check=True, capture_output=True, text=True).stdout
    g("init", "-q")
    write("app/__init__.py", ""), write("app/a.py", PY), write("a.mjs", JS)
    g("add", "-A"), g("commit", "-qm", "good")
    ut("init", "--feature", "functions")
    state = repo + "/.ultimate-testing/"
    write(".ultimate-testing/list.py", "def make(n):\n    return [list(range(n))]\ndef inputs(st):\n    return st.tuples(st.lists(st.integers(0, 3)), st.booleans())\n")
    write(".ultimate-testing/n.py", "def make(n, i):\n    return [i]\n")
    write(".ultimate-testing/s.py", "def make(n):\n    return ['a' * n + '!']\n")
    write(".ultimate-testing/cart.py", "def make(n):\n    return [list(range(n)), 2]\ndef prepare(args, module):\n    return [module.Cart(args[0]), args[1]]\n")
    write(".ultimate-testing/list.mjs", "export const make = (n) => [Array.from({ length: n }, (_, i) => i)];\nexport const inputs = (fc) => fc.tuple(fc.array(fc.nat(3)), fc.boolean());\n")
    write(".ultimate-testing/n.mjs", "export const make = (n, i) => [i];\n")
    write(".ultimate-testing/in.jsonl", '[[1, 2, 1]]\n[[3, 1, 2, 1], true]\n[[2, 1], true]\n["ab", false]\n')
    write(".ultimate-testing/big.jsonl", json.dumps([list(range(250000))]) + "\n")
    write(".ultimate-testing/weak.jsonl", "[5]\n[7]\n[true]\n"), write(".ultimate-testing/hang.jsonl", '["%s!"]\n' % ("a" * 40))
    gen = lambda f: ("--gen", state + f)
    small = ("--sizes", "250,500,1000,2000")

    # healthy code stays quiet
    # these six do not compare times, so they run side by side
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        add, cart, js, leak_py, leak_js, blow = [pool.submit(ut, "function", *a, code=c) for c, a in (
            (0, ("app/a.py:add", *gen("list.py"), *small)), (0, ("app/a.py:Cart.total", *gen("cart.py"), *small)), (0, ("a.mjs:unique", *gen("list.mjs"), *small)),
            (1, ("app/a.py:leaky", *gen("n.py"), "--sizes", "10")), (1, ("a.mjs:leaky", *gen("n.mjs"), "--sizes", "10")),
            (1, ("app/a.py:blowup", *gen("s.py"), "--timeout", "3")))]
    out = add.result()
    assert "none found" in out and "loop" not in out, out
    out = cart.result()
    assert "none found" in out and "loop" not in out and "time for one call" in out, out
    out = js.result()
    assert "none found" in out and "loop inside" not in out and "`seen.reverse()` never ran" in out, out
    for t in ("app/a.py:unique", "a.mjs:unique"):
        assert "SAME on 4 inputs" in ut("same", t, "--base", "HEAD", "--inputs", state + "in.jsonl")
        assert "SAME on 1 inputs" in ut("same", t, "--base", "HEAD", "--inputs", state + "big.jsonl"), "recorded calls can be longer than a command line may be"
        assert "WEAK: 3 of 3" in ut("same", t, "--base", "HEAD", "--inputs", state + "weak.jsonl"), "inputs that only throw prove little, and the card must say so"
    assert "neither version answered" in ut("same", "app/a.py:blowup", "--base", "HEAD", "--inputs", state + "hang.jsonl", "--timeout", "1", code=2)

    # planted faults
    assert "KEEPS" in leak_py.result() and "KEEPS" in leak_js.result()
    out = blow.result()
    assert "STOPPED: size 32 did not finish" in out, out
    write("app/a.py", PY.replace("seen = list(dict.fromkeys(items))", "seen = []\n    for x in items:\n        if x not in seen: seen.append(x)").replace("seen[::-1]", "sorted(seen)").replace("return items[0]", "return items.pop(0)"))
    write("a.mjs", JS.replace("[...new Set(items)]", "[...items].filter((x, i, all) => all.indexOf(x) === i)").replace("seen.reverse()", "seen.sort()").replace("items[0] * 2", "items.shift() * 2"))
    dirty = g("status", "--porcelain")
    pairs = (("app/a.py:unique", "list.py", "250,500,1000,2000"), ("a.mjs:unique", "list.mjs", "2000,4000,8000,16000"))
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        cards = [pool.submit(ut, "function", t, *gen(f), "--sizes", n, "--size", "2000", "--base", "HEAD", code=1) for t, f, n in pairs]
    for (t, _, _), card in zip(pairs, cards):
        out = card.result()
        assert "SLOWER" in out and "loop inside a loop" in out.split("in HEAD")[0], out
        assert t.startswith("a.mjs") or "`flip` was never true" in out or sys.version_info < (3, 12) and "Python 3.12 or newer" in out, out
        out = ut("same", t, "--base", "HEAD", "--inputs", state + "in.jsonl", code=1)
        assert "on 2 of 4" in out or "on 1 of 4" in out, out
    assert re.search(r"smallest input  \[\[3, ?1, ?2, ?1\], ?true\]", out), out
    write("app/busy.py", "import time\nN = [0]\ndef busy(items):\n    N[0] += 1\n    time.sleep(0.07 if N[0] % 7 == 0 else 0.005)\n    return len(items)\n")
    write(".ultimate-testing/busy.py", "def make(n):\n    return [list(range(n))]\n")
    assert int(re.search(r"input size (\d+)", ut("function", "app/busy.py:busy", *gen("busy.py"), "--timeout", "5")).group(1)) > 64, "one slow round in five must not stop the sizes from rising"
    os.unlink(os.path.join(repo, "app/busy.py"))
    write(".ultimate-testing/one.jsonl", "[[4, 5]]\n"), write(".ultimate-testing/num.jsonl", "[4]\n"), write(".ultimate-testing/obj.jsonl", '{"items": [3, 1, 2, 1], "flip": true}\n')
    for t in ("app/a.py:first", "a.mjs:first"):
        assert "must be one JSON list" in ut("same", t.replace("first", "unique"), "--base", "HEAD", "--inputs", state + "obj.jsonl", code=2), "a line that is no list must not be called with other arguments and found SAME"
        assert "arguments_after" in ut("same", t, "--base", "HEAD", "--inputs", state + "one.jsonl", code=1), "a changed argument is a difference"
    assert "NOT COMPARABLE" in ut("same", "app/a.py:lucky", "--base", "HEAD", "--inputs", state + "num.jsonl", code=2)
    echo = "%s -c 'import json,sys,time\nfor l in sys.stdin: %%s; print(json.dumps(dict(ok=json.loads(l))), flush=True)'" % sys.executable
    assert "SAME on 1" in ut("same", "--old", echo % "0", "--new", echo % "1", "--inputs", state + "num.jsonl")
    out = ut("same", "--old", echo % "0", "--new", echo % "time.sleep(99)", "--timeout", "1", "--inputs", state + "num.jsonl", code=1)
    assert "still running" in out, out
    m = [json.loads(l) for l in open(state + "runs/" + open(state + "current").read() + "/metrics.jsonl")]
    assert {x["side"] for x in m if x["name"] == "unique.call_time"} >= {"before", "after"}, m

    # what was never tried
    out = ut("function", "app/a.py:unique", "--limits", "items=api.py:9", "--skip", "items=null=typed list", "--inputs-report")
    assert "limits: api.py:9" in out and "left out: null" in out and "over 1000 characters" in out and "never tried: null" in out.split("flip")[1], out

    # made inputs, when the pinned library is already on this computer
    cache = os.path.expanduser("~/.cache/ultimate-testing")
    if any(n.startswith("fast-check-") for n in (os.listdir(cache) if os.path.isdir(cache) else [])):
        out = ut("same", "a.mjs:unique", "--base", "HEAD", *gen("list.mjs"), "--count", "300", code=1)
        assert '[[1,0],true]' in out or '[[0,1],true]' in out, out
    else:
        print("not checked: inputs made by fast-check, which is not in the tool cache")

    # answers that look alike but differ, found when the skill was run on itself
    old = "export const fail = (n) => { throw Object.assign(new Error('no'), { status: 401 }); };\nexport const raw = (n) => { throw { status: 401 }; };\nexport const link = (n) => new URL('https://a.test/' + n);\n"
    pold = "class S:\n    __slots__ = ('v',)\n    def __init__(self, v):\n        self.v = v\ndef slot(n):\n    return S(n + 1)\n"
    os.makedirs(repo + "/packages/tax"), os.makedirs(repo + "/packages/shop"), os.makedirs(repo + "/node_modules/@w")
    write("packages/tax/package.json", '{"name": "@w/tax", "type": "module", "exports": "./i.js"}'), write("packages/tax/i.js", "export const tax = (n) => n * 2;\n")
    write("packages/shop/package.json", '{"type": "module"}'), write("packages/shop/c.js", "import { tax } from '@w/tax';\nexport const total = (n) => tax(n) + 1;\n")
    os.symlink("../../packages/tax", repo + "/node_modules/@w/tax")
    write("same.mjs", old), write("same_.py", pold), write("one.jsonl", "[1]\n[2]\n"), g("add", "same.mjs", "same_.py", "packages"), g("commit", "-qm", "twins")
    write("same.mjs", old.replace("401", "500").replace("a.test", "evil.test")), write("same_.py", pold.replace("n + 1", "n + 2")), write("packages/tax/i.js", "export const tax = (n) => n * 3;\n")
    for t in ("same.mjs:fail", "same.mjs:raw", "same.mjs:link", "same_.py:slot", "packages/shop/c.js:total"):
        assert "DIFFERENT" in ut("same", t, "--base", "HEAD", "--inputs", "one.jsonl", code=1), t
    assert open(repo + "/packages/tax/i.js").read().endswith("n * 3;\n"), "cleanup must not follow links into the user's packages"
    g("reset", "-q", "HEAD~1"), [shutil.rmtree(repo + x) for x in ("/node_modules", "/packages")], [os.unlink(repo + x) for x in ("/one.jsonl", "/same.mjs", "/same_.py")]

    # probes: another way to load SQLite, forked workers, and an app that is stopped
    write("w.py", "import os, time\nfrom sqlite3 import dbapi2\ndef work():\n    for i in range(5):\n        dbapi2.connect(':memory:').execute('select 1')\npid = os.fork()\nif not pid:\n    work()\n    os._exit(0)\nos.waitpid(pid, 0)\n")
    ut("exec", "--name", "w", "--probe", "python", "--measure", "cover", "--", sys.executable, "w.py")
    assert '"reads": 5' in ut("probe", "w") and (sys.version_info < (3, 12) or "never ran: 4" not in ut("cover", "w")), ut("probe", "w")
    write("s.mjs", "import http from 'node:http';\nconst pay = () =>\n  'paid';\nhttp.createServer((q, r) => r.end(q.url === '/pay' ? pay() : 'up')).listen(+process.argv[2]);\n")
    port = ut("port").strip()
    ut("serve", "--name", "s", "--probe", "node", "--measure", "cover", "--ready", "http://127.0.0.1:" + port, "--", "node", "s.mjs", port)
    time.sleep(2.2), urllib.request.urlopen("http://127.0.0.1:%s/pay" % port).read(), ut("stop", "s")
    assert "pay" not in ut("cover", "s").split("s.mjs", 1)[1].split("\n  ")[0], ut("cover", "s")
    write("sec.py", "import io, sys\nuser = {'id': 1, 'auth': {'password': 'hunter2'}}\npwd = 'hunter2'\nsession = 'db'\nsys.stdout = io.StringIO()\nx = 1\n")
    out = ut("debug", "--at", "sec.py:6", "--show", "user['auth']['password']", "--show", "user['auth'].get('password')", "--", sys.executable, "sec.py")
    assert out.count("(hidden)") == 4 and "hunter2" not in out and "session = 'db'" in out, out
    for f in ("w.py", "s.mjs", "sec.py"):
        os.unlink(os.path.join(repo, f))

    # debuggers
    write("d.py", "def total(items):\n    s = 0\n    for x in items:\n        s += x\n    try:\n        return items['a']\n    except TypeError:\n        return s\nprint(total([1, 2]))\n")
    write("d.mjs", "function total(items) {\n  let s = 0;\n  for (const x of items)\n    s += x;\n  return s;\n}\nconsole.log(total([1, 2]));\n")
    out = ut("debug", "--throws", "all", "--", sys.executable, "d.py")
    assert "THROWN TypeError" in out and "d.py:6" in out and "1 stop." in out, out
    assert "after line 4: s = 3" in ut("track", "--lines", "d.py:1-8", "--show", "s", "--", sys.executable, "-u", "-X", "dev", "d.py"), "python's own flags are no script"
    assert "script file or -m MODULE" in ut("debug", "--throws", "all", "--", sys.executable, "-c", "1/0", code=2)
    assert "after line 4: s = 3" in ut("track", "--lines", "d.mjs:1-6", "--show", "s", "--", "node", "d.mjs")
    out = ut("debug", "--at", "d.mjs:4", "--when", "s > 0", "--show", "s + x", "--", "node", "d.mjs")
    assert "total d.mjs:4" in out and "s + x => 3" in out and "1 stop." in out, out
    write("c.cjs", "const a = 1, password = 'hunter2', pwd = 'hunter2', jwt = 'hunter2';\nPromise.resolve().then(() => { throw new Error('boom ' + a); });\n")
    assert "(top level) c.cjs:1" in ut("debug", "--at", "c.cjs:1", "--", "node", "c.cjs"), "the first statement of the program is a stop too"
    out = ut("debug", "--at", "c.cjs:1", "--when", "false", "--", "node", "c.cjs", code=1)
    assert "0 stops. Program ended, exit 1." in out and "Error: boom 1" in out, "a crash with no stop must still show the error and the exit code: " + out
    assert "THROWN Error: boom 1" in ut("debug", "--throws", "uncaught", "--", "node", "c.cjs")
    out = ut("debug", "--at", "c.cjs:2", "--show", "password", "--", "node", "c.cjs")
    assert "a = 1" in out and out.count("(hidden)") == 4 and "hunter2" not in out, out
    for cmd, when in ((("node", "d.mjs"), "s >"), ((sys.executable, "d.py"), "s >")):
        assert "--when is not valid" in ut("debug", "--at", cmd[1] + ":4", "--when", when, "--", *cmd, code=2)
        out = ut("debug", "--at", cmd[1] + ":4", "--when", "totl > 0", "--", *cmd, code=1)
        assert "--when failed 2 times" in out and "totl" in out.split("--when failed")[1], "a condition with a typo must not read as never true: " + out
        assert "--when failed" not in ut("debug", "--at", cmd[1] + ":4", "--when", "s > 0", "--", *cmd)
    for at in ("nope.js:1", "c.cjs:9"):
        out = ut("debug", "--at", at, "--", "node", "c.cjs", code=2)
        assert ("cannot read" in out or "no code runs on line 9" in out) and "    at " not in out, out
    os.unlink(os.path.join(repo, "c.cjs"))
    write("loop.py", "import time\ndef go():\n    s = 0\n    for i in range(3000000):\n        s += i\n    if s < 0:\n        s = 1\nt = time.time()\ngo()\nprint('took', time.time() - t, flush=True)\n")
    if sys.version_info >= (3, 12):
        plain = subprocess.run([sys.executable, "loop.py"], cwd=repo, capture_output=True, text=True).stdout
        took, bare = (float(re.search(r"took ([\d.e-]+)", x).group(1)) for x in (ut("debug", "--at", "loop.py:7", "--", sys.executable, "loop.py", code=1), plain))
        assert took < 4 * bare + 0.1, "a breakpoint that is never hit must cost almost nothing: %s against %s" % (took, bare)
    for f in ("d.py", "d.mjs", "loop.py"):
        os.unlink(os.path.join(repo, f))
    assert g("status", "--porcelain") == dirty, "the user's files must not change"
    assert len(g("worktree", "list").strip().split("\n")) == 1, "old copies must be gone"
print("ok")
