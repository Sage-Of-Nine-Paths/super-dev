"""One function in depth: its cost, its growth, its lines, its inputs, and old against new. Commands are registered by ut.py."""
import contextlib, hashlib, json, math, os, queue, re, shutil, signal, statistics, subprocess, sys, threading, uuid
import func_run
import ut as u

JS = (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts")
SIZES = [2 ** i for i in range(2, 18)]
NOTES = os.path.join(u.HOME, "inputs.json")
LINKS = ("node_modules", ".venv", "venv", "vendor")


# ---------- which inputs were tried

NUM = {"zero": lambda v: v == 0, "one": lambda v: v == 1, "negative": lambda v: v < 0, "a fraction": lambda v: v % 1 != 0, "above 2 billion": lambda v: v > 2 ** 31}
TEXT = {"empty": lambda v: not v, "one character": lambda v: len(v) == 1, "over 1000 characters": lambda v: len(v) > 1000, "only spaces": lambda v: v and not v.strip(),
        "non-English letters or emoji": lambda v: any(ord(c) > 127 for c in v), "a comma or quote": lambda v: re.search("[,'\"]", v), "a line break": lambda v: "\n" in v}
LIST = {"empty": lambda v: not v, "one item": lambda v: len(v) == 1, "many items": lambda v: len(v) > 2, "over 1000 items": lambda v: len(v) > 1000,
        "repeated items": lambda v: len({func_run.text(x) for x in v}) < len(v)}
KINDS = {"number": NUM, "text": TEXT, "list": LIST, "true or false": {"true": lambda v: v, "false": lambda v: not v}, "object": {"empty": lambda v: not v}}


def look(v, path, got):
    """Adds what one value shows to got: {path: {"type: kind"}}."""
    mine = got.setdefault(path, set())
    if isinstance(v, dict) and v.get("$") in ("tuple", "set"):
        v = v["v"]
    if v is None or isinstance(v, dict) and v.get("$") == "undefined":
        return mine.add("null")
    if isinstance(v, dict) and "$" in v:
        return mine.add("type " + str(v["$"]))
    t = ("true or false" if isinstance(v, bool) else "number" if isinstance(v, (int, float)) else "text" if isinstance(v, str) else "list" if isinstance(v, list) else "object")
    mine.add("type " + t)
    mine.update("%s: %s" % (t, k) for k, is_it in KINDS[t].items() if is_it(v))
    for x in v[:200] if t == "list" else []:
        look(x, path + "[]", got)
    for k, x in list(v.items())[:30] if t == "object" else []:
        look(x, "%s.%s" % (path, k), got)


def never(tried):
    types = [k[5:] for k in tried if k.startswith("type ") and k[5:] in KINDS]
    return [k for k in ["null"] + ["%s: %s" % (t, k) for t in sorted(types) for k in KINDS[t]] if k not in tried]


@contextlib.contextmanager
def notes():
    """Several agents write this file, so it is locked."""
    import fcntl
    with open(os.path.join(u.HOME, "inputs.lock"), "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        d = u.rjson(NOTES, {})
        yield d
        u.wjson(NOTES, d)


def remember(key, names, encoded, branches, source):
    """branches: what these inputs never ran. It shrinks as more inputs are tried, until the file changes."""
    got = {}
    for args in encoded:
        for i, v in enumerate(args if isinstance(args, list) else [args]):
            look(v, names[i] if i < len(names) else "argument %d" % (i + 1), got)
    with notes() as d:
        x = d.setdefault(key, {})
        x["inputs"] = x.get("inputs", 0) + len(encoded)
        for p, kinds in got.items():
            q = x.setdefault("params", {}).setdefault(p, {})
            q["tried"] = sorted(kinds | set(q.get("tried", [])))
        if branches is not None:
            same = x.get("source") == source and x.get("never_ran") is not None
            x["never_ran"] = [b for b in branches if b in x["never_ran"]] if same else branches
            x["source"] = source


def report(only=None):
    d = u.rjson(NOTES, {})
    if only and only not in d:
        u.die("no inputs recorded for %s. Run `ut function` or `ut same` on it first" % only)
    for key, x in sorted(d.items()):
        if only and key != only:
            continue
        print("%s   %d inputs tried" % (key, x.get("inputs", 0)))
        for p, q in x.get("params", {}).items():
            skip = q.get("skip", {})
            print("  " + p)
            if q.get("limits") or not re.search(r"\[\]|\.", p):
                print("    limits: " + (q.get("limits") or "NOT WRITTEN, add them with --limits"))
            left = [k for k in never(q.get("tried", [])) if k not in skip]
            print("    never tried: " + (", ".join(left) or "nothing on the list"))
            for k, why in skip.items():
                print("    left out: %s, because %s" % (k, why))
        b = x.get("never_ran")
        print("  branches: " + ("not measured" if b is None else "all ran both ways" if not b else "some never ran"))
        for g in b or []:
            print("    " + g)
    if not d:
        print("no inputs recorded yet")


# ---------- running the function

def where(a):
    """The file, its name for people, and the folder of the checkout it is in. That can be a copy made by `ut worktree`."""
    m = re.match(r"(.+?):([\w$.]+)$", a.target or "") or u.die("give FILE:NAME, such as src/cart.py:total or src/cart.js:Cart.total")
    cwd = os.path.realpath(a.cwd or ".")
    path = os.path.realpath(os.path.join(cwd, m.group(1)))
    if not os.path.isfile(path):
        u.die("no such file: " + path)
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=os.path.dirname(path), capture_output=True, text=True).stdout.strip() or cwd
    rel = os.path.relpath(path, os.path.realpath(top))
    kind = "node" if path.endswith(JS) else "python" if path.endswith(".py") else None
    return {"file": path, "name": m.group(2), "top": os.path.realpath(top), "cwd": cwd, "rel": rel, "key": "%s:%s" % (rel, m.group(2)), "kind": kind}


def python_for(top):
    for n in (".venv", "venv"):
        p = os.path.join(top, n, "bin", "python")
        if os.path.exists(p):
            return p
    return sys.executable


def command(w, mode, a, **o):
    o = json.dumps(dict(o, file=w["file"], name=w["name"], top=w["top"], gen=a.gen and os.path.realpath(a.gen)))
    if w["kind"] == "node":
        small = ["--max-semi-space-size=1", "--min-semi-space-size=1"] if mode == "memory" else ["--allow-natives-syntax"] if mode == "lines" else []  # small: more collections, so the peak shows
        return ["node", "--expose-gc", "--no-warnings", *small, os.path.join(u.HERE, "func.mjs"), mode, o]
    return [a.python or python_for(w["top"]), os.path.join(u.HERE, "func_run.py"), mode, o]


def child(w, mode, a, items, **o):
    """Answers as they come, so sizes that finished still count when a later one hangs."""
    if items and isinstance(items[0], str) and sum(map(len, items)) > 100000:  # recorded lines can be longer than a command line may be
        path = os.path.join(u.run_dir(a), "raw", "items-%s.jsonl" % uuid.uuid4().hex[:6])
        with open(path, "w") as f:
            f.write("\n".join(items))
        items = {"file": path}
    p = subprocess.Popen(command(w, mode, a, items=items, **o), cwd=w["cwd"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, start_new_session=True)
    q, err, got, hung = queue.Queue(), [], [], False
    threading.Thread(target=lambda: [q.put(l) for l in p.stdout] + [q.put(None)], daemon=True).start()
    e = threading.Thread(target=lambda: err.append(p.stderr.read()), daemon=True)
    e.start()
    try:
        while True:
            l = q.get(timeout=a.timeout)
            if l is None:
                break
            got.append(json.loads(l))
    except queue.Empty:
        hung = True
    finally:
        try:
            os.killpg(p.pid, signal.SIGKILL) if hung or p.poll() is None and not p.wait(5) is None else None
        except (OSError, subprocess.TimeoutExpired):
            pass
        p.wait()
    e.join(2)
    if p.returncode and not hung and (mode == "time" or not got):
        text = "".join(err).strip()[-1500:]
        if mode == "time":
            u.die("could not run %s:\n%s" % (w["key"], text))
        print("%s pass failed: %s" % (mode, text.split("\n")[-1]))
    return got, hung


@contextlib.contextmanager
def base_copy(w, ref):
    """The same place in an older commit, in a throwaway worktree."""
    if not u.IS_GIT:
        u.die("--base needs git history")
    sha = u.git("rev-parse", "--verify", ref + "^{commit}", cwd=w["top"])
    tree = os.path.join(u.HOME, "worktrees", "base-" + uuid.uuid4().hex[:6])
    u.git("worktree", "add", "--detach", "-q", tree, sha, cwd=w["top"])
    try:
        for n in LINKS:
            if os.path.isdir(os.path.join(u.ROOT, n)) and not os.path.exists(os.path.join(tree, n)):
                u.link_deps(os.path.join(u.ROOT, n), os.path.join(tree, n), tree)
        f, cwd = os.path.join(tree, w["rel"]), os.path.join(tree, os.path.relpath(w["cwd"], w["top"]))
        yield dict(w, file=f, top=tree, cwd=cwd if os.path.isdir(cwd) else tree) if os.path.isfile(f) else None
    finally:
        for n in LINKS:
            if os.path.islink(os.path.join(tree, n)):
                os.unlink(os.path.join(tree, n))
        u.git("worktree", "remove", "--force", tree, cwd=w["top"], check=False)
        shutil.rmtree(tree, ignore_errors=True)


def digest(w):
    return hashlib.sha256(open(w["file"], "rb").read()).hexdigest()[:12]


def params(w):
    """Argument names, for the inputs record. Read from the source, so a wrong guess costs only a name."""
    src, last = open(w["file"], encoding="utf-8", errors="replace").read(), re.escape(w["name"].split(".")[-1])
    if w["kind"] == "python":
        import ast
        for n in ast.walk(ast.parse(src)):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == w["name"].split(".")[-1]:
                return [x.arg for x in n.args.posonlyargs + n.args.args]
        return []
    m = re.search(r"\b%s\s*=\s*(?:async\s*)?(?:function\s*\w*\s*)?\(([^(){}]*)\)|\b%s\s*\(([^(){}]*)\)\s*(?::[^{;]+)?\{" % (last, last), src)
    got = [re.split(r"[\s:=?]", p.strip())[0].lstrip(".") or "argument" for p in (m.group(1) or m.group(2) or "").split(",")] if m else []
    return ["this"] * ("." in w["name"] and not re.search(r"static\s+(async\s+)?%s\b" % last, src)) + got


# ---------- numbers into words

def grow(points):
    """How many times the cost doubles when the input doubles, as the middle of the last steps. None when it cannot be known.
    The middle, because one jump (numbers outgrowing 32 bits, a full CPU cache) is no loop inside a loop."""
    near = {}
    for n, c in points:
        if n > 0 and c > 0:
            near.setdefault(round(math.log2(n)), []).append((math.log2(n), math.log2(c)))
    pts = [[statistics.median(p[i] for p in v) for i in (0, 1)] for _, v in sorted(near.items())][-4:]
    if len(pts) < 3 or pts[-1][0] - pts[0][0] < 1.9:
        return None
    return statistics.median_low((y2 - y1) / (x2 - x1) for (x1, y1), (x2, y2) in zip(pts, pts[1:]))


def words(k, noun):
    if k is None:
        return "not known. It needs three or more sizes, spread over 4 times, that %s" % ("take over 0.02 ms" if noun == "slower" else "use over 4 KB")
    if k < 0.25:
        return "stays about the same when the input doubles"
    return "doubling the input makes it %.1f times %s%s" % (2 ** k, noun, ". Look for a loop inside a loop" if 1.7 <= k < 2.6 else ". It explodes on large inputs" if k >= 2.6 else "")


def times(x):
    return "%.0f%%" % (x * 100 - 100) if x < 2 else "%.1f times" % x if x < 10 else "%.0f times" % x


def amount(v, unit):
    if v is None:
        return "not measured"
    if unit == "ms":
        return "%.3g ms" % v if v < 1000 else "%.1f s" % (v / 1000)
    return "%d bytes" % v if v < 1024 else "%.1f KB" % (v / 1024) if v < 1048576 else "%.1f MB" % (v / 1048576)


def leaking(m):
    """Bytes kept per call, only when every batch after the first added about as much."""
    h, n = m["held"], m["calls"]
    steps = [b - a for a, b in zip(h, h[1:])]
    low = min(steps)
    return round(statistics.median(steps) / n, 1) if low > max(1500, 4 * n) and low > max(steps) / 4 else 0


def save(d, name, value, unit, side=None):
    """With --base both sides are known, so they are written as before and after whatever `ut gate` said last."""
    if value is None or unit == "ms" and value < 0.001:
        return
    if not side:
        return u.save_metric(d, name, round(value, 4), unit)
    m = {"name": name, "value": round(value, 4), "unit": unit, "better": "lower", "side": side}
    if unit == "ms" and u.crowded():
        m["busy"] = True
    u.append(os.path.join(d, "metrics.jsonl"), m)


def measure(w, a, items, size, auto=False):
    """Every pass for one version. size None means recorded lines, taken together."""
    r = {}
    n_of = lambda i: i if isinstance(i, int) else len(i)
    r["times"], hung = child(w, "time", a, items, auto=auto)
    ts = r["times"]
    if not ts:
        u.die("%s did not finish one call in %g s" % (w["key"], a.timeout))
    done = [t["item"] for t in ts]
    if hung:
        r["hung"] = n_of(items[len(done)])
    if size is None and isinstance(items[0], int):
        ok = [t["item"] for t in ts if t["ms"] <= 20] or done[:1]
        size = ok[-1]
    r["size"] = size
    r["growth"] = grow(sorted((n_of(t["item"]), t["low"]) for t in ts if t["low"] >= 0.02))  # the fastest round, since other programs only add time
    late = [i for i in done if i <= size][-5:] if size else done
    r["memory"], _ = child(w, "memory", a, late or done)
    for m in r["memory"]:
        m["most"] = m["peak"] if m.get("peak") is not None else m.get("made")
    r["memory_growth"] = grow(sorted((n_of(m["item"]), m["most"]) for m in r["memory"] if (m["most"] or 0) > max(4096, 3 * m.get("rough", 0))))
    at = lambda rows, k: next((x.get(k) for x in rows if x["item"] == size), None) if size else (
        statistics.median(x[k] for x in rows if x.get(k) is not None) if any(x.get(k) is not None for x in rows) else None)
    for k, rows in (("ms", ts), ("cpu", ts), ("peak", r["memory"]), ("made", r["memory"]), ("rough", r["memory"]), ("depth", r["memory"]), ("most", r["memory"])):
        r[k] = at(rows, k)
    leak, _ = child(w, "leak", a, [max([i for i in done if i <= 256] or [size])] if size else done)  # many calls, so small inputs
    r["leak"] = leaking(leak[0]) if leak else None
    r["errors"] = [t["error"] for t in ts if t.get("error")]
    return r


def cmd_function(a):
    """One function in depth: time, CPU, memory, growth with input size, lines, leaks, branches. Python, JavaScript, TypeScript."""
    w = where(a) if a.target else None
    for flag in a.limits or []:
        p, _, text = flag.partition("=")
        with notes() as d:
            d.setdefault(w["key"], {}).setdefault("params", {}).setdefault(p, {})["limits"] = text
    for flag in a.skip or []:
        m = re.match(r"(.+?)=(.+?)=(.+)$", flag) or u.die("--skip needs 'PARAM=KIND=WHY'")
        with notes() as d:
            d.setdefault(w["key"], {}).setdefault("params", {}).setdefault(m.group(1), {}).setdefault("skip", {})[m.group(2)] = m.group(3)
    if a.inputs_report:
        return report(w and w["key"])
    if not w:
        u.die("give FILE:NAME")
    if not w["kind"]:
        u.die("built in for Python, JavaScript and TypeScript. For this language write a small program that calls the function and prints `name value unit` lines, then: ut compare --base REF --numbers --run CMD for time and memory, ut same --old CMD --new CMD for the answers. See references/functions.md")
    if not a.gen and not a.inputs:
        if a.limits or a.skip:
            return
        u.die("give --gen FILE (a make function) or --inputs FILE (one JSON list of arguments per line). See references/functions.md")
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    d, name = u.run_dir(a), u.slug(w["name"])
    if a.inputs:
        items = [l.strip() for l in open(a.inputs) if l.strip()][:200] or u.die("no inputs in " + a.inputs)
        size = None
    else:
        items = [int(x) for x in a.sizes.split(",")] if a.sizes else SIZES
        size = a.size or u.rjson(NOTES, {}).get(w["key"], {}).get("size")  # the same size every time, or runs do not compare
        if size and size not in items:
            items = sorted(items + [size])
    now, was, note = measure(w, a, items, size, auto=not a.sizes), None, ""
    if size and now["size"] == size and size not in [t["item"] for t in now["times"]]:
        u.die("size %d was not reached: a smaller size already takes over 60 ms. Give a smaller --size" % size)
    size = now["size"]
    if a.base:
        with base_copy(w, a.base) as old:
            if old:
                done = [t["item"] for t in now["times"]]
                first, _ = child(old, "time", a, done, auto=bool(size))
                reached = [t["item"] for t in first]
                if size and reached and size not in reached:
                    print("the old version is too slow for size %d, so both are compared at %d" % (size, reached[-1]))
                    size, done = reached[-1], reached
                    now = measure(w, a, done, size)
                was = measure(old, a, done, size)
                mid = lambda rows, k: statistics.median(x[k] for x in rows if not size or x["item"] == size)
                rounds = {k: [(r["ms"], mid(r["times"], "low"))] for k, r in (("now", now), ("was", was))}
                for _ in range(2):  # take turns, so a busy moment does not hit one side only
                    for side, k in ((w, "now"), (old, "was")):
                        got, _ = child(side, "time", a, [size] if size else done)
                        rounds[k] += [(mid(got, "ms"), mid(got, "low"))] if got else []
                now["ms"], was["ms"] = (statistics.median(x[0] for x in rounds[k]) for k in ("now", "was"))
                n, o = ([x[1] for x in rounds[k]] for k in ("now", "was"))  # judged on the fastest calls, which other programs disturb least
                ratio = statistics.median(n) / statistics.median(o)
                note = ("SLOWER, " + times(ratio) if min(n) > max(o) and ratio > 1.05 else
                        "faster, " + times(1 / ratio) if max(n) < min(o) and ratio < 0.95 else "no clear change")
            else:
                print("this file does not exist in %s, so these are first numbers" % a.base)
    lines, _ = child(w, "lines", a, [size] if size else [t["item"] for t in now["times"]])
    seen, _ = child(w, "branches", a, [t["item"] for t in now["times"] if not size or t["item"] <= size])
    last = seen[-1] if seen else {}
    src = open(w["file"], encoding="utf-8", errors="replace").read().split("\n")
    line = lambda l: "%d  %s" % (int(l), src[int(l) - 1].strip()[:90])
    gaps = None if "gaps" not in last else ["line %d: %s" % tuple(g) for g in last["gaps"]] + ["line %s never ran" % line(l) for l in last["dead"]]
    remember(w["key"], params(w), [x["input"] for x in seen if "input" in x] or [json.loads(i) for i in items if isinstance(i, str)], gaps, digest(w))
    if size:
        with notes() as n:
            n[w["key"]]["size"] = size

    print("%s   %s" % (w["key"], "input size %d" % size if size else "%d recorded inputs, middle value" % len(items)))
    if now["errors"]:
        print("NOTE: it threw on %d of %d inputs, such as: %s" % (len(now["errors"]), len(now["times"]), now["errors"][0]))
    row = lambda label, k, unit: print("  %-22s%s%s" % (label, "%-16s-> " % amount(was[k], unit) if was else "", amount(now[k], unit) + (note and k == "ms" and "   " + note or "")))
    row("time for one call", "ms", "ms")
    row("CPU for one call", "cpu", "ms")
    if now["cpu"] is not None and now["ms"] > 1 and now["cpu"] < now["ms"] / 2:
        print("  it mostly waits: for a disk, a network, a lock or a timer")
    if w["kind"] == "python":
        row("extra memory at peak", "peak", "B")
        print("  %-22s%s" % ("deepest call stack", "%d calls deep. Python keeps its values on the heap" % now["depth"] if now["depth"] else "not measured"))
        print("  %-22s%s" % ("bytes made in total", "not measured. Python does not count them"))
    else:
        if (now["made"] or 0) < 3 * (now["rough"] or 0) and now["made"] is not None:
            print("  %-22sunder %s, too little to count" % ("bytes made in total", amount(now["made"] + now["rough"], "B")))
        else:
            row("bytes made in total", "made", "B")
        row("extra memory at peak", "peak", "B") if now["peak"] is not None else print("  %-22s%s" % ("extra memory at peak", "no collection happened during the call, so at most the bytes made" if now["made"] is not None else "not measured"))
        print("  %-22s%s" % ("stack", "not measured. V8 does not report it"))
    keeps = lambda r: "not measured" if r["leak"] is None else "none found" if not r["leak"] else "KEEPS about %s per call" % amount(r["leak"], "B")
    print("  %-22s%s%s" % ("leak", keeps(was) + " -> " if was else "", keeps(now)))
    for label, k, noun in (("growth, time", "growth", "slower"), ("growth, memory", "memory_growth", "bigger")):
        print("  %-22s%s" % (label, words(now[k], noun)) + ("\n  %-22s%s" % ("  in " + a.base, words(was[k], noun)) if was else ""))
    if now.get("hung"):
        t = now["times"][-1]
        print("  STOPPED: size %s did not finish in %g s. The size before it took %s" % (now["hung"], a.timeout, amount(t["ms"], "ms")))
    for m in lines:
        if "share" in m and m["total"] >= 50:
            print("  slow lines of this file, own time only")
            for l, t in sorted(m["share"].items(), key=lambda x: -x[1])[:4]:
                print("    %3.0f%%  %s" % (100 * t / m["total"], line(l)))
        elif "share" in m:
            print("  slow lines: not known, only %d samples" % m["total"])
        elif "made" in m and m["made"]:
            print("  bytes made for one call, by function. V8 does not give the line")
            for k, b in sorted(m["made"].items(), key=lambda x: -x[1])[:4]:
                print("    %9s  %s, line %s" % (amount(b, "B"), *k.rsplit(":", 1)))
        elif "time" in m:
            total = sum(m["time"].values()) or 1
            print("  slow lines. Calls count for the line that makes them")
            for l, t in sorted(m["time"].items(), key=lambda x: -x[1])[:4]:
                print("    %3.0f%%  %s" % (100 * t / total, line(l)))
            if now["ms"] and m["ms"] > 2 * now["ms"]:
                print("    recording made it %.0f times slower, so lines that run very often look worse than they are" % (m["ms"] / now["ms"]))
        elif "peak" in m and max(m["peak"].values(), default=0) > 1024:
            print("  memory added by line, at its highest and what stayed when the line was done")
            for l, b in sorted(m["peak"].items(), key=lambda x: -x[1])[:4]:
                if b > 1024:
                    print("    %9s %9s  %s" % (amount(b, "B"), amount(max(0, m["kept"][l]), "B"), line(l)))
        elif "why" in m:
            print("  slow lines: not measured, " + m["why"])
    print("  branches: " + ("not measured, " + last.get("why", "the pass gave no answer") if gaps is None else "every one ran both ways" if not gaps else "these inputs miss some"))
    for g in gaps or []:
        print("    " + g)

    sides = [(now, "after"), (was, "before")] if was else [(now, None)]
    for r, side in sides:
        save(d, name + ".call_time", r["ms"], "ms", side)
        save(d, name + ".call_memory", None if r["most"] is None else r["most"] / 1024, "KB", side)
        save(d, name + ".call_kept", r["leak"], "bytes", side)
        save(d, name + ".call_growth", r["growth"] and max(0, 2 ** r["growth"] * 100 - 100), "%", side)
    u.wjson(os.path.join(d, "function-%s.json" % name), {"function": w["key"], "base": a.base, "now": now, "before": was, "lines": lines, "never_ran": gaps})
    bad = now["leak"] or now.get("hung") or "SLOWER" in note
    sys.exit(1 if bad else 0)


def cmd_same(a):
    """Old and new version on the same inputs: result, error, changed arguments. Prints the smallest input that differs."""
    own = not (a.old or a.new)
    if own and not (a.target and a.base):
        u.die("give FILE:NAME --base REF, or --old CMD --new CMD")
    if not own and not (a.old and a.new):
        u.die("--old and --new go together")
    if bool(a.gen) == bool(a.inputs):
        u.die("give --gen FILE (an `inputs` function) or --inputs FILE (one JSON list of arguments per line)")
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    d = u.run_dir(a)
    raw = os.path.join(d, "raw", "same-" + uuid.uuid4().hex[:6])
    os.makedirs(raw)
    os.environ["HYPOTHESIS_STORAGE_DIRECTORY"] = raw  # else it leaves a folder in the repo
    w = where(a) if a.target else None
    if own and not w["kind"]:
        u.die("for this language give --old CMD --new CMD. See references/functions.md")
    with base_copy(w, a.base) if own else contextlib.nullcontext() as old:
        if own:
            old or u.die("%s does not exist in %s" % (w["rel"], a.base))
            pair = [{"cmd": command(x, "serve", a), "cwd": x["cwd"]} for x in (old, w)]
        else:
            pair = [{"cmd": c, "cwd": os.path.realpath(a.cwd or ".")} for c in (a.old, a.new)]
        o = {"old": pair[0], "new": pair[1], "timeout": a.timeout, "own": own, "log": os.path.join(raw, "inputs.jsonl"), "count": a.count,
             "gen": a.gen and os.path.realpath(a.gen)}
        try:
            r = recorded(o, a.inputs) if a.inputs else generated(o, own and w["kind"] == "node")
        except RuntimeError as e:
            u.die(str(e))
    tried = u.lines(o["log"])
    gaps = None
    if own:
        seen, _ = child(w, "branches", a, [func_run.text(x) for x in tried[:500]])
        last = seen[-1] if seen else {}
        gaps = None if "gaps" not in last else ["line %d: %s" % tuple(g) for g in last["gaps"]] + ["line %d never ran" % l for l in last["dead"]]
    remember(w["key"] if w else a.new, params(w) if own else [], tried, gaps, own and digest(w))
    if r["n"] == r["silent"]:
        u.die("neither version answered any input, so nothing was compared")
    if r.get("diff"):
        line, x, y = r["diff"]
        cut = lambda s: s if len(s) < 600 else s[:600] + "... (%d characters)" % len(s)
        if not r["steady"]:
            print("NOT COMPARABLE: the old version gives different answers to the same input. Fix the clock, random numbers or stored state first.\n  input  %s" % cut(line))
            sys.exit(2)
        print("DIFFERENT%s\n  smallest input  %s\n  old  %s\n  new  %s" % (", on %d of %d inputs" % (r["count"], r["n"]) if "count" in r else "", cut(line), cut(x), cut(y)))
    else:
        print("SAME on %d inputs: result, error and changed arguments" % r["n"])
    if not own:
        print("This fills no cell, since ut does not know the file: ut covered FILE functions measured|failed --why \"ut same ...\"")
    if r["silent"]:
        print("%d inputs got no answer from either version" % r["silent"])
    if r["errors"] * 2 > r["n"]:
        print("WEAK: %d of %d inputs only made the old version throw. Make more valid inputs" % (r["errors"], r["n"]))
    for g in gaps or []:
        print("  not covered, " + g)
    u.append(os.path.join(d, "same.jsonl"), {"function": w["key"] if w else a.new, "base": a.base or a.old, "inputs": r["n"], "same": not r.get("diff")})
    sys.exit(1 if r.get("diff") else 0)


def recorded(o, path):
    pair, worst, count = func_run.Pair(o), None, 0
    try:
        for l in open(path):
            if l.strip() and not pair.same(l.strip()):
                count += 1
                worst = min(worst or pair.last, pair.last, key=lambda x: len(x[0]))
        pair.last = worst
    finally:
        r = pair.result()
    if not r["n"]:
        u.die("no inputs in " + path)
    return dict(r, count=count)


def generated(o, js):
    if js:
        cmd = ["node", "--no-warnings", os.path.join(u.HERE, "func.mjs"), "drive", json.dumps(dict(o, lib=u.tool_path("fast-check")[0]))]
    else:
        cmd = u.tool_path("hypothesis") + ["python", os.path.join(u.HERE, "func_run.py"), "drive", json.dumps(o)]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode or not p.stdout.strip():
        raise RuntimeError("no comparison was made:\n" + p.stderr.strip()[-1500:])
    return json.loads(p.stdout.strip().split("\n")[-1])


def cmd_track(a):
    """Every value a variable takes between two lines while a command runs. Node and Python."""
    m = re.match(r"(.+):(\d+)-(\d+)$", a.lines) or u.die("give FILE:FIRST-LAST, the lines of the function")
    re.match(r"node|python", os.path.basename(a.cmd[0]) if a.cmd else "") or u.die("the command must start with node or python")
    opts = json.dumps({"track": [m.group(1), int(m.group(2)), int(m.group(3))], "at": None, "when": a.when, "show": a.show, "throws": None,
                       "trigger": a.trigger, "after": a.after, "max": a.max, "timeout": a.timeout})
    run, cmd = u.debugger(a.cmd)
    d = u.run_dir(a)
    p = u.run_group(run + [opts] + cmd, cwd=a.cwd, env=u.base_env(d), text=True)
    import recall
    u.append(os.path.join(d, "commands.jsonl"), {"name": "track", "cmd": recall.hide_cmd(a.cmd), "at": a.lines, "exit": p.returncode})
    print(recall.hide(p.stdout + p.stderr)[-6000:].rstrip())
    sys.exit(p.returncode)


def register(add):
    common = (("--gen", {"help": "file with make(n), inputs(st) and maybe prepare(args, module)"}), ("--inputs", {"help": "JSON lines, one list of arguments each"}),
              ("--cwd", {}), ("--python", {"help": "the project's Python, if it is not .venv or venv"}))
    add("function", cmd_function, ("target", {"nargs": "?", "help": "FILE:NAME"}), ("--base", {"help": "commit to compare with"}), ("--size", {"type": int}), ("--sizes", {"help": "such as 100,200,400"}),
        ("--inputs-report", {"action": "store_true", "help": "what was never tried"}), ("--limits", {"action": "append", "help": "PARAM=where its limits come from"}),
        ("--skip", {"action": "append", "help": "PARAM=KIND=why it is left out"}), ("--timeout", {"type": float, "default": 20}), *common)
    add("same", cmd_same, ("target", {"nargs": "?", "help": "FILE:NAME"}), ("--base", {}), ("--old", {}), ("--new", {}), ("--count", {"type": int, "default": 500}),
        ("--timeout", {"type": float, "default": 5, "help": "seconds for one call"}), *common)
    add("track", cmd_track, ("--lines", {"required": True, "help": "FILE:FIRST-LAST"}), ("--show", {"action": "append", "required": True, "help": "variable or expression"}), ("--when", {}), ("--trigger", {}),
        ("--after", {"type": float, "default": 1}), ("--max", {"type": int, "default": 60}), ("--timeout", {"type": float, "default": 20}), ("--cwd", {}), ("cmd", {"nargs": __import__("argparse").REMAINDER}))
