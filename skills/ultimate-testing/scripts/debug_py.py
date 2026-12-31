"""Scripted debugger for Python: stop at a line, stop at an error, or follow a value. Called by `ut.py debug` and `ut.py track`.
Uses sys.monitoring on 3.12+, which costs nothing on lines nobody asked about. Older versions use sys.settrace."""
import json, os, re, runpy, subprocess, sys, threading

o, cmd = json.loads(sys.argv[1]), sys.argv[2:]
HIDE = re.compile(r"pass(word|wd|phrase)?$|(^|_)pwd?$|session.?id|jwt|private.?key|passcode|secret|token|api.?key|authorization|cookie|credential", re.I)
SECRET = re.compile(r"""((?:\w*(?:password|passwd|passphrase|pwd|session.?id|jwt|private.?key|passcode|secret|token|api.?key|authorization|cookie|credential)\w*)['"]?\s*[:=,]\s*)(b?'(?:[^'\\]|\\.)*'|b?"(?:[^"\\]|\\.)*"|[^,)}\]\s]+)""", re.I)
OUT = os.fdopen(os.dup(1), "w", buffering=1)  # the app may point stdout somewhere else
FAST = sys.version_info >= (3, 12)
hits, real = 0, {}


def show(name, v):
    if HIDE.search(name):
        return "(hidden)"
    if isinstance(v, dict):
        v = {k: "(hidden)" if HIDE.search(str(k)) else x for k, x in list(v.items())[:20]}
    try:
        s = repr(v)
    except Exception as e:
        s = "<repr failed: %s>" % e
    s = SECRET.sub(r"\1(hidden)", s)
    return s if len(s) <= 200 else s[:200] + "…"


def say(*a, flush=True):
    print(*a, file=OUT, flush=flush)


def look(e, f):
    try:
        return show(e.rstrip("'\"])( ."), eval(e, f.f_globals, f.f_locals))  # u['password'] is a password too
    except Exception as x:
        return "error: %r" % x


def dump(frames, why):
    global hits
    hits += 1
    say("\n#%d %s" % (hits, why))
    for i, (f, line) in enumerate(frames[:6]):
        say("  %s %s:%d" % (f.f_code.co_name, os.path.relpath(f.f_code.co_filename), line))
        if i < 2:
            for k, v in list(f.f_locals.items())[:25]:
                if not k.startswith("__") and not callable(v) and type(v).__name__ != "module":
                    say("      %s = %s" % (k, show(k, v)))
        if i == 0:
            for e in o["show"]:
                say("      %s => %s" % (e, look(e, f)))
    sys.stdout.flush()


def end(why):
    say("%d %s%s. %s" % (hits, "change" if o.get("track") else "stop", "" if hits == 1 else "s", why))
    if not hits and bad[0]:
        say("--when failed %d time%s, and that counts as false. First: %s" % (bad[0], "" if bad[0] == 1 else "s", bad[1]))
    sys.stdout.flush()
    os._exit(0 if hits else 1)


def mine(f):
    n = f.f_code.co_filename
    return n != __file__ and not n.startswith("<") and "site-packages" not in n and not n.startswith(os.path.dirname(os.__file__))


def up(f):
    out = []
    while f:
        if mine(f):
            out.append((f, f.f_lineno))
        f = f.f_back
    return out


def crash(tb, e, how="THROWN"):
    fs = []
    while tb:
        if mine(tb.tb_frame):
            fs.append((tb.tb_frame, tb.tb_lineno))
        tb = tb.tb_next
    dump(fs[::-1], "%s %s: %s" % (how, type(e).__name__, e))


bad = [0, ""]


def wanted(f):
    try:
        return not o["when"] or eval(o["when"], f.f_globals, f.f_locals)
    except Exception as e:  # counted, so `0 stops` after a typo does not read as `never true`
        bad[0], bad[1] = bad[0] + 1, bad[1] or "%s: %s" % (type(e).__name__, e)
        return False


def stop_here(f, line):
    if wanted(f):
        dump(up(f), "stopped")
        if hits >= o["max"]:
            end("Reached --max.")


last = {}


def follow(f, line):
    """The value is read before a line runs, so a change belongs to the line that ran before it in the same call."""
    global hits
    key = threading.get_ident(), id(f)
    was, came = last.get(key, ({}, None))
    now = {e: look(e, f) for e in o["show"]} if wanted(f) else was
    for e, v in now.items():
        if v != was.get(e) and not v.startswith("error: NameError"):
            hits += 1
            say("%s %s = %s" % ("after line %d:" % came if came else "at the start, line %d:" % line, e, v), flush=True)
            if hits >= o["max"]:
                end("Reached --max.")
    last[key] = now, line


def left(f):
    follow(f, None)
    last.pop((threading.get_ident(), id(f)), None)


raised = [None]


def threw(f, e):
    if e is raised[0] or isinstance(e, (StopIteration, StopAsyncIteration, GeneratorExit, SystemExit)) or not mine(f):
        return  # the same error passing through callers
    raised[0] = e
    dump(up(f), "THROWN %s: %s" % (type(e).__name__, e))
    if hits >= o["max"]:
        end("Reached --max.")


args = cmd[1:]
sys.path.insert(0, os.getcwd())
module = args[0] == "-m"
sys.argv = args[1:] if module else args
if not module:
    sys.path.insert(0, os.path.dirname(os.path.abspath(args[0])))

if o["when"]:
    try:
        compile(o["when"], "--when", "eval")
    except SyntaxError as e:
        say("--when is not valid Python: %s" % e, flush=True)
        os._exit(2)
file, first, final = None, 0, 0
if o.get("track"):
    file, first, final = o["track"]
elif o["at"]:
    file, first = o["at"].rsplit(":", 1)
    first = final = int(first)
if file:
    file = os.path.realpath(file)
    try:
        with open(file, "rb") as code:
            todo, can = [compile(code.read(), file, "exec")], set()
    except (OSError, SyntaxError) as e:
        say("cannot read %s: %s" % (file, e), flush=True)
        os._exit(2)
    import dis
    while todo:
        c = todo.pop()
        can |= {l for _, l in dis.findlinestarts(c) if l}
        todo += [x for x in c.co_consts if hasattr(x, "co_code")]
    if not can & set(range(first, final + 1)):
        say("no code runs on line %s of %s. Pick a line with a statement." % (first if first == final else "%d-%d" % (first, final), file), flush=True)
        os._exit(2)


def here(code):
    n = code.co_filename
    if n not in real:
        real[n] = os.path.realpath(n)
    return real[n] == file


act = follow if o.get("track") else stop_here


def watch():
    if FAST:
        mon, E = sys.monitoring, sys.monitoring.events
        mon.use_tool_id(mon.DEBUGGER_ID, "ultimate-testing")

        def line(code, l):
            if not (first <= l <= final and here(code)):
                return mon.DISABLE  # never asked again for this line
            act(sys._getframe(1), l)

        def done(code, at, v):
            f = sys._getframe(1)
            if (threading.get_ident(), id(f)) in last:
                left(f)
        events = 0
        if file:
            mon.register_callback(mon.DEBUGGER_ID, E.LINE, line)
            events |= E.LINE
        if o.get("track"):
            mon.register_callback(mon.DEBUGGER_ID, E.PY_RETURN, done)
            events |= E.PY_RETURN
        if o["throws"] == "all":
            mon.register_callback(mon.DEBUGGER_ID, E.RAISE, lambda c, at, e: threw(sys._getframe(1), e))
            events |= E.RAISE
        mon.set_events(mon.DEBUGGER_ID, events)
    elif file or o["throws"] == "all":
        def local(f, e, a):
            if e == "exception" and o["throws"] == "all":
                threw(f, a[1])
            elif e == "line" and file and first <= f.f_lineno <= final and here(f.f_code):
                act(f, f.f_lineno)
            elif e == "return" and (threading.get_ident(), id(f)) in last:
                left(f)
            return local
        tracer = lambda f, e, a: local if o["throws"] == "all" and mine(f) or file and here(f.f_code) else None
        threading.settrace(tracer)
        sys.settrace(tracer)


threading.Timer(o["timeout"], end, ["Time is up."]).start()
if o["trigger"]:
    threading.Timer(o["after"], subprocess.Popen, [o["trigger"]], {"shell": True}).start()
if o["throws"]:
    threading.excepthook = lambda a: a.exc_value is raised[0] or crash(a.exc_traceback, a.exc_value)
watch()
try:
    runpy.run_module(args[1], run_name="__main__", alter_sys=True) if module else runpy.run_path(args[0], run_name="__main__")
except SystemExit as e:
    end("Program ended, exit %s." % e.code)
except BaseException as e:
    sys.settrace(None)
    if o["throws"] and e is not raised[0]:
        crash(e.__traceback__, e)
    end("Program crashed with %s: %s" % (type(e).__name__, e))
end("Program ended.")
