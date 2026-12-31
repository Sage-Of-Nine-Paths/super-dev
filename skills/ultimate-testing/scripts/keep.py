"""Browser tests that stay in the user's project, as normal Playwright files, and their repair when the page changes.
A script proves each test before it goes in: it must pass three times, and it must fail when the server call behind it fails. See references/keep.md."""
import argparse, collections, contextlib, difflib, hashlib, io, json, os, re, shutil, subprocess, zipfile
from urllib.parse import urlsplit

import ut as u

ACT = "click|dblclick|tap|hover|focus|blur|press|scrollIntoViewIfNeeded|fill|type|pressSequentially|selectOption|setInputFiles|check|uncheck|setChecked|dragTo|clear"
DATA = {"fill", "type", "pressSequentially", "selectOption", "setInputFiles", "check", "uncheck", "setChecked", "clear"}  # what the user enters. A repair must enter the same
LOCATE = {"getByRole", "getByText", "getByLabel", "getByPlaceholder", "getByAltText", "getByTitle", "getByTestId", "locator", "frameLocator", "contentFrame", "filter", "and", "within"}
PLACE = re.compile(r"^(?:(?:const|let|var|public|private|protected|readonly|static)\s+)*(?:this\.)?([\w$]+)\s*(?::\s*[\w.]+\s*)?=(?![=>])\s*(.+?)\s*;?$", re.S)
OPENS = re.compile(r"(?:^|\s)(?:(?:async|get|static|public|private|function)\s+)*([\w$]+)\s*(?:=\s*(?:async\s*)?)?\([^{]*\{$", re.S)
STEP = re.compile(r"^await test\.step\(\s*(['\"`])_*\1\s*,\s*async\s*\(\s*\)\s*=>\s*\{$", re.S)
CLOSE = re.compile(r"^[})\];,\s]*$")
CHEAT = {r"\.(skip|only|fixme|fail|slow)\b": "a test is skipped, or expected to fail", r"\.catch\s*\(|\btry\b|\.allSettled\b": "an error is swallowed", r"\bif\s*\(|\?\?|&&|\|\||\s\?\s": "a step runs only sometimes",
         r"\b(force|trial|noWaitAfter)\b['\"]?\s*:|dispatchEvent|\.evaluate\w*\s*\(|addInitScript|setContent|addStyleTag|addScriptTag": "it goes around what a user can do", r"\.route\w*\s*\(|\.fulfill\s*\(|\.abort\s*\(": "a server answer is faked",
         r"\.(first|last|nth)\s*\(|\.or\s*\(|\bnth=|:nth-match|:first\b|\)\[\d+\]|//[^'\"]*\[\d+\]|\]\s*\(": "it takes any of several controls. Name the right one", r"waitForTimeout|setTimeout|\btimeout\b['\"]?\s*:|networkidle": "it only waits longer", r"\breturn\s*;?$|process\.exit|\bthrow\b": "the test may end early",
         r"\.(soft|poll|toPass)\b": "a check becomes softer"}
INSIDE = re.compile(r"['\"](force|trial|noWaitAfter|timeout)['\"]\s*:|nth=|:nth-match|:first\b|\)\[\d+\]|//[^'\"]*\[\d+\]")  # these also hide in strings


def cheats(line):
    """What a line does to get past a problem. A word that only stands in a text, such as a button named "Skip", does not count."""
    seen = line.mask + "\n" + "\n".join(m.group() for m in INSIDE.finditer(line.text))
    return [why for rx, why in CHEAT.items() if re.search(rx, seen, re.M)]


SECRET = re.compile(r"passw|passcode|secret|token|api.?key|\bpin\b|\botp\b", re.I)
CONFIGS = ["playwright.config." + x for x in ("ts", "js", "mts", "mjs", "cts", "cjs")]
SPEC = re.compile(r"\.(spec|test)\.[cm]?[jt]sx?$")


# ---------- reading a test file

def bare(text):
    """The code without comments, and a twin of the same length in which the inside of each string is blank."""
    out, mask, i, n, last = [], [], 0, len(text), ""
    deep = []  # open ${ in templates: how many { are open in each
    def put(s, hide=False):
        out.append(s)
        mask.append(re.sub(r"[^\n]", "_", s) if hide else s)
    def template(i):
        while i < n:
            if text[i] == "\\":
                put(text[i:i + 2], True)
                i += 2
            elif text[i] == "`":
                put("`")
                return i + 1
            elif text.startswith("${", i):
                put("${", True)
                deep.append(0)
                return i + 2
            else:
                put(text[i], True)
                i += 1
        return i
    while i < n:
        c = text[i]
        if text.startswith("//", i):
            i = text.find("\n", i) if "\n" in text[i:] else n
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            put(" " + "\n" * text.count("\n", i, j))
            i = j
            continue
        if c in "'\"" or c == "/" and (not last or last in "(,=:[!&|?{};+" or re.search(r"\breturn\s*$", "".join(out[-12:]))):
            j, box = i + 1, False
            while j < n and text[j] != "\n" and (text[j] != c or box):
                box = c == "/" and (text[j] == "[" or box and text[j] != "]")
                j += 2 if text[j] == "\\" else 1
            put(c)
            put(text[i + 1:j], True)
            put(text[j:j + 1])
            i, last = j + 1, c
            continue
        if c == "`":
            put(c)
            i, last = template(i + 1), "`"
            continue
        if deep and c == "}" and deep[-1] == 0:
            deep.pop()
            put(c, True)
            i, last = template(i + 1), "`"
            continue
        if deep and c in "{}":
            deep[-1] += 1 if c == "{" else -1
        put(c)
        last = c if not c.isspace() else last
        i += 1
    return "".join(out), "".join(mask)


Line = collections.namedtuple("Line", "text mask at")  # one statement, on one line, and where it begins in the file


def statements(source):
    """The file as a list of statements. A line that opens a block, and one that closes it, count as their own."""
    code, mask = bare(source)
    out, start, depth, i = [], 0, 0, 0
    def cut(end):
        nonlocal start
        a, m = code[start:end], mask[start:end]
        if a.strip():
            lead = len(a) - len(a.lstrip())
            at = source_line(start + lead)
            keep = [j for j in range(len(a)) if not (m[j].isspace() and (j == 0 or m[j - 1].isspace()))]
            text, hid = ("".join(" " if s[j].isspace() and m[j].isspace() else s[j] for j in keep).strip() for s in (a, m))
            text = re.sub(r"\s+(?=\.\w)", "", text) if hid == text else text
            out.append(Line(text, hid, at))
        start = end
    def source_line(pos):
        return code.count("\n", 0, pos) + 1
    while i < len(mask):
        c = mask[i]
        if c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        elif c == "{":
            before = mask[start:i].rstrip()
            if before.endswith("=>") or before.endswith(")") or re.search(r"\b(else|try|finally|do|class\s[\w\s.<>]+)$", before) or not before:
                cut(i + 1)
                depth = 0
            else:
                depth += 1
        elif c == "}":
            if depth > 0:
                depth -= 1
            else:
                cut(i)
                j = re.compile(r"[})\];,\s]*").match(mask, i).end()  # "});" and the like
                j = i + len(mask[i:j].split("\n")[0])
                i = j
                cut(i)
                depth = 0
                continue
        elif c == ";" and depth <= 0:
            cut(i + 1)
            depth = 0
        elif c == "\n" and depth <= 0:
            rest = mask[i:].lstrip()
            if not re.match(r"[.?:=&|+*,)\]]", rest) and not re.search(r"[=.,(&|+?:]\s*$", mask[start:i]):  # the statement goes on in the next line
                cut(i + 1)
                depth = 0
        i += 1
    cut(len(code))
    return out


def plain(line):
    """The same statement with one style of quotes."""
    t, m, i = list(line.text), line.mask, 0
    while i < len(m):
        if m[i] in "'`":
            j = m.find(m[i], i + 1)
            if j < 0:
                break
            if not re.search(r'["\\\n]|\$\{', line.text[i + 1:j]):
                t[i] = t[j] = '"'
            i = j
        i += 1
    return "".join(t).rstrip("; ")


def names_in(line):
    """Variables and members that a statement uses, without the words inside strings and the keys of objects."""
    return {m.group(1) for m in re.finditer(r"(?<![\w$])([A-Za-z_$][\w$]*)", line.mask) if not (re.match(r"\s*:", line.mask[m.end():]) and re.search(r"[{,]\s*$", line.mask[:m.start()]))} \
        - {"expect", "await", "page", "this", "async", "const", "let", "var", "new", "return", "true", "false", "null", "undefined", "test"} - LOCATE


def is_check(line):
    return bool(re.search(r"(?<![\w$.])expect(\.\w+)?\s*\(|\bassert\b|\bwaitFor(URL|Response|Request|Event|Function|Selector|LoadState)?\s*\(", line.mask))


def blocks(lines):
    """For each statement, the blocks around it. Steps do not count, since they only give a name to a part."""
    out, stack = [], []
    for l in lines:
        if CLOSE.match(l.mask):
            for _ in range(l.mask.count("}")):
                stack and stack.pop()
            out.append(tuple(x for x in stack if x))
            continue
        out.append(tuple(x for x in stack if x))
        if l.mask.endswith("{"):
            stack.append(None if STEP.match(l.mask) else l.text)
    return out


def made_by(lines):
    """{name: names it is made from}, for variables, members and functions."""
    out = {}
    for l, around in zip(lines, blocks(lines)):
        m = PLACE.match(l.mask)
        if m:
            out.setdefault(m.group(1), set()).update(names_in(l) - {m.group(1)})
        for head in around:
            f = OPENS.search(statements(head)[0].mask if statements(head) else head)
            if f and f.group(1) not in ("test", "describe", "step", "constructor", "beforeEach", "afterEach"):
                out.setdefault(f.group(1), set()).update(names_in(l))
        d = re.match(r"^(?:const|let|var)\s*[{\[]([^=]*)[}\]]\s*=", l.mask)
        for n in re.findall(r"[\w$]+", d.group(1)) if d else []:
            out.setdefault(n, set()).update(names_in(l) - {n})
    return out


def behind(lines, start=None):
    """All names that the checks rest on, also through other variables."""
    made, todo = made_by(lines), set(start or ()) | set().union(*(names_in(l) for l in lines if is_check(l)))
    done = set()
    while todo:
        n = todo.pop()
        done.add(n)
        todo |= made.get(n, set()) - done
    return done


def top_level(mask, sign):
    depth = 0
    for i, c in enumerate(mask):
        depth += (c in "([{") - (c in ")]}")
        if c == sign and depth == 0:
            return i
    return -1


def chain(mask):
    """Is this only a way to find something: page.getByRole(...).filter(...) or a name such as shop.pay?"""
    return bool(re.match(r"^[A-Za-z_$][\w$]*([.\s(]|$)", mask)) and top_level(mask, ",") < 0 and not re.search(r"\bawait\b|=>|\bnew\b|\+\+|--|(?<![=!<>])=(?!=)|\]\s*\(", mask) and set(re.findall(r"([\w$]+)\s*\(", mask)) <= LOCATE


def act(line):
    """(verb, what is entered) of a step that does one thing, or None."""
    m = re.match(r"^await\s+(.+)$", line.mask.rstrip("; "), re.S)
    if not m or is_check(line) or not m.group(1).endswith(")"):
        return None
    body, text = m.group(1), plain(line)[m.start(1):]
    v = [x for x in re.finditer(r"\.(%s)\s*\(" % ACT, body)]
    if not v or top_level(body, ",") >= 0:
        return None
    v = v[-1]
    if not chain(body[:v.start()]) or top_level(body[v.end():-1], ")") >= 0:
        return None
    verb, inner, said = v.group(1), body[v.end():-1], text[v.end():-1]
    if "=>" in inner or "await" in inner or re.search(r"[\w$]\s*\(", inner):
        return None
    if body[:v.start()] == "page":  # the old style: page.fill("#name", "Ann")
        i = top_level(inner, ",")
        said = said[i + 1:] if i >= 0 else ""
    return {"tap": "click"}.get(verb, verb), re.sub(r"\s+", " ", said).strip()


def place(line, around=()):
    """(name) of a statement that only says where a control is, or None."""
    m = PLACE.match(line.mask)
    if m and m.group(2) and chain(m.group(2)) and re.search(r"\.(getBy\w+|locator|frameLocator|filter)\s*\(", m.group(2)):
        return m.group(1)
    r = re.match(r"^return\s+(.+?);?$", line.mask, re.S)
    f = around and OPENS.search(statements(around[-1])[0].mask)
    return f.group(1) if r and f and chain(r.group(1)) else None


def new_check(line):
    """An added check that only looks."""
    m = re.match(r"^await\s+expect\((.*)\)(\.not)?\.to\w+\(([^()]*)\);?$", line.mask, re.S)
    return bool(m) and (chain(m.group(1)) or m.group(1) == "page")


def judge(old, new, others=()):
    """What a repair changed: (refused, needs the user's word, moved, added). Only a few forms are harmless. All else needs the user's word.
    `others`: the text of the other test files, whose checks may use a member of this one."""
    a, b = statements(old), statements(new)
    in_a, in_b = blocks(a), blocks(b)
    checked = behind(a) | behind(b)
    for t in others:
        lines = statements(t)
        used, code = behind(lines), " ".join(l.mask for l in lines if not act(l))
        members = set(re.findall(r"\.([\w$]+)|([\w$]+)\s*\(", code))
        members = {x or y for x, y in members}
        checked |= behind(a, used & members) | behind(b, used & members)
    bad, ask, moved, added = [], [], [], []
    defined = collections.Counter(n for l, r in zip(a, in_a) for n in [place(l, r) or (PLACE.match(l.mask) or [None, None])[1]] if n)
    say = lambda l, what: "line %d, %s: %s" % (l.at, what, l.text[:160])

    def kind(l, around):
        if is_check(l):
            return "check"
        if act(l):
            return "act"
        n = place(l, around)
        if n:
            return "check" if n in checked else "place"
        return "frame" if STEP.match(l.mask) or CLOSE.match(l.mask) else "other"

    def where(l):
        return re.split(r"\.(?:%s)\s*\(" % ACT, plain(l))[0]

    def slyly(l, partner=None):
        for w in cheats(l):
            if not partner or w not in cheats(partner):
                bad.append("line %d: %s: %s" % (l.at, w, l.text[:160]))

    for how, i, j, x, y in difflib.SequenceMatcher(None, list(map(plain, a)), list(map(plain, b)), autojunk=False).get_opcodes():
        if how == "equal":
            for p, q, l in zip(in_a[i:j], in_b[x:y], b[x:y]):
                if p != q and not CLOSE.match(l.mask):
                    ask.append(say(l, "it now stands in another block"))
            continue
        lost, more = ([(l, kind(l, r)) for l, r in zip(s, t)] for s, t in ((a[i:j], in_a[i:j]), (b[x:y], in_b[x:y])))
        of = lambda side, what: [l for l, w in side if w == what]
        ask += [say(l, "what the test expects was changed or taken out") for l in of(lost, "check")]
        ask += [say(l, "more than a way to find something was changed") for l in of(lost, "other")]
        for l in of(more, "other"):
            slyly(l, next(iter(of(lost, "other")), None))
            ask.append(say(l, "new code that is not a plain step or check"))
        for l in of(more, "check"):
            slyly(l, next(iter(of(lost, "check")), None))
            if new_check(l) and not of(lost, "check"):
                added.append(("NEW CHECK", l))
            else:
                ask.append(say(l, "a check, or something that a check rests on, is new"))
        came, last = of(more, "act"), 0
        for l in came:
            slyly(l, max(of(lost, "act"), key=lambda o: difflib.SequenceMatcher(None, where(o), where(l)).ratio(), default=None))
        for l in of(lost, "act"):
            same = next((c for c in came if act(c) == act(l) and c.at > last), None)  # in the same order as before
            if same:
                came.remove(same)
                last = same.at
                moved.append((l, same))
            else:
                ask.append(say(l, "a step was taken out, or does something else now"))
        for l in came:
            if act(l)[0] in DATA or act(l)[1] and act(l)[0] != "press":
                ask.append(say(l, "new data is entered, or a step has new options"))
            else:
                added.append(("NEW STEP, which a user must now do too", l))
        came = of(more, "place")
        for l in of(lost, "place"):
            name = PLACE.match(l.mask) and PLACE.match(l.mask)[1]
            same = next((c for c in came if (PLACE.match(c.mask) and PLACE.match(c.mask)[1]) == name), None)
            if same:
                came.remove(same)
                moved.append((l, same))
                slyly(same, l)
            else:
                ask.append(say(l, "a control is no longer found at all"))
        for l in came:
            slyly(l)
            if (PLACE.match(l.mask) or [None, "return"])[1] in defined or not PLACE.match(l.mask):
                ask.append(say(l, "a name gets a second meaning"))
            else:
                added.append(("NEW NAME", l))
    return list(dict.fromkeys(bad)), list(dict.fromkeys(ask)), moved, added


# ---------- writing a test from a flow

def js(text):
    parts = str(text).split("{unique}")
    return " + unique + ".join(json.dumps(p, ensure_ascii=False) for p in parts if p or len(parts) == 1) if len(parts) > 1 and all(parts) else \
        "`%s`" % re.sub(r"([`\\]|\$\{)", r"\\\1", str(text)).replace("{unique}", "${unique}") if len(parts) > 1 else json.dumps(str(text), ensure_ascii=False)


def typed(v):
    if not isinstance(v, str):
        return json.dumps(v)
    m = re.fullmatch(r"\$([A-Z][A-Z0-9_]{2,})", v)
    return "process.env.%s!" % m.group(1) if m else js(v)


def finds(t, weak):
    if isinstance(t, str) or t.get("css"):
        css = t if isinstance(t, str) else t["css"]
        weak.append(css)
        return "page.locator(%s)" % js(css)
    if t.get("role"):
        more = ["name: " + js(t["name"])] * ("name" in t) + ["exact: true"] * bool(t.get("exact"))
        return "page.getByRole(%s%s)" % (js(t["role"]), ", { %s }" % ", ".join(more) if more else "")
    for k, f in (("label", "getByLabel"), ("testid", "getByTestId"), ("text", "getByText")):
        if t.get(k):
            return "page.%s(%s)" % (f, js(t[k]))
    u.die("cannot tell what to find: %s" % json.dumps(t))


def write_test(flow, name, ts=True):
    """A flow file as a Playwright test. Refuses what would make a poor test."""
    weak, body, steps = [], [], flow.get("steps") or []
    if not any("expect" in s for s in steps):
        u.die("the flow has no `expect` step, so the test would prove nothing. Add what the user must see at the end")
    if "expect" not in steps[-1]:
        u.die("the last step is not an `expect`, so nobody checks what it did")
    for i, s in enumerate(steps):
        t = next((s[k] for k in ("click", "fill", "hover", "select", "upload", "expect") if k in s), None)
        if "wait" in s:
            u.die("step %d waits for a fixed time, which makes a test fail now and then. Use `expect` for what must appear" % (i + 1))
        if "slow" in s or "lose" in s:
            u.die("step %d changes the network line. Leave that to `ut network`" % (i + 1))
        if "fill" in s and SECRET.search(json.dumps(t)) and not re.fullmatch(r"\$[A-Z][A-Z0-9_]{2,}", str(s.get("value"))):
            u.die("step %d types a password or key. It must not go into a file that is shared: use \"value\": \"$E2E_PASSWORD\" and set that in the environment" % (i + 1))
        if "goto" in s:
            to = urlsplit(s["goto"])
            line = "await page.goto(%s);" % js((to.path or "/") + ("?" + to.query if to.query else "") + ("#" + to.fragment if to.fragment else ""))
        elif "mock" in s:
            wait = "await new Promise((ok) => setTimeout(ok, %d)); " % s["delay"] if s.get("delay") else ""
            answer = "route.fulfill({ status: %d, json: %s })" % (s.get("status") or 200, json.dumps(s.get("json", {}), ensure_ascii=False)) if s.get("status") or "json" in s else "route.continue()"
            line = "await page.unroute(%s);" % js(s["mock"]) if s.get("off") else "await page.route(%s, async (route) => { %sawait %s; });" % (js(s["mock"]), wait, answer)
        elif "offline" in s:
            line = "await page.context().setOffline(%s);" % str(bool(s["offline"])).lower()
        elif "press" in s:
            line = "await page.keyboard.press(%s);" % js(s["press"])
        elif "upload" in s:
            line = "await %s.setInputFiles(%s);" % (finds(t, weak), js(s["file"]))
        elif "expect" in s:
            line = "await expect(%s).%s();" % (finds(t, weak), "toBeHidden" if s.get("gone") else "toBeVisible")
        elif t is not None:
            line = "await %s.%s;" % (finds(t, weak), "click()" if "click" in s else "hover()" if "hover" in s else "%s(%s)" % ("fill" if "fill" in s else "selectOption", typed(s["value"])))
        else:
            u.die("unknown step " + json.dumps(s))
        if s.get("answer") not in (None, False):  # Playwright presses Cancel when nobody answers a pop-up
            body.append("  page.once('dialog', (d) => d.accept(%s));" % ("" if s["answer"] is True else typed(str(s["answer"]))))
        body += ["  await test.step(%s, async () => {" % js(s["name"]), "    " + line, "  });"] if s.get("name") else ["  " + line]
    to = urlsplit(flow["url"])
    start = (to.path or "/") + ("?" + to.query if to.query else "")
    text = "\n".join(["import { test, expect } from '@playwright/test';", "", "test(%s, async ({ page }) => {" % js(name)]
                     + (["  const unique = Date.now().toString(36); // new in each run"] if "{unique}" in json.dumps(steps) else []) + ["  await page.goto(%s);" % js(start)] + body + ["});", ""])
    return text if ts else re.sub(r"(process\.env\.\w+)!", r"\1", text), weak


SETTINGS = """import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: './%s',
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  use: { baseURL: process.env.BASE_URL || '%s', trace: 'on-first-retry' },%s
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
});
"""


# ---------- running

def at_home(a):
    """The folder that holds the Playwright settings, and those settings or None."""
    if a.cwd:
        d = os.path.realpath(a.cwd)
    else:
        names = u.git("ls-files", "-co", "--exclude-standard", "-z", cwd=u.ROOT).decode(errors="replace").split("\0") if u.IS_GIT else os.listdir(u.ROOT)
        have = sorted({os.path.dirname(f) for f in names if os.path.basename(f) in CONFIGS})
        if len(have) > 1:
            u.die("Playwright settings in several folders: %s. Name one with --cwd" % ", ".join(h or "." for h in have))
        d = os.path.join(u.ROOT, have[0]) if have else u.ROOT
    if not (d + os.sep).startswith(u.ROOT + os.sep):
        u.die("--cwd must be inside the repo")
    return d, next((os.path.join(d, c) for c in CONFIGS if os.path.isfile(os.path.join(d, c))), None)


def near(url):
    import recall
    if url and not re.fullmatch(recall.LOCAL, urlsplit(url).hostname or "") and urlsplit(url).hostname != "::1":
        u.die("--url must be on this computer, such as http://localhost:3000")
    return url


installed = {}  # once we know that only the user's own Chrome is here, later runs go straight to it


def play_once(d, name, **job):
    """One Playwright run: {"seen": calls, "tests": {title: [result]}, "text": why nothing ran}."""
    out = os.path.join(d, "raw", "keep-" + name)
    shutil.rmtree(out, ignore_errors=True)
    try:
        p = u.run_group(["node", os.path.join(u.HERE, "keep.mjs")], cwd=job["cwd"], env=u.base_env(d), text=True, errors="replace", stdin=subprocess.PIPE, timeout=900, data=json.dumps(dict(job, out=out, **installed)))
    except subprocess.TimeoutExpired:
        print("COULD NOT RUN: the tests did not end in 15 minutes. Name fewer files")
        raise SystemExit(3)
    if p.returncode == 4:
        print(p.stderr.strip())
        print("Ask the user first. Then, in %s: npm install -D @playwright/test && npx playwright install chromium (about 300 MB)" % os.path.relpath(job["cwd"], u.ROOT))
        raise SystemExit(4)
    if p.returncode:
        u.die("the run broke: " + p.stderr.strip()[-600:])
    r = json.loads(p.stdout)
    installed.update({"channel": r["channel"]} if r.get("channel") else {})
    rep, tests = u.rjson(os.path.join(out, "report.json"), {}), {}
    def walk(s, path):
        for spec in s.get("specs", []):
            for t in spec["tests"]:
                tests.setdefault((spec["file"], " > ".join(path + [spec["title"]])), []).extend(dict(x, project=t["projectName"], ok=x["status"] == t["expectedStatus"] != "skipped") for x in t["results"])
        for c in s.get("suites", []):
            walk(c, path + ([c["title"]] if c.get("title") else []))
    for s in rep.get("suites", []):
        walk(s, [])
    for x in (x for v in tests.values() for x in v if not x["ok"] and x["status"] != "skipped"):
        x["facts"] = facts(x)
    shutil.rmtree(out, ignore_errors=True)  # traces hold what was typed, also passwords
    wrong = "\n".join(re.sub(r"\x1b\[[\d;]*m", "", e.get("message", "")) for e in rep.get("errors", []))
    return dict(r, tests=tests, text=(wrong or r["text"]).strip(), config=rep.get("config", {}))


def play(d, name, **job):
    """One run. A browser that crashed says nothing about the test, so then it runs once more."""
    for _ in range(2):
        r = play_once(d, name, **job)
        crash = next((x["facts"]["msg"].split("\n")[0] for v in r["tests"].values() for x in v if "facts" in x and re.search(r"browserType\.launch|Target crashed|Page crashed|[Bb]rowser has been closed", x["facts"]["msg"])), None)
        if not crash:
            return r
    print("COULD NOT RUN: the browser itself broke twice: " + crash[:300])
    raise SystemExit(3)


def ok(results):
    return bool(results) and all(x["ok"] for x in results)


def clean(text):
    return re.sub(r"\x1b\[[\d;]*m", "", text or "")


def facts(x):
    """What one failed result shows: message, line, controls on the page, errors that the page itself threw."""
    errs = [e for e in x.get("errors", []) if e.get("location")] or x.get("errors", [])
    msg, at = clean(errs[0]["message"]) if errs else "it passes, but it is marked with test.fail()" if x["status"] == "passed" else x["status"], (errs[0].get("location") or {}) if errs else {}
    page, threw = "", []
    for f in x.get("attachments", []):
        if not os.path.isfile(f.get("path") or ""):
            continue
        if f["name"].startswith("error-context"):
            m = re.search(r"```yaml\n(.*?)```", open(f["path"], errors="replace").read(), re.S)
            page = m.group(1) if m else ""
        elif f["name"] == "trace":
            with contextlib.suppress(OSError, zipfile.BadZipFile), zipfile.ZipFile(f["path"]) as z:
                for n in z.namelist():
                    if n.endswith(".trace"):
                        for l in z.read(n).decode(errors="replace").split("\n"):
                            if '"pageError"' in l:
                                with contextlib.suppress(ValueError, AttributeError):
                                    e = json.loads(l).get("params", {}).get("error", {})
                                    threw.append(str((e.get("error") or e).get("message") or e)[:200])
    return {"msg": msg, "file": at.get("file"), "line": at.get("line"), "page": page, "threw": list(dict.fromkeys(threw))}


def controls(page):
    return [(m.group(1), json.loads('"%s"' % m.group(2)) if m.group(2) is not None else "") for m in re.finditer(r'^\s*- \'?([a-z]+)(?: "((?:[^"\\]|\\.)*)")?', page, re.M)]


def alike(msg, page):
    """Controls on the page now that could be the one the test looks for, the likeliest first."""
    m = re.search(r"getByRole\('(\w+)'(?:, \{ name: ['/](.*?)['/])?|getBy(\w+)\(['/](.*?)['/]|locator\('(.*?)'\)", msg)
    if not m:
        return [], []
    role, want = m.group(1), (m.group(2) or m.group(4) or m.group(5) or "").lower()
    if not role and m.group(3) in ("Label", "Placeholder"):
        role = ("textbox", "combobox", "checkbox", "radio", "spinbutton", "searchbox")
    pool = [c for c in dict.fromkeys(controls(page)) if (c[0] in role if isinstance(role, tuple) else c[0] == role if role else c[1])]
    words = set(re.findall(r"\w+", want))
    rank = lambda c: difflib.SequenceMatcher(None, want, c[1].lower()).ratio() + len({w for w in words if len(w) > 2} & set(re.findall(r"\w+", c[1].lower())))
    pool.sort(key=rank, reverse=True)
    return [c for c in pool if rank(c) >= 0.6][:5], pool[:5]


def why(x, seen):
    """(verdict, reason, facts) for a test that failed twice."""
    f = x["facts"]
    msg, first = f["msg"], f["msg"].split("\n")[0][:200]
    down = [k for k, v in seen.items() if v["status"].get("0")]
    sick = ["%s answered %s" % (k, s) for k, v in seen.items() for s in v["status"] if int(s) >= (400 if v["kind"] == "write" else 500)]
    hint = "".join(" Also: %s answered %s." % (k, s) for k, v in seen.items() for s in v["status"] if v["kind"] in ("read", "page", "open") and 400 <= int(s) < 500)
    if re.search(r"ERR_CONNECTION_REFUSED|ECONNREFUSED", msg) or any(seen[k]["kind"] == "open" for k in down):
        return "COULD NOT RUN", "the app does not answer. Start it, or pass its address with --url", f
    if sick or f["threw"]:
        return "LIKELY A BUG", "; ".join(sick + ["the page threw: " + t for t in f["threw"]])[:400], f
    if re.search(r"^(Error: )?(expect\b|\w*[Ee]xpect)", msg) or "expect(" in first:
        return "LIKELY A BUG", "the page does not show what the test expects: " + " ".join(l.strip() for l in msg.split("\n") if re.match(r"\s*(Locator|Expected|Received|Error)", l))[:300], f
    if re.search(r"intercepts pointer events|is not enabled|is disabled|not editable", msg):
        return "LIKELY A BUG", "the control is there, but a user cannot use it: " + (re.search(r"[^\n]*(intercepts pointer events|not enabled|disabled|not editable)[^\n]*", msg).group().strip(" -"))[:200], f
    if "strict mode violation" in msg:
        return "PAGE CHANGED", "several controls now fit: " + " | ".join(re.findall(r"aka (.+)", msg)[:4]), f
    if re.search(r"waiting for (getBy|locator|frameLocator)", msg):
        like, there = alike(msg, f["page"])
        what, names = re.search(r"waiting for (.+)", msg).group(1), lambda x: ", ".join('%s "%s"' % c for c in x)
        if like:
            return "PAGE CHANGED", "%s is not on the page. Like it: %s.%s" % (what, names(like), hint), f
        return "LIKELY A BUG", "%s is not on the page, and nothing like it is. The feature may be gone, or have a new name.%s%s" % (what, " Now there: %s." % names(there) if there else "", hint), f
    return "CANNOT TELL", first, f


def rel(p):
    return os.path.relpath(p, u.ROOT)


def cmd_run(a, d):
    home, config = at_home(a)
    if not config:
        u.die("no Playwright settings in this project, so there are no kept tests yet. Make one with: ut keep new FLOW.json")
    files = [os.path.realpath(f) for f in a.files]
    job = dict(cwd=home, config=config, url=near(a.url), project=a.project, files=files)
    r = play(d, "run", **job)
    if not r["tests"]:
        print("COULD NOT RUN: " + (r["text"][:800] or "no test was found"))
        raise SystemExit(3)
    red = {k: v for k, v in r["tests"].items() if any("facts" in x for x in v)}
    off = [k for k, v in r["tests"].items() if v and all(x["status"] == "skipped" for x in v) or not v]
    again = play(d, "again", **dict(job, quick=True, files=sorted({os.path.join(r["config"].get("rootDir", home), f) for f, _ in red}))) if red else None
    before = play(d, "old", **dict(job, url=near(a.old_url), files=sorted({os.path.join(r["config"].get("rootDir", home), f) for f, _ in red}))) if red and a.old_url else None
    print("%d passed, %d failed, %d skipped" % (sum(map(ok, r["tests"].values())), len(red), len(off)))
    rows, worst = [], 0
    for key, v in red.items():
        second = again["tests"].get(key)
        if ok(second):
            verdict, reason, f = "UNSTEADY", "it failed once and passed once. Repair does not help here: look for a race, shared data or a fixed wait", next(x for x in v if "facts" in x)["facts"]
        else:
            verdict, reason, f = why(next((x for x in second or v if "facts" in x), next(x for x in v if "facts" in x)), again["seen"])
        was = "" if not before else " The old app passes this test." if ok(before["tests"].get(key)) else " It fails on the old app too."
        worst = max(worst, 1 if verdict in ("LIKELY A BUG", "PAGE CHANGED") else 0)
        print("\n%s  %s\n  %s%s\n  %s" % (verdict, key[1], (rel(f["file"]) + ":%s" % f["line"] + "  ") if f["file"] else "", key[0] if not f["file"] else "", reason + "." * (not reason.endswith(".")) + was))
        rows.append({"test": key[1], "file": f["file"] and rel(f["file"]), "line": f["line"], "verdict": verdict, "why": reason})
    if r["left"]:
        print("\nnot run, because they use another browser: " + ", ".join(r["left"]))
    if r["code"] and not red:
        print("\nCOULD NOT RUN to the end: " + (r["text"][:600] or "Playwright ended with code %s" % r["code"]))
        raise SystemExit(3)
    if off:
        print("\nskipped, so nobody checks them: " + ", ".join(t for _, t in off[:10]))
    if any(x["verdict"] == "PAGE CHANGED" for x in rows):
        print("\nPAGE CHANGED: look at the page and the last commits first. Changed on purpose? Then write a new version and: ut keep repair FILE --with NEW")
    if any(x["verdict"] == "LIKELY A BUG" for x in rows):
        print("\nLIKELY A BUG: prove it and file it with `ut finding`. Leave the test red.")
    u.wjson(os.path.join(d, "keep.json"), rows)
    raise SystemExit(0 if not red else 1 if worst else 3)


# ---------- proof

def copy_for(a, home):
    import fix
    links = ["node_modules", ".venv", "venv", "vendor"]
    inside = os.path.relpath(home, u.ROOT)
    if inside != ".":
        links.append(os.path.join(inside, "node_modules"))
    links += [os.path.join(inside, x) for x in ("playwright/.auth", ".auth")]
    name = "keep-%d" % os.getpid()
    with contextlib.redirect_stdout(io.StringIO()):
        u.cmd_worktree(argparse.Namespace(run=a.run, name=name, link=links))
    w = fix.copies(u.run_dir(a), name)
    for sub in {".", inside}:  # settings that git hides, which the tests may read
        for f in os.listdir(os.path.join(u.ROOT, sub)):
            if re.fullmatch(r"\.env[\w.]*", f) and os.path.isfile(os.path.join(u.ROOT, sub, f)) and not os.path.exists(os.path.join(w["path"], sub, f)):
                shutil.copy2(os.path.join(u.ROOT, sub, f), os.path.join(w["path"], sub, f))
    return w


def notices(d, job, good, fine):
    """Make each server call behind the tests fail, one at a time: (calls that some test noticed, saving calls that none noticed, tests that noticed nothing, note)."""
    calls = {k: v for k, v in good["seen"].items() if any(s[0] in "23" for s in v["status"])}
    longest = max(x["duration"] for v in good["tests"].values() for x in v)
    wait = int(min(60000, 2000 + 1.5 * longest))  # as long as the good run needed, or a slow page would look like a failed one
    yes, no, dark, late, blind = [], [], [], [], {k for k in good["tests"] if k[1] not in fine}
    for kind in ("write", "read", "page"):
        keys = [k for k, v in calls.items() if v["kind"] == kind and k not in fine]
        late += keys[8:]
        for k in keys[:8]:
            if kind != "write" and not blind:
                break
            r = play(d, "break", **dict(job, **{"break": k, "wait": wait, "limit": 20000 + 2 * int(longest), "repeat": 1}))
            if not r["broke"] or not r["tests"]:
                dark.append(k)
                continue
            red = {t for t, v in r["tests"].items() if not ok(v)}
            blind -= red
            if red:
                yes.append(k)
            elif kind == "write":
                no.append(k)
    note = ("; not tried: " + ", ".join(late) if late else "") + ("; not called again, so not tried: " + ", ".join(dark) if dark else "")
    return yes, no, sorted(k[1] for k in blind), note if any(v["kind"] in ("write", "read", "page") for v in calls.values()) else "; the script saw no server call, only opened pages"


def reasons(a):
    out = {}
    for f in a.fine or []:
        k, _, w = f.partition("=")
        if not w.strip():
            u.die("--fine needs a reason: --fine \"POST /api/log=only counts visits\"")
        out[k.strip()] = w.strip()
    return out


def digest(*texts):
    return hashlib.sha256("\0".join(texts).encode()).hexdigest()


def read(p):
    with open(p, encoding="utf-8", newline="") as f:
        return f.read()


def put_in(d, files, words):
    for path, text in files.items():
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path):
            old = os.path.join(d, "patches", "keep", "before", rel(path))
            os.makedirs(os.path.dirname(old), exist_ok=True)
            root, end = os.path.splitext(old)
            n = 1
            while os.path.exists(old):  # the first one is the user's own
                n += 1
                old = "%s-%d%s" % (root, n, end)
            shutil.copy2(path, old)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        print("wrote " + rel(path))
    u.append(os.path.join(d, "keep-log.jsonl"), {"files": [rel(p) for p in files], "approved": words})
    print("Nothing is committed.")


def steady(r, times=3):
    """Tests that did not pass each time."""
    return {k: v for k, v in r["tests"].items() if not ok(v) or len(v) < times}


def cmd_new(a, d):
    home, config = at_home(a)
    drafts = os.path.join(d, "patches", "keep")
    flow = u.rjson(a.file) if a.file else None
    if not flow and not a.draft:
        u.die("give a flow file, or a test you wrote: ut keep new --with DRAFT --to e2e/checkout.spec.ts")
    url = near(a.url or (flow or {}).get("url")) or u.die("where does the app run? --url http://localhost:3000")
    other = [f for f in ("cypress.config.ts", "cypress.config.js", "cypress.json", "wdio.conf.js", "wdio.conf.ts") if os.path.exists(os.path.join(home, f))]
    if other and not config:
        u.die("this project tests its pages with another tool (%s). Write the test in that tool, as references/keep.md shows" % other[0])
    if config:
        dirs = [p["testDir"] for p in play(d, "list", cwd=home, config=config, list=True, project=a.project)["config"].get("projects", [])]
        folder = dirs[0] if dirs else u.die("the Playwright settings of this project do not load. Run `npx playwright test --list` to see why")
    else:
        folder = os.path.join(home, "e2e")
    ts = os.path.exists(os.path.join(home, "tsconfig.json")) or bool(config and config.endswith("ts"))
    name = a.name or (os.path.splitext(os.path.basename(a.file))[0] if a.file else None)
    target = os.path.realpath(a.to) if a.to else os.path.join(folder, "%s.spec.%s" % (u.slug(name or u.die("--to FILE")), "ts" if ts else "js"))
    if not target.startswith(u.ROOT + os.sep) or not SPEC.search(target):
        u.die("--to must be a test file in the repo, such as e2e/checkout.spec.ts")
    if os.path.exists(target):
        u.die("%s exists. To change it: ut keep repair %s --with NEW" % (rel(target), rel(target)))
    files = {}
    if a.draft:
        files[target] = read(a.draft)
    else:
        files[target], weak = write_test(flow, name.replace("-", " "), ts)
        for w in weak:
            print("WEAK: %s is found by its place in the code. A role, label or text lasts longer" % w)
    if not config:
        start = ("\n  webServer: { command: %s, url: '%s', reuseExistingServer: !process.env.CI }," % (json.dumps(a.start), url)) if a.start else ""
        files[os.path.join(home, "playwright.config." + ("ts" if ts else "mjs"))] = SETTINGS % (os.path.relpath(folder, home), url.rstrip("/"), start)
    for p, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(drafts, rel(p))), exist_ok=True)
        with open(os.path.join(drafts, rel(p)), "w", encoding="utf-8", newline="") as f:
            f.write(text)
        print("draft: " + os.path.join(drafts, rel(p)))
    for l in statements(files[target]) if a.draft else []:
        for w in cheats(l):
            if w != "a server answer is faked":
                u.die("line %d: %s: %s" % (l.at, w, l.text[:120]))
        if act(l) and act(l)[0] in DATA and SECRET.search(l.text) and re.match(r"['\"`]", act(l)[1]):
            u.die("line %d types a password or key. It must not go into a file that is shared: use process.env.E2E_PASSWORD" % l.at)
    if not any(is_check(l) for l in statements(files[target])):
        u.die("the test checks nothing")
    prove(a, d, home, config, files, target, url, [target])


def prove(a, d, home, config, files, target, url, run, must=None):
    """Run the draft in a copy of the project. must: tests that failed before a repair, with all that passed."""
    import fix
    fine, book = reasons(a), os.path.join(d, "keep-proof.json")
    seal = digest(url, json.dumps([sorted(fine), a.project, a.ok_change, [read(p) for p in run if os.path.exists(p)], config and read(config)]), *[p + "\0" + t for p, t in sorted(files.items())], *[read(p) for p in sorted(files) if os.path.exists(p)])
    done = u.rjson(book, {})
    quick = bool(a.approved) and seal in done  # proved a moment ago. One more run shows that it still passes
    w = copy_for(a, home)
    try:
        there = lambda p: os.path.join(w["path"], rel(p))
        for p, text in files.items():
            os.makedirs(os.path.dirname(there(p)), exist_ok=True)
        conf = config or next(p for p in files if os.path.basename(p) in CONFIGS)
        job = dict(cwd=there(home), config=there(conf), url=url, project=a.project, files=[there(p) for p in run])
        before = None
        if must is not None:
            before = play(d, "before", **dict(job, quick=True))
            if not before["tests"]:
                print("COULD NOT RUN the old test: " + before["text"][:600])
                raise SystemExit(3)
            if all(ok(v) or all(x["status"] == "skipped" for x in v) for v in before["tests"].values()):
                u.die("the old test passes, so there is nothing to repair")
        for p, text in files.items():
            with open(there(p), "w", encoding="utf-8", newline="") as f:
                f.write(text)
        good = play(d, "good", **dict(job, quick=True, repeat=1 if quick else 3))
        if not good["tests"]:
            print("COULD NOT RUN: " + (good["text"][:800] or "no test was found"))
            raise SystemExit(3)
        red, tests, still = steady(good, 1 if quick else 3), good["tests"], []
        if before:
            lost = [k[1] for k in before["tests"] if k not in tests]
            if lost:
                print("REFUSED: a test is missing now: " + ", ".join(lost))
                raise SystemExit(1)
            healed = [k for k, v in before["tests"].items() if not ok(v) and k not in red]
            still = [k for k in red if k in before["tests"] and not ok(before["tests"][k]) and any("facts" in x for x in tests[k])]
            for k in still if healed else []:
                print("STILL RED, and that stays so: %s: %s" % (k[1], why(next(x for x in tests[k] if "facts" in x), good["seen"])[1]))
                red.pop(k)
        if red:
            for k, v in red.items():
                bad = [x for x in v if not x["ok"]]
                verdict, reason, f = why(bad[0], good["seen"]) if bad and bad[0]["status"] != "skipped" else ("SKIPPED", "it does not run", {"line": None})
                if bad and len(bad) < len(v):
                    reason = "it passed %d of %d times. Does the test need fresh data? Use {unique}, or a new user for each run. " % (len(v) - len(bad), len(v)) + reason
                print("REFUSED: %s, line %s\n  %s: %s" % (k[1], f["line"], verdict, reason))
            raise SystemExit(1)
        if good["code"] and not still:
            print("COULD NOT RUN to the end: " + (good["text"][:600] or "Playwright ended with code %s" % good["code"]))
            raise SystemExit(3)
        print("passes 1 more time" if quick else "passes 3 of 3 times")
        if not quick:
            yes, no, blind, note = notices(d, job, dict(good, tests={k: v for k, v in tests.items() if ok(v)}), fine)
            if yes:
                print("fails when this breaks: " + ", ".join(yes) + note)
            elif blind and not no:
                print("CANNOT TELL if it would see a broken server: " + note.strip("; ") + ". Break the feature by hand once, and see the test fail")
            for k in fine:
                print("not checked, because %s: %s" % (fine[k], k))
            if no and must is None:
                print("REFUSED: every test stays green when this fails: %s\nCheck what it changes, for example after loading the page again. Or the page hides the error, which is a bug.\nIf no test is about it: --fine \"%s=reason\"" % (", ".join(no), no[0]))
                raise SystemExit(1)
            if blind and yes and must is None:
                print("REFUSED: this test stays green whatever breaks: %s\nLet it check a result that the server gave. If it needs no server, or only reads a page that the server built, break that by hand once. Then: --fine \"%s=reason\"" % (", ".join(blind), blind[0]))
                raise SystemExit(1)
            if no:
                print("WEAK, as before the repair: no test notices when this breaks: " + ", ".join(no))
    finally:
        fix.discard(w)
    u.wjson(book, dict(done, **{seal: True}))
    if a.approved:
        return put_in(d, files, a.approved)
    print("READY. Nothing is in the project yet. Show the user the draft and ask. After a yes, the same command with --approved \"their words\"")
    if not config and re.search(r'"(vitest|jest)"', read(os.path.join(home, "package.json")) if os.path.exists(os.path.join(home, "package.json")) else ""):
        print("NOTE: this project also has Vitest or Jest, which may pick up the new file. Leave the test folder out in its settings")


def cmd_repair(a, d):
    """Swap in a new version of a test that no longer finds its way, if it still expects the same."""
    home, config = at_home(a)
    target = os.path.realpath(a.file or u.die("which file?"))
    if not config or not os.path.isfile(target) or not target.startswith(u.ROOT + os.sep):
        u.die("not a Playwright test of this project: %s" % a.file)
    old, new = read(target), read(a.draft or u.die("write the new version to a file of its own, then: --with NEW"))
    if old == new:
        u.die("the new version is the same")
    run = [os.path.realpath(t) for t in a.tests or []] or [target]
    if not all(SPEC.search(t) for t in run):
        u.die("%s is no test itself. Name the tests that use it: --tests e2e/checkout.spec.ts" % rel(target))
    names = u.git("ls-files", "-co", "--exclude-standard", "-z", "--", home, cwd=u.ROOT).decode(errors="replace").split("\0")
    others = [read(p) for f in names for p in [os.path.join(u.ROOT, f)] if re.search(r"\.[cm]?[jt]s$", f) and p != target and os.path.isfile(p) and os.path.getsize(p) < 300_000 and "expect" in read(p)]
    bad, ask, moved, added = judge(old, new, others)
    for x, y in moved:
        print("line %d: %s\n     now: %s" % (x.at, x.text[:200], y.text[:200]))
    for what, l in added:
        print("%s: %s" % (what, l.text[:200]))
    if bad:
        print("REFUSED:\n  " + "\n  ".join(bad))
        raise SystemExit(1)
    if ask and not a.ok_change:
        print("REFUSED, because this changes what the test checks:\n  " + "\n  ".join(ask) + "\nIs the new result right, or is it a bug? Only the user knows. If they say it is right: --ok-change \"their words\"")
        raise SystemExit(1)
    for x in ask:
        print("changed with the user's word: " + x)
    if not moved and not added and not ask:
        u.die("nothing in the new version changes what the test does")
    url = near(a.url) or u.die("where does the app run? --url http://localhost:3000")
    prove(a, d, home, config, {target: new}, target, url, run, must=True)


def cmd_keep(a):
    """Browser tests that the user keeps: make one, run them, repair one when the page changed."""
    d = u.run_dir(a)
    if a.do == "run":
        a.files = ([a.file] if a.file else []) + (a.tests or [])
    {"new": cmd_new, "run": cmd_run, "repair": cmd_repair}[a.do](a, d)


def register(add):
    add("keep", cmd_keep, ("do", {"choices": ["new", "run", "repair"]}), ("file", {"nargs": "?", "help": "new: a flow file. run and repair: a test file"}), ("--with", {"dest": "draft", "help": "a test, or a new version of one, that you wrote"}), ("--to", {"help": "where the new test goes"}),
        ("--url", {"help": "where the app runs"}), ("--old-url", {"help": "run: the app before the change"}), ("--tests", {"nargs": "+", "help": "repair of a shared file: the tests that use it"}), ("--name", {}), ("--cwd", {"help": "the folder with the Playwright settings"}), ("--project", {"help": "name of a project in those settings"}),
        ("--start", {"help": "new, without settings yet: the command that starts the app"}), ("--fine", {"action": "append", "metavar": "CALL=REASON", "help": "a server call this test is not about"}),
        ("--ok-change", {"metavar": "WORDS", "help": "what the user said about the new result"}), ("--approved", {"metavar": "WORDS", "help": "what the user said about putting it into the project"}))
