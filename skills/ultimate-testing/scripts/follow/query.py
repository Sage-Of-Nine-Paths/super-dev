"""Reads a local Postgres or MySQL test database with the Python driver the project already has. stdin {url, sql: [...]}. Only reads."""
import json
import sys
from urllib.parse import unquote, urlsplit

o = json.load(sys.stdin)
u = urlsplit(o["url"])
pg = u.scheme.startswith("postgres")
who = dict(host=u.hostname, port=u.port or (5432 if pg else 3306), user=unquote(u.username or ""), password=unquote(u.password or ""))
c = None
for name in ("psycopg", "psycopg2") if pg else ("pymysql", "MySQLdb"):
    try:
        m = __import__(name)
    except ImportError:
        continue
    c = m.connect(o["url"]) if pg else m.connect(database=u.path[1:], **who)
    break
if c is None:
    sys.exit("no driver")
c.autocommit = True if pg else c.autocommit(True)
out = []
for s in o["sql"]:
    k = c.cursor()
    try:
        k.execute(s)
        out.append([list(r) for r in k.fetchall()] if k.description else [])
    except Exception as e:
        out.append({"error": str(e)[:120]})
        if o.get("strict"):  # no query runs after the read-only line before it failed
            break
print(json.dumps(out, default=str))
