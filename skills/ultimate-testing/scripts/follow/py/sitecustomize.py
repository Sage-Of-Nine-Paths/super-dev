"""Loaded into a Python app by `ut trace`. Turns OpenTelemetry on from the tool cache. The app's source stays untouched."""
import json
import os
import sys


def _start(home):
    import builtins

    def note(**o):
        with open(os.environ["UT_NOTES"], "a") as f:
            f.write(json.dumps(o) + "\n")

    sys.path.append(home)  # last, so the app's own versions of shared packages win
    try:
        from opentelemetry.instrumentation import dbapi
        from opentelemetry.instrumentation.auto_instrumentation import initialize

        def through(name):  # OpenTelemetry sees cursors only, and sqlite3 also runs SQL straight on the connection
            def call(self, *a, **k):
                getattr(self.__wrapped__, name)  # a driver without this shortcut still fails as before
                c = self.cursor()
                getattr(c, name)(*a, **k)
                return c
            return call
        for n in ("execute", "executemany"):
            setattr(dbapi.TracedConnectionProxy, n, through(n))
        initialize()
    except Exception as e:
        note(failed=repr(e)[:200])

    stores = {"psycopg": "postgresql", "psycopg2": "postgresql", "asyncpg": "postgresql", "pymysql": "mysql", "MySQLdb": "mysql",
              "redis": "redis", "pymongo": "mongodb"}
    blind = ("asyncmy", "oracledb", "pyodbc", "duckdb", "neo4j", "libsql", "mysql.connector")

    real, seen = builtins.__import__, set()

    def imp(name, g=None, *a, **k):  # only what the app itself imports. OpenTelemetry loads every driver it finds
        if name in stores or name in blind:
            who = ((g or {}).get("__name__") or "").split(".")[0]
            if name not in seen and who not in ("opentelemetry", name.split(".")[0]):
                seen.add(name)
                note(**({"loaded": name, "store": stores[name]} if name in stores else {"unwatched": name}))
        return real(name, g, *a, **k)
    builtins.__import__ = imp


if os.environ.get("UT_OTEL_PY"):
    try:
        _start(os.environ["UT_OTEL_PY"])
    except Exception:
        pass
