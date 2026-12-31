#!/usr/bin/env python3
"""Check a PR body against the evidence-first template. Stdlib only.

Usage: python3 check_pr_body.py PR_BODY.md [--evidence-root DIR] [--max-lines 40]

Checks: known ## headings appear in template order; ## Why and ## Verification exist;
Why opens with a goal sentence (not "This PR", not a bullet); body is under the line cap;
every local path in backticks or links under evidence/ exists. Exit 0 ok, 1 problems.
"""
import argparse
import os
import re
import sys

ORDER = ["Why", "What changed", "Scope", "Tradeoffs", "Blast Radius", "Verification"]
REQUIRED = {"Why", "Verification"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("body")
    ap.add_argument("--evidence-root", default=".")
    ap.add_argument("--max-lines", type=int, default=40)
    a = ap.parse_args()

    text = open(a.body, encoding="utf-8").read()
    lines = text.rstrip("\n").split("\n")
    problems = []

    if len(lines) >= a.max_lines:
        problems.append(f"body is {len(lines)} lines; keep it under {a.max_lines} and link the rest")

    fence, inside = "", set()
    for i, l in enumerate(lines):  # a line that starts with ## inside a code block is output, not a heading
        m = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", l)
        if fence:
            inside.add(i)
            if m and m.group(1).startswith(fence) and not m.group(2).strip():
                fence = ""
        elif m:
            fence = m.group(1)
    heads = [(i, m.group(1).strip()) for i, l in enumerate(lines) if i not in inside and (m := re.match(r"^##\s+(.+?)\s*$", l))]
    names = [h for _, h in heads]
    for h in names:
        if h not in ORDER:
            problems.append(f"unknown heading '## {h}' (allowed: {', '.join(ORDER)})")
    known = [h for h in names if h in ORDER]
    if known != sorted(known, key=ORDER.index):
        problems.append(f"headings out of order: {known}; expected order {ORDER}")
    for r in REQUIRED - set(names):
        problems.append(f"missing '## {r}'")

    if "Why" in names:
        start = next(i for i, h in heads if h == "Why") + 1
        first = next((l.strip() for l in lines[start:] if l.strip()), "")
        if not first or first.startswith("##"):
            problems.append("## Why is empty; open it with the goal")
        elif re.match(r"^(this pr|this change|in this pr)\b", first, re.I):
            problems.append(f"## Why opens with '{first[:40]}'; open with the goal a user would recognize")
        elif first.startswith(("-", "*", "|", "```")):
            problems.append("## Why opens with a list/table/code; open with one goal sentence")

    paths = set(re.findall(r"`([^`\s]*evidence/[^`\s]+)`", text))
    paths |= set(re.findall(r"\]\(((?:\./)?[^)\s]*evidence/[^)\s]+)\)", text))
    for p in sorted(paths):
        if "<" in p or "..." in p:
            problems.append(f"placeholder path left in body: {p}")
            continue
        if not os.path.exists(os.path.join(a.evidence_root, p)):
            problems.append(f"linked artifact does not exist: {p}")

    if problems:
        for p in problems:
            print(f"FAIL {p}")
        return 1
    print(f"OK {len(lines)} lines, headings {names}, {len(paths)} artifacts found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
