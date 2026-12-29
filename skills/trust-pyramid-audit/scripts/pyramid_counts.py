#!/usr/bin/env python3
"""Count comment lines and custom lint rules in a repository (stdlib only).

Usage: python3 pyramid_counts.py [ROOT] [--json] [--top N]

Comment counts are exact for Python (tokenize) and a careful heuristic for
C-like languages (JS/TS/Go/Rust/Java/...). Lint-rule counts are heuristics
over config files and local rule sources; treat them as an inventory to
check, not ground truth.
"""
import io
import json
import os
import re
import sys
import tokenize
from collections import Counter

SKIP_DIRS = {".git", "node_modules", "dist", "build", "out", "vendor", "target",
             ".venv", "venv", "__pycache__", ".next", "coverage", "third_party",
             "pylib", ".tox", ".mypy_cache", ".ruff_cache", "site-packages"}
C_LIKE = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".go",
          ".rs", ".java", ".kt", ".swift", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs"}
JS_LIKE = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts"}
DIRECTIVE = re.compile(r"^\s*(?://|/\*+|#)\s*(eslint-|@ts-|prettier-ignore|biome-ignore|"
                       r"istanbul|c8 |noqa|type:|pragma|pylint:|mypy:|ruff:|fmt:|nolint|"
                       r"go:|SPDX-License|webpackChunkName|/ <reference|#region|#endregion)")
CONSTRAINT = re.compile(r"(?i)\b(do not (remove|change|touch)|don't (remove|change)|workaround|"
                        r"hack|important|must not|never|always|todo|fixme|xxx)\b")
REGEX_PREV = set("(,=:[!&|?{};+-*%<>~^") | {""}


def c_like_comments(src, js):
    """Return list of comment texts (one entry per physical comment line)."""
    out, i, n, prev = [], 0, len(src), ""
    while i < n:
        ch = src[i]
        two = src[i:i + 2]
        if two == "//":
            j = src.find("\n", i)
            j = n if j < 0 else j
            out.append(src[i:j])
            i = j
        elif two == "/*":
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.extend(src[i:j].splitlines() or [""])
            i = j
        elif ch in "'\"`":
            q, i = ch, i + 1
            while i < n and src[i] != q:
                if src[i] == "\\":
                    i += 1
                elif q != "`" and src[i] == "\n":
                    break
                i += 1
            i += 1
            prev = "a"
        elif js and ch == "/" and prev in REGEX_PREV:
            i += 1
            in_class = False
            while i < n and src[i] != "\n":
                c = src[i]
                if c == "\\":
                    i += 1
                elif c == "[":
                    in_class = True
                elif c == "]":
                    in_class = False
                elif c == "/" and not in_class:
                    break
                i += 1
            i += 1
            prev = "a"
        else:
            if not ch.isspace():
                prev = ch if ch in REGEX_PREV else "a"
            i += 1
    return out


def python_comments(src):
    out = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type == tokenize.COMMENT and not (tok.start[0] == 1 and tok.string.startswith("#!")):
                out.append(tok.string)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        out = [line for line in src.splitlines() if line.lstrip().startswith("#")]
    return out


def count_lint_rules(path, rel, text, rules):
    name = os.path.basename(path)
    ext = os.path.splitext(name)[1]
    if ext in JS_LIKE and "node_modules" not in rel:
        if re.search(r"\bcreate\s*(\(|:)\s*(function\s*)?\(?\s*context", text) and re.search(r"\bmeta\s*:", text) \
                and not re.search(r"\.(test|spec)\.", name):
            rules["eslint_local_rule_files"] += 1
    if name.startswith("eslint.config.") or name.startswith(".eslintrc"):
        rules["eslint_restriction_messages"] += len(re.findall(r"\bmessage\s*:", text))
        rules["eslint_local_plugin_rules_enabled"] += len(re.findall(r"[\"'](local|custom|internal|[\w-]+-local)/[\w-]+[\"']\s*:", text))
    if ext in {".yml", ".yaml"}:
        if re.search(r"(?m)^id:\s*\S", text) and re.search(r"(?m)^(rule|language):", text) and "rule-tests" not in rel \
                and not re.search(r"(?m)^(valid|invalid):", text):
            rules["ast_grep_rules"] += len(re.findall(r"(?m)^id:\s*\S", text))
        if re.search(r"(?m)^rules:\s*$", text) and re.search(r"(?m)^\s*-\s*id:", text):
            rules["semgrep_rules"] += len(re.findall(r"(?m)^\s*-\s*id:", text))
        if name.startswith(".golangci"):
            rules["golangci_forbidigo_patterns"] += len(re.findall(r"(?m)^\s*-\s*(p:|pattern:|\^)", text))
    if name in {"pyproject.toml", "ruff.toml", ".ruff.toml"}:
        m = re.search(r"(?ms)^\[tool\.ruff(?:\.lint)?\.flake8-tidy-imports\.banned-api\](.*?)(^\[|\Z)", text) \
            or re.search(r"(?ms)^\[(?:lint\.)?flake8-tidy-imports\.banned-api\](.*?)(^\[|\Z)", text)
        if m:
            rules["ruff_banned_apis"] += len(re.findall(r"msg", m.group(1)))
    if name in {"pyproject.toml", ".importlinter", "setup.cfg"}:
        rules["import_linter_contracts"] += len(re.findall(r"\[\[tool\.importlinter\.contracts\]\]|\[importlinter:contract:", text))
    if name.startswith(".dependency-cruiser"):
        rules["dependency_cruiser_rules"] += len(re.findall(r"\bfrom\s*:", text))
    if name in {"clippy.toml", ".clippy.toml"}:
        rules["clippy_disallowed_entries"] += len(re.findall(r"\bpath\s*=", text))
    if ext == ".py" and re.search(r"(?i)(lint|check|flake8|pylint)", rel):
        rules["python_custom_checkers"] += len(re.findall(r"class\s+\w+\((?:ast\.NodeVisitor|BaseChecker|checkers\.BaseChecker)\)", text))
    if ext == ".go" and "analysis.Analyzer{" in text:
        rules["go_analyzers"] += text.count("analysis.Analyzer{")


def scan(root):
    comments, directives, constraint = Counter(), Counter(), Counter()
    code_files, per_file, rules = Counter(), Counter(), Counter()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            path = os.path.join(dirpath, fn)
            rel = os.path.relpath(path, root)
            ext = os.path.splitext(fn)[1]
            try:
                if os.path.getsize(path) > 2_000_000:
                    continue
                with open(path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            count_lint_rules(path, rel, text, rules)
            if ext == ".py":
                found = python_comments(text)
            elif ext in C_LIKE:
                found = c_like_comments(text, ext in JS_LIKE)
            else:
                continue
            code_files[ext] += 1
            for c in found:
                if DIRECTIVE.match(c):
                    directives[ext] += 1
                else:
                    comments[ext] += 1
                    per_file[rel] += 1
                    if CONSTRAINT.search(c):
                        constraint[ext] += 1
    return comments, directives, constraint, code_files, per_file, rules


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(description="Count comment lines and custom lint rules.")
    ap.add_argument("root", nargs="?", default=".")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--top", type=int, default=10)
    opts = ap.parse_args(argv)
    root, top = opts.root, opts.top
    comments, directives, constraint, code_files, per_file, rules = scan(root)
    report = {
        "root": os.path.abspath(root),
        "code_files_by_ext": dict(code_files),
        "comment_lines_by_ext": dict(comments),
        "comment_lines_total": sum(comments.values()),
        "directive_comment_lines_total": sum(directives.values()),
        "constraint_like_comment_lines_total": sum(constraint.values()),
        "top_commented_files": per_file.most_common(top),
        "custom_lint_rules": dict(rules),
        "custom_lint_rules_total": sum(rules.values()),
    }
    if opts.json:
        print(json.dumps(report, indent=2))
        return 0
    print(f"root: {report['root']}")
    print(f"code files: {dict(code_files)}")
    print(f"comment lines (excl. tool directives): {report['comment_lines_total']}  by ext: {dict(comments)}")
    print(f"tool-directive comment lines: {report['directive_comment_lines_total']}")
    print(f"constraint-like comments (do not remove/workaround/hack/never/TODO...): {report['constraint_like_comment_lines_total']}")
    print("top commented files:")
    for rel, n in report["top_commented_files"]:
        print(f"  {n:6d}  {rel}")
    print(f"custom lint rules (heuristic) total: {report['custom_lint_rules_total']}")
    for k, v in sorted(rules.items()):
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
