"""Self-test of climb.py. No network, no model. Run: python3 climbtest.py"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
tmp = os.path.realpath(tempfile.mkdtemp())
repo, home = tmp + "/home/bob/shop", tmp + "/runs"
ENV = dict(os.environ, UB_HOME=home, GIT_CONFIG_GLOBAL=os.devnull, **{"GIT_%s_%s" % (a, b): "t@t.invalid" for a in ("AUTHOR", "COMMITTER") for b in ("NAME", "EMAIL")})


def sh(c, cwd=repo):
    return subprocess.run(["sh", "-ec", c], cwd=cwd, env=ENV, check=True, capture_output=True, text=True).stdout.strip()


def ub(*a, data=None, code=0, cwd=repo, script="ub.py", **env):
    p = subprocess.run([sys.executable, os.path.join(SCRIPTS, script), *a], cwd=cwd, env=dict(ENV, **env), input=json.dumps(data) if data is not None else None, capture_output=True, text=True)
    assert p.returncode == code, (a, p.returncode, p.stdout, p.stderr)
    return p.stdout + p.stderr


def put(p, s):
    os.makedirs(os.path.dirname(os.path.join(repo, p)) or repo, exist_ok=True)
    with open(os.path.join(repo, p), "w") as f:
        f.write(s)


# climb: a better prompt wins, the same one does not, sealed cases work once, locked files stay
os.makedirs(tmp + "/c")
with open(tmp + "/c/cases.jsonl", "w") as f:
    f.writelines(json.dumps({"input": i, "expected": "even" if i % 2 == 0 else "odd"}) + "\n" for i in range(60))
with open(tmp + "/c/app.py", "w") as f:
    f.write("import json,os,sys\ni=json.load(sys.stdin)['input'];g=open(os.environ['PROMPT_FILE']).read()\nprint(json.dumps({'output':('even' if i%2==0 else 'odd') if 'good' in g else 'even','tokens':5}))\n")
for n, x in (("a", "bad"), ("b", "good")):
    with open(tmp + "/c/" + n, "w") as f:
        f.write(x)
climb = lambda *a, code=0: ub(*a, code=code, cwd=tmp + "/c", script="climb.py")
out = climb("init", "k", "--cases", "cases.jsonl", "--run", "%s %s/c/app.py" % (sys.executable, tmp), "--runs", "1", "--lock", "app.py", "--cap", "215")
assert "train 15, dev 20, sealed 25" in out, out
assert "KEEP" in climb("compare", "k", "a", "b", "--on", "dev", "--parallel", "8")
out = climb("compare", "k", "a", "a", "--on", "dev", "--parallel", "8")
assert "REJECT" in out and "F1" in out and "tokens 5 each" in out, out
climb("compare", "k", "a", "b", "--on", "train", "--parallel", "8")
assert "kept for the final test" in climb("compare", "k", "a", "b", "--on", "dev", code=0) + climb("compare", "k", "a", "b", "--on", "dev", code=4)
out = climb("compare", "k", "a", "b", "--on", "sealed", "--parallel", "8")
assert "GAIN PROVEN" in out and "used once" in climb("compare", "k", "a", "b", "--on", "sealed", code=3), out
with open(tmp + "/c/obj.jsonl", "w") as f:
    f.writelines(json.dumps({"input": {"b": True, "a": i}, "expected": {"a": i, "b": True}}) + "\n" for i in range(60))
climb("init", "o", "--cases", "obj.jsonl", "--run", "%s -c 'import json,sys;print(json.dumps(json.load(sys.stdin)[\"input\"]))'" % sys.executable, "--runs", "1")
assert "old: score 100.0%" in climb("compare", "o", "a", "b", "--on", "dev", "--parallel", "8"), "objects are compared by value"
climb("init", "r", "--cases", "cases.jsonl", "--run", "%s app.py" % sys.executable, "--runs", "1")
for _ in range(2):
    assert "absolute paths" in climb("compare", "r", "a", "b", "--on", "sealed", code=5), "a failed start does not use up the sealed cases"
with open(tmp + "/c/app.py", "a") as f:
    f.write("#\n")
assert "changed since the start" in climb("compare", "k", "a", "b", "--on", "train", code=3)
print("ok")
