"""Do something, then show what it changed in any store. A look is a command that prints the state, one `name value` on each line. See references/parts.md."""
import concurrent.futures, fcntl, fnmatch, hashlib, os, re, subprocess, time

import ut as u


class Blind(Exception):
    pass


def number(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def sh(cmd, a, env, timeout=None):
    try:
        p = u.run_group(["sh", "-c", cmd], timeout=timeout or a.timeout, cwd=a.cwd, env=env, stdin=subprocess.DEVNULL, text=True, errors="replace")
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "still running after %g s" % (timeout or a.timeout)


def state(looks, a, env):
    """{name: value} from every look. A name printed twice gets a number, so two equal records still count as two."""
    out = {}
    for i, cmd in enumerate(looks):
        code, text, err = sh(cmd, a, env)
        if code:
            raise Blind("look %d ended with %d: %s" % (i + 1, code, (err or text).strip()[-300:]))
        for l in filter(None, map(str.strip, text.split("\n"))):
            name, value = (l.split(None, 1) + [""])[:2]
            n, k = 1, name
            while k in out:
                n += 1
                k = "%s#%d" % (name, n)
            out[k] = value.strip()
    return out


def changes(a, b, skip=()):
    out = {}
    for k in [*a, *[k for k in b if k not in a]]:
        if k not in skip and a.get(k) != b.get(k):
            x, y = number(a.get(k)), number(b.get(k))
            out[k] = dict(change="added" if k not in a else "removed" if k not in b else "changed", by=y - x if x is not None and y is not None else None)
    return out


def rule(text):
    m = re.fullmatch(r"(\S+)\s+(same|any|added|removed|changed|[+-]\d+(?:\.\d+)?|=.*)", text.strip())
    return m.groups() if m else u.die('--want takes "NAME CHANGE", such as "stock:7 -1", "order:* +1", "total =50", "user:* same". Changes: +N -N =VALUE same added removed changed any. Got: ' + text)


def met(want, a, b, diff):
    """(true or false, what was seen). With * in the name, +N and =N count lines. Without it they are the value."""
    name, how = want
    many = "*" in name
    mine = {k: v for k, v in diff.items() if fnmatch.fnmatchcase(k, name) or k == name}
    if how == "any":
        return True, "%d changed" % len(mine)
    if how == "same":
        return not mine, "%d changed" % len(mine) if mine else "same"
    if how in ("added", "removed", "changed"):
        n = sum(v["change"] == how for v in mine.values())
        return n > 0, "%d %s" % (n, how)
    if many:
        after = sum(fnmatch.fnmatchcase(k, name) for k in b)
        net = after - sum(fnmatch.fnmatchcase(k, name) for k in a)
        return (after == number(how[1:]), "%d lines" % after) if how[0] == "=" else (net == float(how), "%+d lines" % net)
    if how[0] == "=":
        x, y = number(b.get(name)), number(how[1:])
        if name not in b and y == 0:
            return True, "no line with this name, counted as 0"
        return (x == y if x is not None and y is not None else b.get(name) == how[1:]), "gone" if name not in b else "%g" % x if x is not None else "another text" if b[name] != how[1:] else "the same text"
    x, y = number(a.get(name, 0)), number(b.get(name, 0))
    if x is None or y is None:
        return False, "not a number, so use `changed` or `=TEXT`"
    return abs(y - x - float(how)) < 1e-9, "%+g" % (y - x)


def meant(want, k, change):
    """True when a want speaks for this line. `order:* +1` allows a new order, and not an old one that changed or went."""
    name, how = want
    if k != name and not fnmatch.fnmatchcase(k, name):
        return False
    return "*" not in name or how[0] not in "+-" or change == ("removed" if how[0] == "-" else "added")


NOT_REACHED = (6, 7, 28, 35, 52, 56)  # curl: no such host, refused, too slow, no answer. The app never said no


def show(k, v):
    import recall
    return "%s %s" % (recall.tidy(k, 80), "%+g" % v["by"] if v["by"] is not None else v["change"])


def cmd_effect(a):
    """Do an action and check what it changed in any database, queue, cache, file or device. Exit 0 right, 1 wrong, 3 cannot tell."""
    d, env = u.run_dir(a), None
    if a.flow not in [f["id"] for f in u.flows()]:
        u.die("no such flow in flows.json: " + a.flow)
    env, wants, path = u.base_env(d), [rule(w) for w in a.want or []], os.path.join(d, "effect.json")
    a.cwd = os.path.abspath(a.cwd or u.ROOT)
    broken = a.cwd.startswith(os.path.join(u.HOME, "worktrees") + os.sep)  # a copy, broken on purpose: its result says nothing about the app
    look = hashlib.sha256("\n".join([a.cwd, *a.look]).encode()).hexdigest()[:12]
    e = dict(flow=a.flow, name=a.name or u.slug(a.do[0])[:60], side="copy" if broken else u.rjson(os.path.join(d, "side.json"), "now"), look=look, wants=[" ".join(w) for w in wants])

    def end(status, text, **more):
        with open(path + ".lock", "a") as l:
            fcntl.flock(l, fcntl.LOCK_EX)
            old = u.rjson(path, [])
            u.wjson(path, [x for x in old if (x["flow"], x["name"], x["side"]) != (a.flow, e["name"], e["side"])] + [dict(e, status=status, why=text, sees=more.get("sees", False) or any(x["look"] == look and x["sees"] for x in old), changed=more.get("changed", []))])
        print({"right": "RIGHT", "wrong": "WRONG", "unknown": "CANNOT TELL", "seen": "NOT JUDGED"}[status] + ": " + text)
        raise SystemExit({"right": 0, "wrong": 1, "unknown": 3, "seen": 0}[status])

    if a.reset:
        code, text, err = sh(a.reset, a, env)
        if code:
            end("unknown", "the reset ended with %d: %s" % (code, (err or text).strip()[-300:] or "it printed nothing"))
    try:
        zero = state(a.look, a, env)
        time.sleep(0.3)
        before = state(a.look, a, env)
    except Blind as x:
        end("unknown", str(x))
    moving = set(changes(zero, before))  # changes on its own, such as a clock
    if moving:
        print("Left out, because they change with no action: " + ", ".join(sorted(moving)[:8]) + (" and %d more" % (len(moving) - 8) if len(moving) > 8 else ""))
    if len(moving) * 2 > len(before) or any(all(k in moving for k in ks) for ks in ([k for k in {**zero, **before} if fnmatch.fnmatchcase(k, n) or k == n] for n, _ in wants) if ks):
        end("unknown", "the look is not steady: %d of %d lines change with no action. Print less, such as no times and no counters of the look itself" % (len(moving), len(before)))
    ran = []
    for cmd in a.do:
        if a.together > 1:
            with concurrent.futures.ThreadPoolExecutor(a.together) as pool:
                ran += pool.map(lambda i: sh(cmd, a, dict(env, UT_N=str(i))), range(1, a.together + 1))
        else:
            ran.append(sh(cmd, a, env))
    codes = [r[0] for r in ran]
    lost = next((r for r in ran if r[0] in (124, 126, 127) or r[0] in NOT_REACHED and any("curl" in c for c in a.do)), None)
    if lost:
        end("unknown", "the action did not run (%d): %s" % (lost[0], (lost[2] or lost[1]).strip()[-300:]))
    try:
        stop, last, still = time.monotonic() + a.wait, None, 0
        while True:  # work in the background may finish later: wait until it is right, then one second more, since a second delivery comes late
            after = state(a.look, a, env)
            diff = changes(before, after, moving)
            told = [met(w, before, after, diff) for w in wants]
            still = still + 1 if after == last and diff and all(ok for ok, _ in told) else 0
            if still > 2 or time.monotonic() > stop:
                break
            last = after
            time.sleep(0.4)
    except Blind as x:
        end("unknown", "after the action, " + str(x))
    print("Action: %s" % ("exit %d" % codes[0] if len(codes) == 1 else "%d of %d ended with 0" % (codes.count(0), len(codes))))
    print("Changed: %d" % len(diff))
    for k, v in list(diff.items())[:20]:
        print("  " + show(k, v))
    if len(diff) > 20:
        print("  and %d more" % (len(diff) - 20))
    sees = bool(diff) or any(x["look"] == look and x["sees"] for x in u.rjson(path, []))
    changed = [show(k, v) for k, v in list(diff.items())[:20]]
    if not sees:
        end("unknown", "nothing changed, and this look has never seen a change. It is blind, or the action did nothing. Run it once with an action that surely changes the data" + ("" if codes[0] == 0 else ". The action said: " + (ran[0][2] or ran[0][1]).strip()[-200:]))
    if all(how == "any" for _, how in wants) and not (a.fails and 0 in codes):
        end("seen", "no --want says what is right. Say what must change, and what must not", sees=True, changed=changed)
    none = [n for n, how in wants if how == "same" and not any(k == n or fnmatch.fnmatchcase(k, n) for k in {**before, **after})]
    if none:
        end("unknown", "the look prints no line named %s, so `same` proves nothing. Print it, or say `%s =0` when there should be none" % (", ".join(none), none[0]), sees=True, changed=changed)
    bad = ["%s wanted %s, saw %s" % (n, h, seen) for (n, h), (ok, seen) in zip(wants, told) if not ok]
    extra = [k for k, v in diff.items() if not any(meant(w, k, v["change"]) for w in wants)]
    if extra:
        bad.append('also changed: %s. If that is meant, add --want "NAME any"' % ", ".join(show(k, diff[k]) for k in extra[:6]))
    if a.fails and 0 in codes:
        bad.append("the action was accepted, and it should be refused")
    if a.fails and a.fails is not True and not all(a.fails.lower() in (r[1] + r[2]).lower() for r in ran if r[0]):
        bad.append("it failed, but did not say %r. It said: %s" % (a.fails, next((r[2] or r[1]) for r in ran if r[0] and a.fails.lower() not in (r[1] + r[2]).lower()).strip()[-200:] or "nothing"))
    if not a.fails and a.together == 1 and any(codes):
        bad.append("the action ended with %d: %s" % (next(c for c in codes if c), next((r[2] or r[1]) for r in ran if r[0]).strip()[-200:]))
    end("wrong" if bad else "right", "; ".join(bad) or "; ".join("%s %s" % w for w in wants), sees=True, changed=changed)


def column(d):
    """For `ut covered`: flow, state and why."""
    after = u.rjson(os.path.join(d, "side.json")) == "after"
    for x in u.rjson(os.path.join(d, "effect.json"), []):
        if x["status"] in ("right", "wrong") and x["side"] != "copy" and not (after and x["side"] == "before"):
            yield x["flow"], "measured" if x["status"] == "right" else "failed", "ut effect %s: %s" % (x["name"], x["why"])


def register(add):
    add("effect", cmd_effect, ("flow", {"help": "flow id from flows.json"}), ("--look", {"action": "append", "required": True, "help": "command that prints the state, one `name value` on each line. It must only read"}),
        ("--do", {"action": "append", "required": True, "help": "the action. Repeat it to do things in order, such as the same order twice"}),
        ("--want", {"action": "append", "help": '"NAME CHANGE", such as "order:* +1", "stock:7 -1", "user:* same"'}), ("--together", {"type": int, "default": 1, "help": "run the action this many times at once. $UT_N is 1, 2, 3"}),
        ("--fails", {"nargs": "?", "const": True, "help": "the action must be refused. Give the words of the refusal, so another failure does not pass for one"}), ("--wait", {"type": float, "default": 5, "help": "seconds that background work may take"}), ("--reset", {"help": "puts the test data back first"}),
        ("--name", {}), ("--cwd", {}), ("--timeout", {"type": float, "default": 60}))
