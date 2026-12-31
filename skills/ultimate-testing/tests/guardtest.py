#!/usr/bin/env python3
"""Checks the live database guard: what counts as live, what stops, and which reads are refused. Run: python3 tests/guardtest.py
Set UT_PG_TEST to a folder with @electric-sql/pglite, @electric-sql/pglite-socket and pg in node_modules to also read a real PostgreSQL."""
import json, os, socket, subprocess, sys, tempfile, time

os.environ.setdefault("UT_TELEMETRY", "off")

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
sys.path.insert(0, SCRIPTS)
sys.dont_write_bytecode = True
import guard  # noqa: E402

# ---------- which host does a setting lead to
P = "s3cr" + "3t"
for name, value, want in (
        ("DATABASE_URL", "postgres://app:%s@db.shop.com:5432/x" % P, ["db.shop.com"]), ("X", "postgresql+psycopg://a:b@10.0.0.4/x", ["10.0.0.4"]), ("X", "mongodb+srv://a:b@c0.ab.mongodb.net/x", ["c0.ab.mongodb.net"]),
        ("X", "mongodb://a:b@one.x.com:27017,two.x.com:27018/x", ["one.x.com", "two.x.com"]), ("X", "jdbc:postgresql://db.x.com/x", ["db.x.com"]), ("X", "jdbc:sqlserver://db.x.com:1433;databaseName=x", ["db.x.com"]),
        ("DATABASE_URL", "postgres://a:p@ss@db.x.com/x", ["db.x.com"]), ("DB_DSN", "host=db.x.com user=a password=b", ["db.x.com"]), ("DB_DSN", "app:pw@tcp(db.x.com:3306)/shop", ["db.x.com"]), ("PGHOST", "db.x.com", ["db.x.com"]),
        ("DB_HOST", "db", ["db"]), ("SUPABASE_URL", "https://abc.supabase.co", ["abc.supabase.co"]), ("SHOP_REDIS_URL", "rediss://:x@r.upstash.io:6379", ["r.upstash.io"]), ("DATABASE_URL_UNPOOLED", "postgres://a@n.neon.tech/x", ["n.neon.tech"]),
        ("SPRING_DATASOURCE_URL", "jdbc:mysql://m.x.com:3306/a", ["m.x.com"]), ("REDIS_HOST", "[::1]:6379", ["::1"]), ("ConnectionStrings", "Server=tcp:a.database.windows.net,1433;Database=x", ["a.database.windows.net"]),
        ("DB_CONNECTION", "mysql", []), ("DB_CONNECTION", "Server=a.x.net;Database=x", ["a.x.net"]), ("POSTGRES_IMAGE", "postgres:16", []), ("DATABASE_URL", "file:./dev.db", []), ("DATABASE_URL", "sqlite:///x.db", []), ("DATABASE_URL", "", []),
        ("DB_PORT", "5432", []), ("DATABASE_URL", "postgres://u:p@localhost/x?host=db.x.com", ["localhost", "db.x.com"]), ("DATABASE_URL", "postgres://u:p@localhost/x?host=/cloudsql/a:b:c", ["localhost", "cloudsql"]),
        ("DATABASE_URL", "postgres:///x?host=/var/run/postgresql", []), ("REDIS_URL", "redis://:ab/cd=@cache.x.com", ["cache.x.com"]), ("DATABASE_URL", "postgres://u:p@/x", [guard.UNREADABLE]), ("RDS_HOSTNAME", "a.rds.amazonaws.com", ["a.rds.amazonaws.com"]),
        ("SQS_QUEUE_URL", "https://sqs.eu.amazonaws.com/1/q", ["sqs.eu.amazonaws.com"]), ("CACHE_HOST", "c.x.com", ["c.x.com"]), ("DB_SERVER_VERSION", "8.0", []), ("DB_CONNECTION_TIMEOUT", "1.5", []), ("DB_HOST", "null", []),
        ("DB_DSN", "root:pw@unix(/tmp/mysql.sock)/shop", []), ("ELASTIC_APM_SERVER_URL", "https://apm.x.com", []), ("API_URL", "https://api.x.com", []), ("PGHOST", "/var/run/postgresql", []), ("DB_NAME", "shop.main", [])):
    got = [h for h, _ in guard.hosts_in(value, guard.named(name))]
    assert got == want, (name, value, got)
assert guard.near("127.0.0.1", ()) and guard.near("db", {"db"}) and not guard.near("db", set()) and not guard.near("localhost.evil.com", ()) and not guard.near("10.0.0.4", ()) and not guard.near("127.0.0.1.x.com", ())

# ---------- which statements may run on a live database
for sql in ("SELECT id FROM orders WHERE user_id = 7 LIMIT 10", "select count(*) from orders where day = '2026-01-01' limit 1", "WITH a AS (SELECT id FROM t WHERE id IN (1,2)) SELECT id FROM a LIMIT 5", "SELECT max(created_at) FROM o LIMIT 1",
            "SELECT date_trunc('day', t) d, count(*) FROM o WHERE t > now() - interval '7 days' GROUP BY 1 ORDER BY 1 LIMIT 31", "SELECT 'drop table x; --' AS a FROM t LIMIT 1", "SELECT replace(a, 'x', 'y') FROM t WHERE id = 1 LIMIT 1",
            'SELECT "update" FROM t WHERE id = 1 LIMIT 1', "SELECT cast(a AS numeric(10,2)) FROM t WHERE id = 1 LIMIT 1", "SELECT updated_at, deleted FROM t WHERE id = 1 LIMIT 1"):
    assert guard.refuse(sql) == "", (sql, guard.refuse(sql))
for sql in ("DELETE FROM orders", "UPDATE t SET a = 1", "SELECT 1; DROP TABLE t", "WITH x AS (DELETE FROM t RETURNING id) SELECT id FROM x LIMIT 1", "SELECT id INTO n FROM t LIMIT 1", "SELECT id FROM t WHERE id = 1 FOR UPDATE",
            "SELECT id FROM t LIMIT 1 FOR SHARE", "SELECT pg_sleep(9) LIMIT 1", "SELECT pg_terminate_backend(3) LIMIT 1", 'SELECT "pg_sleep"(9) LIMIT 1', "SELECT pg_catalog.pg_sleep(9) LIMIT 1", "SELECT nextval('s') LIMIT 1", "SELECT pg_sleep/**/(9) LIMIT 1",
            "SELECT dblink('x', 'y') LIMIT 1", "SELECT id FROM (SELECT 1) a, pg_sleep(5) AS (x) LIMIT 1", "SELECT id FROM t", "SELECT id FROM t LIMIT 5000", "SELECT id FROM t LIMIT 10 OFFSET 90000", "SELECT * FROM t LIMIT 1", "SELECT t.* FROM t LIMIT 1",
            "SELECT id, * FROM t LIMIT 1", "EXPLAIN ANALYZE SELECT 1", "COPY t TO PROGRAM 'x'", "CALL f()", "SELECT \"'\" , sleep(5), \"'\" LIMIT 1", "SELECT '\\' , sleep(5), ' LIMIT 1", "SELECT $$a$$ LIMIT 1", "SELECT 'a LIMIT 1", "SELECT get_lock('a', 9) LIMIT 1",
            "SELECT load_file('/etc/passwd') LIMIT 1", "SELECT id FROM t LIMIT 1 -- x", "", "SELECT id FROM t LIMIT 1 INTO OUTFILE '/x'",
            "WITH RECURSIVE a AS (SELECT 1) SELECT id FROM a LIMIT 1", "SELECT id, api_password FROM t WHERE id = 1 LIMIT 1", 'SELECT "resetToken" FROM t WHERE id = 1 LIMIT 1'):
    assert guard.refuse(sql), "must be refused: " + sql
one = guard.shape("SELECT a FROM t WHERE id = 7 LIMIT 1")
assert one == guard.shape("select a  from t where id = 812 LIMIT 1") and one != guard.shape("SELECT a FROM t WHERE name = 7 LIMIT 1") and one == guard.shape("SELECT b AS c FROM t WHERE id = 7 LIMIT 1") and guard.shape("SELECT a FROM t WHERE id IN (1,2,3) LIMIT 9") == guard.shape("SELECT a FROM t WHERE id IN (4) LIMIT 9")

# ---------- how much a plan reads
step = lambda kind, rows, table=None, cost=(0, 100), **k: dict({"Node Type": kind, "Plan Rows": rows, "Startup Cost": cost[0], "Total Cost": cost[1]}, **({"Relation Name": table} if table else {}), **k)
assert guard.cost_pg(step("Seq Scan", 1, "big", Filter="x"), {"big": 5e6})[0] == 5e6, "one row found, but all are read"
assert guard.cost_pg(step("Seq Scan", 1, "new"), {})[1][0] > guard.BIG, "an unknown size is not small"
assert guard.cost_pg(step("Index Scan", 300, "big", Filter="x"), {"big": 60000})[0] == 60000, "what a filter throws away was read too"
assert guard.cost_pg(step("Nested Loop", 6250000, Plans=[step("Seq Scan", 50, "u"), step("Materialize", 50, Plans=[step("Seq Scan", 50, "u")])]), {"u": 50})[1][0] > guard.BIG, "rows made out of nothing"
last = step("Limit", 10, cost=(0, 0.5), Plans=[step("Index Scan", 5e6, "big", cost=(0, 250000))])
assert guard.cost_pg(last, {"big": 5e6})[0] < 100, "the newest 10 rows through an index are cheap"
last["Plans"][0]["Filter"] = "x"
assert guard.cost_pg(last, {"big": 5e6})[0] == 5e6, "with a filter the limit may never be reached"
assert guard.cost_pg(step("Limit", 10, cost=(90, 91), Plans=[step("Sort", 5e6, cost=(90, 100), Plans=[step("Index Scan", 5e6, "big")])]), {})[0] >= 5e6, "a sort reads all before the limit"
assert guard.cost_pg(step("Nested Loop", 1, Plans=[step("Index Scan", 3000, "a"), step("Seq Scan", 50, "b")]), {"b": 500})[0] == 3000 + 3000 * 500, "a scan inside a loop"
assert guard.cost_my([[1, "SIMPLE", "o", None, "ALL", None, None, None, None, 900000, 10, ""]])[1] == (900000, "full table scan on o")
assert guard.cost_my([[1, "SIMPLE", "o", "ref", "k", "k", "4", "const", 900, ""], [1, "SIMPLE", "i", "ref", "k", "k", "4", "o.id", 300, ""]])[0] == 900 + 270000, "MariaDB, and a join multiplies"


def ut(*a, data=None, code=0, cwd=None, **env):
    e = {k: v for k, v in os.environ.items() if k not in ("UT_ROOT", "UT_RUN", "UT_URL") and not guard.named(k)}
    p = subprocess.run([sys.executable, os.path.join(SCRIPTS, "ut.py"), *a], input=data or "", capture_output=True, text=True, cwd=cwd or repo, env=dict(e, **env))
    out = p.stdout + p.stderr
    assert p.returncode == code, (a, p.returncode, out)
    assert P not in out, "a password was printed: " + out
    return out


with tempfile.TemporaryDirectory() as tmp:
    repo = os.path.realpath(tmp) + "/shop"
    os.makedirs(repo + "/api/src")

    def write(p, s):
        with open(repo + "/" + p, "w") as f:
            f.write(s)
    subprocess.run(["git", "init", "-q", repo], check=True)
    live = "postgres://app:%s@db.shop.example.com:5432/shop" % P
    write(".env.example", "DATABASE_URL=" + live), write("api/.env", "# x\nexport DATABASE_URL=\"%s\" # live\nPORT=3000\nREPLICA_DB_URL=${DATABASE_URL}\n" % live)
    out = ut("init", "--feature", "pay")
    assert "LIVE DATABASE" in out and "DATABASE_URL in api/.env leads to db.shop.example.com" in out and "REPLICA_DB_URL" in out and "example\n" not in out, out
    ut("db", code=1)
    go = ("exec", "--name", "x", "--", "sh", "-c", "touch ran; echo URL=$DATABASE_URL")
    assert "Nothing was started" in ut(*go, code=2) and not os.path.exists(repo + "/ran"), "the program must not start"
    write(".ultimate-testing/flows.json", json.dumps({"flows": [{"id": "pay", "name": "Pay", "priority": "P0", "files": ["api/**"], "check": "touch ran"}]}))
    ut("gate", code=2), ut("replay", "x", "--shows", "touch ran", code=2)
    ut("serve", "--name", "a", "--", "touch", "ran", code=2), ut("startup", "--name", "a", "--", "touch", "ran", code=2)
    assert not os.path.exists(repo + "/ran")
    # the way out: a local address for every program, never a remote one
    assert "refused" in ut("db", "use", "DATABASE_URL", data=live, code=2)
    ut("db", "use", "DATABASE_URL", data="postgres://localhost:1/shop_test"), ut("db", "use", "REPLICA_DB_URL", data="postgres://localhost:1/shop_test")
    assert "URL=postgres://localhost:1/shop_test" in ut(*go) and "is set for tests" in ut("db")
    ut("gate"), ut("db", "use", "DATABASE_URL", data=""), ut(*go, code=2)
    ut("db", "test-host", "db.shop.example.com"), ut(*go)
    write(".ultimate-testing/db.json", "{\"use\": {}, \"test_hosts\": {}, \"not_used\": {}}"), write("api/.env", "PORT=3000\n")
    ut(*go)
    # an address inside a command, a plan or a check
    ut("exec", "--name", "x", "--", "psql", live, code=2)
    assert "never write to a live store" in ut("plan", data=json.dumps([{"id": "a", "name": "A", "area": "flows", "layer": "e2e", "priority": "P1", "cmd": "psql redis://cache.example.com"}]), code=2)
    write(".ultimate-testing/flows.json", json.dumps({"flows": [{"id": "pay", "name": "Pay", "priority": "P0", "check": "psql mysql://db.example.com/x"}]}))
    ut("gate", code=2)
    write(".ultimate-testing/flows.json", json.dumps({"flows": []}))
    ut(*go, code=2, REDIS_URL="redis://cache.example.com:6379")
    # compose names and config files
    write("api/.env", "DB_HOST=db\n"), ut(*go, code=2)
    write("docker-compose.yml", "services:\n  db:\n    image: postgres:16\n    environment:\n      cache: x\n  web:\n    image: x\nvolumes:\n  data:\n"), ut(*go)
    write("api/.env", "DB_HOST=image\n"), ut(*go, code=2)
    write("api/.env", ""), write("api/src/application.yml", "spring:\n  datasource:\n    url: jdbc:postgresql://pg.example.com/x\n  # redis://old.example.com\n"), write("api/src/application-prod.yml", "url: jdbc:postgresql://prod.example.com/x\n")
    out = ut(*go, code=2)
    assert "pg.example.com" in out and "prod.example" not in out and "old.example" not in out, out
    ut("db", "not-used", "pg.example.com", code=2), ut("db", "not-used", "other.example.com", "--why", "x", code=2), ut("db", "not-used", "pg.example.com", "--why", "the test profile uses H2"), ut(*go)
    ut("covered", "files,flows", "all", "na", "--why", "self test"), ut("finish", "--force")
    run = open(repo + "/.ultimate-testing/current").read()
    assert "the test profile uses H2" in open(repo + "/.ultimate-testing/runs/%s/REPORT.md" % run).read(), "the report names what was let through"
    # ---------- every command that starts something goes through one door
    for f in ("api/.env", "api/src/application.yml", "api/src/application-prod.yml", "docker-compose.yml"):
        os.remove(repo + "/" + f)
    os.path.exists(repo + "/ran") and os.remove(repo + "/ran")
    ut("init", "--feature", "doors"), write("f.py", "def f(x):\n    return x\n")
    subprocess.run(["git", "-C", repo, "add", "f.py"], check=True), subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x"], check=True)
    write(".env", "DATABASE_URL=%s\n" % live)
    known = set(subprocess.run([sys.executable, os.path.join(SCRIPTS, "ut.py"), "help"], capture_output=True, text=True, cwd=repo).stdout.split("{")[1].split("}")[0].split(","))
    assert guard.QUIET <= known, "no such command: %s" % (guard.QUIET - known)
    for a in (("function", "f.py:f", "--inputs", "[[1]]"), ("bisect", "--good", "HEAD", "--check", "touch ran"), ("mutate", "--cwd", ".", "--test", "touch ran"), ("leak", "--name", "x", "--live", "touch ran", "http://localhost:1/"), ("run",), ("load", "http://localhost:1/", "--name", "x")):
        out = ut(*a, code=2)
        assert "LIVE DATABASE" in out, (a, out)
    assert not os.path.exists(repo + "/ran")
    ut("db", "use", "DATABASE_URL", data="postgres://localhost:1/t")
    write("f.py", "import os\ndef f(x):\n    return os.environ.get('DATABASE_URL')\n")
    assert "localhost:1/t" in ut("exec", "--name", "y", "--", sys.executable, "-c", "import f; print(f.f(1))")
    ut("db", "use", "DATABASE_URL", data=""), os.remove(repo + "/.env")

    # ---------- how real projects write it. True: must stop. False: must not
    R = "db.example.com"
    url = "postgres://u:%s@%s/x" % (P, R)
    cases = [
        ("rails host", {"config/database.yml": "default: &d\n  adapter: postgresql\ndevelopment:\n  <<: *d\n  host: %s\n" % R}, True), ("rails, only production", {"config/database.yml": "development:\n  adapter: postgresql\n  host: localhost\nproduction:\n  adapter: postgresql\n  host: %s\n  url: %s\n" % (R, url)}, False),
        ("rails env", {"config/database.yml": "development:\n  adapter: postgresql\n  host: <%= ENV['DB_HOST'] %>\n"}, False), ("django", {"shop/settings.py": "DATABASES = {\n    'default': {\n        'ENGINE': 'django.db.backends.postgresql',\n        'HOST': '" + R + "',\n    }\n}\n"}, True),
        ("django local", {"shop/settings.py": "DATABASES = {\n    'default': {\n        'ENGINE': 'django.db.backends.postgresql',\n        'HOST': '127.0.0.1',\n    }\n}\nEMAIL_HOST = 'smtp.example.com'\nALLOWED_HOSTS = ['www.example.com']\n"}, False),
        ("django code", {"shop/settings.py": "DATABASES = {\n    'default': {\n        'HOST': os.environ['DB_HOST'],\n    }\n}\n"}, False), ("django folder", {"shop/settings/local.py": "CACHE = 'redis://%s/1'\n" % R}, True),
        ("spring redis", {"src/main/resources/application.properties": "spring.data.redis.host=%s\n" % R}, True), ("spring kafka", {"src/main/resources/application.yml": "spring:\n  kafka:\n    bootstrap-servers: %s:9092\n" % R}, True),
        ("spring default", {"src/main/resources/application.yml": "spring:\n  datasource:\n    url: jdbc:postgresql://${DB_HOST:localhost}:5432/x\nserver:\n  address: 10.0.0.9\n"}, False), (".net", {"appsettings.json": '{\n  "ConnectionStrings": {\n    "DefaultConnection": "Server=tcp:%s,1433;Database=x"\n  }\n}\n' % R}, True),
        (".net local", {"appsettings.json": '{\n  "ConnectionStrings": {\n    "DefaultConnection": "Server=localhost;Database=x"\n  },\n  "Api": {\n    "Url": "https://api.example.com"\n  }\n}\n'}, False), ("go yaml", {"config.yaml": "database:\n  host: %s\n  port: 5432\nhttp:\n  host: shop.example.com\n" % R}, True),
        ("elixir", {"config/config.exs": "config :shop, ShopWeb.Endpoint,\n  pubsub_server: Shop.PubSub.Main,\n  database: 1\n"}, False), ("web host only", {"config.yaml": "database:\n  host: localhost\nhttp:\n  host: shop.example.com\n"}, False), ("node config", {"config/default.json": '{\n  "db": {\n    "host": "%s"\n  }\n}\n' % R}, True), ("prisma", {"prisma/schema.prisma": 'datasource db {\n  url = "%s"\n}\n' % url}, True),
        ("prisma env", {"prisma/schema.prisma": 'datasource db {\n  url = env("DATABASE_URL")\n}\n'}, False), ("script", {"package.json": '{"scripts": {\n"dev": "DATABASE_URL=%s next dev"\n}}\n' % url}, True), ("package links", {"package.json": '{\n"repository": {"url": "https://github.com/x/db"},\n"dependencies": {"redis": "4"}\n}\n'}, False),
        ("compose env", {"docker-compose.yml": "services:\n  web:\n    image: x\n    environment:\n      DATABASE_URL: %s\n" % url}, True), ("deep env", {"apps/a/b/c/.env": "DATABASE_URL=%s\n" % url}, True), ("odd env name", {".env-local": "DATABASE_URL=%s\n" % url}, True),
        ("next, local wins", {"package.json": '{"dependencies": {"next": "15"}}', ".env": "DATABASE_URL=%s\n" % url, ".env.local": "DATABASE_URL=postgres://localhost/x\n"}, False), ("plain dotenv, .env.local is not read", {"package.json": "{}", ".env": "DATABASE_URL=%s\n" % url, ".env.local": "DATABASE_URL=postgres://localhost/x\n"}, True),
        ("next, local is live", {"package.json": '{"dependencies": {"next": "15"}}', ".env": "DATABASE_URL=postgres://localhost/x\n", ".env.local": "DATABASE_URL=%s\n" % url}, True), ("production file", {".env.production": "DATABASE_URL=%s\n" % url, ".env": "DATABASE_URL=postgres://localhost/x\n"}, False),
        ("compose below", {"infra/docker-compose.yml": "services:\n  db:\n    container_name: shop-pg\n    image: postgres\n", ".env": "DB_HOST=db\nREDIS_HOST=shop-pg\n"}, False), ("filled in later", {".env": "DATABASE_URL=postgres://u:p@${DBH}/x\nDBH=%s\n" % R}, True), ("laravel", {".env": "DB_CONNECTION=mysql\nDB_HOST=%s\nMAIL_HOST=smtp.example.com\n" % R}, True),
        ("laravel local", {".env": "DB_CONNECTION=mysql\nDB_HOST=127.0.0.1\nCACHE_DRIVER=redis\nREDIS_HOST=127.0.0.1\nMAIL_HOST=smtp.example.com\nBROADCAST_DRIVER=log\nQUEUE_CONNECTION=sync\nSESSION_DRIVER=file\nAPP_URL=https://shop.example.com\n"}, False)]
    con = "Server=%s;Database=a" % R
    cases += [
        ("compose list", {"docker-compose.yml": "services:\n  web:\n    environment:\n      - DB_HOST=%s\n" % R}, True), ("compose map", {"docker-compose.yml": "services:\n  web:\n    environment:\n      DB_HOST: %s\n" % R}, True),
        ("compose own db", {"docker-compose.yml": "services:\n  web:\n    environment:\n      DB_HOST: db\n      - REDIS_HOST=${REDIS_HOST:-db}\n  db:\n    image: postgres:16\n"}, False),
        ("compose loads .env.prod", {"docker-compose.yml": "services:\n  web:\n    env_file: .env.prod\n", ".env.prod": "DATABASE_URL=%s\n" % url}, True), ("compose loads a list", {"docker-compose.yml": "services:\n  web:\n    env_file:\n      - .env.prod\n    image: x\n", ".env.prod": "DATABASE_URL=%s\n" % url}, True),
        ("django fallback", {"shop/settings.py": "DATABASES = {\n    'default': {\n        'ENGINE': 'x',\n        'HOST': os.environ.get('DB_HOST', '%s'),\n    }\n}\n" % R}, True),
        ("django fallback not used", {"shop/settings.py": "DATABASES = {\n    'default': {\n        'HOST': os.environ.get('DB_HOST', '%s'),\n    }\n}\n" % R, ".env": "DB_HOST=localhost\n"}, False),
        ("django local fallback", {"shop/settings.py": "DATABASES = {\n    'default': {\n        'HOST': os.environ.get('DB_HOST', 'localhost'),\n    }\n}\n"}, False),
        ("js fallback", {"config/db.js": "module.exports = {\n  host: process.env.DB_HOST || '%s',\n}\n" % R}, True), ("typeorm", {"src/data-source.ts": "export const db = new DataSource({\n  type: 'postgres',\n  host: '%s',\n})\n" % R}, True),
        ("db.ts in one line", {"src/db.ts": "export const pool = new Pool({ host: '%s', port: 5432 })\n" % R}, True), ("db.ts local", {"src/db.ts": "export const pool = new Pool({ host: process.env.DB_HOST ?? 'localhost' })\n"}, False),
        ("db.py code", {"shop/db.py": "def connect(args):\n    return open_db(host=args.host, database=args.name)\n"}, False),
        (".net names", {".env": "ConnectionStrings__Default=%s\n" % con}, True), ("conn name", {".env": "DB_CONN=%s\n" % con}, True), (".net default", {"appsettings.json": '{\n  "ConnectionStrings": {\n    "Default": "%s"\n  }\n}\n' % con}, True),
        (".net localdb", {"appsettings.json": '{\n  "ConnectionStrings": {\n    "Default": "Server=(localdb)\\\\mssqllocaldb;Database=a"\n  }\n}\n'}, False)]
    keep = {k: os.environ.pop(k) for k in list(os.environ) if guard.named(k)}
    wrong = []
    for name, made, want in cases:
        with tempfile.TemporaryDirectory(dir=os.path.dirname(repo)) as one:
            for p, text in made.items():
                os.makedirs(os.path.dirname(os.path.join(one, p)), exist_ok=True)
                with open(os.path.join(one, p), "w") as f:
                    f.write(text)
            guard.u.ROOT, guard.u.HOME = one, os.path.join(one, ".ultimate-testing")
            bad = guard.scan()
            assert P not in guard.tell(bad), name
            wrong += [(name, "must stop" if want else "must not stop", [(x["name"], x["where"], x["key"]) for x in bad])] if bool(bad) != want else []
            if name == "production file":
                assert guard.scan(text="-- npm run build && next start"), "a production start reads the production file"
                assert guard.scan(text="-- node --env-file=.env.production app.js") and guard.scan(text="-- sh -c '. ./.env.production; node app.js'") and not guard.scan(text="-- node --env-file=.env app.js"), "a file that the command names is read"
    assert not wrong, "\n".join(map(str, wrong))
    guard.u.ROOT, guard.u.HOME = repo, repo + "/.ultimate-testing"
    for text, want in (("psql -h db.example.com -U a", 1), ("mysql -hdb.example.com x", 1), ("redis-cli -h localhost get a", 0), ("DB_HOST=db.example.com npm test", 1), ("DB_HOST=localhost npm test", 0), ("curl https://example.com -h x", 0), ("DB_HOST=$H npm test", 0),
                       ("DOCKER_HOST=ssh://me@box.example.com docker compose up", 1), ("docker -H tcp://box.example.com:2375 ps", 1), ("docker -H unix:///var/run/docker.sock ps", 0), ("docker run -h web img", 0), ("app --db-host db.example.com", 1), ("app --db-host localhost", 0),
                       ("app --host 0.0.0.0", 0), ("psql 'host=db.example.com dbname=x'", 1), ("psql 'host=localhost dbname=x'", 0), ("psql service=prod", 1)):
        assert len(guard.command(text)) == want, (text, guard.command(text))

    # ---------- a local port that ssh passes on. The listener is only named ssh
    lines = "import socket, sys\ns = socket.socket(); s.bind(('127.0.0.1', 0)); s.listen(); print(s.getsockname()[1], flush=True); sys.stdin.read()"
    if guard.shutil.which("lsof"):
        real = guard.TUNNEL
        p = subprocess.Popen([sys.executable, "-c", lines], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        port = p.stdout.readline().strip()
        guard.TUNNEL = guard.re.compile("python", guard.re.I)
        for text in ("DATABASE_URL=postgres://localhost:%s/x\n" % port, "DB_HOST=127.0.0.1\nDB_PORT=%s\n" % port, "PGHOST=localhost\nPGPORT=%s\n" % port):
            write(".env", text)
            assert [x["why"] for x in guard.scan()] != [], text
        assert guard.command("psql postgres://localhost:%s/x" % port)
        guard.TUNNEL = real
        guard.ports.clear()
        assert guard.scan() == [], "any other program on a local port is fine"
        p.communicate(), os.remove(repo + "/.env")
    os.environ.update(keep)
    began = time.monotonic()
    guard.u.ROOT = repo
    guard.scan()
    assert time.monotonic() - began < 1, "the guard runs before each program, so it must be quick"

    pg = os.environ.get("UT_PG_TEST")
    if pg:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        write("api/src/application.yml", "")
        with open(repo + "/server.mjs", "w") as f:
            f.write("""import {createRequire} from 'module'; import {pathToFileURL as u} from 'url'; const q=createRequire(process.argv[2]+'/x.js');
const {PGlite}=await import(u(q.resolve('@electric-sql/pglite'))), {PGLiteSocketServer}=await import(u(q.resolve('@electric-sql/pglite-socket')));
const db=await PGlite.create(); await db.exec(`create table users(id int primary key, email text, note text); create table orders(id int primary key, user_id int, total int);
create view slow as select id, pg_sleep(0.5)::text as z from users; insert into users select g, 'u'||g||'@example.com', 'n' from generate_series(1,50) g; insert into orders select g, g%50, g from generate_series(1,60000) g; create index on orders(user_id); analyze;`);
await new PGLiteSocketServer({db, port:+process.argv[3], host:'127.0.0.1'}).start(); console.log('up');""")
        os.symlink(os.path.join(os.path.realpath(pg), "node_modules"), repo + "/node_modules")
        srv = subprocess.Popen(["node", repo + "/server.mjs", os.path.realpath(pg), str(port)], stdout=subprocess.PIPE, text=True)
        try:
            assert srv.stdout.readline().strip() == "up"
            ut("init", "--feature", "reads")
            write("api/.env", "DATABASE_URL=postgres://postgres:postgres@localhost:%d/postgres\n" % port)
            ask = lambda sql, code=0, *a: ut("db", "read", "DATABASE_URL", *a, data=sql, code=code)
            ask("SELECT count(*) FROM orders LIMIT 1", 2)
            assert "refused: it would read about 60000 rows" in ask("SELECT id FROM orders WHERE total = 5 LIMIT 5", 2)
            out = ask("SELECT u.email, count(*) FROM users u JOIN orders o ON o.user_id = u.id WHERE u.id = 7 GROUP BY u.email LIMIT 5")
            assert "(email)\t1200" in out and "read-only" in out and "@example" not in out, out
            assert out.count("\n") == 2 and "60000" in ask("SELECT id FROM orders ORDER BY id DESC LIMIT 3"), "the newest rows through the key are cheap"
            for i in (1, 2, 3):
                ask("SELECT total FROM orders WHERE id = %d LIMIT 1" % i)
            assert "4 of the same kind" in ask("SELECT total FROM orders WHERE id = 4 LIMIT 1", 2) and "4 rows" in ask("SELECT total FROM orders WHERE id IN (1,2,3,4) LIMIT 9")
            assert "is a view" in ask("SELECT id FROM slow LIMIT 5", 2) and "refused" in ask("SELECT a.id FROM users a, users b, users c, users d LIMIT 5 ".replace("SELECT a.id", "SELECT count(*)"), 2)
            assert "refused" in ask("SELECT id FROM orders WHERE mod(total, 1000) = 999999 ORDER BY id LIMIT 1", 2), "an index scan whose filter throws all rows away"
            assert "example.com" not in ask("SELECT cast(email AS numeric) FROM users WHERE id = 1 LIMIT 1", 2), "the text of an error can hold a value"
            assert "the database said" in ask("SELECT nope FROM users WHERE id = 1 LIMIT 1", 2)
            # behind the words: the connection itself refuses to write, and stops when the read-only line fails
            url = "postgres://postgres:postgres@localhost:%d/postgres" % port
            raw = lambda sqls: json.loads(subprocess.run(["node", os.path.join(SCRIPTS, "follow", "query.cjs")], input=json.dumps({"url": url, "root": repo, "sql": sqls, "strict": True}), capture_output=True, text=True, check=True).stdout)
            assert "read-only" in raw(["BEGIN READ ONLY", "DELETE FROM orders"])[-1]["error"] and len(raw(["BEGIN READ NOTHING", "DELETE FROM orders"])) == 1
            assert raw(["SELECT count(*) FROM orders"])[0][0][0] == "60000"
            write("api/.env", "DATABASE_URL=postgres://postgres@db.example.com:%d/postgres\n" % port)
            assert "Show the user the exact query" in ask("SELECT id FROM orders WHERE id = 1 LIMIT 1", 2)
            write("api/.env", "DATABASE_URL=postgres://postgres:postgres@localhost:%d/postgres?host=db.example.com\n" % port)
            assert "db.example.com" in ask("SELECT id FROM orders WHERE id = 1 LIMIT 1", 2, "--allow-host", "localhost"), "a yes for one host is not a yes for the one behind it"
        finally:
            srv.terminate(), srv.wait()
print("live database guard: ok" + ("" if os.environ.get("UT_PG_TEST") else ", without a real PostgreSQL"))
