"""Runs one Python function for func.py: time, memory, lines, leaks, branches, and old against new.
Runs with the project's own Python, so standard library only, 3.9+. Each mode gets a fresh process."""
import dis, gc, importlib, importlib.util, inspect, json, math, os, queue, re, signal, statistics, subprocess, sys, threading, time


# ---------- values as JSON text, the same in func.mjs

def enc(v, deep=0):
    if v is None or isinstance(v, (bool, str)):
        return v
    t = type(v).__name__
    if deep > 20:
        return {"$": "too deep"}
    if isinstance(v, int):
        return int(v) if abs(v) < 2 ** 53 else {"$": "bigint", "v": str(v)}
    if isinstance(v, float):
        return {"$": "num", "v": repr(v)} if math.isnan(v) or math.isinf(v) or v == 0 and math.copysign(1, v) < 0 else v
    go = lambda x: enc(x, deep + 1)
    if t == "list":
        return [go(x) for x in v]
    if t == "dict" and "$" not in v and all(isinstance(k, str) for k in v):
        return {k: go(x) for k, x in v.items()}
    if isinstance(v, dict):
        return {"$": "map", "v": [[go(k), go(x)] for k, x in v.items()]}
    if isinstance(v, (tuple, list)):
        return {"$": t, "v": [go(x) for x in v]}
    if isinstance(v, (set, frozenset)):
        return {"$": "set", "v": sorted((go(x) for x in v), key=text)}
    if isinstance(v, (bytes, bytearray)):
        return {"$": "bytes", "v": bytes(v).hex()}
    if inspect.isgenerator(v) or hasattr(v, "__next__"):
        return {"$": "iterator", "v": [go(x) for _, x in zip(range(1000), v)]}
    if hasattr(v, "__dict__") and not callable(v) and not isinstance(v, BaseException):
        return {"$": t, "v": {k: go(x) for k, x in vars(v).items()}}
    slots = [k for c in type(v).__mro__ for k in ([c.__dict__["__slots__"]] if isinstance(c.__dict__.get("__slots__"), str) else c.__dict__.get("__slots__", ()))]
    if slots and not callable(v) and not isinstance(v, BaseException):
        return {"$": t, "v": {k: go(getattr(v, k)) for k in slots if hasattr(v, k)}}
    return {"$": t, "v": re.sub(r" at 0x[0-9a-f]+", "", repr(v))}


def dec(v):
    if isinstance(v, list):
        return [dec(x) for x in v]
    if not isinstance(v, dict):
        return v
    if "$" not in v:
        return {k: dec(x) for k, x in v.items()}
    make = {"bigint": int, "num": float, "bytes": bytes.fromhex, "undefined": lambda x: None, "tuple": lambda x: tuple(map(dec, x)),
            "set": lambda x: set(map(dec, x)), "map": lambda x: {dec(k): dec(y) for k, y in x}}.get(v["$"])
    if not make:
        raise ValueError("cannot rebuild a %s from JSON. Give plain data and build it in prepare(args, module)" % v["$"])
    return make(v.get("v"))


def text(v):
    return json.dumps(v, sort_keys=True)


def row(line):
    """One recorded call. Anything but a list would be spread into the wrong arguments."""
    v = dec(json.loads(line))
    if not isinstance(v, list):
        raise ValueError("each line must be one JSON list of arguments, and this one is not: " + line.strip()[:80])
    return v


# ---------- load the code under test

def load_file(path):
    spec = importlib.util.spec_from_file_location("ut_inputs", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def load(o):
    path, top = os.path.realpath(o["file"]), os.path.realpath(o["top"])
    base, name = os.path.dirname(path), [os.path.splitext(os.path.basename(path))[0]]
    while os.path.exists(os.path.join(base, "__init__.py")):
        name.insert(0, os.path.basename(base))
        base = os.path.dirname(base)
    sys.path[:1] = [base, os.getcwd(), top]
    if name[-1] == "__init__":
        name.pop()
    try:
        m = importlib.import_module(".".join(name))
    except ImportError as e:
        if "relative import" not in str(e):
            raise
        m = importlib.import_module(os.path.splitext(os.path.relpath(path, top))[0].replace(os.sep, "."))
    if os.path.realpath(m.__file__) != path:
        sys.exit("another module named %s was loaded instead: %s" % (".".join(name), m.__file__))
    f = m
    for part in o["name"].split("."):
        f = getattr(f, part)
    return m, f


class Target:
    def __init__(self, o):
        self.o, self.loop = o, None
        self.module, self.fn = load(o)
        self.gen = load_file(o["gen"]) if o.get("gen") else None
        self.prepare = getattr(self.gen, "prepare", None)
        self.two = self.gen and hasattr(self.gen, "make") and len(inspect.signature(self.gen.make).parameters) > 1
        self.code = getattr(inspect.unwrap(getattr(self.fn, "__func__", self.fn)), "__code__", None)

    def plain(self, item, i=0):
        """item is a size for make(), or one recorded line."""
        if isinstance(item, str):
            return row(item)
        return list(self.gen.make(item, i) if self.two else self.gen.make(item))

    def args(self, item, i=0):
        a = self.plain(item, i)
        return list(self.prepare(a, self.module)) if self.prepare else a

    def call(self, a):
        r = self.fn(*a)
        if inspect.isawaitable(r):
            import asyncio
            self.loop = self.loop or asyncio.new_event_loop()

            async def wait():
                return await r
            r = self.loop.run_until_complete(wait())
        if inspect.isasyncgen(r):
            import asyncio
            self.loop = self.loop or asyncio.new_event_loop()

            async def drain():
                out = []
                async for x in r:
                    out.append(x)
                    if len(out) == 1000:
                        break
                return out
            r = self.loop.run_until_complete(drain())
        return r

    def quiet(self, a):
        try:
            self.call(a)
        except Exception as e:
            return "%s: %s" % (type(e).__name__, str(e)[:200])


def say(**k):
    b = (json.dumps(k) + "\n").encode()
    while b:  # a pipe takes 64 KB at a time
        b = b[os.write(OUT, b):]


# ---------- the passes

def time_pass(t):
    """No recording is on here. Arguments are made before the clock starts."""
    for item in t.o["items"]:
        err = t.quiet(t.args(item))
        m = time.perf_counter()
        a = t.args(item, 1)
        s = time.perf_counter()
        t.quiet(a)
        one, make = max(time.perf_counter() - s, 1e-7), max(s - m, 1e-7)
        reps, rounds = max(1, min(1000, int(0.004 / one), int(0.05 / make))), 5 if one < 0.2 else 3 if one < 1 else 1
        wall, cpu = [], []
        for r in range(rounds):
            todo = [t.args(item, 2 + r * reps + i) for i in range(reps)]
            c, s = time.process_time(), time.perf_counter()
            for a in todo:
                t.quiet(a)
            wall.append((time.perf_counter() - s) / reps * 1e3)
            cpu.append((time.process_time() - c) / reps * 1e3)
        say(item=item, ms=statistics.median(wall), low=min(wall), cpu=statistics.median(cpu), error=err)
        if t.o.get("auto") and statistics.median(wall) > 60:  # one busy round must not end the climb
            return


def memory_pass(t):
    import tracemalloc
    deep = [0, 0]

    def depth(frame, event, arg):  # counts from the function itself
        if event == "call" and (deep[0] or frame.f_code is t.code):
            deep[0] += 1
            deep[1] = max(deep)
        elif event == "return" and deep[0]:
            deep[0] -= 1
    for item in t.o["items"]:
        t.quiet(t.args(item))
        a = t.args(item, 1)
        gc.collect()
        tracemalloc.start()
        was = tracemalloc.get_traced_memory()[0]
        t.quiet(a)
        peak = tracemalloc.get_traced_memory()[1] - was
        tracemalloc.stop()
        a, deep[:] = t.args(item, 2), [0, 0]
        sys.setprofile(depth)
        t.quiet(a)
        sys.setprofile(None)
        say(item=item, peak=max(0, peak), depth=deep[1])


def record(t, read):
    """Calls read() between lines of the function. What it calls counts for the line that made the call."""
    code, stack, got = t.code, [], {}

    def step(kind, line=None):
        v = read()
        if stack and stack[-1]:
            x = got.setdefault(stack[-1], [0, 0, 0])
            x[0] += v[0]
            x[1] = max(x[1], v[1])
        if kind == "line":
            if stack:
                stack[-1] = line
            got.setdefault(line, [0, 0, 0])[2] += 1
        elif kind == "in":
            stack.append(line)
        elif stack:
            stack.pop()
        read(True)
    if sys.version_info >= (3, 12):
        mon, E = sys.monitoring, sys.monitoring.events
        mon.use_tool_id(mon.PROFILER_ID, "ultimate-testing")
        hooks = {E.LINE: lambda c, l: step("line", l), E.PY_START: lambda c, o: step("in"),
                 E.PY_RESUME: lambda c, o: step("in", sys._getframe(1).f_lineno),
                 E.PY_RETURN: lambda c, o, v: step("out"), E.PY_YIELD: lambda c, o, v: step("out")}
        for e, f in hooks.items():
            mon.register_callback(mon.PROFILER_ID, e, f)
        mon.register_callback(mon.PROFILER_ID, E.PY_UNWIND, lambda c, o, x: step("out") if c is code else None)
        on = lambda: (mon.set_events(mon.PROFILER_ID, E.PY_UNWIND), mon.set_local_events(mon.PROFILER_ID, code, sum(hooks)))
        off = lambda: (mon.set_events(mon.PROFILER_ID, 0), mon.set_local_events(mon.PROFILER_ID, code, 0))
    else:
        def local(f, e, a):
            if e != "exception":
                step("line" if e == "line" else "out", f.f_lineno)
            return local

        def tracer(f, e, a):
            if f.f_code is code:
                step("in")
                return local
        on, off = lambda: sys.settrace(tracer), lambda: sys.settrace(None)
    return got, on, off


def lines_pass(t):
    import tracemalloc
    if not t.code:
        return say(why="this function is not written in Python")
    item, last = t.o["items"][-1], [0.0]

    def clock(reset=False):
        now = time.perf_counter()
        if reset:
            last[0] = now
        return now - last[0], 0
    got, on, off = record(t, clock)
    a = t.args(item)
    t.quiet(a)
    end, n, spent = time.time() + 0.7, 0, 0
    while n < 3 or time.time() < end and n < 2000:
        a = t.args(item, n)
        on()
        clock(True)
        s = time.perf_counter()
        t.quiet(a)
        spent += time.perf_counter() - s
        off()
        n += 1
        if time.time() > end + 5:
            break
    say(time={l: v[0] / n * 1e3 for l, v in got.items()}, hits={l: v[2] / n for l, v in got.items()}, ms=spent / n * 1e3)
    if sys.version_info >= (3, 12):
        sys.monitoring.free_tool_id(sys.monitoring.PROFILER_ID)

    def heap(reset=False):
        now, peak = tracemalloc.get_traced_memory()
        if reset:
            tracemalloc.reset_peak() if hasattr(tracemalloc, "reset_peak") else None
            last[0] = tracemalloc.get_traced_memory()[0]
        return now - last[0], peak - last[0]
    got, on, off = record(t, heap)
    a = t.args(item)
    gc.collect()
    tracemalloc.start()
    on()
    heap(True)
    t.quiet(a)
    off()
    tracemalloc.stop()
    say(peak={l: v[1] for l, v in got.items()}, kept={l: v[0] for l, v in got.items()})


def leak_pass(t):
    """Memory still held after a full collection, at the end of three equal batches of calls."""
    import tracemalloc
    items = t.o["items"]
    call = lambda i: t.quiet(t.args(items[i % len(items)], i))
    s = time.perf_counter()
    for i in range(5):
        call(i)
    n = max(20, min(2000, int(0.15 / max((time.perf_counter() - s) / 5, 1e-6))))
    tracemalloc.start()
    held, done = [], 5
    for _ in range(4):
        for i in range(n):
            call(done + i)
        done += n
        gc.collect()
        held.append(tracemalloc.get_traced_memory()[0])
    say(calls=n, held=held)


class Branches:
    """Which way each `if`, `and`, `or` and `x if y else z` went. Also used by probes/py/sitecustomize.py."""

    def __init__(self, want):
        mon, E = sys.monitoring, sys.monitoring.events
        self.known, self.seen = {}, {}

        def went(code, at, to):
            here = self.known.get(code)
            if here is None:
                here = self.known[code] = self.conditions(code) if want(code) else {}
            if at not in here:
                return mon.DISABLE
            key, jump, jumped = here[at]
            got = self.seen.setdefault(key, set())
            got.add(jumped if to == jump else not jumped)
            return mon.DISABLE if split or len(got) == 2 else None
        split = hasattr(E, "BRANCH_LEFT")  # 3.14 turns each way off by itself, older ones only both
        self.events = E.BRANCH_LEFT | E.BRANCH_RIGHT if split else E.BRANCH
        self.hooks = [(e, went) for e in ((E.BRANCH_LEFT, E.BRANCH_RIGHT) if split else (E.BRANCH,))]

    @staticmethod
    def conditions(code):
        out, was = {}, ""
        for i in dis.get_instructions(code):
            hidden, was = was in ("CHECK_EXC_MATCH", "WITH_EXCEPT_START"), i.opname if i.opname not in ("CACHE", "TO_BOOL", "NOT_TAKEN") else was
            way = re.match(r"POP_JUMP_(?:FORWARD_|BACKWARD_)?IF_(TRUE|FALSE|NONE|NOT_NONE)$", i.opname)
            p = i.positions
            if way and not hidden and p and p.lineno and p.col_offset is not None:
                out[i.offset] = ((code.co_filename, p.lineno, p.col_offset, p.end_lineno, p.end_col_offset, "NONE" in way.group(1)), i.argval, way.group(1) in ("TRUE", "NONE"))
        return out

    def gaps(self):
        """{file: [[line, words]]} for conditions that only ever went one way."""
        out, src = {}, {}
        for (f, l, c, l2, c2, none), got in list(self.seen.items()):
            if len(got) == 2:
                continue
            if f not in src:
                try:
                    src[f] = open(f, "rb").read().split(b"\n")
                except OSError:
                    src[f] = []
            row = src[f][l - 1] if l <= len(src[f]) else b""
            if row.strip().startswith(b"assert"):
                continue
            what = (row[c:c2] if l2 == l else row[c:]).decode(errors="replace").strip()[:80]
            never = not next(iter(got))
            out.setdefault(f, []).append([l, "`%s` %s" % (what, ("only ever went one way" if none else "was never " + ("true" if never else "false")))])
        return {f: sorted(v) for f, v in out.items()}


def branches_pass(t):
    for item in t.o["items"]:
        if not isinstance(item, str):
            say(input=enc(t.plain(item)))
    if sys.version_info < (3, 12) or not t.code:
        return say(why="branches need a Python function and Python 3.12 or newer")
    codes, todo = set(), [t.code]
    while todo:
        c = todo.pop()
        codes.add(c)
        todo += [x for x in c.co_consts if hasattr(x, "co_code")]
    mon, b, ran = sys.monitoring, Branches(lambda c: c in codes), set()
    mon.use_tool_id(mon.COVERAGE_ID, "ultimate-testing")

    def line(c, l):
        if c in codes:
            ran.add(l)
        return mon.DISABLE
    for e, f in b.hooks + [(mon.events.LINE, line)]:
        mon.register_callback(mon.COVERAGE_ID, e, f)
    ready = [t.args(i) for i in t.o["items"]]
    mon.set_events(mon.COVERAGE_ID, b.events | mon.events.LINE)
    for a in ready:
        t.quiet(a)
    mon.set_events(mon.COVERAGE_ID, 0)
    want = {l for c in codes for _, _, l in c.co_lines() if l} - {t.code.co_firstlineno}
    say(gaps=[g for v in b.gaps().values() for g in v], dead=sorted(want - ran))


# ---------- old against new

def serve(t):
    """One JSON list of arguments per line in, one answer per line out."""
    here = os.path.realpath(t.o["top"])
    say(ready=1)
    for line in sys.stdin:
        out = {}
        try:
            plain = row(line)
            a = list(t.prepare(plain, t.module)) if t.prepare else plain
        except Exception as e:
            say(setup="%s: %s" % (type(e).__name__, e))
            continue
        try:
            was = text(enc(a))
            out["ok"] = enc(t.call(a))
        except Exception as e:
            out["error"] = ("%s: %s" % (type(e).__name__, e)).replace(here, "")
        try:
            now = enc(a)
            if text(now) != was:
                out["arguments_after"] = now
        except Exception:
            pass
        say(**out)


class Worker:
    """One version of the code, kept running. A hang or crash is an answer too."""

    def __init__(self, cmd, cwd, timeout, own, env=None):
        self.a, self.timeout, self.own = (cmd, cwd, env), timeout, own
        self.start()

    def start(self):
        cmd, cwd, env = self.a
        self.p = subprocess.Popen(cmd, shell=isinstance(cmd, str), cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, start_new_session=True)
        self.q, self.err, self.fresh = queue.Queue(), [], True
        p, q, err = self.p, self.q, self.err

        def read():
            for l in p.stdout:
                q.put(l)
            q.put(None)
        threading.Thread(target=read, daemon=True).start()
        threading.Thread(target=lambda: [(err.append(l), err.__delitem__(slice(0, -30))) for l in p.stderr], daemon=True).start()
        if self.own:
            try:
                first = self.q.get(timeout=60)
            except queue.Empty:
                first = None
            if not first:
                time.sleep(0.1)
                self.stop()
                raise RuntimeError("the code did not load:\n" + "".join(self.err)[-1500:])

    def ask(self, line):
        try:
            self.p.stdin.write(line + "\n")
            self.p.stdin.flush()
            r = self.q.get(timeout=self.timeout + (20 if self.fresh and not self.own else 0))
        except queue.Empty:
            r = '{"no_answer": "still running after %g s"}' % self.timeout
        except OSError:  # it ended before it read the line. What it printed says why
            try:
                r = self.q.get(timeout=2)
            except queue.Empty:
                r = None
        self.fresh = False
        if r is None or r.startswith('{"no_answer"'):
            self.stop()
            r = r or '{"no_answer": "the process died"}'
            self.start()
        try:
            r = json.loads(r)
        except ValueError:
            if not self.own:
                raise RuntimeError("this program did not answer. For each line it must print one line, {\"ok\": RESULT} or {\"error\": TEXT}, and nothing else. It printed: " + r.strip()[:200])
            return text(r.strip())
        if not self.own and not (isinstance(r, dict) and {"ok", "error", "no_answer"} & set(r)):
            raise RuntimeError("this program did not answer. For each line it must print one line, {\"ok\": RESULT} or {\"error\": TEXT}, and nothing else. It printed: " + text(r)[:200])
        if isinstance(r, dict) and "setup" in r:
            raise RuntimeError("could not build the arguments: " + r["setup"])
        return text(r)

    def stop(self):
        try:
            os.killpg(self.p.pid, signal.SIGKILL)
        except OSError:
            pass
        self.p.wait()


class Pair:
    def __init__(self, o):
        self.old, self.new = (Worker(o[k]["cmd"], o[k]["cwd"], o["timeout"], o["own"]) for k in ("old", "new"))
        self.n = self.errors = self.silent = 0
        self.last, self.log = None, open(o["log"], "a")

    def same(self, line):
        self.log.write(line + "\n")
        a, b = self.old.ask(line), self.new.ask(line)
        self.n += 1
        has = lambda r, k: k in r and isinstance(json.loads(r), dict) and k in json.loads(r)
        self.errors += has(a, "error")
        self.silent += has(a, "no_answer") and has(b, "no_answer")
        if a != b:
            self.last = [line, a, b]
        return a == b

    def result(self):
        out = {"n": self.n, "errors": self.errors, "silent": self.silent}
        if self.last:
            again = [self.old.ask(self.last[0]) for _ in range(2)]
            out.update(diff=self.last, steady=again == [self.last[1]] * 2)
        self.log.close()
        self.old.stop(), self.new.stop()
        return out


def drive(o):
    """Hypothesis makes the inputs and shrinks the one that differs. Runs in a Python that has Hypothesis, not the app."""
    from hypothesis import HealthCheck, given, settings, strategies as st
    pair, inputs = Pair(o), load_file(o["gen"]).inputs(st)

    class Differs(Exception):
        pass

    @settings(max_examples=o["count"], database=None, deadline=None, suppress_health_check=list(HealthCheck))
    @given(inputs)
    def check(args):
        if not pair.same(text(enc(list(args)))):
            raise Differs
    try:
        check()
    except BaseException as e:
        if not pair.last:
            pair.result()
            raise e
    say(**pair.result())


if __name__ == "__main__":
    mode, o = sys.argv[1], json.loads(sys.argv[2])
    if isinstance(o.get("items"), dict):
        o["items"] = [l.strip() for l in open(o["items"]["file"]) if l.strip()]
    OUT = os.dup(1)
    os.dup2(2, 1)  # the app may print. Answers go out on the saved copy.
    sys.argv = [o.get("file", "")]
    if mode == "drive":
        drive(o)
    else:
        {"time": time_pass, "memory": memory_pass, "lines": lines_pass, "leak": leak_pass, "branches": branches_pass, "serve": serve}[mode](Target(o))
    sys.stdout.flush()
    os._exit(0)  # threads the app started must not keep us here
