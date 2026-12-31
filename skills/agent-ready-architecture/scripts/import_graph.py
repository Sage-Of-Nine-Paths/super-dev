#!/usr/bin/env python3
"""Map the real import graph between directory layers of a TS/JS or Python repo.

Usage:
  import_graph.py ROOT [--depth N] [--alias PREFIX=DIR ...] [--forbid 'A->B' ...]
                       [--externals] [--json]

Layer = first N path components under ROOT (default 2, e.g. src/renderer).
--forbid takes fnmatch patterns on layers ('src/renderer*->src/main*').
Exit 1 when a forbidden edge exists, so it doubles as a pre-tooling check.
Standard library only. Regex-based for JS/TS, ast-based for Python.
"""
import argparse
import ast
import fnmatch
import json
import os
import re
import sys
from collections import defaultdict

SKIP = {"node_modules", ".git", "dist", "build", "out", ".next", ".venv", "venv",
        "__pycache__", "target", "vendor", "coverage", ".turbo", ".tox", ".mypy_cache"}
JS_EXT = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
JS_STATIC = re.compile(
    r"""(?:^|[;\n])\s*(import|export)\s+(type\s+)?(?:[\w*{}\s,$]+?\s+from\s+)?['"]([^'"\n]+)['"]""")
JS_DYNAMIC = re.compile(r"""\b(?:require|import)\(\s*['"]([^'"\n]+)['"]\s*\)""")


def layer_of(rel, depth):
    parts = rel.replace(os.sep, "/").split("/")
    if len(parts) > depth:
        parts = parts[:depth]
    else:
        parts = parts[:-1] or parts
    return "/".join(parts) or "."


def js_imports(text):
    for m in JS_STATIC.finditer(text):
        yield m.group(3), bool(m.group(2)), text.count("\n", 0, m.start(3)) + 1
    for m in JS_DYNAMIC.finditer(text):
        yield m.group(1), False, text.count("\n", 0, m.start(1)) + 1


def resolve_js(spec, path, root, aliases):
    if spec.startswith("."):
        return os.path.relpath(os.path.normpath(os.path.join(os.path.dirname(path), spec)), root)
    for prefix, target in aliases:
        if spec.startswith(prefix):
            return os.path.normpath(os.path.join(target, spec[len(prefix):]))
    return None


def py_module_path(mod, root):
    for base in ("", "src"):
        cand = os.path.join(root, base, *mod.split("."))
        if os.path.isdir(cand) or os.path.isfile(cand + ".py"):
            return os.path.relpath(cand, root)
        head = os.path.join(root, base, mod.split(".")[0])
        if os.path.isdir(head) or os.path.isfile(head + ".py"):
            return os.path.relpath(cand, root)
    return None


def py_names(spec, target, node, root):
    """`from app import db` reaches app/db when that is a module, and app itself for any other name."""
    subs = [a.name for a in node.names if target and (os.path.isdir(os.path.join(root, target, a.name)) or os.path.isfile(os.path.join(root, target, a.name + ".py")))]
    for name in subs:
        yield spec.rstrip(".") + "." + name if spec.strip(".") else spec + name, os.path.join(target, name), node.lineno
    if len(subs) < len(node.names):
        yield spec, target, node.lineno


def py_imports(text, path, root):
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return
    pkg = os.path.relpath(os.path.dirname(path), root)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield a.name, py_module_path(a.name, root), node.lineno
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = pkg
                for _ in range(node.level - 1):
                    base = os.path.dirname(base)
                target = os.path.normpath(os.path.join(base, *(node.module or "").split(".")))
                yield from py_names("." * node.level + (node.module or ""), target, node, root)
            elif node.module:
                yield from py_names(node.module, py_module_path(node.module, root), node, root)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--depth", type=int, default=2)
    ap.add_argument("--alias", action="append", default=[])
    ap.add_argument("--forbid", action="append", default=[])
    ap.add_argument("--externals", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    root = os.path.abspath(a.root)
    aliases = [tuple(x.split("=", 1)) for x in a.alias]
    edges = defaultdict(lambda: {"count": 0, "type_only": 0, "examples": []})
    externals = defaultdict(lambda: defaultdict(int))

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP and not d.startswith(".")]
        for name in filenames:
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root)
            src = layer_of(rel, a.depth)
            if name.endswith(JS_EXT) and not name.endswith(".d.ts"):
                text = open(path, encoding="utf-8", errors="replace").read()
                found = ((s, resolve_js(s, path, root, aliases), t, ln) for s, t, ln in js_imports(text))
            elif name.endswith(".py"):
                text = open(path, encoding="utf-8", errors="replace").read()
                found = ((s, tgt, False, ln) for s, tgt, ln in py_imports(text, path, root))
            else:
                continue
            for spec, target, type_only, line in found:
                if target is None or target.startswith(".."):
                    if a.externals and not spec.startswith("."):
                        pkg = spec.split("/")[0] if not spec.startswith("@") else "/".join(spec.split("/")[:2])
                        externals[src][pkg.split(".")[0]] += 1
                    continue
                target = target.replace(os.sep, "/")
                is_dir = os.path.isdir(os.path.join(root, target))
                dst = layer_of(target + "/_" if is_dir else target, a.depth)
                if dst == src:
                    continue
                e = edges[(src, dst)]
                e["count"] += 1
                e["type_only"] += int(type_only)
                if len(e["examples"]) < 3:
                    e["examples"].append(f"{rel}:{line} -> {spec}")

    violations = []
    for rule in a.forbid:
        lhs, rhs = [s.strip() for s in rule.split("->", 1)]
        for (s, d), e in edges.items():
            if fnmatch.fnmatch(s, lhs) and fnmatch.fnmatch(d, rhs):
                violations.append({"rule": rule, "from": s, "to": d, **e})
    cycles = sorted({tuple(sorted(k)) for k in edges if (k[1], k[0]) in edges})

    if a.json:
        print(json.dumps({
            "edges": [{"from": s, "to": d, **e} for (s, d), e in sorted(edges.items())],
            "cycles": cycles, "violations": violations,
            "externals": {k: dict(v) for k, v in externals.items()}}, indent=2))
    else:
        print(f"# layer edges under {root} (depth {a.depth})")
        for (s, d), e in sorted(edges.items(), key=lambda kv: -kv[1]["count"]):
            print(f"{s} -> {d}: {e['count']} imports ({e['type_only']} type-only)  e.g. {e['examples'][0]}")
        print(f"\n# two-way layer pairs (cycles): {len(cycles)}")
        for c in cycles:
            print(f"{c[0]} <-> {c[1]}")
        if a.externals:
            print("\n# external packages per layer")
            for layer, pk in sorted(externals.items()):
                top = sorted(pk.items(), key=lambda kv: -kv[1])[:8]
                print(f"{layer}: " + ", ".join(f"{p}({n})" for p, n in top))
        print(f"\n# forbidden-edge violations: {len(violations)}")
        for v in violations:
            print(f"[{v['rule']}] {v['from']} -> {v['to']}: {v['count']}")
            for ex in v["examples"]:
                print(f"    {ex}")
    sys.exit(1 if violations else 0)


if __name__ == "__main__":
    main()
