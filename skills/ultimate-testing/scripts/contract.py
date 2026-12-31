"""Did a change break other apps that use this API? The script compares and judges the shape. The agent says who else calls it. See references/contract.md."""
import http.client, json, os, re, sys, time
from urllib.parse import quote, urlsplit

import ut as u

METHODS = ("get", "put", "post", "delete", "patch", "head", "options")
LIMITS = {"maximum": -1, "exclusiveMaximum": -1, "maxLength": -1, "maxItems": -1, "minimum": 1, "exclusiveMinimum": 1, "minLength": 1, "minItems": 1}  # the direction that is stricter
KNOWN = {"$ref", "type", "nullable", "format", "enum", "pattern", "items", "properties", "required", "allOf", "oneOf", "anyOf", "not", "additionalProperties", "multipleOf", "unread", *LIMITS}
WORDS = {"title", "description", "summary", "example", "examples", "deprecated", "externalDocs", "xml", "readOnly", "writeOnly", "$comment", "$id", "$schema", "$defs", "definitions", "allowEmptyValue", "discriminator"}  # they change nothing for a caller


# ---------- read a description of an API

def load(text, name):
    try:
        return json.loads(text)
    except ValueError:
        pass
    if not text.strip() or text.lstrip()[0] == "<":  # both sides broken the same way would compare as equal
        u.die("%s %s, so there is nothing to compare" % (name, "is an HTML or XML page" if text.strip() else "is empty"))
    try:
        import yaml
        got = yaml.safe_load(text)
        return got if isinstance(got, (dict, list)) else u.die("%s holds no data, only: %s" % (name, " ".join(text.split())[:80]))
    except ImportError:
        u.die("%s is YAML, and this Python cannot read it. Turn it into JSON with the project's own tool, such as `npx redocly bundle --ext json` or `ruby -ryaml -rjson -e 'puts JSON.dump(YAML.load(STDIN.read))'`" % name)
    except Exception as e:
        u.die("%s is neither JSON nor YAML: %s" % (name, str(e).split("\n")[0]))


def is_spec(x):
    return isinstance(x, dict) and isinstance(x.get("paths"), dict) and bool(x.get("openapi") or x.get("swagger"))


class Side:
    """One version of an API description, with its $refs followed."""

    def __init__(self, doc):
        self.doc = doc

    def at(self, x):
        for _ in range(20):
            if not (isinstance(x, dict) and "$ref" in x):
                return x if isinstance(x, dict) else {}
            ref, x = x["$ref"], self.doc
            if not ref.startswith("#/"):
                return {"unread": ref}  # another file
            for part in ref[2:].split("/"):
                x = (x or {}).get(part.replace("~1", "/").replace("~0", "~")) if isinstance(x, dict) else None
        return {"unread": "a $ref that leads to itself"}

    def shape(self, x):
        """A schema with allOf joined into it."""
        x = self.plain(self.at(x))
        for k in ("anyOf", "oneOf"):  # "X or null" is a nullable X
            some = [v for v in x.get(k) or [] if v != {"type": "null"}]
            if len(some) == 1:
                x = dict({w: v for w, v in x.items() if w != k}, allOf=(x.get("allOf") or []) + some, **({"nullable": True} if len(x[k]) > 1 else {}))
        if "allOf" not in x:
            return x
        out = {k: v for k, v in x.items() if k != "allOf"}
        out["properties"], out["required"] = dict(out.get("properties") or {}), list(out.get("required") or [])
        for part in x["allOf"]:
            part = self.shape(part)
            for k, v in (part.get("properties") or {}).items():
                mine = out["properties"].get(k)
                out["properties"][k] = v if mine in (None, v) else {"allOf": [mine, v]}
            out["required"] += part.get("required") or []
            for k, v in part.items():
                if k in LIMITS and k in out:
                    out[k] = max(out[k], v, key=lambda n, way=LIMITS[k]: n * way)  # both hold, so the stricter one counts
                elif k == "additionalProperties" and v is False:
                    out[k] = False
                elif k == "enum" and k in out:
                    out[k] = [n for n in out[k] if n in v]
                else:
                    out.setdefault(k, v)
        return out

    def plain(self, x):
        """The same schema in one spelling."""
        x = dict(x)
        if "const" in x:
            x["enum"] = [x.pop("const")]
        for k, limit in (("exclusiveMinimum", "minimum"), ("exclusiveMaximum", "maximum")):  # OpenAPI 3.0 writes true next to the limit
            if isinstance(x.get(k), bool):
                if x.pop(k) and limit in x:
                    x[k] = x.pop(limit)
        return x

    def locks(self, op):
        """Ways to log in for a call: [{(what the scheme is): scopes}]. No login at all is one empty way."""
        known = (self.doc.get("components") or {}).get("securitySchemes") or self.doc.get("securityDefinitions") or {}
        asked = op["security"] if op.get("security") is not None else self.doc.get("security")
        what = lambda n: json.dumps({k: v for k, v in self.at(known.get(n) or {"name": n}).items() if k in ("type", "in", "name", "scheme")}, sort_keys=True)
        return [{what(n): set(scopes or []) for n, scopes in way.items()} for way in asked or [{}]]

    def homes(self):
        """The paths that stand before every call."""
        if self.doc.get("basePath"):
            return {self.doc["basePath"].rstrip("/")}
        return {urlsplit(s.get("url") or "").path.rstrip("/") for s in self.doc.get("servers") or []}

    def kinds_of(self, op, word):
        """Swagger 2.0 names the content types apart from the schema."""
        return op.get(word) or self.doc.get(word) or ["application/json"]

    def calls(self):
        out = {}
        for path, item in self.doc["paths"].items():
            item = self.at(item)
            for m in METHODS:
                if m in item:
                    op = dict(item[m] or {})
                    ps = {}
                    for p in map(self.at, (item.get("parameters") or []) + (op.get("parameters") or [])):
                        ps[p.get("in"), p.get("name")] = p
                    names = re.findall(r"\{([^}]+)\}", path)
                    op["params"] = {("path", names.index(k[1])) if k[0] == "path" and k[1] in names else k: v for k, v in ps.items()}  # callers do not see the name of a path part
                    out[m.upper(), re.sub(r"\{[^}]+\}", "{}", path)] = (path, op)
        return out

    def body(self, op):
        """({content type: schema}, required) of what the caller sends."""
        b = self.at(op.get("requestBody"))
        if b:
            return {k: v.get("schema") or {} for k, v in (b.get("content") or {}).items()}, bool(b.get("required"))
        old = next((p for p in op["params"].values() if p.get("in") == "body"), None)  # Swagger 2
        return ({t: old.get("schema") or {} for t in self.kinds_of(op, "consumes")}, bool(old.get("required"))) if old else ({}, False)

    def answers(self, op):
        out = {}
        for code, r in (op.get("responses") or {}).items():
            r = self.at(r)
            out[str(code)] = {k: v.get("schema") or {} for k, v in r["content"].items()} if r.get("content") else {t: r["schema"] for t in self.kinds_of(op, "produces")} if r.get("schema") else {}
        return out

    def headers(self, op, code):
        return set(self.at((op.get("responses") or {}).get(code) or (op.get("responses") or {}).get(int(code) if code.isdigit() else code)).get("headers") or {})


def kinds(s):
    t = s.get("type")
    t = set(t) if isinstance(t, list) else {t} if t else {"object"} if s.get("properties") else set()
    return (t | {"null"}) if s.get("nullable") else t


class Diff:
    def __init__(self, old, new):
        self.old, self.new, self.rows = old, new, []

    def say(self, level, where, what, field=None):
        row = {"level": level, "where": where, "what": what, "field": field}
        if row not in self.rows:
            self.rows.append(row)

    def schema(self, a, b, where, sends, path="", seen=()):
        """sends: the caller sends this. Otherwise the caller reads it, and what is safe turns around."""
        key = (json.dumps(a, sort_keys=True, default=str), json.dumps(b, sort_keys=True, default=str))
        if key in seen or len(seen) > 40:
            return  # a type that holds itself
        seen += (key,)
        a, b, name = self.old.shape(a), self.new.shape(b), path or "the body"
        last = path.split(".")[-1].replace("[]", "") or None
        for s in (a, b):
            if s.get("unread"):
                return self.say("unknown", where, "%s is described in %s, which was not read" % (name, s["unread"]))
        for k in ("oneOf", "anyOf", "not"):
            p, q = ([s[k]] if isinstance(s.get(k), dict) else s.get(k) or [] for s in (a, b))
            if len(p) != len(q) or k == "not" and p != q:
                self.say("unknown", where, "%s can take several forms, and the description changed. Read it" % name, last)
                return
            left = list(q)
            for v in p:  # the same form in both: equal, or with the same name, or at the same place
                twin = next((w for w in left if w == v), left[0])
                left.remove(twin)
                self.schema(v, twin, where, sends, path, seen)
        for k in sorted({k for s in (a, b) for k in s if k not in KNOWN and k not in WORDS and k[:2] != "x-"}):
            if a.get(k) != b.get(k):
                self.say("check" if k == "default" else "unknown", where, "%s: \"%s\" was %s, now %s" % (name, k, json.dumps(a.get(k), default=str)[:60], json.dumps(b.get(k), default=str)[:60]), last)
        if a.get("multipleOf") != b.get("multipleOf"):
            self.say("breaking" if sends and b.get("multipleOf") and (a.get("multipleOf") or 0.1) % b["multipleOf"] else "check", where, "%s must be a multiple of %s, was %s" % (name, b.get("multipleOf"), a.get("multipleOf")), last)
        x, y = kinds(a), kinds(b)
        if x == {"null"} and y != x:
            self.say("unknown", where, "%s was empty in the old answer, so its kind is not known" % name, last)
        elif x and y:
            wide = lambda t: t | {"integer"} if "number" in t else t
            broken = wide(x) - wide(y) if sends else wide(y) - wide(x)
            if broken == {"null"}:
                self.say("breaking", where, "%s can no longer be null" % name if sends else "%s can now be null" % name, last)
            elif broken:
                self.say("breaking", where, "%s was %s, now %s" % (name, " or ".join(sorted(x)), " or ".join(sorted(y))), last)
                return
        elif x and not y or y and not x:
            self.say("unknown", where, "%s has a type in only one of the two versions" % name, last)
        if a.get("format") != b.get("format"):
            self.say("check", where, "%s changed format from %s to %s" % (name, a.get("format"), b.get("format")), last)
        p, q = a.get("enum"), b.get("enum")
        if p is not None or q is not None:
            lost, more = [v for v in p or [] if q is not None and v not in q], [v for v in q or [] if p is not None and v not in p]
            if sends and (lost or p is None):
                self.say("breaking", where, "%s no longer takes %s" % (name, ", ".join(map(str, lost)) or "free text"), last)
            if not sends and (more or q is None):
                self.say("check", where, "%s can now be %s, which old callers do not know" % (name, ", ".join(map(str, more)) or "any value"), last)
        if sends:
            for k, way in LIMITS.items():
                was, now = a.get(k), b.get(k)
                if isinstance(now, (int, float)) and not isinstance(now, bool) and (was is None or isinstance(was, (int, float)) and (now - was) * way > 0):
                    self.say("breaking", where, "%s has a stricter %s: %s, was %s" % (name, k, now, "none" if was is None else was), last)
            if b.get("pattern") and a.get("pattern") != b["pattern"]:
                self.say("breaking", where, "%s must now match %s" % (name, b["pattern"]), last)
        if a.get("items") or b.get("items"):
            self.schema(a.get("items") or {}, b.get("items") or {}, where, sends, path + "[]", seen)
        extra = [{} if s.get("additionalProperties") in (None, True) else s["additionalProperties"] for s in (a, b)]
        if extra[1] is False and extra[0] is not False:
            if sends:
                self.say("breaking", where, "%s no longer takes extra fields" % name, last)
        elif extra[0] is False and extra[1] is not False:
            if not sends:
                self.say("check", where, "%s can now hold extra fields" % name, last)
        elif extra[0] != extra[1] or extra[0]:
            self.schema(extra[0], extra[1], where, sends, path + ".*", seen)
        hidden = "readOnly" if sends else "writeOnly"  # such a field is not part of this direction
        pa, pb = ({k: v for k, v in (s.get("properties") or {}).items() if not side.at(v).get(hidden)} for s, side in ((a, self.old), (b, self.new)))
        ra, rb = ({k for k in s.get("required") or [] if k in p or k not in (s.get("properties") or {})} for s, p in ((a, pa), (b, pb)))
        for k in [*pa, *[k for k in pb if k not in pa]]:
            here = (path + "." if path else "") + k
            if k not in pb:
                closed = b.get("additionalProperties") is False
                self.say("breaking" if not sends or closed else "check", where, "%s was removed%s" % (here, "" if not sends or closed else ", so what callers send there may be ignored"), k)
            elif k not in pa:
                self.say("breaking" if sends and k in rb else "safe", where, "%s is new%s" % (here, " and required" if sends and k in rb else ""), k)
            else:
                if sends and k in rb and k not in ra:
                    self.say("breaking", where, "%s is now required" % here, k)
                if not sends and k in ra and k not in rb:
                    self.say("breaking", where, "%s may now be missing" % here, k)
                self.schema(pa[k], pb[k], where, sends, here, seen)

    def param(self, p):
        """A parameter as a schema. Swagger 2.0 writes the type next to the name."""
        return p.get("schema") or {k: v for k, v in p.items() if k not in ("name", "in", "required", "schema", "style", "explode")}

    def run(self):
        a, b = self.old.calls(), self.new.calls()
        p, q = self.old.homes(), self.new.homes()
        if p - q or q and not p and q != {""}:
            self.say("check" if p & q else "breaking" if p and q else "unknown", "every call", "the address before the path was %s, now %s" % (", ".join(sorted(x or "/" for x in p)) or "not given", ", ".join(sorted(x or "/" for x in q)) or "not given"))
        for key in [*a, *[k for k in b if k not in a]]:
            where = "%s %s" % (key[0], (a.get(key) or b[key])[0])
            if key not in b:
                self.say("breaking", where, "this call was removed", key[1].rsplit("/", 1)[-1].strip("{}") or None)
                continue
            if key not in a:
                self.say("safe", where, "this call is new")
                continue
            x, y = a[key][1], b[key][1]
            for k in [*x["params"], *[k for k in y["params"] if k not in x["params"]]]:
                p, q = x["params"].get(k), y["params"].get(k)
                if (p or q).get("in") == "body":
                    continue
                name = "%s parameter %s" % ((p or q).get("in"), (p or q).get("name"))
                must = q and q.get("required")
                if q is None:
                    self.say("check", where, "%s was removed, so it may be ignored" % name, p.get("name"))
                elif p is None:
                    self.say("breaking" if must else "safe", where, "%s is new%s" % (name, " and required" if must else ""), q.get("name"))
                else:
                    if must and not p.get("required"):
                        self.say("breaking", where, "%s is now required" % name, q.get("name"))
                    self.schema(self.param(p), self.param(q), where, True, name)
                    if any(p.get(k) != q.get(k) for k in ("style", "explode")):
                        self.say("unknown", where, "%s is written into the address in another way" % name, q.get("name"))
            (sa, ma), (sb, mb) = self.old.body(x), self.new.body(y)
            if mb and not ma:
                self.say("breaking", where, "a body is now required")
            for t in sa:
                if t in sb:
                    self.schema(sa[t], sb[t], where, True)
                else:
                    self.say("breaking", where, "it no longer takes %s" % t if sb else "it no longer takes a body")
            ra, rb = self.old.answers(x), self.new.answers(y)
            for code in [*ra, *[c for c in rb if c not in ra]]:
                here = "%s, answer %s" % (where, code)
                if code not in rb:
                    self.say("breaking" if code[0] == "2" else "check", here, "this answer was removed")
                elif code not in ra:
                    self.say("check", here, "this answer is new")
                else:
                    for t in ra[code]:
                        if t in rb[code]:
                            self.schema(ra[code][t], rb[code][t], here, False)
                        else:
                            self.say("breaking", here, "it no longer answers with %s" % t)
                    for h in sorted(self.old.headers(x, code) - self.new.headers(y, code)):
                        self.say("breaking", here, "the header %s was removed" % h, h)
            ways = self.new.locks(y)
            for way in self.old.locks(x):
                if not any(all(s in way and scopes <= way[s] for s, scopes in n.items()) for n in ways):
                    self.say("breaking", where, "it now needs a login or key" if not way else "a login that worked before no longer does")
        return self.rows


# ---------- real answers

def shape_of(values):
    """The schema that fits these real values."""
    out = {"type": sorted({"null" if v is None else "boolean" if isinstance(v, bool) else "integer" if isinstance(v, int) else "number" if isinstance(v, float) else
                           "string" if isinstance(v, str) else "array" if isinstance(v, list) else "object" for v in values})}
    objects, items = [v for v in values if isinstance(v, dict)], [x for v in values if isinstance(v, list) for x in v]
    if objects:
        keys = list(dict.fromkeys(k for v in objects for k in v))
        out["properties"] = {k: shape_of([v[k] for v in objects if k in v]) for k in keys}
        out["required"] = [k for k in keys if all(k in v for v in objects)]
    if items:
        out["items"] = shape_of(items)
    return out


def near(url):
    import recall
    host = re.sub(r":\d+$", "", urlsplit(url).netloc)
    return re.fullmatch(recall.LOCAL, host) or u.die("%s is not this computer. Test a copy that runs here" % host)


def ask(base, req, timeout=15):
    """(status, JSON or None, text). Status 0: no answer."""
    p = urlsplit(base)
    c = (http.client.HTTPSConnection if p.scheme == "https" else http.client.HTTPConnection)(p.hostname, p.port, timeout=timeout)
    body = req.get("body")
    headers = dict({"accept": "application/json"}, **(req.get("headers") or {}))
    if body is not None and not isinstance(body, str):
        body = json.dumps(body)
        headers.setdefault("content-type", "application/json")
    try:
        c.request(req.get("method", "GET").upper(), p.path.rstrip("/") + req["path"], body.encode() if body is not None else None, headers)
        r = c.getresponse()
        text = r.read(5_000_000).decode(errors="replace")
        try:
            return r.status, json.loads(text), text
        except ValueError:
            return r.status, None, text
    except (OSError, http.client.HTTPException) as e:
        return 0, None, "%s: %s" % (type(e).__name__, e)
    finally:
        c.close()


def leaves(x, path=""):
    if isinstance(x, dict):
        for k, v in x.items():
            yield from leaves(v, (path + "." if path else "") + k)
    elif isinstance(x, list):
        yield "%s, the length of the list" % (path or "the body"), len(x)
        for i, v in enumerate(x):
            yield from leaves(v, "%s[%d]" % (path, i))
    else:
        yield path, x


def values(old, new, shaky=()):
    """[(what changed, field)] for values that differ while the shape is the same."""
    was, out = dict(leaves(old)), {}
    for p, v in leaves(new):
        if p in was and was[p] != v and p not in shaky and type(was[p]) is type(v) and not re.search(r"(^|[._])(id|uuid|at|.*_at|time|date|token)$", p, re.I) and not re.search(r"[a-z]At$", p):
            out.setdefault(re.sub(r"\[\d+\]", "[]", p), []).append((p, v))
    return [("%s has another value: %s, was %s%s. Same shape, maybe another meaning, such as cents for dollars" % (hits[0][0], str(hits[0][1])[:60], str(was[hits[0][0]])[:60],
             ", and %d more like it" % (len(hits) - 1) if len(hits) > 1 else ""), p.split(".")[-1].split("[")[0]) for p, hits in out.items()]


def live(a, d):
    """Send the same requests to the old and the new app, and compare the answers."""
    reqs = u.rjson(a.requests) or u.die("cannot read %s. It is a JSON list: [{\"method\": \"GET\", \"path\": \"/api/items\"}]" % a.requests)
    near(a.old_url), near(a.new_url)
    if urlsplit(a.old_url).netloc == urlsplit(a.new_url).netloc:
        u.die("both addresses are the same app. Start the old code beside it: `ut worktree` or `git worktree`, then `ut serve` on another port")
    rows = []
    for q in reqs:
        where = "%s %s" % (q.get("method", "GET").upper(), q["path"])
        twice = [[ask(b, q), ask(b, q)] if q.get("method", "GET").upper() == "GET" else [ask(b, q)] for b in (a.old_url, a.new_url)]
        (s1, j1, t1), (s2, j2, t2) = twice[0][-1], twice[1][-1]
        say = lambda level, what, field=None: rows.append({"level": level, "where": where, "what": what, "field": field})
        if not s1 or not s2:
            say("unknown", "the %s app did not answer: %s" % ("old" if not s1 else "new", t1 if not s1 else t2))
        elif s1 != s2:
            say("breaking" if s1 < 400 else "check", "it answered %d, now %d" % (s1, s2))
        elif s1 >= 400:
            say("unknown", "both answered %d, so the normal answer was not compared. Repair the request" % s1)
        elif (j1 is None) != (j2 is None):
            say("breaking", "the answer was %sJSON, now it is %s" % ("" if j1 is not None else "not ", "not" if j1 is not None else "JSON"))
        elif j1 is None:
            say("safe" if t1 == t2 else "check", "the text is the same" if t1 == t2 else "the text differs")
        else:
            x = Diff(Side({}), Side({}))
            x.schema(shape_of([j1]), shape_of([j2]), where, False)
            rows += x.rows
            shaky = {p for side in twice for one, two in [(dict(leaves(side[0][1])), dict(leaves(side[-1][1])))] for p in one.keys() | two.keys() if one.get(p) != two.get(p)}  # a clock or a random id
            for what, field in values(j1, j2, shaky):
                say("check", what, field)
            if '": []' in json.dumps(j1) or j1 == []:
                say("unknown", "a list is empty, so what is inside it was not compared. Fill the test data")
            if not any(r["where"] == where for r in rows):
                say("safe", "same shape and values")
    return rows


# ---------- odd requests made from the description

def sample(side, s, depth=0):
    s = side.shape(s)
    for k in ("example", "default"):
        if k in s:
            return s[k]
    if s.get("enum"):
        return s["enum"][0]
    for k in ("oneOf", "anyOf"):
        if s.get(k):
            return sample(side, s[k][0], depth + 1)
    t = next(iter(sorted(kinds(s) - {"null"})), "string")
    if t == "object":
        return {k: sample(side, v, depth + 1) for k, v in (s.get("properties") or {}).items() if k in (s.get("required") or []) or depth == 0} if depth < 6 else {}
    if t == "array":
        return [sample(side, s.get("items") or {}, depth + 1)] if depth < 6 else []
    if t in ("integer", "number"):
        return max(1, s.get("minimum") or 1)
    if t == "boolean":
        return True
    fixed = {"date": "2026-01-31", "date-time": "2026-01-31T10:00:00Z", "email": "test@example.com", "uuid": "00000000-0000-4000-8000-000000000001", "uri": "https://example.com"}
    return fixed.get(s.get("format"), "test".ljust(s.get("minLength") or 0, "x")[:s.get("maxLength") or 99])


WRONG = {"string": [{"a": 1}, "x" * 100_000, "\u0000", "' OR '1'='1", ""], "integer": ["abc", -1, 2 ** 63, 1.5, None], "number": ["abc", -1, 1e308, None], "boolean": ["maybe", None], "array": ["abc", {}, None], "object": ["abc", [], None]}
TRACE = re.compile(r"Traceback \(most recent|\bat [\w.<>$]+ ?\([^)]*:\d+(:\d+)?\)|SQLSTATE|syntax error at or near|SQLITE_ERROR|java\.lang\.|/node_modules/|\.py\", line \d+")


def odd_cases(side, only, writes):
    """(where, what is odd, request, whether a good server must refuse it)"""
    for (m, _), (path, op) in side.calls().items():
        if only and only not in path or m not in ("GET", "HEAD") and not writes:
            continue
        ps, query, where = op["params"].values(), {}, "%s %s" % (m, path)
        full = path
        for p in ps:
            v = sample(side, p.get("schema") or p) if "example" not in p else p["example"]
            if p.get("in") == "path":
                full = full.replace("{%s}" % p["name"], quote(str(v), safe=""))
            elif p.get("in") == "query" and p.get("required"):
                query[p["name"]] = v
        url = lambda q: full + ("?" + "&".join("%s=%s" % (quote(str(k), safe=""), quote(str(v) if not isinstance(v, (dict, list)) else json.dumps(v), safe="")) for k, v in q.items()) if q else "")
        content, must = side.body(op)
        schema = next((v for k, v in content.items() if "json" in k), None)
        body = sample(side, schema) if schema is not None else None
        good = {"method": m, "path": url(query), "body": body}
        yield where, None, good, False
        for p in ps:
            if p.get("in") != "query":
                continue
            t = next(iter(kinds(side.shape(p.get("schema") or p)) - {"null"}), "string")
            if p.get("required"):
                yield where, "no %s" % p["name"], dict(good, path=url({k: v for k, v in query.items() if k != p["name"]})), True
            for v in WRONG.get(t, []):
                if v is not None and len(str(v)) < 5000:
                    yield where, "%s = %s" % (p["name"], json.dumps(v)[:40]), dict(good, path=url(dict(query, **{p["name"]: v}))), t in ("integer", "number") and v == "abc"
        if isinstance(body, dict):
            shape = side.shape(schema)
            yield where, "a body that is not JSON", dict(good, body="{", headers={"content-type": "application/json"}), True
            for k, s in (shape.get("properties") or {}).items():
                if k in (shape.get("required") or []):
                    yield where, "no %s" % k, dict(good, body={x: v for x, v in body.items() if x != k}), True
                t = next(iter(kinds(side.shape(s)) - {"null"}), "string")
                for v in WRONG.get(t, []):
                    if v is None and "null" in kinds(side.shape(s)):
                        continue
                    yield where, "%s = %s" % (k, json.dumps(v)[:40]), dict(good, body=dict(body, **{k: v})), type(v) in (dict, list) or t in ("integer", "number", "boolean") and isinstance(v, str)


def fits(side, s, v, path="", depth=0):
    """Where a real answer breaks its own description."""
    s = side.shape(s)
    if depth > 12 or s.get("unread") or any(k in s for k in ("oneOf", "anyOf", "not")):
        return []
    real, want = set(shape_of([v])["type"]), kinds(s)
    if want and not real & (want | ({"integer"} if "number" in want else set())):
        return ["%s is %s, described as %s" % (path or "the body", real.pop(), " or ".join(sorted(want)))]
    if s.get("enum") and v not in s["enum"]:
        return ["%s is %r, which is not in its list" % (path, v)]
    out = []
    if isinstance(v, dict):
        out += ["%s is missing" % ((path + "." if path else "") + k) for k in s.get("required") or [] if k not in v]
        for k, x in v.items():
            if k in (s.get("properties") or {}):
                out += fits(side, s["properties"][k], x, (path + "." if path else "") + k, depth + 1)
    if isinstance(v, list) and s.get("items"):
        for x in v[:5]:
            out += fits(side, s["items"], x, path + "[]", depth + 1)
    return list(dict.fromkeys(out))


def odd(a, side):
    near(a.new_url)
    rows, n, normal = [], 0, {}
    for where, what, req, refuse in odd_cases(side, a.only, a.writes):
        n += 1
        code, body, text = ask(a.new_url, req)
        say = lambda level, t: rows.append({"level": level, "where": where, "what": t, "field": None})
        if what is None:
            normal[where] = code
            if not code or code >= 400:
                say("unknown", "the normal request got %s, so the odd ones say less. Give the description an `example` that exists" % (code or text))
                continue
            _, op = next(v for v in side.calls().values() if where.endswith(" " + v[0]) and where.split(" ")[0].lower() in (side.at(side.doc["paths"][v[0]]) or {}))
            answers = side.answers(op)
            told = answers.get(str(code), answers.get("%dXX" % (code // 100), answers.get("default")))
            if told is None:
                say("check", "it answered %d, which the description does not list" % code)
            for t, s in (told or {}).items():
                if "json" in t and body is not None:
                    for f in fits(side, s, body):
                        say("breaking", "the real answer does not match the description: " + f)
        elif code >= 500 or code == 0:
            say("breaking", "with %s it %s" % (what, "answered %d" % code if code else "gave no answer: " + text[:80]))
        elif refuse and code < 400 and normal[where] and normal[where] < 400:
            say("check", "it accepted %s with %d" % (what, code))
        if TRACE.search(text):
            say("breaking", "with %s the answer shows inner error text" % (what or "a normal request"))
    held = [w for w, _ in {("%s %s" % (m, p), 1) for (m, _), (p, _) in side.calls().items() if m not in ("GET", "HEAD")}] if not a.writes else []
    print("%d requests sent" % n + (". NOT TESTED, they write data: %s. Add --writes with a test database" % ", ".join(sorted(held)) if held else ""))
    if not n:
        u.die("no call fits, so nothing was tested")
    return rows


def differs(a, b, path=""):
    """Where two descriptions differ, apart from words for people."""
    if isinstance(a, dict) and isinstance(b, dict):
        for k in [*a, *[k for k in b if k not in a]]:
            if k not in WORDS and k not in ("info", "tags", "operationId"):
                yield from differs(a.get(k), b.get(k), "%s/%s" % (path, k))
    elif a != b:
        yield path


# ---------- the command

def at_commit(commit, path):
    return u.git("show", "%s:%s" % (commit, u.rel_to_repo(path)), cwd=u.ROOT)


def callers(field):
    """Files in this repo that say the name of a changed field."""
    if not field or len(field) < 3 or not u.IS_GIT:
        return []
    out = u.git("grep", "-lIwF", "--untracked", "-e", field, "--", ".", ":!*.lock", ":!*lock.json", ":!*.min.js", cwd=u.ROOT, check=False)
    return [f for f in out.split("\n") if f and not re.search(r"openapi|swagger", f, re.I)][:8]


ORDER = {"breaking": 0, "unknown": 1, "check": 2, "safe": 3}
WORD = {"breaking": "BREAKS CALLERS", "unknown": "CANNOT TELL", "check": "CHECK", "safe": "safe"}


def cmd_contract(a):
    """Did the change break other apps that use this API? Compares two descriptions, two samples or two running apps, or sends odd requests."""
    d = u.run_dir(a)
    for f in a.files or []:
        if not os.path.isfile(f):
            u.die("no such file: " + f)
    if a.do == "live":
        if not (a.requests and a.old_url and a.new_url):
            u.die("live needs --requests FILE --old-url URL --new-url URL")
        rows = live(a, d)
    elif a.do == "odd":
        if not (a.files and a.new_url):
            u.die("odd needs the description and --new-url: ut contract odd openapi.json --new-url http://localhost:3000")
        doc = load(open(a.files[0], errors="replace").read(), a.files[0])
        rows = odd(a, Side(doc if is_spec(doc) else u.die("%s is not an OpenAPI description" % a.files[0])))
    else:
        if a.base and len(a.files) == 1:
            old, new = at_commit(a.base, a.files[0]), open(a.files[0], errors="replace").read()
        elif len(a.files) == 2 and not a.base:
            old, new = (open(f, errors="replace").read() for f in a.files)
        else:
            u.die("diff takes OLD NEW, or one file and --base COMMIT")
        old, new = load(old, "the old file"), load(new, "the new file")
        if is_spec(old) != is_spec(new):
            u.die("one file is an OpenAPI description and the other is not")
        x = Diff(Side(old), Side(new)) if is_spec(old) else Diff(Side({}), Side({}))
        if is_spec(old):
            if not old["paths"]:
                u.die("the old description lists no call, so there is nothing to compare")
            x.run()
        else:  # two samples of one message, such as a queue event
            x.schema(shape_of([old]), shape_of([new]), "the message", a.sends)
            for what, field in values(old, new):
                x.say("check", "the message", what, field)
        rows = x.rows
    rows.sort(key=lambda r: ORDER[r["level"]])
    for r in rows:
        if r["level"] != "safe" or a.all:
            r["used_in"] = callers(r["field"]) if r["level"] in ("breaking", "check") else []
            print("%-14s %s: %s%s" % (WORD[r["level"]], r["where"], r["what"], "\n%15sthis repo uses the name in: %s" % ("", ", ".join(r["used_in"])) if r.get("used_in") else ""))
    n = {k: sum(r["level"] == k for r in rows) for k in ORDER}
    if a.do == "diff" and not rows:
        spots = list(differs(old, new))
        if spots:
            print("NOTE: the files differ here, and no caller should notice. Look at it once: " + ", ".join(spots[:4]))
    print("%d break callers, %d cannot tell, %d to check, %d safe" % (n["breaking"], n["unknown"], n["check"], n["safe"]))
    name = u.slug(a.name or a.do)
    kept = [x for x in u.rjson(os.path.join(d, "contract.json"), []) if x["name"] != name]
    u.wjson(os.path.join(d, "contract.json"), kept + [{"name": name, "do": a.do, "t": time.time(), "rows": rows}])
    u.save_metric(d, "%s.contract_breaks" % name, n["breaking"], "count")
    if n["breaking"] or n["check"]:
        print("NOW YOU: for each line, say who calls it: this repo, another repo, a phone app already installed, a customer, a queue. If nobody can know, ask the user. See references/contract.md")
    sys.exit(1 if n["breaking"] else 3 if n["unknown"] else 0)


def register(add):
    add("contract", cmd_contract, ("do", {"choices": ["diff", "live", "odd"], "help": "diff: two files. live: the same requests to the old and the new app. odd: strange requests made from the description"}),
        ("files", {"nargs": "*", "help": "OpenAPI in JSON or YAML, or two JSON samples of a message"}), ("--base", {"help": "commit with the old description"}),
        ("--requests", {"help": "JSON list of {method, path, body, headers}"}), ("--old-url", {}), ("--new-url", {}), ("--only", {"help": "only paths with this text"}),
        ("--writes", {"action": "store_true", "help": "odd: also send POST, PUT, PATCH and DELETE. Only with a test database"}),
        ("--sends", {"action": "store_true", "help": "samples: others send this message to us, so what is safe turns around"}), ("--name", {}), ("--all", {"action": "store_true", "help": "also list safe changes"}))
