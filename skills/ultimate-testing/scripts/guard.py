"""`ut db`: keeps tests away from a live database, and reads one safely when the user allows it.

Before a command that starts a program of the project, ut looks at where the project's databases, caches and queues are. An address on another
computer stops it. Values are never printed, only the name of the setting and the host.
"""
import fcntl, fnmatch, json, os, re, shutil, subprocess, sys, time
from types import SimpleNamespace

import ut as u

STORE = (r"(?:jdbc:)?(?:postgres(?:ql)?|pgsql|mysqlx?|mysql2|mariadb|mongodb|rediss?|valkeys?|sqlserver|mssql|oracle|cockroach(?:db)?|clickhouses?|cassandra|scylla|amqps?|nats|kafka|neo4j|bolt|"
         r"libsql|memcached|couchbases?|influxdb|questdb|trino|snowflake|redshift)(?:\+[\w.]+)?")
ADDRESS = re.compile(r"(?<![\w-])%s:(?://|thin:@(?://)?)([^\s\"'`<>,)\]]*(?:,[\w.-]+:\d+[^\s\"'`<>,)\]]*)*)" % STORE, re.I)
KIND = (r"(?:PG|DB|DATABASE|POSTGRES|POSTGRESQL|MYSQL|MARIADB|MONGO|MONGODB|REDIS|VALKEY|MSSQL|SQLSERVER|ORACLE|CLICKHOUSE|CASSANDRA|RABBITMQ|AMQP|KAFKA|NATS|NEO4J|ELASTIC|ELASTICSEARCH|OPENSEARCH|MEMCACHED|RDS|SQS|QUEUE|"
        r"CACHE|BROKER|SUPABASE|TURSO|LIBSQL|DYNAMODB|COCKROACH|COCKROACHDB|FIREBASE_DATABASE|COUCHDB|INFLUX|INFLUXDB|UPSTASH_REDIS_REST|KV_REST_API|DATASOURCE)")
NAMED = re.compile(r"^(?:\w+_)?%s(?:_\w+)?_?(?:HOST|HOSTNAME|HOSTS|SERVER|SERVERS|ADDR|ADDRESS|URL|URI|DSN|ENDPOINT|BROKERS|NODES?|CONNECTION|CONNECTION_STRING)(_\w+)?$|^(?:%s)(?:HOST|HOSTADDR|URL|URI)$" % (KIND, KIND), re.I)
NOT_NAMED = re.compile(r"_APM_|VERSION|TIMEOUT|_PORT$|POOL|_SSL|_IMAGE|PREFIX|_NAME$", re.I)
SKIP = {"node_modules", "vendor", "dist", "build", "target", "venv", "site-packages", "coverage", "out", "tmp", "public", "static", "assets", "__pycache__"}
CONFIG = ("application*.yml", "application*.yaml", "application*.properties", "appsettings*.json", "database.*", "db.json", "db.yml", "db.ts", "db.js", "db.mjs", "db.cjs", "db.py", "data-source.*", "datasource.*", "config.*", "default.*", "development.*", "local.*", "settings*.py", "settings*.toml", "settings*.json",
          "ormconfig.*", "knexfile.*", "drizzle.config.*", "schema.prisma", "alembic.ini", "wrangler.toml", "secrets.toml", "cable.yml", "mongoid.yml", "package.json")
COMPOSE = re.compile(r"(docker-)?compose.*\.ya?ml$")
TEXT = re.compile(r"\.(ya?ml|json|properties|toml|ini|py|rb|js|cjs|mjs|ts|prisma|php|exs?|cfg|conf)$")
SAMPLE = re.compile(r"example|sample|template|\.dist$|\.md$", re.I)
PROD = re.compile(r"(?:^|[._-])(?:prod(?:uction)?|staging|stage)(?:[._-]|$)", re.I)
RUNS_PROD = re.compile(r"\bproduction\b|\b(?:next|nuxt|astro|vite|remix-serve)\s+(?:start|preview|build)\b|\b(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?(?:start|build|preview|serve)\b", re.I)
HOSTKEY = re.compile(r"""^[\s{(\[-]*["':]?([\w.-]*?(?:host|hostname|server|servers|addr|address|addresses|endpoint|brokers|nodes|contact-points|url|uri|dsn|connectionstring|defaultconnection))["']?\s*(?:=>|:|=)\s*(.+?)[\s,;})\]]*$""", re.I)
WORDY = re.compile(r"postgres|mysql|maria|mongo|redis|valkey|sqlserver|mssql|oracle|clickhouse|cassandra|rabbit|amqp|kafka|nats|neo4j|elasticsearch|opensearch|memcache|database|data-?source|connectionstrings|(?<![a-z])(?:db|dbs|pg|sql|adapter|dialect|cache|broker|queue)(?![a-z])", re.I)
TUNNEL = re.compile(r"^(ssh|autossh|cloud.sql.pro|cloud_sql_pro|kubectl|session-m|tsh|teleport|flyctl|fly|pscale|railway|stunnel|socat|chisel|alloydb-)", re.I)
CLIENT = re.compile(r"\b(?:psql|pg_dump|pg_restore|createdb|dropdb|mysql|mysqldump|mysqladmin|mariadb|mongosh|mongo|mongodump|redis-cli|valkey-cli|clickhouse-client|cqlsh|sqlcmd)\b([^|;&\n]*)")
PORTS = {"postgres": "5432", "postgresql": "5432", "mysql": "3306", "mariadb": "3306", "redis": "6379", "mongodb": "27017"}
UNREADABLE = "(an address that cannot be read)"
CODE = (".js", ".ts", ".mjs", ".cjs", ".py", ".rb", ".php", ".ex", ".exs")
INLINE = re.compile(r"""[{,(]\s*["']?(host|hostname|server|endpoint)["']?\s*(?:=>|:|=)\s*(["'][^"']+["'])""", re.I)  # new Pool({ host: "db.shop.com" })
ENV_FILE = re.compile(r"(?:--env-file(?:-if-exists)?|DOTENV_CONFIG_PATH|\bdotenv\s+-[ef])[=\s]+[\"']?([^\s\"';|&]+)|((?:[\w./~-]*/)?(?:[\w-]+)?\.env(?:\.[\w-]+)*)(?![\w/])")


def joined(value):
    """Server=...;Database=... of .NET and `host=... dbname=...`: it holds a store's address, whatever its setting is called."""
    return bool(re.search(r"(?:^|[\s;\"'])(?:host|server|data source|addr|address)\s*=\s*[^\s;]", value, re.I) and re.search(r"(?:^|[\s;\"'])(?:database|initial catalog|dbname)\s*=", value, re.I))


def choices(new=None):
    path = os.path.join(u.HOME, "db.json")
    if new is not None:
        u.make_home()
        u.wjson(path, new)
        os.chmod(path, 0o600)  # a test database can have a password too
    return u.rjson(path, {"use": {}, "test_hosts": {}, "not_used": {}})


def named(k):
    """Does this setting hold the address of a store? loose: only when the value looks like an address, since DB_CONNECTION=mysql is none."""
    m = not NOT_NAMED.search(k) and NAMED.match(k)
    return m and ("loose" if m.group(1) or re.search(r"CONNECTION$", k, re.I) else "yes")


def split(one):
    """(host, port) of `host`, `host:port`, `[::1]:port` or `(host`."""
    m = re.match(r"\[([^\]]+)\](?::(\d+))?$|\(?([^:,()\\]*)(?:[:,\\](\d+))?", one.strip())
    return (m.group(1) or m.group(3) or "").lower().rstrip("."), m.group(2) or m.group(4)


def from_url(rest):
    """Hosts of the text after `//`. The part behind `?host=` wins in many drivers, so both count."""
    if "@" in rest and "@" not in re.split(r"[/?#]", rest)[0] and "@" not in rest.split("?")[-1]:
        rest = rest.rsplit("@", 1)[1]  # a password with a slash in it
    front, _, query = rest.partition("?")
    top = re.split(r"[/#;\\]", front.rsplit("@", 1)[-1])[0]
    more = [x for x in re.findall(r"(?:^|&)(?:host|hostaddr|server|servername)=([^&]*)", query.replace("%2F", "/").replace("%3A", ":"), re.I) if not re.match(r"/(?!cloudsql)", x)]
    port = re.search(r"(?:^|&)port=(\d+)", query)
    out = [split(x) for x in top.split(",")] + [("cloudsql", None) if x.startswith("/") else split(x) for y in more for x in y.split(",")]
    out = [(h, port.group(1) if port and not p else p) for h, p in out if h]
    return out or ([(UNREADABLE, None)] if "@" in rest or "$" in rest else [])


def hosts_in(value, kind):
    """[(host, port)] of an address. One that cannot be read counts as a host too, so it stops the run and does not slip past."""
    value = value.strip()
    kind = kind or ("loose" if joined(value) else "")
    out = [x for m in ADDRESS.finditer(value) for x in from_url(m.group(1))]
    if kind or out:
        out += [split(re.sub(r"^\w+:(?=[a-z])", "", x, flags=re.I)) for x in re.findall(r"(?:^|[\s;\"'])(?:host|server|data source|hostaddr|addr|address)\s*=\s*([^\s;\"']+)", value, re.I) if not x.startswith("/")]
    if kind and not out and not ADDRESS.search(value):
        if not value or re.match(r"(?:file|sqlite\d?|memory|unix|h2|jdbc:h2|jdbc:sqlite):|:memory:|[./~]|(?:true|false|null|none|nil|undefined)$|\d+(?:\.\d+){0,2}$", value, re.I) or "unix(" in value:
            return []
        m = re.match(r"\w[\w+.-]*://(.*)", value)
        t = re.search(r"\b(?:tcp|udp)\(([^)]*)\)", value)
        if m:
            out = from_url(m.group(1))
        elif t:
            out = [split(t.group(1))]
        elif kind != "loose" or re.search(r"\w\.\w|:\d", value):
            out = [split(x) for x in value.split("/")[0].rsplit("@", 1)[-1].split(",")]
    return [(h, p) for h, p in out if h]


def walk(cwd=None):
    """Files that can name a store: (.env files, config files, compose files), up to five folders deep, without dependencies."""
    envs, confs, comps = set(), set(), set()
    for top in {u.ROOT, os.path.realpath(cwd or u.ROOT)}:
        for at, dirs, names in os.walk(top):
            deep = 0 if at == top else os.path.relpath(at, top).count(os.sep) + 1
            dirs[:] = [x for x in dirs if x not in SKIP and (not x.startswith(".") or x in (".config", ".devcontainer"))] if deep < 5 else []
            inside = os.path.basename(at).lower() in ("settings", "config", "configs", "conf")
            for n in names:
                p = os.path.join(at, n)
                if COMPOSE.match(n):
                    comps.add(p)
                elif SAMPLE.search(n):
                    continue
                elif re.match(r"\.env($|[.-])|\.envrc$|\.flaskenv$|\.dev\.vars$|.+\.env$", n):
                    envs.add(p)
                elif TEXT.search(n) and (any(fnmatch.fnmatch(n.lower(), c) for c in CONFIG) or inside and n.endswith((".py", ".rb", ".exs", ".toml", ".yml", ".yaml", ".json"))) and not re.search(r"lock|tsconfig", n):
                    confs.add(p)
    return sorted(envs), sorted(confs), sorted(comps)


def body(path):
    try:
        with open(path, errors="replace") as f:
            return f.read(200000)
    except OSError:
        return ""


def services(comps):
    """Names in the project's compose files. Such a name leads to a container on this computer."""
    out = set()
    for f in comps:
        text = body(f)
        out |= set(re.findall(r"^\s*container_name:\s*[\"']?([\w.-]+)", text, re.M))
        block = re.search(r"^services:[ \t]*\r?\n((?:[ \t]+.*\n|\s*\n|#.*\n)*)", text + "\n", re.M)
        pad = block and re.search(r"^([ \t]+)[\w.-]+:", block.group(1), re.M)
        out |= set(re.findall(r"^%s([\w.-]+):" % pad.group(1), block.group(1), re.M)) if pad else set()
    return {x.lower() for x in out}


def near(host, names):
    return host in names or host in ("localhost", "::1", "0.0.0.0", "host.docker.internal", "localdb") or bool(re.fullmatch(r"127(\.\d+){3}", host)) or host.endswith((".localhost", ".test"))


ports = {}


def tunnel(port):
    """The program that listens on a local port, when it hands the traffic on to another computer."""
    if not port or not shutil.which("lsof"):
        return ""
    if port not in ports:
        ports[port] = ""
        try:
            text = subprocess.run(["lsof", "-nP", "-iTCP:%d" % int(port), "-sTCP:LISTEN", "-Fpc"], capture_output=True, text=True, timeout=5).stdout
        except (subprocess.TimeoutExpired, OSError):
            return ""
        for pid, name in re.findall(r"^p(\d+)\nc(.*)$", text, re.M):
            if TUNNEL.match(name):
                cmd = subprocess.run(["ps", "-ww", "-o", "command=", "-p", pid], capture_output=True, text=True).stdout
                if not re.search(r"colima|\.lima|podman|gvproxy|minikube|docker", cmd):  # these lead to containers on this computer
                    ports[port] = name
    return ports[port]


def fill(v, have):
    """${NAME}, ${NAME:default}, ${NAME:-default} and $NAME, from the settings and the environment."""
    for _ in range(3):
        v = re.sub(r"\$\{(\w[\w.]*)(?::?-?([^}]*))?\}|\$(\w+)", lambda x: have.get(x.group(1) or x.group(3)) or os.environ.get(x.group(1) or x.group(3) or "") or x.group(2) or "", v)
    return v


def settings(path):
    """[(name, value)] of a .env file, as written."""
    out = []
    for m in re.finditer(r"^[ \t]*(?:export[ \t]+)?([A-Za-z_][\w.]*)[ \t]*[=:][ \t]*(?:\"((?:[^\"\\]|\\.)*)\"|'([^']*)'|([^\n]*))", body(path), re.M):
        v = next(g for g in m.groups()[1:] if g is not None)
        out.append((m.group(1), re.sub(r"\s#.*$", "", v).strip() if m.group(4) is not None else v))
    return out


def loaded(text, cwd, comps):
    """Env files that the command names, or a compose file loads. They count whatever they are called, also .env.prod."""
    out = [os.path.join(top, os.path.expanduser(m.group(1) or m.group(2))) for m in ENV_FILE.finditer(text or "") for top in (cwd or u.ROOT, u.ROOT)]
    for f in comps:
        for m in re.finditer(r"^([ \t]*)env_file:[ \t]*([^\n]*)\n((?:\1[ \t]*-[^\n]*\n|\1[ \t]+[^\n]*\n)*)", body(f) + "\n", re.M):
            names = re.findall(r"[^\s\[\],\"']+", m.group(2)) or re.findall(r"^\s*-\s*(?:path:\s*)?[\"']?([^\s\"'#]+)", m.group(3), re.M)
            out += [os.path.join(os.path.dirname(f), x) for x in names]
    return {os.path.realpath(x) for x in out if os.path.isfile(x)}


def compose_values(path):
    """[(name, value, kind)] of a compose file: whole addresses, and settings such as DB_HOST under `environment`."""
    out = []
    for l in body(path).split("\n"):
        if re.match(r"\s*#", l):
            continue
        m = re.match(r"""\s*(?:-\s*)?["']?([A-Za-z_]\w*)["']?(?:=|:\s)\s*(.+?)["']?\s*$""", l)
        v = fill(re.sub(r"\s#.*$", "", m.group(2)).strip("\"' "), {}) if m else ""
        if ADDRESS.search(l):
            out.append(("an address", fill(l, {}), None))
        elif m and (named(m.group(1)) or joined(v)):
            out.append((m.group(1), v, named(m.group(1))))
    return out


def env_values(envs, prod, sure=()):
    """[(name, value, file)]. Next.js, Vite and their kind let .env.local win. Plain dotenv does not, so there every file counts."""
    raw = [(p, settings(p)) for p in envs if prod or p in sure or not PROD.search(os.path.basename(p))]
    have, out = {k: v for _, kv in raw for k, v in kv}, []
    for p, kv in raw:
        at = os.path.dirname(p)
        layered = re.search(r'"(next|vite|nuxt|astro|react-scripts|@remix-run/dev|@sveltejs/kit|@vue/cli-service)"\s*:', body(os.path.join(at, "package.json")))
        better = {k for q, other in raw if layered and q != p and os.path.dirname(q) == at and q.endswith(".local") and not p.endswith(".local") for k, _ in other}
        out += [(k, fill(v, dict(have, **dict(kv))), p) for k, v in kv if k not in better]
    return out


def config_values(path, prod, have=None):
    """[(key, value, is a host key)] of a config file: whole addresses, and host keys that stand in a block about a store."""
    text = body(path)
    ls = [l for l in text.split("\n") if l.strip() and not re.match(r"\s*(#|//|;|\*|<!--)", l)]
    pad = [len(l) - len(l.lstrip()) - (0 if not l.lstrip().startswith("- ") else -2) for l in ls]
    out, section = [], ""
    for i, l in enumerate(ls):
        section = l if re.match(r"\s*\[[^\]]+\]\s*$", l) else section
        above, at = [], pad[i]
        for j in range(i - 1, max(-1, i - 400), -1):
            if pad[j] < at:
                above.append(ls[j])
                at = pad[j]
            if not at:
                break
        if not prod and any(re.match(r"""[\s"':\[{]*(production|prod|staging)\b["'\]]*\s*(=>|:|=|$)""", x, re.I) for x in above + [section]):
            continue
        if ADDRESS.search(l):
            out.append(("an address", fill(l, {}), None))
            continue
        whole = [x or y for x, y in re.findall(r"\"([^\"]*)\"|'([^']*)'", l)] + ([] if path.endswith(CODE) else [l])
        if any(joined(x) for x in whole):
            out.append(("a connection string", fill(next(x for x in whole if joined(x)), {}), None))
            continue
        m = HOSTKEY.match(l) or path.endswith(CODE) and INLINE.search(l)
        if not m or path.endswith("package.json"):
            continue
        beside = [ls[j] for step in (-1, 1) for j in run_of(pad, i, step)] if pad[i] else []  # lines at the left edge have nothing to do with each other
        about = " ".join([os.path.basename(path), m.group(1), section] + [re.split(r"[:=]", x)[0] for x in above] + [x if re.search(r"adapter|dialect|driver|engine|client|type|provider", x, re.I) else re.split(r"[:=]", x)[0] for x in beside])
        v = m.group(2).strip().rstrip(",;")
        quoted = re.match(r"([\"'])(.*)\1$", v)
        if not quoted and path.endswith(CODE):  # process.env.DB_HOST || "db.shop.com": the setting wins, and without one the text counts
            named_in = [have[x] for x in re.findall(r"[A-Z][A-Z0-9_]+", v) if (have or {}).get(x)]
            quoted = re.match("(')(.*)'$", "'%s'" % named_in[0]) if named_in else re.search(r"""(?:\|\||\?\?|,|\bor\b|:|=)\s*(["'])([^"']+)\1[\s)]*$""", v)
        v = fill(quoted.group(2) if quoted else v, {})
        if WORDY.search(about) and (quoted or not re.search(r"\(|process\.env|os\.|ENV|<%|^[{\[]", v) and not path.endswith(CODE)):
            out.append((m.group(1), v, "yes" if re.search("host|server|addr|node|broker|point", m.group(1), re.I) else "loose"))
    return out


def run_of(pad, i, step):
    """Lines of the same block as line i, in one direction."""
    j = i + step
    while 0 <= j < len(pad) and pad[j] >= pad[i]:
        if pad[j] == pad[i]:
            yield j
        j += step


def scan(cwd=None, text=""):
    """[{name, where, host, key, why, config}] for each store that is not on this computer. `text` is the command that will run."""
    env, c, out = dict(os.environ), choices(), []
    env.update(c["use"])
    envs, confs, comps = walk(cwd)
    sure = loaded(text, cwd, comps)
    envs = sorted(set(envs) | sure)
    names, prod = services(comps), bool(RUNS_PROD.search(text)) or "production" in (env.get("NODE_ENV"), env.get("RAILS_ENV"), env.get("APP_ENV"))
    rel = lambda p: os.path.relpath(p, u.ROOT) if p.startswith(u.ROOT + os.sep) else p

    def judge(name, value, where, kind, port=None, config=False):
        for host, own in hosts_in(value, kind):
            at, why = own or port or PORTS.get(re.split(r"[:+]", value)[0]), ""
            if near(host, names):
                why = tunnel(at)
                if not why:
                    continue
            key = "%s:%s" % (host, at) if why else host
            if key in c["test_hosts"] or config and key in c["not_used"] or any(x["name"] == name and x["key"] == key and x["where"] == where for x in out):
                continue
            out.append(dict(name=name, where=where, host=host, key=key, why=why, config=config))

    def port_of(k, have):
        port = have.get(re.sub(r"(HOST(?:NAME|ADDR)?|SERVER|ADDR(?:ESS)?)(?=_|$)", "PORT", k, count=1, flags=re.I), "")
        return port if port.isdigit() else None
    for k, v in env.items():
        if not k.startswith("UT_"):
            judge(k, v, "ut db use" if k in c["use"] else "the environment", named(k), port_of(k, env))
    values = env_values(envs, prod, sure)
    have = dict({k: v for k, v, _ in values}, **env)
    for k, v, p in values:
        if k not in env:  # a value in the environment wins over the file
            judge(k, v, rel(p), named(k), port_of(k, {a: b for a, b, q in values if q == p}))
    for p in confs + comps:
        if prod or not PROD.search(os.path.basename(p)):
            for k, v, kind in config_values(p, prod, have) if p in confs else compose_values(p):
                judge(k, v, rel(p), kind, config=True)
    for k, v, kind in in_command(text):
        judge(k, v, "the command", kind)
    return out


def in_command(text):
    """[(name, value, kind)] that a command names itself: addresses, NAME=value, and the host flag of a database client."""
    text = text or ""
    out = [("an address", m.group(), None) for m in ADDRESS.finditer(text)]
    out += [(m.group(1), m.group(2).strip("\"'"), named(m.group(1))) for m in re.finditer(r"\b([A-Za-z_]\w*)=(\"[^\"]*\"|'[^']*'|[^\s;&|]+)", text) if named(m.group(1)) and "$" not in m.group(2)]
    out += [("--" + m.group(1), m.group(2).strip("\"'"), named(m.group(1).replace("-", "_"))) for m in re.finditer(r"(?<!\S)--([a-z][\w-]*)(?:=|\s+)(\"[^\"]*\"|'[^']*'|[^\s;&|]+)", text) if named(m.group(1).replace("-", "_")) and "$" not in m.group(2)]
    far = re.search(r"\bDOCKER_HOST=[\"']?([^\s\"']+)", text) or re.search(r"\bdocker(?:-compose)?\s+(?:-\S+\s+)*(?:-H|--host)(?:=|\s*)([^\s\"']+)", text)
    if far or re.search(r"\bdocker\b", text) and os.environ.get("DOCKER_HOST"):  # its containers run there
        out.append(("DOCKER_HOST", far.group(1) if far else os.environ["DOCKER_HOST"], "yes"))
    out += [("the service name", "pg-service-" + x, "yes") for x in re.findall(r"\bPGSERVICE=([\w.-]+)", text)]
    for m in CLIENT.finditer(text):
        out += [("the host flag", x.strip("\"'"), "yes") for x in re.findall(r"\s(?:-h|--host|--server|-S)(?:\s+|=)?([\w.\"':-]+)", m.group(1)) if x not in ("elp",)]
        out += [("the host in the command", x, "yes") for x in re.findall(r"\bhost(?:addr)?=([^\s\"'&]+)", m.group(1)) if "://" not in m.group(1)]
        out += [("the service name", "pg-service-" + x, "yes") for x in re.findall(r"\bservice=([\w.-]+)", m.group(1))]
    return out


def command(text):
    """Stores on another computer that a command names itself, for commands that run later."""
    c, names, out = choices(), services(walk()[2]) if in_command(text) else set(), []
    for k, v, kind in in_command(text):
        for h, p in hosts_in(v, kind):
            key = "%s:%s" % (h, p) if near(h, names) else h
            if (not near(h, names) or tunnel(p)) and key not in c["test_hosts"]:
                out.append({"host": h, "key": key})
    return out


def tell(bad):
    o = ["LIVE DATABASE. Nothing was started, because this project is set to use a store that is not on this computer:"]
    for x in bad[:8]:
        o.append("  %s in %s leads to %s%s" % (x["name"], x["where"], x["key"], ", and `%s` passes that port on to another computer" % x["why"] if x["why"] else ""))
    o += ["Tests write data, so point them at a test database first. One of:"]
    names = sorted({x["name"] for x in bad if not x["config"] and x["where"] != "the command"})
    if names:
        o.append("  ut db use %s    then type a local address on stdin. Every program that ut starts gets this value" % names[0])
    if any(x["config"] for x in bad):
        o.append("  ut db not-used HOST --why \"...\"    for a config file that the tests do not load")
    o.append("  ut db test-host HOST    only after the user said that HOST is a test database that may be changed")
    return "\n".join(o)


# Commands that start nothing of the project. Every other command is checked, also one that is added later.
QUIET = set("init doctor tool skill db finding vote verdict decide board covered finish clean stop status update dashboard plan choose step recall remember lessons bugs history metric port pace impact neighbours leftovers target learn "
            "prompt help ci-file gclog probe hot cover worktree".split())


def door(a):
    """Runs before each command. Programs that it starts then get the test addresses."""
    if a.c in QUIET or not os.path.isdir(u.HOME):
        return
    bad = scan(getattr(a, "cwd", None), " ".join(sys.argv[2:]))
    if bad:
        u.die(tell(bad))
    os.environ.update(choices()["use"])


# ---------- reading a live database without hurting it

ROWS, BIG, WORK, COST, BUDGET, TWINS = 200, 10000, 100000, 20000, 20, 3
WORDS = re.compile(r"\b(insert|update|delete|merge|replace|upsert|create|alter|drop|truncate|grant|revoke|call|do|execute|prepare|copy|lock|vacuum|analyze|refresh|cluster|reindex|set|reset|begin|commit|rollback|savepoint|"
                   r"listen|notify|into|outfile|dumpfile|load|handler|attach|share|declare|fetch|import|kill|flush|purge|sleep|benchmark|procedure)\b", re.I)
CALLS = set("""count sum avg min max abs ceil ceiling floor round trunc mod power sqrt sign greatest least coalesce nullif ifnull isnull if length char_length octet_length lower upper trim ltrim rtrim left right substr substring
    position strpos split_part concat concat_ws replace date date_trunc date_part extract now current_date current_timestamp to_char to_timestamp to_date date_format datediff timestampdiff date_add date_sub year month day hour
    minute second week quarter unix_timestamp from_unixtime age make_date make_interval cast convert row_number rank dense_rank ntile lag lead first_value last_value percentile_cont percentile_disc mode stddev variance
    stddev_pop stddev_samp var_pop var_samp array_agg string_agg group_concat json_agg jsonb_agg json_build_object jsonb_build_object array_length cardinality unnest any all some exists in values over filter group within
    and or not on using as select from where by when then else case with between like ilike is distinct having limit offset join lateral interval numeric decimal varchar char pg_relation_size pg_total_relation_size
    pg_table_size pg_indexes_size pg_get_indexdef format_type union intersect except partition order recursive materialized""".split())


def bare(sql):
    """The statement without comments and without what is inside quotes. None when a quote or comment is never closed."""
    out = re.sub(r"'(?:[^'\\]|'')*'|\"[^\"\\]*\"", lambda m: "''" if m.group()[0] == "'" else '"x"', sql)  # in one pass, so a quote inside the other kind hides nothing
    return None if re.search(r"--|/\*|#|\\|\$\w*\$|`", out) or out.count("'") % 2 or out.count('"') % 2 else out


def refuse(sql):
    """Why this statement may not run on a live database, or ''."""
    s = bare(sql.strip().rstrip(";").strip())
    if s is None:
        return "it has a comment, a backslash, a backtick or a quote that does not close. Write it plainly"
    if ";" in s:
        return "one statement at a time"
    if not re.match(r"(select|with)\b", s, re.I):
        return "only SELECT"
    hit = WORDS.search(re.sub(r"\breplace\s*\(", "f(", s, flags=re.I))
    if hit:
        return "it holds the word %s. If that is a column, put it in double quotes" % hit.group().upper()
    odd = [n for n in re.findall(r"([\w.\"]+)\s*\(", s) if n.lower() not in CALLS]
    if odd:
        return "it calls %s(), and only plain counting, text and date functions are allowed here" % odd[0]
    if re.search(r"\brecursive\b", s, re.I):
        return "RECURSIVE can run without end"
    hit = re.search(r"\w*(?:passw|passwd|pwd|secret|token|api_?key|private_?key|salt|credential|card_?num|ssn)\w*", sql, re.I)
    if hit:
        return "%s looks like a secret. Ask without it" % hit.group()
    m = re.search(r"\blimit\s+(\d+)(?:\s+offset\s+(\d+))?$", s, re.I)
    if not m or int(m.group(1)) > ROWS:
        return "end it with LIMIT %d or less" % ROWS
    if m.group(2):
        return "OFFSET reads and throws away every row before it. Filter on the last id you saw"
    if re.search(r"\bselect\s+(?:distinct\s+)?\*|\w\.\*|,\s*\*", s, re.I):
        return "name the columns you need. * also brings large and private ones"
    return ""


def shape(sql):
    """The tables and filters without values and new names, so the same question about another row, or for another column, looks the same."""
    sql = re.sub(r"^.*?\bfrom\b", "from", sql.strip(), count=1, flags=re.I | re.S) if re.match(r"\s*select", sql, re.I) else sql
    sql = re.sub(r"\bas\s+(?:\w+|\"[^\"]*\")", "", sql, flags=re.I)
    s = re.sub(r"'(?:[^']|'')*'|\b\d+(?:\.\d+)?\b", "?", sql)
    return " ".join(re.sub(r"\?(?:\s*,\s*\?)+", "?", s).lower().split())


def cost_pg(plan, size):
    """(rows it reads, the worst step) from EXPLAIN (FORMAT JSON). size: {table: rows}"""
    worst, total = (0, ""), 0

    def walk(n, times, part):
        """times: how often this step runs. part: the share it reads before a LIMIT stops it."""
        nonlocal worst, total
        kids, kind = n.get("Plans", []), n["Node Type"]
        part = 1 if n.get("Filter") else part  # with a filter the limit may never be reached
        rows = n.get("Plan Rows", 0) * part
        if kind == "Seq Scan" or "Scan" in kind and n.get("Filter") and not n.get("Index Cond") and n.get("Relation Name"):  # `Plan Rows` leaves out what the filter throws away
            rows = max(rows, size.get(n.get("Relation Name"), BIG + 1) * part)  # a table without a known size counts as big
        if rows * times > WORK and not n.get("Relation Name"):  # a join or function can make rows out of nothing
            total, worst = max(total, rows * times), max(worst, (rows * times, kind))
        if n.get("Relation Name"):
            total += rows * times
            if rows * times > worst[0]:
                worst = (rows * times, "%s on %s" % (n["Node Type"], n["Relation Name"]))
        for i, k in enumerate(kids):
            again, less = times, 1 if re.search("Sort|Aggregate|Hash|Materialize|Group|Unique|Window", kind) else part
            if kind == "Limit":
                full = k["Total Cost"] - k["Startup Cost"]
                less = min(part, max(0, n["Total Cost"] - k["Startup Cost"]) / full) if full > 0 else part
            if kind == "Nested Loop" and i and k["Node Type"] not in ("Materialize", "Hash"):  # those keep what they read
                again *= max(1, kids[0].get("Plan Rows", 1) * part)
            if k.get("Parent Relationship") == "SubPlan":
                again *= max(1, rows)
            walk(k, again, less)
    walk(plan, 1, 1)
    return total, worst


def cost_my(rows):
    """The same from MySQL's and MariaDB's EXPLAIN table."""
    total, worst, times = 0, (0, ""), {}
    for r in rows:
        at = 4 if len(r) >= 12 else 3  # MariaDB has no partitions column
        n = int(r[at + 5] or 0) if str(r[at + 5] or "0").isdigit() else BIG + 1
        reads = n * times.get(r[0], 1)
        times[r[0]] = max(1, reads)
        total += reads
        if reads > worst[0]:
            worst = (reads, "%s on %s" % ({"ALL": "full table scan", "index": "full index scan"}.get(r[at], r[at] or "read"), r[2]))
    return total, worst


def read(a):
    """One SELECT on a database of the project, read-only, after a look at its plan."""
    import recall
    d, name = u.run_dir(a), a.args[0] if a.args else ""
    envs, _, comps = walk(a.cwd)
    names = services(comps)
    values = [v for k, v in dict(os.environ, **({} if a.allow_host else choices()["use"])).items() if k == name] + [v for k, v, _ in env_values(envs, True) if k == name]

    def place(v):
        """All hosts of an address, so that a second one behind ?host= cannot hide."""
        return ",".join(sorted({"%s:%s" % (h, p) if near(h, names) and tunnel(p or PORTS.get(v.split(":")[0])) else h for h, p in hosts_in(v, "yes")}))
    value = next((v for v in values if place(v) == a.allow_host), values[0] if values else None) or u.die("no setting is named %s. ut db read NAME, such as DATABASE_URL" % (name or "that"))
    kind = {"postgres": "pg", "postgresql": "pg", "mysql": "my", "mysql2": "my", "mariadb": "my"}.get(re.split(r"[:+]", value)[0])
    if not kind or "://" not in value:
        u.die("this reads PostgreSQL and MySQL addresses only. For another store, ask the user to run the read")
    host = place(value)
    if not near(host, names) and host not in (a.allow_host, *choices()["test_hosts"]):
        u.die("%s is on %s, which is not this computer. Show the user the exact query. After a yes: --allow-host %s" % (name, host, host))
    sql = sys.stdin.read().strip().rstrip(";").strip()
    why = refuse(sql)
    if why:
        u.die("refused: " + why)
    log, key = os.path.join(d, "db-reads.jsonl"), shape(sql)
    with open(os.path.join(u.HOME, "db.lock"), "w") as lock:  # one at a time, also when several experts ask
        fcntl.flock(lock, fcntl.LOCK_EX)
        past = [x for x in u.lines(log) if x["host"] == host]
        if sum(x["shape"] == key for x in past) >= TWINS:
            u.die("refused: this is query %d of the same kind. Ask for all rows in one query, with IN (...) or a JOIN" % (TWINS + 1))
        if len(past) >= BUDGET:
            u.die("refused: %d queries went to %s in this run. Join what is left into one, or ask the user" % (len(past), host))
        words = ", ".join("'%s'" % w for w in sorted({x.lower() for x in re.findall(r"\w+", sql)}))
        value = re.sub(r"^(postgres|mysql|mariadb)\w*(\+\w+)?:", lambda m: {"postgres": "postgresql", "mysql": "mysql", "mariadb": "mysql"}[m.group(1)] + ":", value)
        db = SimpleNamespace(url=value, cwd=os.path.abspath(a.cwd or u.ROOT), python=a.python or sys.executable)
        ask = lambda sqls: follow_ask(db, sqls)
        if kind == "pg":
            first = ["BEGIN READ ONLY", "SET LOCAL statement_timeout = '3s'", "SET LOCAL lock_timeout = '500ms'", "SET LOCAL max_parallel_workers_per_gather = 0"]
            plan = ask(first + ["EXPLAIN (FORMAT JSON) " + sql, "SELECT c.relname, max(CASE WHEN c.reltuples >= 0 THEN c.reltuples ELSE pg_relation_size(c.oid) / 40 END) FROM pg_class c "
                                "WHERE c.relkind IN ('r', 'p', 'm') GROUP BY c.relname", "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind IN ('v', 'f') AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND lower(c.relname) IN (%s)" % words, "ROLLBACK"])
            views, tree = plan[6], plan[4][0][0]
            tree = (json.loads(tree) if isinstance(tree, str) else tree)[0]["Plan"]
            reads, worst = cost_pg(tree, {r[0]: float(r[1]) for r in plan[5]})
            if tree["Total Cost"] > COST:
                reads, worst = max(reads, WORK + 1), max(worst, (BIG + 1, "the plan costs %d" % tree["Total Cost"]))
        else:
            maria = "maria" in str(ask(["SELECT version()"])[0][0][0]).lower()
            first = ["SET SESSION max_statement_time = 3" if maria else "SET SESSION max_execution_time = 3000", "SET SESSION innodb_lock_wait_timeout = 1", "START TRANSACTION READ ONLY"]
            plan = ask(first + ["EXPLAIN " + ("" if maria else "FORMAT=TRADITIONAL ") + sql, "SELECT table_name FROM information_schema.tables WHERE table_schema = database() AND table_type = 'VIEW' AND lower(table_name) IN (%s)" % words, "ROLLBACK"])
            (reads, worst), views = cost_my(plan[3]), plan[4]
        if views:
            u.die("refused: %s is a view or a table on another server, and it can hide slow work. Ask the tables under it" % views[0][0])
        if worst[0] > BIG or reads > WORK:
            u.die("refused: it would read about %d rows (%s). Filter on a column with an index, or join in the other order. For a rough count of a table, read reltuples from pg_class%s" % (
                reads, worst[1], "" if kind == "pg" else " or table_rows from information_schema.tables"))
        u.append(log, {"host": host, "shape": recall.hide(key), "rows_read": int(reads), "t": time.time()})
        began = time.monotonic()
        rows = ask(first + [sql, "ROLLBACK"])[len(first)]
        took = time.monotonic() - began
    for r in rows[:ROWS]:
        print("\t".join(mask("" if x is None else str(x))[:200].replace("\n", " ") for x in r))
    print("[%d rows, about %d read, %.2f s with connecting, read-only, query %d of %d on %s]" % (len(rows), reads, took, len(past) + 1, BUDGET, host))


def mask(text):
    import recall
    return re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "(email)", recall.hide(text))


def follow_ask(db, sql):
    """Every statement in one connection. The first that fails ends it, so a query never runs without the read-only lines before it."""
    import follow
    got = follow.Store.ask(SimpleNamespace(kind="", strict=True, **vars(db)), sql)
    bad = next((x for x in got if isinstance(x, dict)), None)
    if bad or len(got) != len(sql):
        u.die("the database said: " + mask(re.sub(r"\"[^\"]*@[^\"]*\"|: \"[^\"]*\"$", "(hidden)", (bad or {"error": "nothing"})["error"])))
    return got


def report(d):
    """Lines for REPORT.md."""
    c, n = choices(), {}
    for x in u.lines(os.path.join(d, "db-reads.jsonl")):
        n[x["host"]] = n.get(x["host"], 0) + 1
    o = ["- Tests could write to `%s`. You said it is a test database." % h for h in c["test_hosts"]]
    o += ["- `%s` is in a config file and was taken as not used by the tests: %s" % x for x in c["not_used"].items()]
    o += ["- %d read-only quer%s to `%s`." % (k, "y" if k == 1 else "ies", h) for h, k in n.items()]
    return ["## Databases", ""] + o + [""] if o else []


def cmd_db(a):
    """Where the project's databases are, a safe test address, and careful reads of a live one."""
    c = choices()
    if a.do == "check":
        bad = scan(a.cwd)
        print(tell(bad) if bad else "no store outside this computer was found in the environment, .env files and common config files")
        for k in c["use"]:
            print("%s is set for tests by `ut db use`" % k)
        sys.exit(1 if bad else 0)
    if a.do == "read":
        return read(a)
    if len(a.args) != 1:
        u.die("give one name: ut db %s %s" % (a.do, "SETTING" if a.do == "use" else "HOST"))
    one = a.args[0]
    if a.do == "use":
        if not re.fullmatch(r"[A-Za-z_]\w*", one):
            u.die("not the name of a setting. The address goes on stdin")
        value = sys.stdin.read().strip()
        names = services(walk()[2])
        far = [h for h, p in hosts_in(value, "yes") if not near(h, names) and h not in c["test_hosts"] or tunnel(p or PORTS.get(re.split(r"[:+]", value)[0]))]
        if far:
            u.die("refused: %s is not a store on this computer" % far[0])
        if value:
            c["use"][one] = value
        else:
            c["use"].pop(one, None)
    elif a.do == "test-host":
        c["test_hosts"][one.lower()] = "the user said so"
    else:
        if not a.why:
            u.die("--why: how do the tests start without this file?")
        if not any(x["config"] and x["key"] == one.lower() for x in scan(a.cwd)):
            u.die("only for a host in a config file, and no config file names %s. For a setting use: ut db use NAME" % one)
        c["not_used"][one.lower()] = " ".join(a.why.split())[:150]
    choices(c)
    print("saved")


def register(add):
    add("db", cmd_db, ("do", {"choices": ["check", "use", "test-host", "not-used", "read"], "nargs": "?", "default": "check"}), ("args", {"nargs": "*"}), ("--why", {}), ("--cwd", {}), ("--python", {}),
        ("--allow-host", {"help": "read only, after the user said yes to this host and this query"}))
