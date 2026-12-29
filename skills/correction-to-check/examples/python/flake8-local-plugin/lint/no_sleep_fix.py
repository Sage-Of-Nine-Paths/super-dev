import ast


class NoSleepFix:
    name = "no-sleep-fix"
    version = "0.1"

    def __init__(self, tree):
        self.tree = tree

    def run(self):
        for node in ast.walk(self.tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "sleep" and isinstance(node.func.value, ast.Name)
                    and node.func.value.id in {"time", "asyncio"}):
                yield (node.lineno, node.col_offset,
                       "LOC100 sleep() as a fix hides a race. Await the event or use app.core.wait_until(predicate, timeout).",
                       type(self))
