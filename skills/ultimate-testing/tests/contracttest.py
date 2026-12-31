"""Checks `ut contract`: what breaks a caller, what does not, and what nobody can tell. Run: python3 tests/contracttest.py"""
import copy, json, os, shutil, subprocess, sys, tempfile, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ.setdefault("UT_TELEMETRY", "off")

for k in ("UT_ROOT", "UT_RUN", "UT_RAW", "UT_URL"):  # this test may itself run inside `ut gate`
    os.environ.pop(k, None)

UT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "ut.py")
home = os.path.realpath(tempfile.mkdtemp(prefix="ut-contract-"))


def ut(*a, code=0, has=(), no=()):
    p = subprocess.run([sys.executable, UT, *map(str, a)], cwd=home, capture_output=True, text=True)
    out = p.stdout + p.stderr
    assert p.returncode == code and all(x in out for x in has) and not any(x in out for x in no), "%s\nwanted exit %s with %s without %s, got %s\n%s" % (a, code, has, no, p.returncode, out)
    return out


def write(name, x):
    with open(os.path.join(home, name), "w") as f:
        f.write(x if isinstance(x, str) else json.dumps(x))


item = {"type": "object", "required": ["id", "price"], "properties": {"id": {"type": "integer"}, "price": {"type": "integer"}, "state": {"type": "string", "enum": ["new", "paid"]}, "next": {"$ref": "#/components/schemas/Item"}}}
OLD = {"openapi": "3.1.0", "components": {"schemas": {"Item": item}}, "paths": {
    "/items/{id}": {"get": {"parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "integer"}}, {"name": "full", "in": "query", "schema": {"type": "boolean"}}],
                            "responses": {"200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Item"}}}}}}},
    "/items": {"post": {"requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object", "required": ["name"], "properties": {"name": {"type": "string", "maxLength": 50}, "note": {"type": "string"}}}}}},
                        "responses": {"201": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Item"}}}}}}}}}


def change(f):
    x = copy.deepcopy(OLD)
    f(x, x["components"]["schemas"]["Item"], x["paths"]["/items"]["post"]["requestBody"]["content"]["application/json"]["schema"])
    write("new.json", x)


write("old.json", OLD)
write("client.js", "show(item.price)\n")
for a in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-qm", "x"]):
    subprocess.run(["git", *a], cwd=home, check=True)
ut("init", "--feature", "items")
diff = lambda **k: ut("contract", "diff", "old.json", "new.json", **k)
# (what changed, exit code, what must be said)
CASES = [
    (lambda x, i, b: None, 0, ["0 break callers"]),
    (lambda x, i, b: x["paths"].update({"/items/{key}": x["paths"].pop("/items/{id}")}) or x["paths"]["/items/{key}"]["get"]["parameters"][0].update(name="key"), 0, ["0 break callers"]),  # another name for a path part
    (lambda x, i, b: i["properties"].update(extra={"type": "string"}), 0, ["safe"]),
    (lambda x, i, b: i["properties"].pop("price"), 1, ["price was removed", "client.js"]),
    (lambda x, i, b: i["properties"]["price"].update(type="string"), 1, ["price was integer, now string"]),
    (lambda x, i, b: i["properties"]["price"].update(type=["integer", "null"]), 1, ["price can now be null"]),
    (lambda x, i, b: i["required"].remove("price"), 1, ["price may now be missing"]),
    (lambda x, i, b: i["properties"]["state"]["enum"].append("refunded"), 0, ["CHECK", "refunded"]),
    (lambda x, i, b: b["required"].append("note"), 1, ["note is now required"]),
    (lambda x, i, b: b["properties"].update(tax={"type": "integer"}), 0, ["0 break callers"]),
    (lambda x, i, b: (b["properties"].update(tax={"type": "integer"}), b["required"].append("tax")), 1, ["tax is new and required"]),
    (lambda x, i, b: b["properties"]["name"].update(maxLength=20), 1, ["stricter maxLength: 20, was 50"]),
    (lambda x, i, b: b["properties"]["name"].update(maxLength=80), 0, ["0 break callers"]),
    (lambda x, i, b: x["paths"].pop("/items"), 1, ["POST /items: this call was removed"]),
    (lambda x, i, b: x["paths"]["/items/{id}"]["get"]["parameters"][1].update(required=True), 1, ["query parameter full is now required"]),
    (lambda x, i, b: i["properties"].update(state={"oneOf": [{"type": "string"}, {"type": "integer"}]}), 3, ["CANNOT TELL", "several forms"]),
    (lambda x, i, b: i["properties"].update(state={"$ref": "other.json#/State"}), 3, ["other.json#/State", "not read"]),
    (lambda x, i, b: x["components"]["schemas"]["Owner"]["properties"].pop("email"), 1, ["owner.email was removed"]),  # behind "Owner or null"
    (lambda x, i, b: x["components"]["schemas"]["Card"]["properties"]["last"].update(type="integer"), 1, ["pay.last was string, now integer"]),  # one of several forms
    (lambda x, i, b: i["properties"].update(owner={"$ref": "#/components/schemas/Owner"}), 0, ["0 break callers"]),  # it can no longer be null
    (lambda x, i, b: i["properties"]["prices"].update(additionalProperties={"type": "string"}), 1, ["prices.* was integer, now string"]),
    (lambda x, i, b: b.update(additionalProperties=False), 1, ["the body no longer takes extra fields"]),
    (lambda x, i, b: b["allOf"][1]["properties"]["code"].update(maxLength=5), 1, ["code has a stricter maxLength: 5, was 10"]),
    (lambda x, i, b: b["properties"].update(made={"type": "string", "readOnly": True}) or b["required"].append("made"), 0, ["0 break callers"]),  # the server fills it
    (lambda x, i, b: b["properties"]["tax_rate"].update(exclusiveMinimum=True), 1, ["stricter exclusiveMinimum"]),
    (lambda x, i, b: b["properties"]["tax_rate"].update(multipleOf=5), 1, ["multiple of 5"]),
    (lambda x, i, b: b["properties"]["name"].update(contentEncoding="base64"), 3, ["contentEncoding"]),  # a word this script does not know
    (lambda x, i, b: x["paths"]["/items"]["post"].pop("requestBody"), 1, ["no longer takes a body"]),
    (lambda x, i, b: x["paths"]["/items"]["post"].update(security=[{"key": []}]), 1, ["it now needs a login or key"]),
    (lambda x, i, b: x["components"]["securitySchemes"].update(key={"type": "http", "scheme": "bearer"}), 1, ["a login that worked before no longer does"]),
    (lambda x, i, b: x["paths"]["/items/{id}"]["get"].update(security=[{"key": []}, {"other": []}]), 0, ["0 break callers"]),
    (lambda x, i, b: x.update(servers=[{"url": "https://api.example.com/v2"}]), 1, ["/v1, now /v2"]),
    (lambda x, i, b: x["paths"]["/items"]["post"]["responses"]["201"].pop("headers"), 1, ["the header Location was removed"]),
    (lambda x, i, b: x["components"]["schemas"].update(Unused={"type": "string"}), 0, ["NOTE: the files differ here", "Unused"]),
]
S = OLD["components"]["schemas"]
S["Owner"] = {"type": "object", "properties": {"name": {"type": "string"}, "email": {"type": "string"}}}
S["Card"], S["Cash"] = ({"type": "object", "properties": {"last": {"type": "string"}, k: {"type": "string"}}} for k in ("card", "cash"))
item["properties"].update(owner={"anyOf": [{"$ref": "#/components/schemas/Owner"}, {"type": "null"}]}, prices={"type": "object", "additionalProperties": {"type": "integer"}},
                          pay={"oneOf": [{"$ref": "#/components/schemas/Card"}, {"$ref": "#/components/schemas/Cash"}]})
post = OLD["paths"]["/items"]["post"]
post["requestBody"]["content"]["application/json"]["schema"]["properties"]["tax_rate"] = {"type": "integer", "minimum": 0}
post["requestBody"]["content"]["application/json"]["schema"]["allOf"] = [{"properties": {"code": {"type": "string", "maxLength": 10}}}, {"properties": {"code": {"type": "string", "maxLength": 10, "description": "x"}}}]
post["responses"]["201"]["headers"] = {"Location": {"schema": {"type": "string"}}}
OLD["paths"]["/items/{id}"]["get"]["security"] = [{"key": []}]
OLD["components"]["securitySchemes"] = {"key": {"type": "apiKey", "in": "header", "name": "X-Key"}}
OLD["servers"] = [{"url": "https://api.example.com/v1"}]
write("old.json", OLD)
for f, code, has in CASES:
    change(f)
    diff(code=code, has=has)
# Swagger 2.0 names its content types and address in other places
TWO = {"swagger": "2.0", "basePath": "/v1", "produces": ["application/json"], "paths": {"/a": {"get": {"parameters": [{"name": "n", "in": "query", "type": "integer", "required": True}], "responses": {"200": {"schema": {"type": "string"}}}}}}}
write("two.json", TWO)
for k, v, word in (("basePath", "/v2", "/v1, now /v2"), ("produces", ["text/xml"], "no longer answers with application/json")):
    write("three.json", dict(TWO, **{k: v}))
    ut("contract", "diff", "two.json", "three.json", code=1, has=[word])
ut("contract", "diff", "two.json", "two.json", has=["0 break callers"])
write("m1.json", {"price": 1200}), write("m2.json", {"price": 12})
ut("contract", "diff", "m1.json", "m2.json", has=["CHECK", "price has another value: 12, was 1200"])
change(lambda x, i, b: i["properties"].pop("price"))
shutil.copy(os.path.join(home, "new.json"), os.path.join(home, "old.json"))
write("m1.json", {"vat": 18, "seat": 4, "created_at": 1, "updatedAt": 1}), write("m2.json", {"vat": 5, "seat": 9, "created_at": 2, "updatedAt": 2})
out = ut("contract", "diff", "m1.json", "m2.json", has=["vat has another value: 5, was 18", "seat has another value"])
assert "created_at" not in out and "updatedAt" not in out, "a time differs on every call"
write("none.json", ""), write("page.json", "<html>500 Internal Server Error</html>"), write("words.json", "it failed")
for f, word in (("none.json", "is empty"), ("page.json", "HTML"), ("words.json", "no data"), ("nope.json", "no such file")):
    assert "Traceback" not in ut("contract", "diff", f, f, code=2, has=[word])
ut("contract", "diff", "old.json", "--base", "HEAD", code=1, has=["price was removed"])
write("a.json", {"id": 1, "total": 5}), write("b.json", {"id": "1", "total": 5})  # one message of a queue
ut("contract", "diff", "a.json", "b.json", code=1, has=["id was integer, now string"])


class App(BaseHTTPRequestHandler):
    def do_GET(self):
        new, code = self.server.new, 200
        path, _, query = self.path.partition("?")
        if path == "/items/1":
            body = {"id": 1, "price": 12 if new else 1200, "seen_at": os.urandom(4).hex(), "tags": []}
        elif path == "/list":
            body = [{"id": 1, "name": "a"}, {"id": 2}] if new else [{"id": 1, "name": "a"}, {"id": 2, "name": "b"}]
        elif path == "/find":
            code, body = (500, 'Traceback (most recent call last): File "/app/x.py", line 3') if "abc" in query else (400, {"error": "n"}) if "n=" not in query else (200, {"n": "one"})
        elif path == "/long":
            body = [{"price": 12 if new and n > 20 else 1200} for n in range(30)]
        elif path == "/few":
            body = [{"price": 5}] * (2 if new else 30)
        else:
            code, body = 404, {"error": "no"}
        out = json.dumps(body).encode()
        self.send_response(code), self.send_header("content-length", str(len(out))), self.end_headers(), self.wfile.write(out)

    def log_message(self, *a):
        pass


servers = []
for new in (0, 1):
    s = ThreadingHTTPServer(("127.0.0.1", 0), App)
    s.new = new
    threading.Thread(target=s.serve_forever, daemon=True).start()
    servers.append(s)
old, new = ("http://localhost:%d" % s.server_port for s in servers)
write("req.json", [{"path": "/items/1"}])
ut("contract", "live", "--requests", "req.json", "--old-url", old, "--new-url", new, code=3, has=["price has another value: 12, was 1200", "a list is empty"], no=["seen_at"])
write("req.json", [{"path": "/list"}])
ut("contract", "live", "--requests", "req.json", "--old-url", old, "--new-url", new, code=1, has=["[].name may now be missing"])
write("req.json", [{"path": "/long"}, {"path": "/few"}])
ut("contract", "live", "--requests", "req.json", "--old-url", old, "--new-url", new, has=["another value: 12, was 1200, and 8 more like it", "the length of the list has another value: 2, was 30"])
write("req.json", [{"path": "/gone"}])
ut("contract", "live", "--requests", "req.json", "--old-url", old, "--new-url", new, code=3, has=["both answered 404"])
ut("contract", "live", "--requests", "req.json", "--old-url", old, "--new-url", "http://localhost:9", code=3, has=["did not answer"])
ut("contract", "live", "--requests", "req.json", "--old-url", old, "--new-url", old, code=2, has=["the same app"])
ut("contract", "live", "--requests", "req.json", "--old-url", old, "--new-url", "https://example.com", code=2, has=["not this computer"])
write("find.json", {"openapi": "3.0.0", "paths": {"/find": {"get": {"parameters": [{"name": "n", "in": "query", "required": True, "schema": {"type": "integer"}}],
      "responses": {"200": {"content": {"application/json": {"schema": {"type": "object", "properties": {"n": {"type": "integer"}}}}}}}}, "post": {"responses": {"200": {}}}}}})
out = ut("contract", "odd", "find.json", "--new-url", new, code=1, has=["n is string, described as integer", 'n = "abc" it answered 500', "inner error text", "NOT TESTED, they write data: POST /find"])
assert "accepted no n" not in out
for s in servers:
    s.shutdown()
shutil.rmtree(home)
print("contract: ok, %d kinds of change" % len(CASES))
