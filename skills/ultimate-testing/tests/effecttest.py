"""Checks what must work for a stack no script knows: `ut effect`, looks, printed numbers, and that nothing is skipped or passed for a wrong reason. Run: python3 tests/effecttest.py"""
import json, os, re, shutil, subprocess, sys, tempfile

os.environ.setdefault("UT_TELEMETRY", "off")

for k in ("UT_ROOT", "UT_RUN", "UT_RAW", "UT_URL"):  # this test may itself run inside `ut gate`
    os.environ.pop(k, None)

UT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "ut.py")
home = os.path.realpath(tempfile.mkdtemp(prefix="ut-effect-"))


def ut(*a, code=0, data=None):
    p = subprocess.run([sys.executable, UT, *map(str, a)], cwd=home, input=data, capture_output=True, text=True)
    out = p.stdout + p.stderr
    assert p.returncode == code, "%s\nwanted exit %s, got %s\n%s" % (a, code, p.returncode, out)
    return out


def write(name, text):
    os.makedirs(os.path.dirname(os.path.join(home, name)), exist_ok=True)
    with open(os.path.join(home, name), "w") as f:
        f.write(text)


def git(*a):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", *a], cwd=home, check=True, capture_output=True)


# a shop in Lua style files: the store is a folder, one file for each record. No script knows it
write("shop.sh", """set -e
case $1 in
buy) n=$(cat db/stock); [ "$n" -gt 0 ] || exit 1; [ -z "$SLOW" ] || sleep 0.2; echo $((n - 1)) > db/stock; echo "seat $n" > db/order-$$ ;;
late) (sleep 1; echo x > db/order-late) >/dev/null 2>&1 & ;;
both) sh shop.sh buy; echo a > db/log ;;
esac
""")
write("speed.sh", "echo parse 40 ms\necho rate 100 op/s higher\necho errs 0 count\n")
write("calc.lua", "return function(a) return a + 1 end\n")
write("lib/tax_rate.ex", "x\n"), write("lib/cart.ex", "TaxRate.of(1)\n"), write("lib/other.ex", "y\n")
write(".gitignore", "db/\n")
git("init", "-q"), git("add", "."), git("commit", "-qm", "x")
write(".ultimate-testing/flows.json", json.dumps({"flows": [{"id": "buy", "name": "Buy a seat", "priority": "P1", "files": ["shop.sh"], "check": "true"}]}))
ut("init", "--feature", "seats", "--goal", "One seat, one buyer")
fresh = "rm -rf db; mkdir db; echo 5 > db/stock"
look = 'for f in db/*; do echo "$(basename $f) $(cat $f)"; done'
buy = ["effect", "buy", "--look", look, "--reset", fresh]

out = ut(*buy, "--do", "true", "--want", "* same", code=3)
assert "never seen a change" in out, "a look that never saw a change must not prove that nothing changed"
assert "RIGHT" in ut(*buy, "--do", "sh shop.sh buy", "--want", "order-* +1", "--want", "stock -1")
assert "RIGHT" in ut(*buy, "--do", "true", "--want", "* same", "--wait", 1), "now the look is known to see"
assert "wanted -1, saw 0" in ut(*buy, "--do", "true", "--want", "stock -1", "--wait", 1, code=1).replace("+0", "0")
assert "also changed: log added" in ut(*buy, "--do", "sh shop.sh both", "--want", "order-* +1", "--want", "stock -1", code=1), "a change nobody named must show"
assert "RIGHT" in ut(*buy, "--do", "sh shop.sh late", "--want", "order-* +1"), "work in the background gets time"
assert "should be refused" in ut(*buy, "--do", "sh shop.sh buy", "--fails", "--want", "* any", code=1)
assert "RIGHT" in ut("effect", "buy", "--look", look, "--reset", fresh + "; echo 0 > db/stock", "--do", "sh shop.sh buy", "--fails", "--want", "* same", "--wait", 1)
assert "did not run" in ut(*buy, "--do", "no-such-program", "--fails", "--want", "* same", code=3), "an action that never ran is no refusal"
assert "wanted -4" in ut(*buy, "--do", "SLOW=1 sh shop.sh buy", "--together", 4, "--want", "order-* +4", "--want", "stock -4", "--wait", 1, "--name", "race", code=1), "four at once must show the lost update"
assert "RIGHT" in ut(*buy, "--do", "sh shop.sh buy", "--do", "sh shop.sh buy", "--want", "order-* +2", "--want", "stock =3", "--name", "race")
assert "did not run" in ut(*buy, "--do", "curl -sf -X POST localhost:1/pay", "--fails", "--want", "* same", code=3), "a dead server is no refusal"
assert "did not say 'sold out'" in ut(*buy, "--do", "echo broken; exit 1", "--fails", "sold out", "--want", "* same", "--wait", 1, code=1)
assert "no line named user" in ut(*buy, "--do", "sh shop.sh buy", "--want", "user:* same", "--want", "order-* any", "--want", "stock any", code=3)
assert "order-old changed" in ut(*buy[:-1], fresh + "; echo a > db/order-old", "--do", "sh shop.sh buy; echo b > db/order-old", "--want", "order-* +1", "--want", "stock -1", code=1), "an old record that broke must not hide behind a new one"
assert "NOT JUDGED" in ut(*buy, "--do", "sh shop.sh buy", "--want", "* any")
assert "RIGHT" in ut("effect", "buy", "--look", "printf 'stock\\t%s\\n' $(cat db/stock)", "--reset", fresh, "--do", "sh shop.sh buy", "--want", "stock -1"), "a tab parts name and value too"
assert "not steady" in ut("effect", "buy", "--look", "echo now $(python3 -c 'import time; print(time.time())')", "--do", "true", "--want", "now +1", code=3)
assert "CANNOT TELL" in ut("effect", "buy", "--look", "exit 4", "--do", "true", code=3)
ut("effect", "nope", "--look", look, "--do", "true", code=2), ut(*buy, "--do", "true", "--want", "stock down", code=2)

# a click on a server whose store we cannot read: the look shows the data, and a silent call is said
write("srv.cjs", """const fs = require('fs'), http = require('http'); fs.mkdirSync('box', { recursive: true });
http.createServer((q, r) => { const n = fs.readdirSync('box').length; for (let i = 0; i < +process.env.TIMES; i++) fs.writeFileSync('box/doc:' + (n + i), 'x'); r.end('{}'); fs.appendFileSync('seen', q.url + '\\n'); }).listen(+process.env.PORT, '127.0.0.1');
""")
port = ut("port").split()[-1]
trace = ["trace", "--name", "buy", "--url", "http://127.0.0.1:%s/" % port, "--request", "POST /buy {}", "--look", 'for f in box/*; do [ -e "$f" ] && echo "$(basename $f) $(cat $f)"; done; true', "--reset", "rm -rf box; mkdir box", "--", "env", "PORT=" + port]
ut("gate", "--label", "before")
out = ut(*trace, "TIMES=1", "node", "srv.cjs")
assert "look doc:*: +1 -0" in out and "no call to it was recorded" in out, out
ut("gate", "--label", "after"), ut(*trace, "TIMES=2", "node", "srv.cjs")
assert "stored data, look doc:*" in ut("trace-compare", code=1), "one record before and two after is a difference, though the calls are the same"
assert "--look" in ut("trace", "--name", "x", "--url", "http://127.0.0.1:1/", "--request", "GET /", "--db", "cassandra://localhost/x", "--", "true", code=2)

write("notes.kv", "not a database\n")
assert "is not a SQLite file" in ut("trace", "--name", "x", "--url", "http://127.0.0.1:1/", "--request", "GET /", "--db", "notes.kv", "--", "true", code=2)
port = ut("port").split()[-1]
write("seen", ""), ut("serve", "--name", "once", "--ready", "http://127.0.0.1:%s/" % port, "--", "env", "PORT=" + port, "TIMES=0", "node", "srv.cjs")
ut("load", "http://127.0.0.1:%s/seat/{n}" % port, "--name", "once", "--rate", 100, "--seconds", 3), ut("stop", "once")
seats = [l for l in open(os.path.join(home, "seen")) if "/seat/" in l and "{" not in l and "%7B" not in l]
assert len(seats) > 300 and len(set(seats)) == len(seats), "each request needs its own number"

# numbers a command prints, for old and new code. Different answers are said
write("speed.sh", "echo parse 60 ms\necho rate 50 op/s higher\necho errs 5 count\n")
out = ut("compare", "--base", "HEAD", "--run", "sh speed.sh", "--name", "buy", "--numbers", "--rounds", 5, code=1)
assert re.search(r"buy parse +40 +60 .*worse", out) and re.search(r"buy rate +100 +50 +-50.*worse", out) and re.search(r"buy errs +0 +5 .*worse", out) and "DIFFERENT OUTPUT" in out, out
assert "--numbers found none" in ut("compare", "--base", "HEAD", "--run", "echo hello", "--numbers", "--rounds", 5, code=2)

# breaks in a language we cannot read must not count as caught because of a typing mistake
copy = re.search(r"(/\S.*?worktrees/\S+)", ut("worktree", "lua")).group(1)
bad = json.dumps([{"file": "calc.lua", "old": "a + 1", "new": "a +", "why": "x"}])
assert "give --build" in ut("mutate", "--cwd", copy, "--test", "grep -q 'a + 1' calc.lua", data=bad, code=2)
assert "INVALID" in ut("mutate", "--cwd", copy, "--test", "grep -q 'a + 1' calc.lua", "--build", "grep -q 'a + [0-9]' calc.lua", data=bad, code=1)
assert "1 of 1 caught" in ut("mutate", "--cwd", copy, "--test", "grep -q 'a + 1' calc.lua", "--build", "none", data=bad)
rb = json.dumps([{"file": "shop.sh", "old": "esac", "new": "", "why": "x"}])
assert "INVALID" in ut("mutate", "--cwd", copy, "--test", "sh -n shop.sh", data=rb, code=1)

assert "WRONG" in ut("effect", "buy", "--cwd", copy, "--look", look, "--reset", fresh, "--do", "echo 9 > db/stock", "--want", "stock -1", "--wait", 1, "--name", "in-copy", code=1)
assert "in-copy" not in ut("covered"), "a copy broken on purpose says nothing about the app"

# two programs that only print their help are not the same
write(".ultimate-testing/in.jsonl", "[1]\n")
assert "did not answer" in ut("same", "--old", "echo usage: x", "--new", "echo usage: x", "--inputs", ".ultimate-testing/in.jsonl", code=2)

# a worker that dies at once did not start
assert "stopped at once" in ut("serve", "--name", "dead", "--", "sh", "-c", "exit 3", code=2)
assert "ready pid" in ut("serve", "--name", "worker", "--ready-cmd", "test -f up", "--", "sh", "-c", "sleep 0.5; touch up; sleep 30"), "a worker with no address"
ut("stop", "worker")
assert "went to the background" in ut("serve", "--name", "daemon", "--ready-cmd", "test -f up2", "--", "sh", "-c", "(sleep 0.5; touch up2) >/dev/null 2>&1 & exit 0")
assert "give --ready-cmd" in ut("serve", "--name", "daemon2", "--", "true", code=2)

# files that rely on code with no import list
out = ut("neighbours", "lib/tax_rate.ex", code=3)
assert "lib/cart.ex" in out and "lib/other.ex" not in out, out

# a small steady leak in exact numbers is a leak
write("live.txt", "".join("%d %d\n" % (i * 100, 5000 + i * 3200) for i in range(30)))
assert "small leak" in ut("leak", "--name", "buy", "--series", "live.txt", code=1)
ut("leak", "--name", "buy", "--series", "live.txt", "--floor", 100)

# the table: a missing script is no reason, and a P0 flow must run
ut("covered", "buy", "memory", "not-run", "--why", "no script for this database", "--because", "tried", code=2)
ut("covered", "buy", "memory", "not-run", "--why", "ran out", code=2), ut("covered", "buy", "memory", "not-run", "--because", "user", "--why", "the skill has nothing for Kafka", code=2)
ut("covered", "buy", "memory", "na", "--why", "no built-in cache, and a screen is not supported")
ut("covered", "buy", "memory", "not-run", "--why", "both ways fail", "--because", "tried", "--tried", "one", "--tried", "two", code=2)
ut("exec", "--name", "one", "--", "false", code=1), ut("exec", "--name", "two", "--", "false", code=1)
ut("covered", "buy", "memory", "not-run", "--why", "both ways fail", "--because", "tried", "--tried", "one", "--tried", "two")
ut("metric", "buy.docs_read", 12, "count", "--col", "database")
run = os.path.join(home, ".ultimate-testing", "runs", open(os.path.join(home, ".ultimate-testing", "current")).read().strip())
assert {e["name"]: e["status"] for e in json.load(open(run + "/effect.json"))}["race"] == "right", "the last run of one check counts"
assert "no P0 flow" in ut("finish", code=2)
ut("init", "--feature", "end")
write("log.txt", "sold 1\n")
assert "WRONG" not in ut("effect", "buy", "--look", "cat log.txt", "--do", "echo sold 2 > log.txt", "--want", "sold +1", "--want", "error =0"), "an error line that was never printed is zero errors"
write("log.txt", "sold 1\n")
assert "error wanted =2" in ut("effect", "buy", "--look", "cat log.txt", "--do", "echo sold 2 > log.txt", "--want", "sold +1", "--want", "error =2", code=1)
write(".ultimate-testing/flows.json", json.dumps({"flows": [{"id": "buy", "name": "Buy a seat", "priority": "P0", "files": ["shop.sh"], "check": "true"}]}))
ut("covered", "files,flows", "all", "na", "--why", "self test")
assert "never ran" in ut("finish", code=2)
assert "P0 flow must run" in ut("covered", "buy", "works", "not-run", "--why", "late", "--because", "time", code=2)
ut("covered", "buy", "works", "not-run", "--why", "the board is not here", "--because", "absent")
assert "NEVER RUN" in ut("finish")
shutil.rmtree(home)
print("ok")
