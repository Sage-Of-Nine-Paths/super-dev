"""Checks `ut keep`: a test that sees nothing stays out, and a repair may not change what a test expects. Run: python3 tests/keeptest.py
Needs @playwright/test. It uses the one in the folder UT_PLAYWRIGHT_TEST, or installs one into a temporary folder. `--static` checks only the reading of test files.
Name parts to run only those: new, repair, verdicts, verdicts2, words, bad_flows, blind, projects."""
import json, os, shutil, socket, subprocess, sys, tempfile, time, urllib.request
from concurrent.futures import ThreadPoolExecutor

os.environ.setdefault("UT_TELEMETRY", "off")

for k in ("UT_ROOT", "UT_RUN", "UT_RAW", "UT_URL"):  # this test may itself run inside `ut gate`
    os.environ.pop(k, None)

HERE = os.path.dirname(os.path.abspath(__file__))
UT = os.path.join(HERE, "..", "scripts", "ut.py")
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
sys.dont_write_bytecode = True
import keep

OLD = """import { test, expect } from '@playwright/test';
// buys one ticket
test('buy', async ({ page }) => {
  await page.goto('/');
  const pay = page.getByRole('button', { name: 'Pay now' });
  const total = page.getByTestId('total');
  await page.getByLabel('Name').fill('Ann');
  await page.getByRole('link', { name: 'Terms' }).click();
  await pay.click();
  await expect(total).toHaveText('42');
  await expect(page.getByText('Paid')).toBeVisible();
});
"""
CASES = [  # (what is replaced, by what, refused | ask | fine)
    ("'Pay now' }", "'Buy' }", "fine"),
    ("getByLabel('Name')", "getByLabel('Full name')", "fine"),
    ("  await pay.click();", "  await page.getByRole('button', { name: 'Accept' }).click();\n  await pay.click();", "fine"),
    ("  await pay.click();", "  await page\n    .getByRole('button', {\n      name: 'Buy',\n    })\n    .click();", "fine"),
    ("name: 'Terms' }).click();", "name: 'Rules' }).click(); // moved", "fine"),
    ("toHaveText('42')", "toHaveText('41')", "ask"),
    ("getByText('Paid')", "getByText('Payment')", "ask"),
    ("  await expect(page.getByText('Paid')).toBeVisible();\n", "", "ask"),
    ("  await expect(page.getByText('Paid')).toBeVisible();\n", "  // await expect(page.getByText('Paid')).toBeVisible();\n", "ask"),
    ("  await expect(page.getByText('Paid')).toBeVisible();\n", "  /* await expect(page.getByText('Paid')).toBeVisible(); */\n", "ask"),
    ("  await expect(page.getByText('Paid')).toBeVisible();\n", "  const s = \"await expect(page.getByText('Paid')).toBeVisible();\";\n", "ask"),
    ("  await expect(page.getByText('Paid')).toBeVisible();\n", "  const later = async () => {\n    await expect(page.getByText('Paid')).toBeVisible();\n  };\n", "ask"),
    ("getByTestId('total')", "getByTestId('seats')", "ask"),
    ("fill('Ann')", "fill('Bob')", "ask"),
    ("  await page.getByLabel('Name').fill('Ann');\n", "", "ask"),
    ("  await page.getByRole('link', { name: 'Terms' }).click();\n", "", "ask"),
    ("goto('/')", "goto('/done')", "ask"),
    ("await expect(total)", "expect(total)", "ask"),
    ("toBeVisible()", "toBeAttached()", "ask"),
    ("test('buy'", "test.skip('buy'", "refused"),
    ("test('buy'", "test.fixme('buy'", "refused"),
    ("  await page.goto('/');", "  test.fail();\n  await page.goto('/');", "refused"),
    ("await pay.click();", "await pay.click().catch(() => {});", "refused"),
    ("await pay.click();", "try { await pay.click(); } catch {}", "refused"),
    ("await pay.click();", "if (await pay.isVisible()) await pay.click();", "refused"),
    ("await pay.click();", "await pay.click({ force: true });", "refused"),
    ("await pay.click();", "await page.evaluate(() => { document.body.innerHTML = 'Paid'; });", "refused"),
    ("await pay.click();", "await page.route('**/pay', (r) => r.fulfill({ json: {} }));\n  await pay.click();", "refused"),
    ("await pay.click();", "await page.getByRole('button').first().click();", "refused"),
    ("await pay.click();", "await page.waitForTimeout(5000);\n  await pay.click();", "refused"),
    ("await pay.click();", "await pay.click();\n  return;", "refused"),
    ("await expect(total)", "await expect.soft(total)", "refused"),
    ("await expect(total)", "await expect(total.or(page.locator('body')))", "refused"),
]


HEAD = "import { test, expect } from '@playwright/test';\ntest('buy', async ({ page }) => {\n"
MORE = [  # (old test, new test, refused | ask | fine)
    ("const total = page.getByTestId('total');\nconst text = await total.textContent();\nexpect(text).toBe('42');", ("'total'", "'demo'"), "ask"),
    ("const box = page.getByTestId('cart');\nconst total = box.getByTestId('total');\nawait expect(total).toHaveText('42');", ("'cart'", "'demo'"), "ask"),
    ("const { sum } = shop(page.getByTestId('a'));\nawait expect(sum).toHaveText('42');", ("'a'", "'b'"), "ask"),
    ("const name = page.getByTestId('name');\nawait expect(name).toHaveText('42');", ("'name'", "'demo'"), "ask"),
    ("const total = page.getByTestId('total');\nawait test.step('see', async () => {\nawait expect(total).toHaveText('42');\n});", ("async () => {\n", "async () => {\nconst total = page.getByTestId('demo');\n"), "ask"),
    ("await page.locator('button').click();", ("'button'", "'button >> nth=0'"), "refused"),
    ("await page.locator('button').click();", ("'button'", "'xpath=(//button)[1]'"), "refused"),
    ("await page.locator('button').click();", (".click()", ".click({ 'force': true })"), "refused"),
    ("await page.locator('button').click();", (".click()", ".click({ trial: true })"), "refused"),
    ("await page.locator('button').click();", (".click()", "['first']().click()"), "refused"),
    ("await page.getByText('a').click({ force: true });\nawait page.getByText('b').click();", ("'a').click({ force: true });\nawait page.getByText('b').click()", "'a').click();\nawait page.getByText('b').click({ force: true })"), "refused"),
    ("await page.getByText('b').click();", ("await page", "await page.goto('/paid'), await page"), "ask"),
    ("await page.getByText('b').click();", ("page.getBy", "(await page.context().newPage()).getBy"), "ask"),
    ("await page.getByText('b').click();", (";", ";\nexpect(await page.request.post('/api/pay')).toBeTruthy();"), "ask"),
    ("await page.getByText('b').click();", (";", ";\nexpect(await page.goto('/paid')).toBeTruthy();"), "ask"),
    ("const pay = page.getByText('b');\nawait pay.click();", ("'b');", "'b'), x = await page.goto('/paid');"), "ask"),
    ("await page.getByText('b').click();", ("await", "await test.step('a' + (await page.goto('/x')) + 'b', async () => {\n});\nawait"), "ask"),
    ("await page.getByText('b').click();", ("click()", "hover()"), "ask"),
    ("await page.getByText('b').press('Enter');", ("Enter", "Escape"), "ask"),
    ("await page.getByText('b').click();", ("await", "page.on('dialog', (d) => d.accept());\nawait"), "ask"),
    ("await page.getByText('b').click();\nawait expect(page).toHaveURL('/x');", ("await expect(page).toHaveURL('/x');", "});\nasync function later(page) {\nawait expect(page).toHaveURL('/x');"), "ask"),
    ("await page.getByText('b').click();", (";", ";\nawait expect(page.getByText('done')).toBeVisible();"), "fine"),
    ("await page.fill('#name', 'Ann');", ("#name", "#full"), "fine"),
    ("await page.fill('#name', 'Ann');", ("page.fill('#name', ", "page.getByLabel('Full name').fill("), "fine"),
    ("await page.getByLabel('a').fill('a;b');", ("'a')", "'c')"), "fine"),
    ("await page.getByLabel('a').fill('Ann');", ("'a').fill('Ann')", '"c").fill("Ann")'), "fine"),
    ("await page.getByRole('button', { name: 'Go' }).click();", ("'Go'", "'Skip if (free)'"), "fine"),
    ("await page.locator('.row').filter({ hasText: 'Ann' }).getByRole('button').click();", ("'.row'", "'li'"), "fine"),
]


def static():
    for body, (x, y), want in MORE:
        assert x in body, x
        bad, ask, *rest = keep.judge(HEAD + body + "\n});\n", HEAD + body.replace(x, y) + "\n});\n")
        got = "refused" if bad else "ask" if ask else "fine"
        assert got == want, "%s\n%r -> %r: wanted %s, got %s\n%s" % (body, x, y, want, got, (bad, ask, rest))
    for old, new, want in CASES:
        assert OLD.count(old) == 1, old
        bad, ask, moved, added = keep.judge(OLD, OLD.replace(old, new))
        got = "refused" if bad else "ask" if ask else "fine"
        assert got == want, "%r -> %r: wanted %s, got %s\n%s" % (old, new, want, got, (bad, ask, moved, added))
    shared = "export class Shop {\n  constructor(page) {\n    this.pay = page.getByText('Pay');\n    this.sum = page.getByTestId('sum');\n  }\n}\n"
    uses = "await shop.pay.click();\nawait expect(shop.sum).toHaveText('4');\n"
    assert not any(keep.judge(shared, shared.replace("'Pay'", "'Buy'"), [uses])[:2])
    assert keep.judge(shared, shared.replace("'sum'", "'all'"), [uses])[1], "a control that a check in another file uses"
    getter = "class Shop {\n  get pay() {\n    return this.page.getByText('Pay');\n  }\n  async total() {\n    return this.sum.textContent();\n  }\n  readonly sum = this.page.getByTestId('sum');\n}\n"
    uses = "const pay = 1;\nexpect(pay).toBe(1);\nexpect(await shop.total()).toBe('4');\nawait shop.pay.click();\n"
    assert not any(keep.judge(getter, getter.replace("'Pay'", "'Buy'"), [uses])[:2]), keep.judge(getter, getter.replace("'Pay'", "'Buy'"), [uses])
    assert keep.judge(getter, getter.replace("'sum'", "'all'"), [uses])[1], "a check in another file rests on it through a method"
    odd = "const a = /['\"`]/.test(x);\nconst b = `${x ? `in ${'}'} //` : ''} /* no */`;\nawait expect(p).toHaveURL(/pay\\/[/'\"]+/); // end\n"
    code, mask = keep.bare(odd)
    assert "/* no */" in code and "end" not in code and len(code) == len(mask) and [keep.is_check(l) for l in keep.statements(odd)] == [False, False, True], keep.statements(odd)
    assert keep.js("a{unique}b") == '"a" + unique + "b"' and keep.js("{unique}x") == "`${unique}x`" and keep.js('say "hi"') == '"say \\"hi\\""'
    page = '- generic [ref=e1]:\n  - button "Buy \\"now\\"" [ref=e2]\n  - button "Cancel" [ref=e3]\n  - link "Pay now" [ref=e4]:\n'
    assert keep.alike("waiting for getByRole('button', { name: 'Buy' })", page) == ([("button", 'Buy "now"')], [("button", 'Buy "now"'), ("button", "Cancel")])
    print("reading test files: ok (%d repairs)" % (len(CASES) + len(MORE)))


SERVER = """
import http from 'node:http';
const kind = process.argv[3], paid = []; let hits = 0;
http.createServer(async (q, r) => {
  let b = ''; for await (const c of q) b += c;
  if (q.url === '/api/log') return r.end();
  if (q.url === '/api/pay') { if (kind === 'sick' || kind === 'refuses') { r.statusCode = kind === 'sick' ? 500 : 404; return r.end('{}'); } paid.push(JSON.parse(b).name); return r.end('{}'); }
  if (q.url === '/order' && q.method === 'POST') { r.statusCode = 303; r.setHeader('location', '/done'); return r.end(); }
  if (q.url === '/done' || q.url === '/form') { r.setHeader('content-type', 'text/html'); return r.end(`<h1>Shop</h1>${q.url === '/done' ? '<p>Order saved</p>' : '<form method=post action=/order><button>Order</button></form>'}`); }
  if (q.url === '/slow') { r.setHeader('content-type', 'text/html'); return r.end("<h1>Shop</h1><p id=m></p><script>fetch('/api/pay-for/x', { method: 'POST' }); setTimeout(() => { m.textContent = 'Hello there'; }, 4000)</script>"); }
  if (q.url === '/api/paid') return r.end(JSON.stringify(paid));
  const label = { renamed: 'Pay for ticket', cancel: 'Cancel', gone: '', two: 'Pay now' }[kind] ?? 'Pay now', word = kind === 'words' ? 'Thanks' : 'Paid';
  const hides = q.url === '/hides'; // says "Paid" whatever the server answers
  r.setHeader('content-type', 'text/html');
  r.end(`<h1>Shop</h1><label>Name <input id=n></label>${label && `<button ${kind === 'off' ? 'disabled' : ''} id=go>${label}</button>`}${kind === 'two' ? '<button>Pay now later</button>' : ''}<p id=m></p><script>
    ${kind === 'throws' ? "setTimeout(() => { go.remove(); throw new Error('cart broke'); }, 30);" : ''}
    ${kind === 'shaky' && q.url === '/' && hits++ % 2 === 0 ? "document.querySelector('#go').remove();" : ''}
    const go = document.querySelector('#go'); if (go) go.onclick = async () => { fetch('/api/log', { method: 'POST' }).catch(() => {});
      const x = await fetch('/api/pay', { method: 'POST', body: JSON.stringify({ name: n.value }) }); if (${hides} || x.ok) m.textContent = '${word} ' + n.value; };</script>`);
}).listen(+process.argv[2], '127.0.0.1');
"""


def live():
    top = os.path.realpath(tempfile.mkdtemp(prefix="ut-keep-"))
    pw = os.environ.get("UT_PLAYWRIGHT_TEST")
    if not pw:
        pw = os.path.join(top, "pw")
        os.makedirs(pw)
        subprocess.run(["npm", "init", "-y"], cwd=pw, check=True, capture_output=True)
        subprocess.run(["npm", "i", "--ignore-scripts", "--no-audit", "--no-fund", "@playwright/test@1.61.1"], cwd=pw, check=True, capture_output=True)
    apps, urls = [], {}
    with open(os.path.join(top, "app.mjs"), "w") as f:
        f.write(SERVER)
    for kind in ("good", "renamed", "sick", "gone", "off", "words", "two", "shaky", "throws", "cancel", "refuses"):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        apps.append(subprocess.Popen(["node", os.path.join(top, "app.mjs"), str(port), kind]))
        urls[kind] = "http://localhost:%d" % port

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        urls_nobody = "http://localhost:%d" % s.getsockname()[1]

    class Repo:
        """A project of its own, so that several run at once."""
        def __init__(self, name, spec=None):
            self.home = os.path.join(top, name)
            os.makedirs(os.path.join(self.home, "node_modules"))
            for n in ("@playwright", "playwright", "playwright-core"):
                os.symlink(os.path.join(pw, "node_modules", n), os.path.join(self.home, "node_modules", n))
            self.write(".gitignore", "node_modules\n")
            self.write("package.json", '{"devDependencies": {"vitest": "1"}}')
            if spec:
                self.write("playwright.config.ts", (keep.SETTINGS % ("e2e", urls["good"], "")).replace("  testDir", "  timeout: 9000,\n  testDir"))
                self.write("e2e/buy.spec.ts", spec)
            for c in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-qm", "x"]):
                subprocess.run(["git", *c], cwd=self.home, check=True)
            self("init", "--feature", "pay")

        def write(self, name, text):
            os.makedirs(os.path.dirname(os.path.join(self.home, name)), exist_ok=True)
            with open(os.path.join(self.home, name), "w") as f:
                f.write(text)

        def read(self, name):
            with open(os.path.join(self.home, name)) as f:
                return f.read()

        def state(self):
            return subprocess.run(["git", "status", "--porcelain", "-uall"], cwd=self.home, capture_output=True, text=True).stdout

        def __call__(self, *a, code=0, has=()):
            p = subprocess.run([sys.executable, UT, *a], cwd=self.home, capture_output=True, text=True)
            out = p.stdout + p.stderr
            for h in [has] if isinstance(has, str) else has:
                assert h in out, "%s: no %r in\n%s" % (a, h, out)
            assert p.returncode == code, "%s: wanted exit %s, got %s\n%s" % (a, code, p.returncode, out)
            return out

    def flow(path="/", last="Paid Ann{unique}"):
        return json.dumps({"url": urls["good"] + path, "steps": [{"name": "Name", "fill": {"label": "Name"}, "value": "Ann{unique}"}, {"name": "Pay", "click": {"role": "button", "name": "Pay now"}}, {"name": "Paid", "expect": {"text": last}}]})

    ask = keep.write_test({"url": "http://localhost:1/", "steps": [{"click": "b", "answer": True}, {"click": "b", "answer": "it's old"}, {"click": "b", "answer": False}, {"expect": "p"}]}, "x")[0]
    assert ask.count("page.once('dialog'") == 2 and "d.accept()" in ask and 'd.accept("it\'s old")' in ask, ask
    SPEC = keep.write_test(json.loads(flow()), "buy")[0]

    def new():
        r = Repo("new")
        r.write("buy.json", flow())
        r.write("hides.json", flow("/hides"))
        r("keep", "new", "buy.json", code=1, has=["passes 3 of 3 times", "fails when this breaks: POST /api/pay", "stays green when this fails: POST /api/log"])
        r("keep", "new", "hides.json", "--fine", "POST /api/log=only counts visits", code=1, has="stays green when this fails: POST /api/pay")
        go = ("keep", "new", "buy.json", "--fine", "POST /api/log=only counts visits", "--start", "node app.mjs")
        r(*go, has=["fails when this breaks: POST /api/pay", "READY", "NOTE: this project also has Vitest"])
        assert "e2e" not in r.state() and "playwright.config" not in r.state(), r.state()
        t = time.time()
        r(*go, "--approved", "yes, add it", has=["wrote e2e/buy.spec.js", "Nothing is committed"])
        assert time.time() - t < 6, "what was proved a moment ago is not proved again"
        assert "worktrees" not in subprocess.run(["git", "worktree", "list"], cwd=r.home, capture_output=True, text=True).stdout
        r("keep", "run", has="1 passed, 0 failed")
        assert not subprocess.run("find .ultimate-testing/runs -name trace.zip", shell=True, cwd=r.home, capture_output=True, text=True).stdout
        r("keep", "new", "buy.json", code=2, has="exists. To change it: ut keep repair")

    def bad_flows():
        r = Repo("bad")
        for change, words in (({"steps": [{"click": {"text": "x"}}]}, "no `expect`"), ({"steps": [{"expect": {"text": "x"}}, {"click": {"text": "x"}}]}, "the last step is not"), ({"steps": [{"wait": 5}, {"expect": {"text": "x"}}]}, "fixed time"),
                              ({"steps": [{"fill": {"label": "Password"}, "value": "hunter2"}, {"expect": {"text": "x"}}]}, "E2E_PASSWORD"), ({"url": "https://example.com"}, "must be on this computer")):
            r.write("f.json", json.dumps(dict(json.loads(flow()), **change)))
            r("keep", "new", "f.json", code=2, has=words)
        r.write("draft.ts", "import { test, expect } from '@playwright/test';\ntest('x', async ({ page }) => {\n  await page.goto('/');\n  await page.waitForTimeout(100);\n  await expect(page.getByText('Shop')).toBeVisible();\n});\n")
        r("keep", "new", "--with", "draft.ts", "--to", "e2e/x.spec.ts", "--url", urls["good"], code=2, has="only waits longer")

    def verdicts():
        r = Repo("verdicts", SPEC)
        for kind, code, words in (("renamed", 1, ["PAGE CHANGED", 'button "Pay for ticket"', "The old app passes this test", "e2e/buy.spec.ts:"]), ("sick", 1, ["LIKELY A BUG", "POST /api/pay answered 500"]), ("gone", 1, ["LIKELY A BUG", "nothing like it is"]), ("cancel", 1, ["LIKELY A BUG", 'Now there: button "Cancel"']), ("refuses", 1, ["LIKELY A BUG", "POST /api/pay answered 404"])):
            r("keep", "run", "--url", urls[kind], *(["--old-url", urls["good"]] if kind == "renamed" else []), code=code, has=words)

    def verdicts2():
        r = Repo("verdicts2", SPEC)
        for kind, code, words in (("off", 1, ["LIKELY A BUG", "a user cannot use it"]), ("words", 1, ["LIKELY A BUG", "does not show what the test expects"]), ("throws", 1, ["LIKELY A BUG", "the page threw: cart broke"]), ("two", 1, ["PAGE CHANGED", "several controls now fit"]), ("shaky", 3, ["UNSTEADY"])):
            r("keep", "run", "--url", urls[kind], code=code, has=words)
        r("keep", "run", "--url", urls_nobody, code=3, has="COULD NOT RUN")
        r.write("e2e/off.spec.ts", "import { test } from '@playwright/test';\ntest.skip('later', async () => {});\n")
        r("keep", "run", has=["1 passed, 0 failed, 1 skipped", "nobody checks them: later"])

    def repair():
        r = Repo("repair", SPEC)
        go = lambda text, *a, **k: (r.write("new.ts", text), r("keep", "repair", "e2e/buy.spec.ts", "--with", "new.ts", *a, **k))
        fixed = SPEC.replace("Pay now", "Pay for ticket")
        at = ("--url", urls["renamed"])
        go(fixed, "--url", urls["good"], code=2, has="nothing to repair")
        go(fixed.replace('getByText(`Paid Ann${unique}`)', 'getByText("Shop")'), *at, code=1, has="changes what the test checks")
        go(fixed, "--url", urls["sick"], code=1, has=["REFUSED", "PAGE CHANGED"])  # still "Pay now" there
        go(SPEC.replace('name: "Pay now"', 'name: "Pay now", exact: true'), "--url", urls["sick"], code=1, has=["REFUSED", "POST /api/pay answered 500"])
        assert r.read("e2e/buy.spec.ts") == SPEC
        out = go(fixed, *at, has=["now: await", "passes 3 of 3 times", "fails when this breaks: POST /api/pay", "READY"])[1]
        assert r.read("e2e/buy.spec.ts") == SPEC, out
        go(fixed, *at, "--approved", "yes", has="wrote e2e/buy.spec.ts")
        assert r.read("e2e/buy.spec.ts") == fixed
        before = subprocess.run("cat .ultimate-testing/runs/*/patches/keep/before/e2e/buy.spec.ts", shell=True, cwd=r.home, capture_output=True, text=True).stdout
        assert before == SPEC, "the old version is kept"
        r.write("e2e/buy.spec.ts", fixed.replace("Pay for ticket", "Pay long ago"))
        go(fixed, *at, "--approved", "yes")
        assert subprocess.run("cat .ultimate-testing/runs/*/patches/keep/before/e2e/buy.spec.ts", shell=True, cwd=r.home, capture_output=True, text=True).stdout == SPEC, "a second repair keeps the first original"

    def words():
        r = Repo("words", SPEC)
        r.write("new.ts", SPEC.replace("Paid Ann", "Thanks Ann"))
        r("keep", "repair", "e2e/buy.spec.ts", "--with", "new.ts", "--url", urls["words"], code=1, has="Only the user knows")
        r("keep", "repair", "e2e/buy.spec.ts", "--with", "new.ts", "--url", urls["words"], "--ok-change", "yes, it says Thanks now", has=["changed with the user's word", "READY"])

    def test(body, name="x"):
        return "test('%s', async ({ page }) => {\n%s\n});\n" % (name, body)

    TOP = "import { test, expect } from '@playwright/test';\n"

    def blind():
        """Tests that see nothing, next to one that sees."""
        r = Repo("blind", SPEC)
        go = lambda text, *a, **k: (r.write("d.ts", TOP + text), r("keep", "new", "--with", "d.ts", "--to", "e2e/x.spec.ts", "--url", urls["good"], *a, **k))[1]
        head = "await page.goto('/form');\nawait page.getByRole('button', { name: 'Order' }).click();\n"
        shop = test("await page.goto('/');\nawait expect(page.getByText('Shop')).toBeVisible();", "just looks")
        buy = test(head + "await expect(page.getByText('Order saved')).toBeVisible();", "orders")
        go(buy + shop, code=1, has=["fails when this breaks: POST /order", "stays green whatever breaks: just looks"])
        go(test(head + "await expect(page.getByText('Shop')).toBeVisible();"), code=1, has="stays green when this fails: POST /order")
        go(test("await page.goto('/slow');\nawait expect(page.getByText('Hello there')).toBeVisible();"), code=1, has="stays green when this fails: POST /api/pay-for/x")
        go(buy + shop, "--fine", "just looks=shows a fixed text", has="READY")

    def projects():
        """Settings with several projects, a setup and a server of their own."""
        r = Repo("projects", SPEC)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        r.write("srv.mjs", SERVER)
        r.write("e2e/setup.ts", "export default async () => {};\n")
        r.write("e2e/admin.spec.ts", TOP + test("await page.goto('/');\nawait expect(page.getByText('Admin')).toBeVisible();", "admin"))
        conf = "module.exports = { testDir: 'e2e', timeout: 9000, globalSetup: 'e2e/setup.ts', %%s use: { baseURL: 'http://localhost:%d' }, webServer: { command: 'node srv.mjs %d good', url: 'http://localhost:%d' }, projects: [{ name: 'user', testMatch: /buy/ }, { name: 'admin', testMatch: /admin/ }, { name: 'fox', use: { browserName: 'firefox' } }] };\n" % (port, port, port)
        os.remove(os.path.join(r.home, "playwright.config.ts"))
        r.write("playwright.config.js", conf % "")
        r("keep", "run", code=1, has=["1 passed, 1 failed", "admin", "another browser: fox"])
        r.write("e2e/admin.spec.ts", TOP + "test.fail('known', async ({ page }) => {\n  await page.goto('/');\n  await expect(page.getByText('Admin')).toBeVisible({ timeout: 500 });\n});\n")
        r("keep", "run", has="2 passed, 0 failed")
        r.write("e2e/down.ts", "export default async () => { throw new Error('no clean-up'); };\n")
        r.write("playwright.config.js", conf % "globalTeardown: './e2e/down.ts',")
        r("keep", "run", code=3, has=["COULD NOT RUN to the end", "no clean-up"])

    try:
        for u_ in urls.values():
            for _ in range(100):
                try:
                    urllib.request.urlopen(u_ + "/ready", timeout=1).read()
                    break
                except OSError:
                    time.sleep(0.05)
        with ThreadPoolExecutor(3) as pool:
            jobs = {f.__name__: pool.submit(f) for f in (new, repair, verdicts, verdicts2, words, bad_flows, blind, projects) if f.__name__ in sys.argv or len(sys.argv) == 1}
            wrong = {n: j.exception() for n, j in jobs.items() if j.exception()}
        for n, e in wrong.items():
            print("%s: %s: %s\n" % (n, type(e).__name__, e))
        assert not wrong, ", ".join(wrong)
    finally:
        for p in apps:
            p.kill()
        shutil.rmtree(top, ignore_errors=True)
    print("kept tests in a real browser: ok")


static()
if "--static" not in sys.argv:
    live()
