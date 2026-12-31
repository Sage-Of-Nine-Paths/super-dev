"""`ut trace`: follow one click from the browser through the server to the database, cache and other services.

OpenTelemetry records the calls. This file starts the app with it, receives the calls on this machine, reads test databases
before and after each step, looks for known problems and prints one tree per step. Values are replaced before anything is saved.
"""
import collections, fcntl, hashlib, http.client, http.server, gzip, json, os, re, secrets, shutil, signal, socket, sqlite3, struct
import subprocess, sys, threading, time, urllib.parse
from types import SimpleNamespace

import ut as u

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "follow")
SALT = secrets.token_bytes(16)  # new each run, so a saved hash cannot be turned back into a value
ROWS = 20000                    # tables above this are only counted
PY = ("asgi wsgi flask django fastapi starlette tornado falcon pyramid aiohttp-server aiohttp-client requests httpx urllib urllib3 threading "
      "sqlite3 psycopg psycopg2 asyncpg pymysql mysqlclient sqlalchemy pymongo redis celery pika kafka-python").split()


def tag(*parts):
    return hashlib.sha256(SALT + "\x00".join(map(str, parts)).encode()).hexdigest()[:12]


def is_local(url):
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return "\\" not in url and (host in ("localhost", "127.0.0.1", "::1") or host.endswith((".localhost", ".test")))  # a browser reads a backslash as a slash


# ---------- values never reach the disk

def clean_sql(s, system=""):
    s = re.sub(r"--[^\n]*|/\*.*?\*/", " ", s, flags=re.S)
    s = re.sub(r"\$(\w*)\$.*?\$\1\$", "?", s, flags=re.S)
    i = s.find("\\'")
    if i >= 0:  # databases disagree on where this text ends, so drop the rest
        s = s[:max(0, s.rfind("'", 0, i))] + "? ..."
    s = re.sub(r"'(?:[^']|'')*'", "?", s)
    if system not in ("postgresql", "sqlite", "mssql", "oracle", "cockroachdb", "cassandra", "clickhouse", "redshift", "snowflake", "trino", "duckdb", "db2", "ibm.db2", "h2database"):  # there "x" is a column name. Elsewhere it can be a value, and values stay out
        s = re.sub(r'"(?:[^"\\]|\\.)*"', "?", s, flags=re.S)
    s = re.sub(r'"[^"]*[^\w".$][^"]*"', "?", s)
    s = re.sub(r"['].*", "?", s, flags=re.S)  # a quote without its partner: drop the rest
    s = re.sub(r"\b0x[0-9a-f]+\b|(?<![\w$])-?\d+(?:\.\d+)?(?:e[+-]?\d+)?\b", "?", s, flags=re.I)
    s = re.sub(r"\(\s*(?:\?|\$\d+|%s)(?:\s*,\s*(?:\?|\$\d+|%s))+\s*\)", "(?...)", s)
    s = re.sub(r"(\(\?\.\.\.\))(?:\s*,\s*\(\?\.\.\.\))+", r"\1", s)
    return re.sub(r"\s+", " ", s).strip()[:160]


def clean_key(k):
    """user:42:cart becomes user:?:?. Only the first word is safe to show."""
    p = re.split(r"([:/|])", k)
    first = p[0] if re.fullmatch(r"[A-Za-z_.\-]{1,30}", p[0]) else "?"
    return first + "".join(x if x in ":/|" else "?" for x in p[1:])


def clean_path(url):
    p = urllib.parse.urlsplit(url).path or "/"
    return "/".join(":id" if re.search(r"\d|@|%", x) or len(x) > 30 else x for x in p.split("/"))[:120]


# ---------- receiving

def proto(b):
    """Fields of one protobuf message: {number: [values]}."""
    out, i = collections.defaultdict(list), 0

    def num():
        nonlocal i
        n = s = 0
        while True:
            c = b[i]
            i += 1
            n |= (c & 127) << s
            s += 7
            if c < 128:
                return n
    while i < len(b):
        k = num()
        w = k & 7
        if w == 0:
            v = num()
        elif w == 1:
            v, i = b[i:i + 8], i + 8
        elif w == 5:
            v, i = b[i:i + 4], i + 4
        else:
            n = num()
            v, i = b[i:i + n], i + n
        out[k >> 3].append(v)
    return out


def from_proto(body):
    def text(m, k):
        return m[k][0].decode(errors="replace") if m[k] else ""

    def value(b):
        m = proto(b)
        return text(m, 1) if m[1] else bool(m[2][0]) if m[2] else m[3][0] if m[3] else struct.unpack("<d", m[4][0])[0] if m[4] else ""
    for rs in proto(body)[1]:
        for ss in proto(rs)[2]:
            for sp in proto(ss)[2]:
                m = proto(sp)
                st = proto(m[15][0]) if m[15] else {}
                at = {text(a, 1): value(a[2][0]) if a[2] else "" for a in map(proto, m[9])}
                links = [proto(x) for x in m[13]]
                yield dict(trace=m[1][0].hex(), id=m[2][0].hex(), parent=m[4][0].hex() if m[4] else "", name=text(m, 5), kind=m[6][0] if m[6] else 0,
                           start=struct.unpack("<Q", m[7][0])[0] / 1e6, end=struct.unpack("<Q", m[8][0])[0] / 1e6, failed=bool(st) and st[3] == [2], at=at,
                           links=[(x[1][0].hex(), x[2][0].hex()) for x in links if x[1] and x[2]])


def from_json(body):
    def value(v):
        return int(v["intValue"]) if "intValue" in v else next((v[k] for k in ("stringValue", "doubleValue", "boolValue") if k in v), "")
    for rs in json.loads(body).get("resourceSpans", []):
        for ss in rs.get("scopeSpans", []):
            for s in ss.get("spans", []):
                yield dict(trace=s["traceId"], id=s["spanId"], parent=s.get("parentSpanId") or "", name=s.get("name", ""), kind=s.get("kind", 0),
                           start=int(s["startTimeUnixNano"]) / 1e6, end=int(s["endTimeUnixNano"]) / 1e6, failed=s.get("status", {}).get("code") in (2, "STATUS_CODE_ERROR"),
                           at={a["key"]: value(a.get("value", {})) for a in s.get("attributes", [])},
                           links=[(x["traceId"], x["spanId"]) for x in s.get("links", [])])


class Receiver:
    """Takes calls from any OpenTelemetry sender on this machine. Keeps them in memory only."""
    def __init__(self):
        me = self
        self.spans, self.last, self.bad = [], time.time(), None

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                if "chunked" in self.headers.get("Transfer-Encoding", ""):
                    b = b""
                    while True:
                        n = int(self.rfile.readline().split(b";")[0], 16)
                        b += self.rfile.read(n)
                        self.rfile.readline()
                        if not n:
                            break
                else:
                    b = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                try:
                    if self.headers.get("Content-Encoding") == "gzip":
                        b = gzip.decompress(b)
                    if self.path.endswith("/traces"):
                        me.spans += list((from_json if "json" in self.headers.get("Content-Type", "") else from_proto)(b))
                        me.last = time.time()
                except Exception as e:
                    me.bad = repr(e)[:120]
                self.send_response(200)
                self.send_header("Content-Type", self.headers.get("Content-Type", "application/json"))
                self.send_header("Content-Length", "2" if "json" in self.headers.get("Content-Type", "") else "0")
                self.end_headers()
                if "json" in self.headers.get("Content-Type", ""):
                    self.wfile.write(b"{}")

            def log_message(self, *a):
                pass
        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.http.server_address[1]
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


def call_of(s):
    """One recorded call in plain, clean form. None for the framework's own inner steps."""
    at, k = s["at"], s["kind"]

    def get(*names):
        return next((at[n] for n in names if at.get(n) not in (None, "")), "")
    system = str(get("db.system.name", "db.system")).lower()
    system = {"postgres": "postgresql", "microsoft.sql_server": "mssql", "mariadb": "mysql", "valkey": "redis"}.get(system, system)
    status = get("http.response.status_code", "http.status_code")
    c = dict(id=s["id"], parent=s["parent"], trace=s["trace"], start=s["start"], ms=s["end"] - s["start"], system=system, status=int(status or 0), raw="", exact=False, key="")
    raw = str(get("db.query.text", "db.statement"))
    if system == "redis":
        cmd = (raw.split() or [s["name"].split()[0] if s["name"] else "?"])[0].upper()
        words = raw.split()
        c.update(kind="cache", name=cmd, exact=len(words) > 1 and "?" not in raw and "other arguments]" not in raw, raw=raw)
        if len(words) > 1 and words[1] != "?":
            c.update(name="%s %s" % (cmd, clean_key(words[1])), key=tag(words[1]))
    elif system:
        c.update(kind="db", raw=raw)
        if system == "mongodb" or not raw and get("db.collection.name", "db.mongodb.collection"):
            table = str(get("db.collection.name", "db.mongodb.collection"))
            c["name"] = ("%s %s" % (get("db.operation.name", "db.operation") or s["name"].split(" ")[0].split(".")[-1], table)).strip()
            c["exact"] = "ut.args" in at or bool(raw) and "?" not in raw
        elif raw:
            c["name"] = clean_sql(raw, system)
            c["exact"] = "ut.args" in at or not re.search(r"\?|\$\d|%s|%\(|:\w+", raw)
        else:
            c.update(kind="pool" if re.search(r"connect|acquire|checkout", s["name"], re.I) else "db", name=clean_sql(s["name"]))
    elif k in (2, "SPAN_KIND_SERVER") or k in (3, "SPAN_KIND_CLIENT"):
        url = str(get("url.full", "http.url", "url.path", "http.target"))
        method = str(get("http.request.method", "http.method"))
        server = k in (2, "SPAN_KIND_SERVER")
        host = urllib.parse.urlsplit(url).netloc.split("@")[-1] if not server else ""
        c.update(kind="server" if server else "http", name=" ".join(x for x in (method, (str(get("http.route")) if server else "") or host + clean_path(url)) if x) if method else clean_sql(s["name"]),
                 exact=not server and method in ("GET", "HEAD"), raw=method + url)  # a body is not recorded, so two POSTs may differ
    elif k in (4, 5, "SPAN_KIND_PRODUCER", "SPAN_KIND_CONSUMER"):
        c.update(kind="queue", name=clean_key(s["name"]) if ":" in s["name"] else clean_sql(s["name"]))
    else:
        return None
    c["same"] = tag(c["kind"], raw or c["raw"], at.get("ut.args", ""))
    bad = s["failed"] or c["status"] >= (500 if c["kind"] == "server" else 400)
    c["error"] = (str(c["status"]) if c["status"] >= 400 else re.sub(r"[^\w.\-]", "", str(get("error.type", "db.response.status_code")))[:40] or "error") if bad else None
    return c


# ---------- what the stores hold

class Skip(Exception):
    pass


def digest(*x):
    return hashlib.sha256(SALT + repr(x).encode()).hexdigest()[:16]


class Store:
    """Reads one local test database or cache. Never writes."""
    def __init__(self, url, cwd, python, look=False):
        self.url, self.cwd, self.python = url, cwd, python
        if look:
            self.kind = "look"
            return
        if "://" not in url:
            url = self.url = "sqlite:///" + os.path.abspath(url)
        self.kind = {"postgres": "postgresql", "rediss": "redis", "valkey": "redis", "mariadb": "mysql", "mongodb+srv": "mongodb"}.get(url.split(":")[0], url.split(":")[0])
        if self.kind not in ("sqlite", "postgresql", "mysql", "mongodb", "redis"):
            u.die("--db reads SQLite, PostgreSQL, MySQL, MongoDB and Redis by itself. For any other store give --look \"COMMAND\" that prints its state, one `name value` on each line. See references/parts.md")
        if self.kind != "sqlite" and not is_local(url):
            u.die("refused: %s is not a local test store" % (urllib.parse.urlsplit(url).hostname or "this"))
        self.path = url[len("sqlite:///"):] if self.kind == "sqlite" else None
        if self.path and os.path.isfile(self.path) and os.path.getsize(self.path):
            with open(self.path, "rb") as f:
                if f.read(16) != b"SQLite format 3\0":
                    u.die("%s is not a SQLite file. Give --look \"COMMAND\" that prints its state, one `name value` on each line. See references/parts.md" % self.path)

    def ask(self, sql):
        """Rows for each statement, or {"error"} for one that failed."""
        if self.kind == "sqlite":
            if not os.path.isfile(self.path):
                raise Skip("no file at " + self.path)
            c = sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(self.path), uri=True, timeout=3)
            c.text_factory = bytes
            out = []
            for s in sql:
                try:
                    out.append(c.execute(s, [None] * s.count("?") if s.startswith("EXPLAIN") else []).fetchall())
                except sqlite3.Error as e:
                    out.append({"error": str(e)[:120]})
            c.close()
            return out
        ask = json.dumps({"url": self.url, "root": self.cwd, "sql": sql, "strict": getattr(self, "strict", False)})
        why = []
        if shutil.which("node") and os.path.isdir(os.path.join(self.cwd, "node_modules")):
            p = subprocess.run(["node", os.path.join(HERE, "query.cjs")], input=ask, capture_output=True, text=True, timeout=60)
            if not p.returncode:
                return json.loads(p.stdout)
            why.append(p.stderr.strip()[:80])
        p = subprocess.run([self.python, os.path.join(HERE, "query.py")], input=ask, capture_output=True, text=True, timeout=60)
        if not p.returncode:
            return json.loads(p.stdout)
        raise Skip("the project has no driver that answers (%s)" % ", ".join(w for w in why + [p.stderr.strip()[-80:]] if w))

    def look(self):
        """{table: {row: content hash} or a count}, or {key: (type, seconds to live, content hash)}"""
        if self.kind == "look":
            import effect
            try:
                rows = effect.state([self.url], SimpleNamespace(cwd=self.cwd, timeout=60), os.environ)
            except effect.Blind as e:
                raise Skip(str(e))
            out = {}
            for k, v in rows.items():  # order:17 and order:18 are two rows of order:*
                out.setdefault(re.sub(r"[^\s:/|=]*(?:\d|@)[^\s:/|=]*", "*", k)[:60], {})[digest(k)] = digest(v)
            return out
        if self.kind == "redis":
            return self.redis()
        if self.kind == "mongodb":
            if not shutil.which("node"):
                raise Skip("needs Node and the project's mongodb package")
            p = subprocess.run(["node", os.path.join(HERE, "query.cjs")], input=json.dumps({"url": self.url, "root": self.cwd, "mongo": ROWS}), capture_output=True, text=True, timeout=60)
            if p.returncode:
                raise Skip(p.stderr.strip()[:80])
            return {t: v if isinstance(v, int) else {digest(k): digest(x) for k, x in v} for t, v in json.loads(p.stdout).items()}
        if self.kind == "sqlite":
            names = [r[0].decode() for r in self.ask(["SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"])[0]]
            q = ['"%s"' % n.replace('"', '""') for n in names]
            keys = [[r[1].decode() for r in sorted(i, key=lambda r: r[5]) if r[5]] for i in self.ask(["PRAGMA table_info(%s)" % n for n in q])]
            sel = ["SELECT %s, * FROM %s LIMIT %d" % (" || '|' || ".join('quote("%s")' % c.replace('"', '""') for c in k) or "NULL", t, ROWS + 1) for t, k in zip(q, keys)]
        else:
            pg = self.kind == "postgresql"
            r = self.ask(([] if pg else ["SET SESSION group_concat_max_len = 1000000"]) + ["SELECT c.oid::regclass::text, coalesce((SELECT string_agg(quote_ident(a.attname), ',') FROM pg_index i JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
                          "WHERE i.indrelid = c.oid AND i.indisprimary), '') FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind = 'r' AND n.nspname NOT IN ('pg_catalog', 'information_schema')"
                          if pg else
                          "SELECT t.table_name, coalesce((SELECT group_concat(k.column_name) FROM information_schema.key_column_usage k WHERE k.table_schema = t.table_schema AND k.table_name = t.table_name AND k.constraint_name = 'PRIMARY'), ''), "
                          "(SELECT group_concat(concat('quote(`', c.column_name, '`)')) FROM information_schema.columns c WHERE c.table_schema = t.table_schema AND c.table_name = t.table_name) FROM information_schema.tables t WHERE t.table_schema = database() AND t.table_type = 'BASE TABLE'"])[-1]  # MySQL cuts a long column list at 1024 characters unless told otherwise
            if isinstance(r, dict):
                raise Skip(r["error"])
            names = [x[0] for x in r]
            sel = ["SELECT %s, md5(t::text) FROM %s t LIMIT %d" % ("md5(row(%s)::text)" % x[1] if x[1] else "NULL", x[0], ROWS + 1) if pg else
                   "SELECT %s, md5(concat_ws('|', %s)) FROM `%s` LIMIT %d" % ("md5(concat_ws('|', %s))" % ",".join("`%s`" % c for c in x[1].split(",")) if x[1] else "NULL", x[2], x[0], ROWS + 1) for x in r]
        out = {}
        for t, rows in zip(names, self.ask(sel)):
            if isinstance(rows, dict):
                raise Skip("%s: %s" % (t, rows["error"]))
            if len(rows) > ROWS:
                out[t] = int(self.ask(["SELECT count(*) FROM %s" % (t if self.kind == "postgresql" else '"%s"' % t if self.kind == "sqlite" else "`%s`" % t)])[0][0][0])
            elif rows and rows[0][0] is None:  # no key: a changed row shows as one removed and one added
                seen = collections.Counter(digest(r) for r in rows)
                out[t] = {(h, i): h for h, k in seen.items() for i in range(k)}
            else:
                out[t] = {digest(r[0]): digest(r[1:]) for r in rows}
        return out

    def redis(self):
        p = urllib.parse.urlsplit(self.url)
        with socket.create_connection((p.hostname, p.port or 6379), 3) as s:
            f = s.makefile("rb")

            def ask(*many):
                s.sendall(b"".join(b"*%d\r\n" % len(c) + b"".join(b"$%d\r\n%s\r\n" % (len(x), x) for x in (y if isinstance(y, bytes) else str(y).encode() for y in c)) for c in many))
                return [read() for _ in many]

            def read():
                l = f.readline().rstrip()
                if l[:1] == b"-":
                    raise Skip("Redis said " + l[1:60].decode())
                if l[:1] == b"$":
                    return None if l == b"$-1" else f.read(int(l[1:]) + 2)[:-2]
                return [read() for _ in range(int(l[1:]))] if l[:1] == b"*" else l[1:]
            if p.password:
                ask(["AUTH", *([p.username] if p.username else []), urllib.parse.unquote(p.password)])
            ask(["SELECT", (p.path or "/0")[1:] or 0])
            cur, keys = b"0", []
            while True:
                cur, more = ask(["SCAN", cur, "COUNT", 1000])[0]
                keys += more
                if cur == b"0" or len(keys) > ROWS:
                    break
            if len(keys) > ROWS:
                raise Skip("more than %d keys" % ROWS)
            keys, out = sorted(set(keys)), {}
            got = ask(*[c for k in keys for c in (["TYPE", k], ["TTL", k], ["DUMP", k], ["OBJECT", "ENCODING", k])]) if keys else []
            for i, k in enumerate(keys):
                t, ttl, dump, enc = got[4 * i:4 * i + 4]
                if dump is not None:
                    k = k.decode(errors="replace")
                    out[tag(k)] = dict(show=clean_key(k), type=t.decode(), ttl=int(ttl), hash=digest(dump), number=enc == b"int")
            return out


def diff(kind, a, b):
    """What a step changed, as counts. No values."""
    out = []
    if kind == "redis":
        for k in {**a, **b}:
            if k not in a or k not in b or a[k]["hash"] != b[k]["hash"] or (a[k]["ttl"] < 0) != (b[k]["ttl"] < 0):
                x = b.get(k) or a[k]
                out.append(dict(what=x["show"], change="removed" if k not in b else "added" if k not in a else "changed", type=x["type"], ttl=x["ttl"] if k in b else None))
        n = collections.Counter(json.dumps(x, sort_keys=True) for x in out)
        return [dict(json.loads(x), n=c) for x, c in sorted(n.items())]
    for t in sorted({**a, **b}):
        x, y = a.get(t, {}), b.get(t, {})
        if isinstance(x, int) or isinstance(y, int):
            size = [v if isinstance(v, int) else len(v) for v in (x, y)]
            r = dict(what=t, added=max(0, size[1] - size[0]), removed=max(0, size[0] - size[1]), changed=None)
        else:
            r = dict(what=t, added=len(y.keys() - x.keys()), removed=len(x.keys() - y.keys()), changed=sum(x[k] != y[k] for k in x.keys() & y.keys()))
        if r["added"] or r["removed"] or r["changed"] or r["changed"] is None:
            out.append(r)
    return out


# ---------- checks

READ = re.compile(r"\s*(?:select|with|find|findone|aggregate|count|distinct|get|mget|hget|hgetall|exists|lrange|smembers|zrange)\b", re.I)
WRITE = re.compile(r"\b(insert|update|delete|replace|merge|bulkwrite|findandmodify|drop|truncate|insertone|insertmany|updateone|updatemany|deleteone|deletemany|save)\b", re.I)
CONTROL = re.compile(r"\s*(begin|start transaction|commit|rollback|savepoint|release|set |pragma|show )", re.I)


def tables(c):
    if c["system"] == "mongodb":
        return {c["name"].split(" ")[-1].lower()}
    return {t.strip('"`[]').split(".")[-1].strip('"`').lower() for t in re.findall(r"\b(?:from|join|into|update)\s+([\w.\"`\[\]]+)", c["name"], re.I)} - {"select"}


def check(steps, a):
    """Problems a recording shows without knowing the app."""
    found = []

    def add(step, kind, text):
        same = next((x for x in found if (x["check"], x["text"]) == (kind, text)), None)
        if not same:
            found.append(dict(step=step["step"], check=kind, text=text))
        elif step["step"] not in same["step"].split(", "):
            same["step"] += ", " + step["step"]
    fills = collections.defaultdict(set)  # cache key -> tables it was built from
    for st in steps:
        by = {c["id"]: c for c in st["all"]}

        def owner(c):
            while c and c["kind"] != "server":
                c = by.get(c["parent"])
            return c
        groups = collections.defaultdict(list)
        for c in st["all"]:
            if c["kind"] not in ("request", "server"):
                s = owner(c)
                groups[s["id"] if s else None].append(c)
            elif c["kind"] == "server":
                groups[c["id"]]  # a request with no watched call at all is the longest silence
        reqs = collections.Counter(c["same"] for c in st["all"] if c["kind"] == "request")
        for c in st["all"]:
            if c["kind"] == "request" and c["error"] and not 400 <= c["status"] < 500:
                add(st, "request failed", "%s (%s)" % (c["name"], c["error"]))
            if c["kind"] == "request" and reqs[c["same"]] > 1:
                add(st, "same call twice", "the same request was sent %d times: %s" % (reqs[c["same"]], c["name"]))
        for sid, calls in groups.items():
            s = by.get(sid)
            where = " in one %s" % s["name"] if s else ""
            calls.sort(key=lambda c: c["start"])
            work = [c for c in calls if c["kind"] in ("db", "cache", "http", "queue") and not CONTROL.match(c["name"])]
            names = collections.Counter((c["kind"], c["name"]) for c in work)
            loops = {k for k, n in names.items() if n >= a.loop}
            for kind, name in sorted(loops):
                add(st, "N+1", "%d times%s: %s" % (names[kind, name], where, name))
            for same, n in collections.Counter(c["same"] for c in work if c["exact"]).items():
                mine = [c for c in work if c["same"] == same]
                if n < 2 or (mine[0]["kind"], mine[0]["name"]) in loops:
                    continue
                between = [c for c in work if mine[0]["start"] < c["start"] < mine[-1]["start"] and c["same"] != same]
                if READ.match(mine[0]["name"]) and any(WRITE.search(c["name"]) or c["kind"] == "cache" and not READ.match(c["name"]) for c in between):
                    continue  # reading again after a write is fine
                add(st, "same call twice", "%d times with the same values%s: %s" % (n, where, mine[0]["name"]))
            if not s:
                continue
            for c in calls:
                if c["error"] and not s["error"] and s["status"] < 400:
                    add(st, "failure hidden", "%s failed (%s), but %s answered %s" % (c["name"], c["error"], s["name"], s["status"] or "without an error"))
                if c["start"] > s["start"] + s["ms"] + 1:
                    add(st, "work after the response", "%s ran after %s had answered. If it fails, the user never knows" % (c["name"], s["name"]))
            t = s["start"]
            for c in [*calls, dict(start=s["start"] + s["ms"], ms=0, name="the answer")]:
                if c["start"] - t > a.quiet:
                    add(st, "silence", "%s: nothing recorded for %d ms before %s. It is the app's own code, or a call that is not watched" % (s["name"], c["start"] - t, c["name"]))
                t = max(t, c["start"] + c["ms"])
            sets = [c for c in calls if c["kind"] == "cache" and c["key"] and re.match(r"(SET|SETEX|PSETEX|SETNX|HSET|HMSET|MSET)\b", c["name"])]
            if not any(WRITE.search(c["name"]) for c in calls if c["kind"] == "db"):
                for c in sets:
                    fills[c["key"]] |= set().union(*[tables(d) for d in calls if d["kind"] == "db" and d["start"] <= c["start"]] or [set()])
    wrote = set()
    for st in steps:
        for x in (x for l, xs in st["state"].items() if l == "redis" for x in xs):
            if x["change"] == "added" and x["ttl"] == -1 and x["type"] == "string" and not x.get("number"):
                add(st, "key with no expiry", "%s never expires%s" % (x["what"], " (%d keys)" % x["n"] if x["n"] > 1 else ""))
        now = set().union(*[tables(c) for c in st["all"] if c["kind"] == "db" and not c["error"] and WRITE.search(c["name"])] or [set()])
        changed = {x["what"].split(".")[-1].strip('"').lower() for l, xs in st["state"].items() if l != "redis" for x in xs}
        wrote = (now & changed) if any(l != "redis" for l in st["state"]) else now
        if not wrote or not st["cache"]:
            continue
        old, new = st["cache"]
        alike = collections.defaultdict(list)
        for k, ts in fills.items():
            if ts & wrote and k in old:
                alike[old[k]["show"], tuple(sorted(ts & wrote))].append(k in new and new[k]["hash"] == old[k]["hash"])
        for (show, ts), stale in alike.items():
            if all(stale):
                add(st, "cache not updated", "%s changed, but the cached copy %s stayed the same" % (", ".join(ts), show))
    return found


def explain(steps, stores, sizes, a, skipped):
    """Ask the database how it would run each SELECT that filters or joins. EXPLAIN does not run the query."""
    found, small = [], 0
    for db in stores:
        if db.kind not in ("sqlite", "postgresql", "mysql"):
            continue
        todo = {}
        for st in steps:
            for c in st["all"]:
                if c["kind"] == "db" and c["system"] == db.kind and re.match(r"\s*(select|with)\b", c["raw"], re.I) and not WRITE.search(c["name"]) and ";" not in c["raw"].rstrip("; \n") and re.search(r"\b(where|join)\b", c["raw"], re.I):
                    todo.setdefault(c["name"], (st["step"], c["raw"].rstrip("; \n")))
        if not todo:
            continue
        n = [0]

        def dollar(m):
            n[0] += 1
            return "$%d" % n[0]
        sql = []
        for _, q in todo.values():
            n[0] = 0
            if db.kind == "sqlite":
                sql.append("EXPLAIN QUERY PLAN " + q)
            elif db.kind == "postgresql":
                q = re.sub(r"%s|%\(\w+\)s", dollar, q)
                sql.append(("EXPLAIN (GENERIC_PLAN) " if re.search(r"\$\d", q) else "EXPLAIN ") + q)
            else:
                sql.append("EXPLAIN " + re.sub(r"\?|%s|%\(\w+\)s", "1", q))
        try:
            plans = db.ask(sql)
        except Skip as e:
            skipped.append("query plans in %s: %s" % (db.kind, e))
            continue
        failed = 0
        for (name, (step, _)), plan in zip(todo.items(), plans):
            if isinstance(plan, dict):
                failed += 1
                continue
            text = "\n".join(" ".join(x.decode() if isinstance(x, bytes) else str(x) for x in r) for r in plan)
            hit = (re.findall(r"\bSCAN (?!.*USING)(\w+)", text) if db.kind == "sqlite" else re.findall(r"Seq Scan on (\w+)", text) if db.kind == "postgresql" else [str(r[2]) for r in plan if str(r[4]) == "ALL"])
            for t in hit:
                real = re.search(r"\b(?:from|join)\s+[\"`]?(\w+)[\"`]?\s+(?:as\s+)?[\"`]?%s\b" % re.escape(t), name, re.I)
                size = sizes.get((real.group(1) if real and real.group(1).lower() not in ("select",) else t).lower(), 0)
                if size >= a.scan_rows:
                    found.append(dict(step=step, check="full table scan", text="reads all %d rows of %s: %s" % (size, t, name)))
                else:
                    small += 1
        if failed:
            skipped.append("query plans: %s could not explain %d of %d queries" % (db.kind, failed, len(sql)))
    if small:
        skipped.append("%d queries read a whole table that has under %d rows here. Fill the test data and run again to judge them" % (small, a.scan_rows))
    return found


# ---------- running

def python_of(cmd, given):
    """The Python that runs the app: named in the command, or on the first line of a script such as uvicorn."""
    if given:
        return given
    exe = shutil.which(cmd[0]) or cmd[0]
    if "python" in os.path.basename(exe):
        return exe
    try:
        with open(exe, "rb") as f:
            m = re.match(rb"#!(\S*python\S*)", f.readline())
        return m.group(1).decode() if m else sys.executable
    except OSError:
        return sys.executable


def python_home(python):
    """OpenTelemetry for this Python version, in the tool cache."""
    t = u.catalog()["tools"].get("otel-python") or u.die("not in tools.json: otel-python")
    v = subprocess.run([python, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"], capture_output=True, text=True).stdout.strip() or u.die("cannot run " + python)
    home = os.path.join(u.CACHE, "otel-python-%s-py%s" % (t["version"], v))
    if not os.path.isdir(home):
        if not shutil.which("uv"):
            u.die("needs uv: https://docs.astral.sh/uv/")
        tmp = home + "." + secrets.token_hex(3)
        pins = ["opentelemetry-distro", "opentelemetry-exporter-otlp-json-http"] + ["opentelemetry-instrumentation-" + p for p in PY]
        p = subprocess.run(["uv", "pip", "install", "-q", "--python", python, "--target", tmp, "--exclude-newer", u.catalog()["cutoff"], *["%s==%s" % (x, t["version"]) for x in pins]], capture_output=True, text=True)
        if p.returncode:
            shutil.rmtree(tmp, ignore_errors=True)
            u.die("uv: " + p.stderr[-600:])
        os.rename(tmp, home)
    return home


def app_env(a, d, port, notes, python):
    env = {k: v for k, v in u.base_env(d).items() if not k.startswith("OTEL_")}  # an address set by the user could send calls away
    here = "http://127.0.0.1:%d" % port
    env.update(UT_NOTES=notes, OTEL_TRACES_EXPORTER="otlp", OTEL_METRICS_EXPORTER="none", OTEL_LOGS_EXPORTER="none", OTEL_TRACES_SAMPLER="always_on", OTEL_PROPAGATORS="tracecontext",
               OTEL_EXPORTER_OTLP_ENDPOINT=here, OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=here + "/v1/traces", OTEL_EXPORTER_OTLP_PROTOCOL="http/protobuf", OTEL_BSP_SCHEDULE_DELAY="100", OTEL_BSP_MAX_QUEUE_SIZE="50000",
               NO_PROXY=",".join(x for x in (env.get("NO_PROXY"), "127.0.0.1,localhost") if x))
    if getattr(a, "with") == "node":
        env.update(UT_OTEL=u.tool_path("otel-node")[0], OTEL_EXPORTER_OTLP_PROTOCOL="http/json", OTEL_NODE_RESOURCE_DETECTORS="none", OTEL_NODE_DISABLED_INSTRUMENTATIONS="fs,dns,net,host-metrics,runtime-node,winston,pino,bunyan",
                   NODE_OPTIONS=(env.get("NODE_OPTIONS", "") + ' --require "%s"' % os.path.join(HERE, "node.cjs")).strip())
    elif getattr(a, "with") == "python":
        env.update(UT_OTEL_PY=python_home(python), OTEL_TRACES_EXPORTER="otlp_json_http", OTEL_EXPORTER_OTLP_PROTOCOL="http/json", PYTHONPATH=os.pathsep.join(x for x in (os.path.join(HERE, "py"), env.get("PYTHONPATH")) if x))
    elif getattr(a, "with") == "java":
        env["JAVA_TOOL_OPTIONS"] = (env.get("JAVA_TOOL_OPTIONS", "") + ' -javaagent:"%s"' % u.tool_path("otel-java")[0]).strip()
    return env


def answers(url):
    p = urllib.parse.urlsplit(url)
    try:
        socket.create_connection((p.hostname, p.port or (443 if p.scheme == "https" else 80)), 1).close()
        return True
    except OSError:
        return False


class Requests:
    """--request steps: the same events as drive.mjs, without a browser."""
    def __init__(self, a):
        self.a = a

    def steps(self):
        for r in self.a.request:
            method, _, rest = r.partition(" ")
            path, _, body = rest.strip().partition(" ")
            yield "%s %s" % (method.upper(), clean_path(path)), (method.upper(), path, body)

    def run(self, step, trace, seen):
        method, path, body = step
        url = urllib.parse.urljoin(self.a.url, path)
        if not is_local(url):
            u.die("refused: not a local target")
        p, sid = urllib.parse.urlsplit(url), secrets.token_hex(8)
        head = {"traceparent": "00-%s-%s-01" % (trace, sid), **({"Content-Type": "application/json"} if body[:1] in "{[" and body else {})}
        head.update(h.split(": ", 1) for h in self.a.header or [])
        c = (http.client.HTTPSConnection if p.scheme == "https" else http.client.HTTPConnection)(p.hostname, p.port, timeout=30)
        t, r = time.time() * 1000, dict(trace=trace, id=sid, method=method, url=url, body=body, status=None, error=None)
        try:
            c.request(method, p.path + ("?" + p.query if p.query else ""), body or None, head)
            x = c.getresponse()
            x.read()
            r["status"] = x.status
        except OSError as e:
            r["error"] = type(e).__name__
        c.close()
        seen.append(dict(r, start=t, ms=time.time() * 1000 - t))


def cmd_trace(a):
    """Follow each click or request through the server to SQL, Redis and other services. Local test apps only."""
    if not a.cmd:
        u.die("give the start command after --")
    if not is_local(a.url):
        u.die("refused: not a local target")
    if bool(a.flow) == bool(a.request):
        u.die("give --flow FILE or --request 'GET /path'")
    d, cwd = u.run_dir(a), os.path.abspath(a.cwd or u.ROOT)
    python = python_of(a.cmd, a.python)
    stores, skipped = [Store(x, cwd, python) for x in a.db or []], []
    if a.look:
        stores.append(Store("; ".join("{ %s\n}" % x for x in a.look), cwd, python, look=True))
    if len({s.kind for s in stores}) < len(stores):
        u.die("give one --db of each kind, and --look COMMAND for the second one")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # so a stop also ends the app
    raw = os.path.join(d, "raw", "trace-" + u.slug(a.name))
    shutil.rmtree(raw, ignore_errors=True)
    os.makedirs(raw)
    notes, rx = os.path.join(raw, "notes.ndjson"), Receiver()
    env = app_env(a, d, rx.port, notes, python)
    if answers(a.url):
        u.die("something already answers at %s. Stop it, or use a free port from `ut port`" % a.url)
    if a.reset:
        subprocess.run(a.reset, shell=True, cwd=cwd, check=True, timeout=120)
    os.makedirs(os.path.join(d, "logs"), exist_ok=True)
    log = os.path.join(d, "logs", "trace-%s.log" % u.slug(a.name))
    with open(log, "wb") as f:
        app = subprocess.Popen(a.cmd, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env, cwd=cwd, start_new_session=True)
    u.append(os.path.join(d, "procs.jsonl"), {"name": "trace-" + a.name, "pid": app.pid, "sig": u.proc_sig(app.pid)})
    drive, steps, failed = None, [], None
    try:
        end = time.time() + a.timeout
        while not answers(a.url):
            if app.poll() is not None or time.time() > end:
                with open(log, errors="replace") as f:
                    print(f.read()[-1200:])
                u.die("the app did not start at " + a.url)
            time.sleep(0.1)
        seen = []

        def look():
            out = {}
            for s in stores:
                try:
                    out[s.kind] = s.look()
                except (Skip, OSError, ValueError, subprocess.TimeoutExpired) as e:
                    x = "%s state: %s" % (s.kind, e)
                    if x not in skipped:
                        skipped.append(x)
            return out

        def one(name, act):
            nonlocal failed
            st = dict(step=name, trace=secrets.token_hex(16), before=look())
            st["from"] = time.time() * 1000
            failed = act(st["trace"])
            time.sleep(a.after / 1000)
            end = time.time() + 5
            while time.time() - rx.last < 0.35 and time.time() < end:
                time.sleep(0.05)
            st["to"] = time.time() * 1000
            st["after"] = look()
            steps.append(st)
        if a.request:
            r = Requests(a)
            for name, step in r.steps():
                one(name, lambda t: r.run(step, t, seen))
        else:
            flow = dict(u.rjson(a.flow) or u.die("cannot read " + a.flow))
            flow["url"] = urllib.parse.urljoin(a.url, urllib.parse.urlsplit(flow.get("url", "")).path or urllib.parse.urlsplit(a.url).path or "/")
            u.wjson(os.path.join(raw, "flow.json"), flow)
            drive = subprocess.Popen(["node", os.path.join(HERE, "drive.mjs"), os.path.join(raw, "flow.json")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=u.base_env(d))

            def event(want):
                for line in drive.stdout:
                    e = json.loads(line)
                    if "request" in e:
                        seen.append(e["request"])
                    if want in e:
                        return e
                u.die("the browser stopped")

            def act(t):
                drive.stdin.write(json.dumps({"trace": t}) + "\n")
                drive.stdin.flush()
                return event("done")["error"]
            while not failed:
                name = event("ready")["ready"]
                if name is None:
                    break
                one(name, act)
            drive.stdin.close()
            drive.wait(10)
        sizes = {t.split(".")[-1].strip('"').lower(): v if isinstance(v, int) else len(v) for s in steps[-1:] for k, x in s["after"].items() if k != "redis" for t, v in x.items()}
        flows = build(steps, seen, rx)
        problems = check(flows, a) + explain(flows, stores, sizes, a, skipped)
    finally:
        for p in (drive, app):
            if p and p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGKILL) if p is app else p.kill()
                except OSError:
                    pass
                p.wait()
        rx.http.shutdown()
    report(a, d, flows, problems, skipped, u.lines(notes), rx, failed, log)


def build(steps, seen, rx):
    """Put the calls of each step in a tree, in order."""
    traces = {s["trace"] for s in steps}
    spans = list(rx.spans)
    moved = {s["trace"]: s["links"][0] for s in spans if s["trace"] not in traces and not s["parent"] and s["links"] and s["links"][0][0] in traces}  # a queue worker starts its own trace and points back
    for s in spans:
        if s["trace"] in moved:
            t, parent = moved[s["trace"]]
            s.update(trace=t, parent=s["parent"] or parent)
    out = []
    for st in steps:
        mine, calls = [s for s in spans if s["trace"] == st["trace"]], {}
        up = {s["id"]: s["parent"] for s in mine}
        for r in seen:
            if r["trace"] == st["trace"]:
                i = r["id"] or secrets.token_hex(8)
                calls[i] = dict(id=i, parent="", kind="request", name="%s %s" % (r["method"], clean_path(r["url"])), start=r["start"], ms=r["ms"] or 0, system="", status=r["status"] or 0, raw="", key="", exact=True,
                                same=tag(r["method"], r["url"], r["body"]), error=r["error"] or (str(r["status"]) if (r["status"] or 0) >= 400 else None))
        for s in mine:
            c = call_of(s)
            if c:
                calls[c["id"]] = c
        for c in list(calls.values()):  # skip over the inner steps that were left out
            while c["parent"] and c["parent"] not in calls:
                c["parent"] = up.get(c["parent"], "")
        for c in list(calls.values()):  # a database library that sits on another one records the same call twice
            p = calls.get(c["parent"])
            if p and c["kind"] == p["kind"] == "db":
                calls.pop(c["id"])
                p["error"] = p["error"] or c["error"]
        order = []

        def walk(parent, depth):
            for c in sorted((c for c in calls.values() if c["parent"] == parent), key=lambda c: c["start"]):
                c["depth"] = depth
                order.append(c)
                walk(c["id"], depth + 1)
        walk("", 0)
        state = {k: diff(k, st["before"][k], st["after"][k]) for k in st["before"] if k in st["after"]}
        outside = [c for c in (call_of(s) for s in spans if s["trace"] not in traces and st["from"] <= s["start"] <= st["to"]) if c and c["kind"] in ("db", "cache", "queue", "http")]
        for x in state.get("redis", []):
            x["number"] = any(v["show"] == x["what"] and v["number"] for v in st["after"]["redis"].values())
        out.append(dict(step=st["step"], all=order, state=state, outside=outside, cache=(st["before"]["redis"], st["after"]["redis"]) if "redis" in state else None))
    return out


def short(calls):
    """Calls for the saved file. The same call again and again becomes one line with a count."""
    out = []
    for c in calls:
        x = dict(name=c["name"], kind=c["kind"], ms=round(c["ms"], 2), depth=c["depth"], error=c["error"], n=1)
        p = out[-1] if out else None
        if p and all(p[k] == x[k] for k in ("name", "kind", "depth", "error")) and x["kind"] not in ("request", "server"):
            p["n"] += 1
            p["ms"] = round(p["ms"] + x["ms"], 2)
        else:
            out.append(x)
    return out


def report(a, d, flows, problems, skipped, notes, rx, failed, log):
    calls = [c for f in flows for c in f["all"]]
    systems = {c["system"] for c in calls if c["system"]}
    blind = sorted({n["unwatched"] for n in notes if "unwatched" in n})
    silent = sorted({n["loaded"] for n in notes if "loaded" in n and n["store"] not in systems})
    skipped += ["calls through %s: this library is not watched" % x for x in blind]
    skipped += ["%s is loaded, but no call through it was recorded in these steps" % x for x in silent]
    skipped += ["OpenTelemetry did not start: " + n["failed"] for n in notes if "failed" in n]
    if rx.bad:
        skipped.append("some recordings could not be read: " + rx.bad)
    lost = sum(c["kind"] == "request" and c["name"].split(" ")[0] != "SOCKET" and not any(x["parent"] == c["id"] for x in calls) for c in calls)
    served = sum(c["kind"] == "server" for c in calls)
    if lost:
        skipped.append("%d requests have no server part. The server's library is not watched, the answer came from a cache, or the request never arrived" % lost)
    if not a.db and not a.look:
        skipped.append("what changed in the database and cache: no --db or --look given")
    unseen = []
    for f in flows:
        kinds = {c["kind"] for c in f["all"]}
        for k, rows in f["state"].items():
            if rows and not kinds & ({"cache"} if k == "redis" else {"db", "cache", "queue"} if k == "look" else {"db"}):
                unseen.append(f["step"])
                skipped.append("%s: the stored data changed (%s), but no call to it was recorded. Its library is not watched, so repeated calls do not show" % (f["step"], k))
        if f["outside"]:
            skipped.append("%s: %d calls ran at that time without a link to the step, such as %s. They are not counted: a worker that does not pass the trace on, or other work" % (f["step"], len(f["outside"]), f["outside"][0]["name"]))
        veiled = collections.Counter(c["name"] for c in f["all"] if c["kind"] in ("db", "queue") and not c["exact"] and not CONTROL.match(c["name"]))
        skipped += ["%s: ran %d times with hidden values, so it may be a repeat: %s" % (f["step"], n, x) for x, n in veiled.items() if 1 < n < a.loop]
    other = sorted({c["system"] for c in calls if c["kind"] == "db" and c["raw"]} - {"sqlite", "postgresql", "mysql"})
    if other:
        skipped.append("how %s runs its queries. Ask it with its own explain command" % ", ".join(other))
    entry = dict(name=a.name, side=u.rjson(os.path.join(d, "side.json"), "now"), ok=not failed, problems=problems, not_checked=skipped,
                 steps=[dict(step=f["step"], calls=short(f["all"]), state={k: [{x: y for x, y in r.items() if x != "number"} for r in v] for k, v in f["state"].items()}) for f in flows])
    path = os.path.join(d, "trace.json")
    with open(path + ".lock", "a") as l:
        fcntl.flock(l, fcntl.LOCK_EX)
        old = u.rjson(path, {}).get("flows", [])
        u.wjson(path, {"flows": [x for x in old if (x["name"], x["side"]) != (a.name, entry["side"])] + [entry], "note": "ms includes the cost of tracing. Do not report it as a speed."})
    for f in entry["steps"]:
        print("\n" + f["step"])
        for c in f["calls"][:80]:
            print("  %s%-7s %s%s  %.1f ms%s" % ("  " * c["depth"], c["kind"], c["name"], " x%d" % c["n"] if c["n"] > 1 else "", c["ms"], "  FAILED " + c["error"] if c["error"] else ""))
        if len(f["calls"]) > 80:
            print("  ... %d more in trace.json" % (len(f["calls"]) - 80))
        if not f["calls"]:
            print("  no request")
        for k, rows in f["state"].items():
            for r in rows:
                if k == "redis":
                    print("  state   redis %s %s%s%s" % (r["what"], r["change"], " x%d" % r["n"] if r["n"] > 1 else "", "" if r["ttl"] is None else ", no expiry" if r["ttl"] == -1 else ", expires in %d s" % r["ttl"]))
                else:
                    print("  state   %s %s: +%d -%d%s" % (k, r["what"], r["added"], r["removed"], ", too big to see changes" if r["changed"] is None else ", %d changed" % r["changed"]))
    print("\nProblems: %d" % len(problems))
    for p in problems:
        print("  [%s] %s: %s" % (p["check"], p["step"], p["text"]))
    if skipped:
        print("Not checked:")
        for s in skipped:
            print("  " + s)
    if failed:
        print("The step '%s' failed: %s" % (flows[-1]["step"], failed))
    if not served:
        print("The server sent no recording, so this shows only the requests. Log: %s" % log)
    elif not blind and not failed and not unseen:  # a count with a blind spot would look too good
        for k, kind in (("db_calls", "db"), ("cache_calls", "cache"), ("out_calls", "http")):
            if kind == "http" or any(c["kind"] == kind for c in calls):
                u.save_metric(d, "%s.%s" % (a.name, k), sum(c["kind"] == kind for c in calls), "count")
        u.save_metric(d, a.name + ".trace_problems", len(problems), "count")
    print("saved %s" % path)
    sys.exit(1 if failed or not served else 0)


# ---------- comparing two recordings

def shape(step):
    """How often each call happens, and under which server route."""
    out, bad, stack = collections.Counter(), set(), {}
    for c in step["calls"]:
        stack[c["depth"]] = c
        under = next((stack[i]["name"] for i in range(c["depth"] - 1, -1, -1) if i in stack and stack[i]["kind"] == "server"), "")
        out[c["kind"], c["name"], under] += c["n"]
        if c["error"]:
            bad.add((c["kind"], c["name"], under))
    return out, bad


def numbered(rec):
    """Steps can share a name, such as the same page before and after a change. Each must meet its own twin."""
    n, out = collections.Counter(), []
    for s in rec["steps"]:
        n[s["step"]] += 1
        out.append(dict(s, step=s["step"] + (" (%d)" % n[s["step"]] if n[s["step"]] > 1 else "")))
    return dict(rec, steps=out)


def differences(old, new):
    old, new = numbered(old), numbered(new)
    out, b = [], {s["step"]: s for s in new["steps"]}
    for s in old["steps"]:
        if s["step"] not in b:
            out.append("%s: this step is gone" % s["step"])
            continue
        (x, xb), (y, yb) = shape(s), shape(b[s["step"]])
        for k in [*x, *[k for k in y if k not in x]]:
            what = "%s: %s %s%s" % (s["step"], k[0], k[1], " in " + k[2] if k[2] else "")
            if x[k] != y[k]:
                out.append(what + (" is missing now" if not y[k] else " is new" if not x[k] else " ran %d times, now %d" % (x[k], y[k])))
            if k in yb - xb:
                out.append(what + " fails now")
        was, now = ({(k, r["what"], r.get("change")): {x: v for x, v in r.items() if x not in ("what", "change", "ttl")} for k, rows in q.get("state", {}).items() for r in rows} for q in (s, b[s["step"]]))
        for k in [*was, *[k for k in now if k not in was]] if set(s.get("state", {})) == set(b[s["step"]].get("state", {})) else []:
            if was.get(k) != now.get(k):
                tell = lambda r: "no change" if not r else ", ".join("%s %s" % (x, v) for x, v in r.items() if v is not None)
                out.append("%s: stored data, %s %s: before %s, now %s" % (s["step"], k[0], k[1], tell(was.get(k)), tell(now.get(k))))
    out += ["%s: this step is new" % n for n in b if n not in {s["step"] for s in old["steps"]}]
    had = {(p["check"], p["text"]) for p in old["problems"]}
    return out + ["new problem: [%s] %s" % (p["check"], p["text"]) for p in new["problems"] if (p["check"], p["text"]) not in had and p["check"] != "silence"]


def cmd_trace_compare(a):
    """Old code against new code: which calls are missing, new, more often or failing. Times are not compared."""
    now = u.rjson(a.new or os.path.join(u.run_dir(a), "trace.json"), {}).get("flows", [])
    was = u.rjson(a.old, {}).get("flows", []) if a.old else now
    pairs = 0
    changed = False
    for new in now:
        if not a.old and new["side"] != a.to or a.name and new["name"] != a.name:
            continue
        old = next((x for x in was if x["name"] == new["name"] and (a.old or x["side"] == a.base)), None)
        if not old:
            print("%s: nothing to compare with" % new["name"])
            continue
        pairs += 1
        out = differences(old, new)
        changed |= bool(out)
        print("%s: %s" % (new["name"], "the same calls and stored data" if not out else "%d differences" % len(out)))
        for x in out:
            print("  " + x)
        for x in dict.fromkeys(old.get("not_checked", []) + new["not_checked"]):
            print("  not checked: " + x)
    if not pairs:
        u.die("no pair to compare. Record with `ut trace` after `ut gate --label before` and again after `ut gate --label after`, or give --old FILE")
    sys.exit(1 if changed else 0)


def register(add):
    add("trace", cmd_trace, ("--name", {"required": True}), ("--url", {"required": True, "help": "where the app answers once started"}),
        ("--flow", {"help": "browser steps, same format as replay"}), ("--request", {"action": "append", "help": "'POST /api/x {\"a\":1}', once for each step, no browser"}), ("--header", {"action": "append", "help": "'Name: value' for --request"}),
        ("--with", {"choices": ["node", "python", "java", "other"], "default": "node", "help": "other: the app already sends OpenTelemetry"}), ("--python", {"help": "the app's Python, when the command does not show it"}),
        ("--db", {"action": "append", "help": "local test store to compare before and after: a SQLite file, or a postgresql, mysql, mongodb or redis address"}), ("--look", {"action": "append", "help": "for any other store: a command that prints its state, one `name value` on each line"}), ("--reset", {"help": "command that puts the test data back first"}),
        ("--after", {"type": int, "default": 500, "help": "ms to keep listening after each step"}), ("--quiet", {"type": int, "default": 300, "help": "report server silence longer than this many ms"}),
        ("--loop", {"type": int, "default": 5, "help": "same query this many times in one request is N+1"}), ("--scan-rows", {"type": int, "default": 100}),
        ("--cwd", {}), ("--timeout", {"type": float, "default": 60}), ("cmd", {"nargs": "..."}))
    add("trace-compare", cmd_trace_compare, ("--old", {"help": "trace.json of another run"}), ("--new", {}), ("--name", {}), ("--base", {"default": "before"}), ("--to", {"default": "after"}))
