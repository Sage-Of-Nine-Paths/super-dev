#!/usr/bin/env python3
"""Checks `ut target` in a throwaway folder, without a network. Run: python3 tests/targettest.py"""
import json, os, subprocess, sys, tempfile, time

os.environ.setdefault("UT_TELEMETRY", "off")

HERE = os.path.dirname(os.path.abspath(__file__))
UT = os.path.join(HERE, "..", "scripts", "ut.py")
sys.path.insert(0, os.path.dirname(UT))
sys.dont_write_bytecode = True
import target as t  # noqa: E402

verdict = lambda *a: t.judge(*a, "ms")[0]
assert [verdict(x, 100, "lower") for x in (80, 100, 120, 121)] == ["beats", "meets", "close", "behind"]
assert [verdict(x, 90, "higher") for x in (113, 90, 80, 50)] == ["beats", "meets", "close", "behind"]
assert verdict(0, 0, "lower") == "meets" and verdict(1, 0, "lower") == "behind" and verdict(0, 5, "higher") == "behind"
assert t.judge(3900, 1300, "lower", "ms")[1] == "2,600 ms over the target of 1,300 ms, 3.0 times as much"

SOURCE = {"title": "Vitals", "url": "https://example.com/vitals", "publisher": "Example", "date": "2025-05", "quote": "good is 2.5 seconds or less"}
GOOD = {"metric": "home.lcp", "name": "Main picture", "why": "The page looks empty.", "target": 2500, "unit": "ms", "kind": "published", "ours_from": "lab",
        "theirs_from": "lab", "source": SOURCE, "how_alike": "same tool", "differences": "any site", "idea": "load it first", "effort": "quick"}
NUMS = {"home.lcp": {"unit": "ms", "better": "lower"}}
assert t.problem(GOOD, NUMS) is None and "must be a number" in t.problem(dict(GOOD, target=-1), NUMS), "below a negative target every number would beat it"
YEAR, MONTH = time.localtime()[:2]
assert t.months_old("%d-%02d" % (YEAR - 1, MONTH)) == 12 and "not in the future" in t.bad_source(dict(GOOD, source=dict(SOURCE, date="%d-12" % (YEAR + 1))))
assert t.problem(dict(GOOD, source=dict(SOURCE, date="undated")), NUMS) is None, "a page without a date must not make the expert guess one"

with tempfile.TemporaryDirectory() as repo:
    repo = os.path.realpath(repo)
    env = {k: v for k, v in os.environ.items() if k not in ("UT_RUN", "UT_LOCKED")}
    env.update(UT_ROOT=repo, PYTHONDONTWRITEBYTECODE="1")

    def ut(*a, data=None, code=0):
        p = subprocess.run([sys.executable, UT, *a], capture_output=True, text=True, cwd=repo, env=env, input=None if data is None else json.dumps(data))
        assert p.returncode == code, (a, p.returncode, p.stdout, p.stderr)
        return p.stdout + p.stderr

    def refused(want, **change):
        row = {k: v for k, v in dict(GOOD, **change).items() if v is not None}
        said = ut("target", data=row, code=1)
        assert "REFUSED" in said and want in said, (want, said)

    def start():
        ut("init", "--feature", "shop")
        ut("plan", data=[{"id": i, "name": i, "area": "speed", "layer": "review", "priority": "P1"} for i in ("speed-review", "product-review")])

    def measure(name, value, unit="ms", *more):
        """Written to the file, so a busy machine cannot mark it."""
        with open(os.path.join(run(), "metrics.jsonl"), "a") as f:
            f.write(json.dumps(dict({"name": name, "value": value, "unit": unit, "better": "lower", "side": "now"}, **dict(more))) + "\n")

    run = lambda: os.path.join(repo, ".ultimate-testing", "runs", open(os.path.join(repo, ".ultimate-testing", "current")).read().strip())
    saved = lambda: json.load(open(os.path.join(run(), "targets.json")))

    # order: nothing before the others finish
    start()
    measure("home.lcp", 3900)
    assert "speed-review" in ut("target", "--ready", code=2)
    ut("step", "speed-review", "running")
    ut("step", "product-review", "running")
    late = ut("target", data=GOOD, code=2)
    assert "speed-review" in late and "product-review" not in late, late
    ut("step", "speed-review", "pass")
    measure("total.call_time", 1)
    assert "home.lcp" in ut("target", "--ready") and "call_time" not in ut("target", "--ready")

    # refusals
    refused("never measured", metric="made.up")
    refused("do not feel", metric="total.call_time")
    refused("the unit is s", unit="s", target=2.5)
    refused("the source needs", source=None)
    refused("ideas, never targets", source=dict(SOURCE, url="https://www.reddit.com/r/webdev/1"))
    refused("does not show the figure", source=dict(SOURCE, quote="our pages are very fast"))
    refused("does not show the figure", target=1500)
    refused("under 15 words", source=dict(SOURCE, quote="2.5 " + "word " * 15))
    refused("not in the future", source=dict(SOURCE, date="2999-01"))
    refused("differences", differences=None)
    refused("network_ms", ours_from="local", theirs_from="field")
    refused("needs `reason`", kind="reasoned", source=None)
    measure("busy.lcp", 5000, "ms", ("busy", True))
    refused("busy", metric="busy.lcp")
    assert not os.path.exists(os.path.join(run(), "targets.json")) or saved() == []

    # a slow number is behind, a good one holds, and the laptop limit is said
    assert "behind" in ut("target", data=GOOD)
    measure("list.p95", 300)
    said = ut("target", data=dict(GOOD, metric="list.p95", target=800, ours_from="local", theirs_from="field", network_ms=400, source=dict(SOURCE, quote="0.8 seconds or less")))
    row = saved()[1]
    assert (row["goal"], row["ours"], row["verdict"], row["real_users"]) == (400, 300, "beats", False) and "Not proven for real users" in said, row
    assert "0 of 0 checked" in said and "2 wait" in said
    ut("target", "--check", "T1", "yes", code=2)
    ut("target", "--check", "T1", "yes", "--why", "opened the page")
    assert "1 of 2 checked targets hold" in ut("target", "--check", "T2", "yes", "--why", "opened the page")
    ut("target", data=GOOD)
    assert "check" not in next(x for x in saved() if x["id"] == "T1"), "a changed target needs a new check"
    ut("target", "--check", "T1", "yes", "--why", "again")

    # the limit, and a number that improves later
    for i in range(4):
        measure("page%d.page_size" % i, 100, "KB")
        ut("target", data=dict(GOOD, metric="page%d.page_size" % i, unit="KB", target=200, source=dict(SOURCE, quote="200 KB")))
    measure("page9.page_size", 100, "KB")
    refused("6 targets is the most", metric="page9.page_size", unit="KB", target=200, source=dict(SOURCE, quote="200 KB"))
    for i in range(3, 7):
        ut("target", "--check", "T%d" % i, "yes", "--why", "read it")
    assert "very good" not in ut("target", "--show")
    with open(os.path.join(run(), "metrics.jsonl"), "a") as f:
        for _ in range(3):
            f.write(json.dumps({"name": "home.lcp", "value": 2000, "unit": "ms", "better": "lower", "side": "now"}) + "\n")
    assert "6 of 6 checked targets hold. A very good result. Some hold on this computer only" in ut("target", "--show")
    sys.argv, os.environ["UT_ROOT"] = ["x"], repo
    assert "| Main picture | 2,000 ms | 2,500 ms | beats" in "\n".join(t.report(run()))

    # the next run takes a target again. An old one needs a new check
    start()
    ut("step", "speed-review", "pass")
    measure("home.lcp", 2600)
    assert "home.lcp" in ut("target", "--known")
    assert "checked: accepted on" in ut("target", "--reuse", "home.lcp")
    path = os.path.join(repo, ".ultimate-testing", "targets.json")
    known = json.load(open(path))
    known["home.lcp"]["saved"] = time.time() - 200 * 86400
    json.dump(known, open(path, "w"))
    assert "OLD" in ut("target", "--known")
    assert "not checked yet" in ut("target", "--reuse", "home.lcp")
    ut("target", "--check", "T1", "no", "--why", "the page changed")
    assert "home.lcp" not in ut("target", "--known")
print("ok")
