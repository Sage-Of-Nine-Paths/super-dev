"""Loaded through PYTHONPATH. The app's source stays untouched.
Records memory, GC, threads, HTTP out and DB calls. Must never break the app."""
import os


def _start(out):
    import atexit, gc, json, re, resource, sys, threading, time, builtins
    buf, lock = [], threading.Lock()
    path = os.path.join(out, "%d.ndjson" % os.getpid())

    def log(k, **o):
        o.update(k=k, t=time.time())
        buf.append(json.dumps(o))

    def flush():
        with lock:
            if buf:
                b = buf[:]
                del buf[:len(b)]
                with open(path, "a") as f:
                    f.write("\n".join(b) + "\n")

    log("start", argv=" ".join(os.path.basename(a) for a in getattr(sys, "orig_argv", ["python"])[1:4]))
    page = os.sysconf("SC_PAGE_SIZE")
    leak = os.environ.get("UT_FORCE_GC")
    if leak:
        import tracemalloc
        tracemalloc.start(1)

    def rss():
        try:
            with open("/proc/self/statm") as f:
                return int(f.read().split()[1]) * page / 1048576
        except OSError:  # macOS has no /proc: this is the peak, so only growth in the peak is visible
            return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1048576

    own = threading.local()

    def sample():
        log("mem", rss=round(rss(), 3), threads=threading.active_count())  # no heap: Python counts only its small blocks, so a leak of large ones would look stable
        for f in extra:
            f()
        if leak:
            own.forced = True
            gc.collect()
            own.forced = False
            log("fgc", heap=round(tracemalloc.get_traced_memory()[0] / 1048576, 4))
        flush()

    app = os.environ.get("UT_APP", os.getcwd()) + os.sep
    names = {}

    def rel(f):
        if f not in names:
            r = os.path.realpath(f)
            names[f] = r[len(app):] if r.startswith(app) and "site-packages" not in r and not f.startswith("<") else None
        return names[f]

    extra, fresh = [], []
    sampler = [None]  # before any thread that reads it
    if os.environ.get("UT_CPU"):  # samples every thread, so waiting inside a call counts too
        cpu = {"busy": 0, "fns": {}, "lines": {}}
        sys.setswitchinterval(0.0001)  # at the usual 5 ms, work shorter than that is never seen: the sampler gets its turn only when the app stops to read or write
        idle = {("selectors.py", "select"), ("threading.py", "wait"), ("socket.py", "accept"), ("queue.py", "get")}

        def look():
            me = threading.get_ident()
            while True:
                time.sleep(0.005)
                for tid, f in list(sys._current_frames().items()):
                    if tid == me or tid == sampler[0]:
                        continue
                    leaf = f.f_code
                    if (os.path.basename(leaf.co_filename), leaf.co_name) in idle:
                        continue
                    owner, done = None, set()
                    while f:
                        r = rel(f.f_code.co_filename)
                        if r:
                            key = "%s %s:%d" % (f.f_code.co_name, r, f.f_code.co_firstlineno)
                            v = cpu["fns"].setdefault(key, {"self": 0, "total": 0, "via": {}})
                            if not owner:
                                owner = True
                                cpu["busy"] += 1
                                v["self"] += 1
                                ln = "%s:%d" % (r, f.f_lineno)
                                cpu["lines"][ln] = cpu["lines"].get(ln, 0) + 1
                                if leaf is not f.f_code:
                                    v["via"][leaf.co_name] = v["via"].get(leaf.co_name, 0) + 1
                            if key not in done:
                                done.add(key)
                                v["total"] += 1
                        f = f.f_back

        def send_cpu():
            out = json.loads(json.dumps(cpu))
            cpu.update(busy=0, fns={}, lines={})
            log("cpu", **out)
        extra.append(send_cpu)
        threading.Thread(target=look, daemon=True, name="ut-cpu").start()
        fresh.append(lambda: (cpu.update(busy=0, fns={}, lines={}), threading.Thread(target=look, daemon=True, name="ut-cpu").start()))

    if os.environ.get("UT_COVER"):
        if sys.version_info < (3, 12):
            sys.stderr.write("ultimate-testing: coverage needs Python 3.12 or newer\n")
        else:
            import importlib.util
            spec = importlib.util.spec_from_file_location("ut_func_run", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "func_run.py"))
            func_run = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(func_run)
            mon, hits, sent = sys.monitoring, {}, {}
            ways = func_run.Branches(lambda code: rel(code.co_filename))
            mon.use_tool_id(mon.COVERAGE_ID, "ultimate-testing")

            def on_line(code, line):
                r = rel(code.co_filename)
                if r:
                    hits.setdefault(r, set()).add(line)
                return mon.DISABLE  # each line reports once, so it stays fast
            for e, f in ways.hooks + [(mon.events.LINE, on_line)]:
                mon.register_callback(mon.COVERAGE_ID, e, f)
            mon.set_events(mon.COVERAGE_ID, ways.events | mon.events.LINE)

            def send_cover():
                half = {rel(f): v for f, v in ways.gaps().items()}
                for f in list(hits):
                    now = {"hit": sorted(list(hits[f])), "half": half.get(f, [])}  # all so far, so the last one is complete
                    if sent.get(f) != now:
                        sent[f] = now
                        log("cover", file=f, **now)
            extra.append(send_cover)
            fresh.append(sent.clear)

    def loop():
        sampler[0] = threading.get_ident()
        every = float(os.environ.get("UT_EVERY_MS", 250)) / 1000
        while True:
            time.sleep(every)
            try:
                sample()
            except Exception as e:
                log("probe-error", error=repr(e))

    began = [0.0]

    def on_gc(phase, info):
        if getattr(own, "forced", False):
            return
        if phase == "start":
            began[0] = time.perf_counter()
        else:
            log("gc", kind="gen%d" % info["generation"], ms=(time.perf_counter() - began[0]) * 1000)
    gc.callbacks.append(on_gc)

    def db(sql):
        s = re.sub(r"\s+", " ", sql if isinstance(sql, str) else str(sql)).strip()
        w = s.split(" ", 1)[0].lower()
        op = ("read" if w in ("select", "show", "explain", "find", "aggregate", "count", "distinct", "get", "mget", "hget", "hgetall", "exists", "ttl", "keys", "scan", "lrange", "llen", "smembers", "zrange") or w == "with" and not re.search(r"\b(insert|update|delete)\b", s, re.I)
              else "write" if w in ("insert", "update", "delete", "merge", "replace", "with", "create", "drop", "alter", "copy", "findandmodify", "bulkwrite", "set", "setex", "setnx", "mset", "del", "hset", "hdel",
                                     "incr", "incrby", "decr", "expire", "lpush", "rpush", "lpop", "rpop", "sadd", "srem", "zadd", "zrem", "xadd") else "other")
        log("db", op=op, req=None, sql=re.sub(r"\b\d+\b", "?", re.sub(r"'[^']*'", "?", s))[:160])

    def wrap(cls, name, see):
        f = getattr(cls, name)
        if getattr(f, "_ut", False):
            return

        def g(self, *a, **k):
            try:
                see(self, *a, **k)
            except Exception:
                pass
            return f(self, *a, **k)
        g._ut = True
        setattr(cls, name, g)

    def patch_sqlite(m):
        # Not set_trace_callback: it needs the GIL while SQLite holds its own lock,
        # which freezes apps that share a connection between threads.
        real, direct = m.connect, sys.version_info >= (3, 11)  # before 3.11 the C version calls cursor(), and our cursor counts

        class Cursor(m.Cursor):
            pass

        class Connection(m.Connection):
            def cursor(self, factory=Cursor):
                return super().cursor(factory)

            def execute(self, sql, *a):  # from 3.11 the C version skips cursor(), so count here
                if direct:
                    db(sql)
                return super().execute(sql, *a)

            def executemany(self, sql, *a):
                if direct:
                    db(sql)
                return super().executemany(sql, *a)
        wrap(Cursor, "execute", see_sql)
        wrap(Cursor, "executemany", see_sql)

        def connect(*a, **k):
            if len(a) < 6:
                k.setdefault("factory", Connection)
            return real(*a, **k)
        m.connect = m.dbapi2.connect = connect  # Django and SQLAlchemy take it from dbapi2

    def see_sql(self, query, *a, **k):
        db(query)

    def patch_psycopg2(m):  # its own cursor is written in C and cannot be changed, so hand out one that can
        class Cursor(m.extensions.cursor):
            def execute(self, *a, **k):
                return super().execute(*a, **k)

            def executemany(self, *a, **k):
                return super().executemany(*a, **k)
        both(Cursor)
        real = m.connect

        def connect(*a, **k):
            c = real(*a, **k)
            if c.cursor_factory is None:
                c.cursor_factory = Cursor
            return c
        m.connect = connect

    def both(*classes):
        for c in classes:
            wrap(c, "execute", see_sql)
            wrap(c, "executemany", see_sql)

    def patch_asyncpg(m):
        for f in ("execute", "executemany", "fetch", "fetchval", "fetchrow", "fetchmany"):
            wrap(m.connection.Connection, f, see_sql)
            if hasattr(m.prepared_stmt.PreparedStatement, f):
                wrap(m.prepared_stmt.PreparedStatement, f, lambda self, *a, **k: db(self._query))

    def patch_redis(m):
        def see(self, *a, **k):
            db(str(a[0]))
        for c in (m.client, m.asyncio.client):
            wrap(c.Redis, "execute_command", see)
            wrap(c.Pipeline, "pipeline_execute_command", see)

    def patch_pymongo(m):  # pymongo has an official hook for this
        from pymongo import monitoring

        class Listener(monitoring.CommandListener):
            def started(self, e):
                target = e.command.get(e.command_name)
                if isinstance(target, str):  # server housekeeping has no collection
                    db("%s %s" % (e.command_name, target))

            def succeeded(self, e):
                pass

            def failed(self, e):
                pass
        monitoring.register(Listener())

    todo = {
        "sqlite3": patch_sqlite,
        "psycopg": lambda m: both(m.Cursor, m.AsyncCursor),
        "psycopg2": patch_psycopg2,
        "psycopg2.extras": lambda m: [wrap(c, "execute", see_sql) for c in (m.DictCursor, m.RealDictCursor, m.NamedTupleCursor)],
        "asyncpg": patch_asyncpg,
        "redis": patch_redis,
        "pymongo": patch_pymongo,
        "pymysql": lambda m: wrap(m.cursors.Cursor, "execute", see_sql),
        "MySQLdb.cursors": lambda m: wrap(m.BaseCursor, "execute", see_sql),
        "http.client": lambda m: wrap(m.HTTPConnection, "putrequest",
                                      lambda self, method, url, *a, **k: log("http", req=None, to="%s %s" % (method, self.host))),
    }
    # Loaded but not counted. A report must say so and must never show "0 calls".
    todo.update({n: None for n in ("mysql.connector", "asyncmy", "oracledb", "pyodbc", "pymssql", "duckdb", "cassandra", "neo4j", "libsql", "valkey")})
    real_import = builtins.__import__

    def imp(name, *a, **k):
        r = real_import(name, *a, **k)
        for n in [n for n in todo if n in sys.modules]:
            m = sys.modules[n]
            if getattr(getattr(m, "__spec__", None), "_initializing", False):
                continue
            fn = todo.pop(n)
            try:
                fn(m)
                ok = True
            except Exception:
                ok = False
            if n != "http.client":
                log("watched" if ok else "unwatched", name=n)
        return r
    builtins.__import__ = imp

    def last():
        try:
            sample()
        except Exception:
            pass
    atexit.register(last)
    threading.Thread(target=loop, daemon=True, name="ut-probe").start()

    def child():  # threads do not live on in a forked worker, and it needs a file of its own
        nonlocal path, lock
        path, lock = os.path.join(out, "%d.ndjson" % os.getpid()), threading.Lock()
        buf.clear()
        log("start", argv=" ".join(os.path.basename(a) for a in getattr(sys, "orig_argv", ["python"])[1:4]))
        for x in fresh:
            x()
        threading.Thread(target=loop, daemon=True, name="ut-probe").start()
        real = os._exit

        def leave(code):  # multiprocessing ends its workers with this, which skips atexit
            last()
            real(code)
        os._exit = leave
    os.register_at_fork(after_in_child=child)


if os.environ.get("UT_OUT"):
    try:
        _start(os.environ["UT_OUT"])
    except Exception:
        pass


def _next():  # Python loads one sitecustomize only, so the app's own would stay hidden behind this file
    import importlib.machinery, importlib.util, sys
    here = os.path.dirname(os.path.abspath(__file__))
    spec = importlib.machinery.PathFinder.find_spec("sitecustomize", [p for p in sys.path if os.path.abspath(p or ".") != here])
    if spec and spec.loader:
        spec.loader.exec_module(importlib.util.module_from_spec(spec))


_next()
