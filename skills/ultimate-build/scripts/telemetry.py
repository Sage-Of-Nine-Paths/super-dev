"""Records how a run went, outside the user's repo: time, tokens and cost per phase and agent, measured values, and what became of each finding.

The same file is in ultimate-build and ultimate-testing. A run folder gets events.jsonl while it runs, and telemetry.json and telemetry.md at the end.
One line per run goes to benchmark.jsonl in the root folder. Tokens come from the session records that Claude Code keeps on this computer. Texts from them are not copied."""
import collections
import datetime
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from hide import clean, hide  # noqa: E402

HOME = os.path.expanduser(os.environ.get("UB_HOME") or "~/build-runs")
SKILL = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
RESULTS = ("fixed", "reported", "refused", "wrong")
WHEN = ("before", "after", "neighbour")
TOKENS = ("input", "cache_write_5m", "cache_write_1h", "cache_read", "output")


def _git(*a):
    p = subprocess.run(["git", *a], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
    return p.stdout.rstrip("\n") if not p.returncode else ""


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:50] or "x" + hashlib.sha256(s.encode()).hexdigest()[:6]


def repo_home():
    """One folder per repo, the same from each copy of it."""
    remote = re.sub(r"^\w+://(?:[^/@]*@)?|^[^/@:]+@", "", _git("remote", "get-url", "origin")).replace(":", "/")
    remote = re.sub(r"\.git/?$", "", remote).lower()
    local = os.path.realpath(_git("rev-parse", "--path-format=absolute", "--git-common-dir") or os.getcwd())
    by_remote, by_path = (os.path.join(HOME, "%s-%s" % (slug(os.path.basename(re.sub(r"/\.git$", "", x))), hashlib.sha256(x.encode()).hexdigest()[:6])) for x in (remote or local, local))
    return by_path if os.path.isdir(by_path) and not os.path.isdir(by_remote) else by_remote


def version():
    """Changes when any file of the skill changes."""
    h = hashlib.sha256()
    for root, dirs, files in os.walk(SKILL):
        dirs[:] = sorted(x for x in dirs if x not in ("__pycache__", "tests", "node_modules") and not x.startswith("."))
        for f in sorted(files):
            if f.endswith((".md", ".py", ".mjs", ".js", ".sh", ".json")):
                h.update(os.path.relpath(os.path.join(root, f), SKILL).encode())
                with open(os.path.join(root, f), "rb") as x:
                    h.update(x.read())
    return h.hexdigest()[:8]


def rows(p):
    out = []
    try:
        with open(p, errors="replace") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def event(d, kind, **more):
    """Adds one line to the run, and returns a mark. Print the mark of start, step and finish: it is how the session record of the lead is found."""
    mark = "t-" + os.urandom(4).hex()
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "events.jsonl"), "a") as f:
        f.write(json.dumps({"at": round(time.time(), 3), **clean(more), "kind": kind, "mark": mark, "session": os.environ.get("CLAUDE_CODE_SESSION_ID", "")}, sort_keys=True) + "\n")
    return mark


def finding(d, by, weight, result, what):
    if result not in RESULTS:
        raise ValueError("result is one of: " + ", ".join(RESULTS))
    return event(d, "finding", by=slug(by), weight=weight, result=result, what=what)


def measure(d, name, value, unit="", when="after"):
    return event(d, "measure", name=name, value=float(value), unit=unit, when=when)


# ---------- the session records

def _at(rec):
    try:
        return datetime.datetime.fromisoformat(rec["timestamp"].replace("Z", "+00:00")).timestamp()
    except (KeyError, ValueError, AttributeError):
        return None


def _parts(rec):
    c = (rec.get("message") or {}).get("content")
    return [{"type": "text", "text": c}] if isinstance(c, str) else [x for x in c or [] if isinstance(x, dict)]


def _records(p):
    return [r for r in rows(p) if r.get("type") in ("assistant", "user") and _at(r)]


def price(usage, model, prices):
    """Dollars at the public list price, or None for a model that is not in the list."""
    model = re.sub(r"-\d{8}$", "", model or "")
    rates = prices["models"].get(model)
    if not rates:
        return None
    t = tokens(usage)
    over = prices["over"].get(model)
    if over and sum(t[k] for k in TOKENS[:4]) > over["tokens"]:
        rates = over["rates"]
    money = sum(t[k] * r for k, r in zip(TOKENS, rates)) / 1e6
    if usage.get("speed") == "fast":
        money *= prices["fast"].get(model, 1)
    if usage.get("inference_geo") == "us":
        money *= prices["us_only"]
    return money + (usage.get("server_tool_use") or {}).get("web_search_requests", 0) * prices["web_search"]


def tokens(u):
    split = u.get("cache_creation") or {}
    hour = split.get("ephemeral_1h_input_tokens") or 0
    return dict(zip(TOKENS, (u.get("input_tokens") or 0, (u.get("cache_creation_input_tokens") or 0) - hour, hour, u.get("cache_read_input_tokens") or 0, u.get("output_tokens") or 0)))


def _role(text, description):
    m = re.search(r"\bYou are the ([\w ,&-]{2,90}?) experts?\b", text[:3000])
    return ", ".join(slug(x) for x in re.split(r",|&|\band\b", m[1]) if x.strip()) if m else ""


def _agent(recs, begin, end, phase_at, prices):
    recs = [r for r in recs if begin <= _at(r) <= end]
    calls, out = {}, {"model_s": 0.0, "tool_s": 0.0, "waiting_s": 0.0, "tool_calls": 0, "failed_tools": 0, "phases": collections.defaultdict(lambda: [0.0, 0, 0.0]), "models": set(), "unknown_price": 0}
    last = None
    for r in recs:
        now = _at(r)
        gap = max(0.0, now - last) if last else 0.0
        last = max(now, last or now)
        if r["type"] == "assistant":
            out["model_s"] += gap
            m = r["message"]
            if m.get("usage") and m.get("model") != "<synthetic>":
                calls[m.get("id") or r.get("uuid")] = (now, m.get("model"), m["usage"])
            out["tool_calls"] += sum(x["type"] == "tool_use" for x in _parts(r))
        else:
            results = [x for x in _parts(r) if x["type"] == "tool_result"]
            out["tool_s" if results else "waiting_s"] += gap
            out["failed_tools"] += sum(bool(x.get("is_error")) for x in results)
            gap = gap if results else 0.0
        out["phases"][phase_at(now)][0] += gap
    total = dict.fromkeys(TOKENS, 0)
    money = 0.0
    for now, model, u in calls.values():
        t, cost = tokens(u), price(u, model, prices)
        for k in TOKENS:
            total[k] += t[k]
        out["models"].add(model)
        out["unknown_price"] += cost is None
        money += cost or 0
        ph = out["phases"][phase_at(now)]
        ph[1] += sum(t.values())
        ph[2] += cost or 0
    out.update(model_calls=len(calls), tokens=total, cost_usd=round(money, 4), models=sorted(out["models"]), seconds=round(out["model_s"] + out["tool_s"], 1))
    return {k: round(v, 1) if isinstance(v, float) and k != "cost_usd" else v for k, v in out.items()}


def _sessions(evs, begin):
    base = os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "projects", "*")
    for s in sorted({e["session"] for e in evs if re.fullmatch(r"[\w-]{8,}", e.get("session") or "")}):
        for p in glob.glob(os.path.join(base, s + ".jsonl")) + glob.glob(os.path.join(base, s, "subagents", "**", "agent-*.jsonl"), recursive=True):
            if os.path.getmtime(p) >= begin:
                yield p


def agents(evs, begin, end, phase_at):
    """The lead and every agent that it started, directly or not, with time, tokens and cost."""
    with open(os.path.join(SKILL, "scripts", "prices.json")) as f:
        prices = json.load(f)
    marks = [e["mark"] for e in evs if e["kind"] in ("start", "step", "finish")]
    files, found, started, first = list(_sessions(evs, begin)), {}, {}, {}
    for p in files:
        meta = (rows(p[:-6] + ".meta.json") or [{}])[0]
        if meta.get("toolUseId"):
            started[meta["toolUseId"]] = (p, meta.get("description") or "agent")
        with open(p, errors="replace") as f:
            raw = f.read()
        if any(m in raw for m in marks):
            recs = _records(p)
            for r in recs:
                for m in marks if r["type"] == "user" else []:
                    if any(x["type"] == "tool_result" and m in json.dumps(x.get("content")) for x in _parts(r)):
                        if m not in first or _at(r) < first[m][0]:
                            first[m] = (_at(r), p, recs)
    for _, p, recs in first.values():  # who saw a mark first ran the command, all others only read about it
        found[p] = {"name": "lead", "role": "lead", "recs": recs}
    todo = list(found.values())
    while todo:
        for r in todo.pop()["recs"]:
            for x in _parts(r) if r["type"] == "assistant" and begin <= _at(r) <= end else []:
                p, name = started.get(x.get("id"), ("", ""))
                if x["type"] == "tool_use" and p and p not in found:
                    recs = _records(p)
                    task = next((y.get("text", "") for q in recs if q["type"] == "user" for y in _parts(q)), "")
                    found[p] = {"name": hide(name), "role": _role(task, name), "recs": recs}
                    todo.append(found[p])
    out = [{"name": v["name"], "role": v["role"], **_agent(v["recs"], begin, end, phase_at, prices)} for v in found.values()]
    return sorted(out, key=lambda x: (x["role"] != "lead", -x["cost_usd"])), prices["read_on"]


# ---------- the summary

def summary(d, info, suggestions=()):
    """info: name, kind (build or test), size. suggestions: {"by", "result": accepted, adapted, refused or open}. Writes telemetry.json, telemetry.md and the line in benchmark.jsonl."""
    evs = rows(os.path.join(d, "events.jsonl"))
    if not evs:
        return None
    begin = evs[0]["at"]
    end = next((e["at"] for e in reversed(evs) if e["kind"] == "finish"), None)
    done, end = bool(end), end or time.time()
    steps = [(e["at"], e["step"]) for e in evs if e["kind"] in ("start", "step") and e.get("step")] or [(begin, "run")]
    phase_at = lambda t: next((s for at, s in reversed(steps) if at <= t), steps[0][1])
    who, read_on = agents(evs, begin, end + 1, phase_at)
    phases = collections.OrderedDict()
    for (at, s), nxt in zip(steps, [x[0] for x in steps[1:]] + [end]):
        phases.setdefault(s, {"seconds": 0.0, "agent_seconds": 0.0, "tokens": 0, "cost_usd": 0.0})["seconds"] += max(0.0, nxt - at)
    for a in who:
        for s, (sec, tok, usd) in a.pop("phases").items():
            for k, v in (("agent_seconds", sec), ("tokens", tok), ("cost_usd", usd)):
                phases[s][k] += v
    phases = {s: {k: round(v, 4 if k == "cost_usd" else 1) for k, v in x.items()} for s, x in phases.items()}
    pull = collections.defaultdict(collections.Counter)
    for s in suggestions:
        pull[s["by"]]["suggestions"] += 1
        pull[s["by"]]["suggestions_" + s["result"]] += 1
    for e in evs:
        if e["kind"] == "finding":
            pull[e["by"]]["findings"] += 1
            pull[e["by"]]["findings_" + e["result"]] += 1
    measures = collections.OrderedDict()
    for e in evs:
        if e["kind"] == "measure":
            measures.setdefault(e["name"], {"unit": e["unit"]})[e["when"]] = e["value"]
    cmds = [e for e in evs if e["kind"] == "command"]
    known = bool(who) and not any(a["unknown_price"] for a in who)
    turns = [e for e in evs if e["kind"] in ("start", "step", "finish")]
    sizes = {old["step"]: {k: e[k] for k in ("added", "removed")} for old, e in zip(turns, turns[1:]) if "added" in e and old.get("step")}
    t = {
        **info, "skill": os.path.basename(SKILL), "version": evs[0].get("version", ""), "finished": done, "started": datetime.datetime.fromtimestamp(begin).isoformat(" ", "seconds"),
        "seconds": round(end - begin, 1), "agents_started": len([a for a in who if a["role"] != "lead"]),
        "tokens": {k: sum(a["tokens"][k] for a in who) for k in TOKENS} if who else None, "cost_usd": round(sum(a["cost_usd"] for a in who), 4) if known else None, "prices_read_on": read_on,
        "phases": phases, "agents": who, "experts": {k: dict(v) for k, v in sorted(pull.items())}, "measures": measures, "lines_after_step": sizes,
        "commands": {"run": len(cmds), "failed": sum(not e["ok"] for e in cmds)},
        "missing": [x for x, no in (("tokens and cost: no session record of the lead was found for %s" % (", ".join(sorted({e["session"] for e in evs if e.get("session")})) or "an unknown session"), not who), ("cost: a model without a known price ran", bool(who) and not known), ("findings: none logged", not any(e["kind"] == "finding" for e in evs)), ("measured values: none logged", not measures)) if no] + ["not measured: " + e["why"] for e in evs if e["kind"] == "unmeasured"],
    }
    t = clean(t)
    _save(os.path.join(d, "telemetry.json"), json.dumps(t, indent=2) + "\n")
    _save(os.path.join(d, "telemetry.md"), page(t))
    b = os.path.join(HOME, "benchmark.jsonl")
    run = os.path.relpath(d, HOME)
    line = {"run": run, **{k: t[k] for k in ("skill", "version", "kind", "name", "size", "started", "finished", "seconds", "agents_started", "tokens", "cost_usd", "measures")},
            "findings": dict(collections.Counter(e["result"] for e in evs if e["kind"] == "finding")), "phases": {k: v["seconds"] for k, v in phases.items()}}
    _save(b, "".join(json.dumps(x, sort_keys=True) + "\n" for x in [*(x for x in rows(b) if x.get("run") != run), line]))
    return t


def _save(p, text):
    tmp = "%s.%d.tmp" % (p, os.getpid())
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, p)


def _time(s):
    return "%d:%02d" % (s // 60, s % 60)


def _usd(v):
    return "?" if v is None else "$%.2f" % v


def _table(head, lines):
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(str(x).replace("|", "\\|") for x in r) + " |" for r in lines), ""]


def page(t):
    o = ["# %s: %s" % (t["kind"], t["name"]), "", "%s %s, size %s, started %s%s" % (t["skill"], t["version"], t["size"], t["started"], "" if t["finished"] else ", NOT FINISHED"), "",
         "**%s minutes, %d agents besides the lead, %s tokens, %s**" % (_time(t["seconds"]), t["agents_started"], format(sum(t["tokens"].values()), ",") if t["tokens"] else "?", _usd(t["cost_usd"])), "",
         "Cost is at the public list price of %s. With a subscription you do not pay it." % t["prices_read_on"], "", *(["Route: " + ", then ".join("%s (%s)" % (s, w or "no reason given") for s, w in t["route"]), ""] if t.get("route") else []), "## Phases", ""]
    o += _table(("phase", "minutes", "work of all agents", "tokens", "cost"), [(k, _time(v["seconds"]), _time(v["agent_seconds"]), format(int(v["tokens"]), ","), _usd(v["cost_usd"]) if t["cost_usd"] is not None else "?") for k, v in t["phases"].items()])
    if t["agents"]:
        o += ["## Agents", ""] + _table(("agent", "role", "minutes", "model / tools", "model calls", "tool calls (failed)", "tokens", "cost"), [
            (a["name"], a["role"], _time(a["seconds"]), "%s / %s" % (_time(a["model_s"]), _time(a["tool_s"])), a["model_calls"], "%d (%d)" % (a["tool_calls"], a["failed_tools"]), format(sum(a["tokens"].values()), ","), "?" if a["unknown_price"] else _usd(a["cost_usd"])) for a in t["agents"]])
    if t["experts"]:
        g = lambda v, *k: sum(v.get(x, 0) for x in k)
        o += ["## What became of their findings", ""] + _table(("expert", "suggestions", "taken", "findings", "fixed", "reported", "refused", "wrong"), [
            (k, g(v, "suggestions"), g(v, "suggestions_accepted", "suggestions_adapted"), g(v, "findings"), g(v, "findings_fixed"), g(v, "findings_reported"), g(v, "findings_refused"), g(v, "findings_wrong")) for k, v in t["experts"].items()])
    if t["measures"]:
        o += ["## Measured", ""] + _table(("what", *WHEN, "unit"), [(k, *("%g" % v[w] if w in v else "-" for w in WHEN), v["unit"]) for k, v in t["measures"].items()])
    if t["lines_after_step"]:
        o += ["## Size of the change", ""] + _table(("after", "lines added", "lines removed"), [(k, v["added"], v["removed"]) for k, v in t["lines_after_step"].items()])
    o += ["Commands of the skill: %d, failed: %d" % (t["commands"]["run"], t["commands"]["failed"])] + ["Not known: " + x for x in t["missing"]]
    return "\n".join(o) + "\n"


def _few(xs):
    return ", ".join(xs[:6]) + (", and %d more" % (len(xs) - 6) if len(xs) > 6 else "")


def compare():
    """All runs of both skills, newest last."""
    rs = rows(os.path.join(HOME, "benchmark.jsonl"))
    lines = [(r["started"][:16], r["skill"].replace("ultimate-", ""), r["version"], r["name"], r["size"], _time(r["seconds"]), r["agents_started"], _usd(r["cost_usd"]),
              "%d / %d" % (r["findings"].get("fixed", 0), sum(r["findings"].values())), _few(["%s %g" % (k, v["after"]) for k, v in r["measures"].items() if "after" in v])) for r in sorted(rs, key=lambda r: r["started"])]
    return "\n".join(_table(("started", "skill", "version", "name", "size", "minutes", "agents", "cost", "findings fixed / all", "measured after"), lines)) if lines else "no finished runs yet\n"
