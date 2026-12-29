#!/usr/bin/env python3
"""Fail if a *_hot.py module allocates inside a function (the tibo.dog `.hot.ts` idea)."""
import ast
import pathlib
import sys

ALLOC = (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp, ast.Lambda)
MSG = ("{path}:{line}: {kind} allocates in a hot path (runs every tick). "
       "Preallocate in __init__ and reuse it, or move this code out of *_hot.py.")


def check(path):
    tree = ast.parse(path.read_text(), filename=str(path))
    errors = []
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for node in ast.walk(fn):
                if isinstance(node, ALLOC):
                    errors.append(MSG.format(path=path, line=node.lineno, kind=type(node).__name__))
    return errors


def main(roots):
    errors = []
    for root in roots or ["."]:
        for path in sorted(pathlib.Path(root).rglob("*_hot.py")):
            errors += check(path)
    print("\n".join(errors))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
