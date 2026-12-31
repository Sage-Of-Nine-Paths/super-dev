#!/usr/bin/env python3
"""Checks `ut trace` and the probes on a small shop: once with planted faults, once healthy. Needs Node 22.15+. Run: python3 tests/followtest.py
Redis parts run when redis-server is installed. The tool cache must hold otel-node and playwright-core, or the first run downloads them."""
import contextlib, io, json, os, shutil, socket, struct, subprocess, sys, tempfile, time, types

os.environ.setdefault("UT_TELEMETRY", "off")

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
top = os.path.realpath(tempfile.mkdtemp(prefix="ut-follow-"))
os.environ["UT_ROOT"] = top
os.environ.pop("UT_RUN", None)  # this test may itself run inside the queue
sys.dont_write_bytecode = True
sys.path.insert(0, SCRIPTS)
import follow as f  # noqa: E402
assert f.is_local("http://app.localhost:3000/") and not f.is_local("http://example.com\\@localhost/"), "a browser would open example.com"

SHOP = """
import http from 'node:http'; import net from 'node:net'; import { DatabaseSync } from 'node:sqlite';
const bad = process.env.BAD, port = +process.env.PORT, db = new DatabaseSync(process.env.FILE);
db.exec('CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY, name TEXT, stock INT); CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY, product_id INT, body TEXT); CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, email TEXT)');
if (!db.prepare('SELECT count(*) n FROM products').get().n) for (let i = 1; i <= 150; i++) { db.prepare('INSERT INTO products VALUES(?,?,5)').run(i, 'P' + i); db.prepare('INSERT INTO reviews(product_id, body) VALUES(?,?)').run(i, 'ok'); }
if (!bad) db.exec('CREATE INDEX by_product ON reviews(product_id)');
const redis = (line) => process.env.REDIS && new Promise((ok) => { const s = net.connect(+process.env.REDIS, '127.0.0.1', () => s.write(line + '\\r\\n')); s.on('data', () => { s.end(); ok(); }); });
http.createServer(async (q, r) => {
  if (q.url === '/') return r.writeHead(200, { 'content-type': 'text/html' }).end('<button onclick="fetch(\\'/api/buy?email=ann@example.com\\', { method: \\'POST\\' }).then(() => { p.textContent = \\'done\\' })">Buy</button><p id=p></p>');
  if (q.url.startsWith('/pay')) return r.writeHead(bad ? 500 : 200).end();
  if (q.url.startsWith('/api/buy')) {
    const one = db.prepare('SELECT * FROM products WHERE id = ?'); one.get(1); if (bad) one.get(1);
    if (bad) for (let i = 1; i < 9; i++) db.prepare('SELECT body FROM reviews WHERE product_id = ?').all(i); else db.prepare('SELECT product_id, body FROM reviews WHERE product_id IN (1,2,3)').all();
    db.prepare('UPDATE products SET stock = stock - 1 WHERE id = ?').run(1); db.prepare("INSERT INTO orders(email) VALUES('ann@example.com')").run();
    await fetch(`http://127.0.0.1:${port}/pay?card=4242424242424242`); await redis(bad ? 'SET session:ann@example.com 1x' : 'SET session:ann@example.com 1x EX 60');
    if (bad) { try { db.prepare('SELECT * FROM nope'); } catch {} await new Promise((k) => setTimeout(k, 450)); setTimeout(() => db.prepare('UPDATE orders SET email = email').run(), 30); }
    return r.writeHead(200).end('{}'); }
  r.writeHead(404).end();
}).listen(port, '127.0.0.1');
"""


def free():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def ut(*a, ok=(0,), **env):
    p = subprocess.run([sys.executable, os.path.join(SCRIPTS, "ut.py"), *a], capture_output=True, text=True, cwd=top, env={**os.environ, **env}, timeout=90)
    assert p.returncode in ok, "%s\n%s\n%s" % (a, p.stdout, p.stderr)
    return p.stdout


def call(id, kind, name, start, ms=1.0, parent="s", system="", same=None, **k):
    return dict(dict(id=id, parent=parent, kind=kind, name=name, start=start, ms=ms, system=system, status=0, raw=name, exact=True, key="", same=same or id, error=None, depth=1), **k)


def rules():
    # values never survive
    for sql, system in (("SELECT * FROM u WHERE mail='ann@x.io' AND n = 42 -- ann", "postgresql"), ('SELECT * FROM u WHERE mail="ann"', "mysql"), ("INSERT INTO u VALUES ('it''s ann', 5), ('ann', 6)", "sqlite"),
                        ("SELECT 'cut off ann", "mysql"), ("SELECT $$ann$$, $t$ann 42$t$", "postgresql"), ("SELECT 'a\\' OR 'ann 42", "mysql"), ("SELECT * FROM u WHERE k = 0xA42", "mysql")):
        out = f.clean_sql(sql, system)
        assert "ann" not in out and "42" not in out, out
    assert f.clean_sql('SELECT "name" FROM t1 WHERE id = $1', "postgresql") == 'SELECT "name" FROM t1 WHERE id = $1'
    assert f.clean_key("user:ann:42") == "user:?:?" and f.clean_key("ann@x.io") == "?" and f.clean_path("http://h/u/42/a@b.c?q=ann") == "/u/:id/:id"

    # the binary form every OpenTelemetry sender speaks
    def field(n, v):
        size = lambda x: bytes([x]) if x < 128 else bytes([x & 127 | 128, x >> 7])
        return bytes([n << 3 | 1]) + struct.pack("<Q", v) if isinstance(v, int) else bytes([n << 3 | 2]) + size(len(v)) + v
    span = field(1, b"\1" * 16) + field(2, b"\2" * 8) + field(5, b"GET") + b"\x30\x03" + field(7, 5000000) + field(8, 9000000) + field(9, field(1, b"db.system") + field(2, field(1, b"redis"))) + field(15, b"\x18\x02")
    s = next(f.from_proto(field(1, field(2, field(2, span)))))
    assert (s["trace"], s["kind"], s["start"], s["end"], s["failed"], s["at"]) == ("01" * 16, 3, 5.0, 9.0, True, {"db.system": "redis"}), s

    # a cached copy that stays the same after its table changed, and one that is removed
    a = types.SimpleNamespace(loop=5, quiet=300)
    key = f.tag("products")
    fill = dict(step="list", state={}, cache=None, all=[call("s", "server", "GET /p", 0, 20, parent=""), call("q", "db", "SELECT * FROM products", 1, system="sqlite"), call("c", "cache", "SET products", 3, system="redis", key=key)])
    buy = dict(step="buy", state={"sqlite": [dict(what="products", added=0, removed=0, changed=1)], "redis": []}, all=[call("s", "server", "POST /buy", 0, 20, parent=""), call("w", "db", "UPDATE products SET n = ?", 1, system="sqlite")])
    row = dict(show="products", hash="1", ttl=60, type="string", number=False)
    assert [p["check"] for p in f.check([fill, dict(buy, cache=({key: row}, {key: row}))], a)] == ["cache not updated"]
    assert not f.check([fill, dict(buy, cache=({key: row}, {}))], a)
    # the same read again after a write is fine, without one it is not
    def reads(mid):
        return [dict(step="x", state={}, cache=None, all=[call("s", "server", "GET /", 0, 20, parent=""), call("a", "db", "SELECT 1", 1, same="r"), *mid, call("b", "db", "SELECT 1", 5, same="r")])]
    assert [p["check"] for p in f.check(reads([]), a)] == ["same call twice"] and not f.check(reads([call("w", "db", "UPDATE t SET a = ?", 3)]), a)
    alone = [dict(step="x", state={}, cache=None, all=[call("s", "server", "GET /slow", 0, 1500, parent="")])]
    assert [p["check"] for p in f.check(alone, a)] == ["silence"], "1.5 s with no call at all is silence too"
    for url in ("postgresql://db.example.com/x", "redis://10.0.0.5:6379"):
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                f.Store(url, top, "python3")
            raise AssertionError("took " + url)
        except SystemExit:
            pass


def main():
    rules()
    subprocess.run(["git", "init", "-q", top], check=True)
    with open(os.path.join(top, "shop.mjs"), "w") as h:
        h.write(SHOP)
    with open(os.path.join(top, "flow.json"), "w") as h:
        json.dump({"url": "http://localhost/", "steps": [{"name": "Buy", "click": {"role": "button", "name": "Buy"}}, {"expect": {"text": "done"}}]}, h)
    ut("init", "--feature", "x")
    have, rp = shutil.which("redis-server"), free()
    if not have:
        print("redis-server is not installed: the Redis checks were left out")
    redis = subprocess.Popen([have, "--port", str(rp), "--save", "", "--bind", "127.0.0.1"], stdout=subprocess.DEVNULL, cwd=top) if have else None
    time.sleep(0.5)
    run = {}
    try:
        for side, bad in (("before", ""), ("after", "1")):
            port, db = free(), os.path.join(top, side + ".db")
            f.u.wjson(os.path.join(f.u.run_dir(), "side.json"), side)
            if redis:
                subprocess.run(["redis-cli", "-p", str(rp), "flushall"], stdout=subprocess.DEVNULL)
            run[side] = ut("trace", "--name", "buy", "--url", "http://127.0.0.1:%d/" % port, "--flow", "flow.json", "--db", db, *(["--db", "redis://127.0.0.1:%d" % rp] if redis else []), "--", "node", "shop.mjs",
                           PORT=str(port), FILE=db, BAD=bad, REDIS=str(rp) if redis else "")
            assert not f.answers("http://127.0.0.1:%d" % port), "the app still runs"
        path = os.path.join(f.u.run_dir(), "trace.json")
        with open(path) as h:
            text = h.read()
        assert "example.com" not in text and "4242" not in text, "a value was saved"
        good, bad = json.loads(text)["flows"]
        assert not good["problems"], run["before"]
        got = {p["check"] for p in bad["problems"]}
        want = {"N+1", "same call twice", "failure hidden", "work after the response", "silence", "full table scan"} | ({"key with no expiry"} if redis else set())
        assert got == want, "%s\n%s" % (got ^ want, run["after"])
        step = next(s for s in bad["steps"] if s["step"] == "Buy")
        assert [(c["kind"], c["depth"]) for c in step["calls"][:3]] == [("request", 0), ("server", 1), ("db", 2)] and any(c["kind"] == "http" and c["error"] == "500" for c in step["calls"]), step
        assert {"what": "orders", "added": 1, "removed": 0, "changed": 0} in step["state"]["sqlite"] and any(x["what"] == "products" and x["changed"] == 1 for x in step["state"]["sqlite"]), step["state"]
        out = ut("trace-compare", ok=(1,))
        assert "SELECT body FROM reviews WHERE product_id = ? in POST /api/buy is new" in out and "/pay in POST /api/buy fails now" in out.replace("  ", " "), out
        assert "the same calls" in ut("trace-compare", "--base", "after")
        assert "refused" in subprocess.run([sys.executable, os.path.join(SCRIPTS, "ut.py"), "trace", "--name", "x", "--url", "https://example.com", "--request", "GET /", "--", "true"], capture_output=True, text=True, cwd=top).stderr
    finally:
        if redis:
            redis.kill()

    # the probe: a driver loaded with import is counted, and one it cannot count is named
    for name, code in {"ioredis": "module.exports = class { sendCommand() {} };", "postgres": "module.exports = () => {};", "mongodb": "module.exports = { Collection: class {} };"}.items():
        os.makedirs(os.path.join(top, "node_modules", name))
        with open(os.path.join(top, "node_modules", name, "index.js"), "w") as h:
            h.write(code)
    with open(os.path.join(top, "p.mjs"), "w") as h:
        h.write("import R from 'ioredis'; import 'postgres'; import 'mongodb'; const c = { name: 'get' }, r = new R(); r.sendCommand(c); r.sendCommand(c); r.sendCommand({ name: 'set' });")
    out = os.path.join(top, "probe")
    os.makedirs(out)
    subprocess.run(["node", "--require", os.path.join(SCRIPTS, "probes", "node.cjs"), "p.mjs"], cwd=top, check=True, env={**os.environ, "UT_OUT": out, "UT_APP": top})
    ev = f.u.lines(os.path.join(out, os.listdir(out)[0]))
    assert [e["sql"] for e in ev if e["k"] == "db"] == ["get", "set"], "a command sent again must count once"
    assert {e["name"] for e in ev if e["k"] == "unwatched"} == {"postgres", "mongodb"} and [e["name"] for e in ev if e["k"] == "watched"] == ["ioredis"], ev

    # MongoDB from driver 8 on goes through our own hook. A stand-in driver with the one method that it wraps
    lib = os.path.join(top, "mongo", "node_modules", "mongodb", "lib")
    os.makedirs(os.path.join(lib, "cmap"))
    for name, code in {"../package.json": '{"name":"mongodb","version":"8.0.0","main":"lib/index.js"}', "index.js": "module.exports = require('./cmap/connection.js');",
                       "cmap/connection.js": "exports.Connection = class { async command(ns, cmd) { if (cmd.find === 'bad') throw Object.assign(new Error('x'), { codeName: 'Broken' }); return { ok: cmd.txnNumber }; } };",
                       "../../../app.js": """const { Connection } = require('mongodb'), c = new Connection();
require('http').createServer(async (q, r) => { let ok = 0; if (q.url === '/list') for (let i = 0; i < 6; i++) ok += (await c.command('d.$cmd', { find: 'people', filter: { email: 'ann@example.com' + i }, lsid: i, txnNumber: 1n })).ok === 1n;
  if (q.url === '/list') { await c.command('admin', { hello: 1 }); await c.command('d', { getMore: 5n, collection: 'people' }); await c.command('d', { find: 'bad' }).catch(() => {}); } r.end(String(ok)); }).listen(process.env.PORT, '127.0.0.1');"""}.items():
        with open(os.path.join(lib, name), "w", encoding="utf-8") as h:
            h.write(code)
    port = free()
    p = ut("trace", "--name", "mongo", "--url", "http://127.0.0.1:%d/" % port, "--request", "GET /list", "--", "node", "mongo/app.js", PORT=str(port))
    said = p
    assert "find people x6" in said and "getMore people" in said and "hello" not in said and "Broken" in said and "[N+1]" in said, said
    assert not any(b"ann@example.com" in open(os.path.join(d, f), "rb").read() for d, _, fs in os.walk(os.path.join(top, ".ultimate-testing")) for f in fs), "a value from a MongoDB query was saved"
    print("ok" if redis else "ok, without the Redis parts: redis-server is not installed")


try:
    main()
finally:
    shutil.rmtree(top, ignore_errors=True)
