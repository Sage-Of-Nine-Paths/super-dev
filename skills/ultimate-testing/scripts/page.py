"""Web pages: Lighthouse on phone and desktop, and the numbers browser.mjs sends. See references/page.md."""
import glob
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import urllib.parse
import uuid

import ut as u

# kind: unit, which way is better, and whether phone and desktop differ enough to keep both
KINDS = {"score": ("count", "higher", True), "fcp": ("ms", "lower", True), "lcp": ("ms", "lower", True), "tbt": ("ms", "lower", True),
         "cls": ("count", "lower", True), "speed_index": ("ms", "lower", True), "ttfb": ("ms", "lower", False), "page_size": ("KB", "lower", False),
         "js_size": ("KB", "lower", False), "unused_js": ("KB", "lower", False), "requests": ("count", "lower", False),
         "accessibility": ("count", "higher", False), "seo": ("count", "higher", False)}
TOUCHES = re.compile(r"\.(jsx|tsx|vue|svelte|astro|html?|erb|haml|slim|twig|jinja2?|j2|hbs|mustache|ejs|pug|jade|liquid|njk|go(?:html|tmpl)|tmpl|templ|[hl]?eex|cshtml|razor|jsp|ftl|blade\.php|phtml|css|s[ac]ss|less|mdx)$|(^|/)(next|vite|astro|svelte|tailwind|postcss|react-router|remix)\.config\.\w+$|(^|/)package\.json$"
                     r"|(^|/)(app|pages|components|public|styles|routes|hooks|client|frontend|web|ui)/.*\.(m?[jt]s|svg|png|jpe?g|webp|avif|woff2?)$")
TESTS = re.compile(r"(^|/)(tests?|__tests__|e2e|cypress|stories)/|\.(test|spec|stories)\.\w+$")


def lighthouse():
    return os.environ.get("UT_LIGHTHOUSE") or u.tool_path("lighthouse")[0]


def local(url):
    host = "" if "\\" in url else urllib.parse.urlparse(url).hostname or ""  # Chrome reads a backslash as a slash, so the host it opens differs
    return bool(re.match(r"(localhost|127\.0\.0\.1|::1)$|.*\.(localhost|test)$", host))


def name_of(url):
    return u.slug(urllib.parse.urlparse(url).path.strip("/") or "home")


def save(a, d):
    """Numbers from browser.mjs. One call, so a run does not start Python twenty times."""
    r = u.rjson(a.save) or u.die("cannot read " + a.save)
    for kind, value, unit, better in r["numbers"]:
        u.save_metric(d, "%s.%s" % (r["name"], kind), value, unit, better)
    if r.get("gc"):
        g = r["gc"]
        u.save_gc(d, r["name"], g["count"], g["total_ms"], g["longest_ms"], g["seconds"])
    print("saved %d numbers as %s.*" % (len(r["numbers"]), r["name"]))


# ---------- measuring

def measure(a, d, urls, note=""):
    for x in urls:
        if not re.match(r"https?://", x):
            u.die("not a web address: " + x)
        if not local(x) and a.allow_host != urllib.parse.urlparse(x).hostname:
            u.die("refused: %s is not on this computer. Get the user's OK, then pass --allow-host" % x)
    names = [name_of(x) for x in urls]
    names = [n if names.count(n) == 1 else "%s-%d" % (n, i + 1) for i, n in enumerate(names)]
    out = os.path.join(d, "raw", "page-%s.json" % uuid.uuid4().hex[:6])
    forms = [a.only] if a.only else ["phone", "desktop"]
    conf = {"pages": [{"name": n, "url": x} for n, x in zip(names, urls)], "runs": a.runs, "forms": forms, "devOk": a.dev_ok, "out": out,
            "storage": a.storage and os.path.abspath(a.storage), "project": u.ROOT, "lighthouse": lighthouse()}
    u.wjson(out + ".in", conf)
    # --exclusive: no other logged command runs meanwhile
    p = u.run_ut([sys.executable, os.path.join(u.HERE, "ut.py"), "--run", os.path.basename(d), "exec", "--exclusive", "--name", "page", "--timeout",
                        str(60 + len(urls) * len(forms) * a.runs * 45), "--", "node", os.path.join(u.HERE, "page.mjs"), "run", out + ".in"], stdout=subprocess.PIPE, text=True)
    r = u.rjson(out)
    if not r:
        u.die("Lighthouse did not finish.\n" + p.stdout[-1500:])
    bad = False
    for page in r["pages"]:
        bad = report(d, page, a) or bad
    if note:
        print(note)
    keep = u.rjson(os.path.join(d, "page.json"), [])
    u.wjson(os.path.join(d, "page.json"), keep + r["pages"])
    return bad


def report(d, p, a):
    """Print one page and save its numbers. True when there is nothing to trust."""
    print("\n%s  %s" % (p["name"], p["url"]))
    if p.get("error") and not p["forms"]:
        print("  NOT MEASURED: " + p["error"])
        return True
    end = urllib.parse.urlparse(p["ended_at"]).hostname
    if not local(p["ended_at"]) and end not in (urllib.parse.urlparse(p["url"]).hostname, a.allow_host):
        print("  NOT MEASURED: the page sent the browser on to %s, which is not on this computer. The numbers would be those of that page. Behind a login? Pass --storage" % end)
        return True
    if p["dev"] and not a.dev_ok:
        print("  NOT MEASURED: this is a dev build (%s). Build for production and serve that, or pass --dev-ok to look anyway" % ", ".join(p["dev"]))
        return True
    if p["dev"]:
        print("  DEV BUILD (%s): these numbers do not count. Nothing was saved" % ", ".join(p["dev"]))
    if p.get("error"):
        print("  stopped early: " + p["error"])
    if p["failed"]:
        print("  WARNING: parts of the page did not load, so it may be the wrong page to measure: " + "; ".join(p["failed"]))
    if p["hosts"]:
        print("  calls other computers: " + ", ".join(p["hosts"]))
    if p["ended_at"].split("#")[0].rstrip("/") != p["url"].split("#")[0].rstrip("/"):
        print("  WARNING: sent on to %s. Behind a login? Pass --storage" % p["ended_at"].split("?")[0])
    forms, first = p["forms"], next(iter(p["forms"]))
    for k, (unit, better, both) in KINDS.items():
        cells = []
        for f, v in forms.items():
            if v["median"].get(k) is None:
                cells.append("%s not measured" % f)
                continue
            lo, hi = v["range"][k]
            cells.append("%s%g%s%s" % (f + " " if both else "", v["median"][k], "" if unit == "count" else " " + unit, " (%g to %g)" % (lo, hi) if lo != hi else ""))
            if not p["dev"]:
                u.save_metric(d, "%s%s.%s" % (p["name"], "-" + f if both else "", k), v["median"][k], unit, better)
            if not both:
                break
        print("  %-13s %s" % (k, "   ".join(cells)))
    for x in forms[first]["fixes"]:
        print("  fix: %s%s%s" % (x["fix"], ", up to %d ms" % x["saves_ms"] if x["saves_ms"] else "", " [%s]" % ", ".join(x["where"]) if x["where"] else ""))
    return bool(p.get("error"))


# ---------- build and serve what changed

def changed(base):
    """Changed and new files: the working tree, or the whole branch when the tree is clean."""
    names = lambda *x: [f for f in u.git(*x, cwd=u.ROOT).decode().split("\0") if f]
    new = names("ls-files", "--others", "--exclude-standard", "-z")
    if base:
        return names("diff", "--name-only", "-z", base) + new, base
    now = names("diff", "--name-only", "-z", "HEAD") + new
    if now:
        return now, "the last commit"
    for b in ("origin/HEAD", "origin/main", "origin/master", "main", "master"):
        fork = u.git("merge-base", "HEAD", b, cwd=u.ROOT, check=False)
        if fork:
            return names("diff", "--name-only", "-z", fork, "HEAD"), b
    return [], "the last commit"


def package(folder):
    return u.rjson(os.path.join(folder, "package.json"), {}) or {}


def app_of(files):
    """The nearest folder above most changed files that is an app of its own."""
    scripts = lambda x: package(os.path.join(u.ROOT, x)).get("scripts", {})
    builds = lambda x: scripts(x).get("build") or scripts(x).get("start")  # with a start script, a server hands out the page
    plain = lambda x: os.path.exists(os.path.join(u.ROOT, x, "index.html"))
    votes = {}
    for f in files:
        above, x = [], os.path.dirname(f)
        while x:
            above.append(x)
            x = os.path.dirname(x)
        above.append("")
        x = next(filter(builds, above), None)
        x = next(filter(plain, above), "") if x is None else x
        votes[x] = votes.get(x, 0) + 1
    return max(votes, key=lambda x: (votes[x], len(x)))


SERVER = ("Gemfile", "go.mod", "pyproject.toml", "requirements.txt", "composer.json", "pom.xml", "build.gradle", "build.gradle.kts", "Cargo.toml", "mix.exs")  # its pages come from a program, so docs/index.html is not the app


def recipe(folder):
    """(stack, build command, start command, static folder). {port} is filled in later. None when the agent must say."""
    p = package(folder)
    deps, scripts = dict(p.get("dependencies", {}), **p.get("devDependencies", {})), p.get("scripts", {})
    up, pm = folder, None
    while not pm:
        pm = next((n for n, f in (("pnpm", "pnpm-lock.yaml"), ("yarn", "yarn.lock"), ("bun", "bun.lock"), ("bun", "bun.lockb"), ("npm", "package-lock.json")) if os.path.exists(os.path.join(up, f))), None)
        if up == u.ROOT or os.path.dirname(up) == up:
            break
        up = os.path.dirname(up)
    build = "%s run build" % (pm or "npm") if "build" in scripts else None
    config = "".join(open(f, errors="replace").read() for f in glob.glob(os.path.join(glob.escape(folder), "*.config.*")) if os.path.isfile(f))
    if "next" in deps:
        return ("Next", build or "next build", None, "out") if re.search(r"output\s*:\s*['\"]export", config) else ("Next", build or "next build", "next start -H 127.0.0.1 -p {port}", None)
    for dep, bin_ in (("@react-router/serve", "react-router-serve"), ("@remix-run/serve", "remix-serve")):
        if dep in deps:
            return "Remix or React Router", build, bin_ + " ./build/server/index.js", None
    if "astro" in deps:
        return "Astro", build or "astro build", "astro preview --host 127.0.0.1 --port {port}", None
    if "react-scripts" in deps:
        return "Create React App", build, None, "build"
    if "vite" in deps and not any(x in deps for x in ("express", "fastify", "koa", "nuxt")):
        return "Vite", build or "vite build", "vite preview --host 127.0.0.1 --port {port} --strictPort", None
    if not build and not p.get("scripts", {}).get("start"):
        static = next((x for x in (("", "public", "dist", "site", "docs") if not any(os.path.exists(os.path.join(folder, m)) for m in SERVER) else ()) if os.path.exists(os.path.join(folder, x, "index.html"))), None)
        if static is not None:
            return "plain files", None, None, static or "."
    return None


def routes(files, app):
    """Addresses that belong to changed page files. Second list: pages with a changing part, such as [id]."""
    good, ask = {"/"}, []
    for f in files:
        f = os.path.relpath(f, app) if app else f
        m = (re.match(r"(?:src/)?app/(.*?)/?(?:page|layout|template|loading)\.\w+$", f) or re.match(r"(?:src/)?pages/(.+?)(?:/?index)?\.(?:jsx?|tsx?|astro|mdx?|vue)$", f)
             or re.match(r"src/routes/(.*?)/?\+(?:page|layout)\b", f) or re.match(r"(?:public/|dist/|site/|docs/)?(.*?)(?:/?index)?\.html?$", f))
        if not m or re.match(r"(?:src/)?pages/(api/|_)", f):
            continue
        r = "/" + "/".join(x for x in m.group(1).split("/") if not re.match(r"\(.*\)$", x))
        if re.search(r"[\[@]", r):
            ask.append(r)
        else:
            good.add(r)
    return sorted(good, key=lambda x: (x != "/", x)), sorted(set(ask))


def private_copy(app, clone):
    """A copy of the project with uncommitted work, so the user's own build folder is never touched. It sits outside the repo: some tools skip ignored folders."""
    for old in glob.glob(os.path.join(u.CACHE, "page-copy-*")):
        if time.time() - os.path.getmtime(old) > 86400:  # left by a run that was killed
            drop(old)
    copy, here = os.path.join(u.CACHE, "page-copy-" + uuid.uuid4().hex[:6]), app
    os.makedirs(copy, mode=0o700)
    for f in u.git("ls-files", "-co", "--exclude-standard", "-z", cwd=u.ROOT).decode().split("\0"):
        src, dst = os.path.join(u.ROOT, f), os.path.join(copy, f)
        if f and os.path.isfile(src):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
    os.makedirs(os.path.join(copy, app), exist_ok=True)
    while True:  # each folder up to the root can have packages and settings git does not know
        src, dst = os.path.join(u.ROOT, here), os.path.join(copy, here)
        for f in glob.glob(os.path.join(glob.escape(src), ".env*")):
            if os.path.isfile(f) and not os.path.exists(os.path.join(dst, os.path.basename(f))):
                shutil.copy2(f, dst)
        mods = os.path.join(dst, "node_modules")
        if os.path.isdir(os.path.join(src, "node_modules")):
            if clone:  # Next refuses packages behind a link. A clone shares the disk space where the disk can
                subprocess.run(["cp", "-Rc" if sys.platform == "darwin" else "-a", *([] if sys.platform == "darwin" else ["--reflink=auto"]), os.path.join(src, "node_modules"), mods], check=True)
            elif not os.path.exists(mods):
                os.symlink(os.path.join(src, "node_modules"), mods)
        if not here:
            return copy
        here = os.path.dirname(here)


def drop(copy):
    for root, dirs, _ in os.walk(copy):  # links to the user's packages go first, so nothing behind them is touched
        for x in [x for x in dirs if os.path.islink(os.path.join(root, x))]:
            os.unlink(os.path.join(root, x))
            dirs.remove(x)
    shutil.rmtree(copy, ignore_errors=True)


def changed_pages(a, d):
    files, against = changed(a.base)
    files = [f for f in files if TOUCHES.search(f) and not TESTS.search(f)]
    if not files and not a.paths:
        rest = [f for f in changed(a.base)[0] if not TESTS.search(f)]
        print("no page files changed since %s%s" % (against, ". Changed: %s. If one of these makes a page or its data, start the app and run: ut page URL" % ", ".join(rest[:8]) if rest else ", so there is nothing to measure"))
        if rest:
            sys.exit(3)
        return False
    app = os.path.relpath(os.path.abspath(a.cwd), u.ROOT) if a.cwd else app_of(files) if files else ""
    app = "" if app == "." else app
    how = recipe(os.path.join(u.ROOT, app))
    if a.start or a.static:
        how = ("your commands", a.build, a.start, a.static)
    elif a.build and how:
        how = (how[0], a.build) + how[2:]
    if not how:
        u.die("cannot tell how to build %s. If it runs already, use: ut page URL. Else read its README and pass --build \"...\" and --start \"... {port}\", or --static FOLDER for built files" % (app or "this project"))
    stack, build, start, static = how
    found, ask = routes(files, app)
    paths = a.paths or found[:5]
    print("%d page files changed since %s. %s in %s, pages: %s" % (len(files), against, stack, app or ".", " ".join(paths)))
    if not a.paths and (ask or found[5:]):
        print("not measured, pass them with --paths: " + " ".join(ask + found[5:]))
    port = subprocess.run([sys.executable, os.path.join(u.HERE, "ut.py"), "port"], capture_output=True, text=True).stdout.strip()
    copy, log, served = private_copy(app, stack == "Next"), os.path.join(d, "logs", "page-build.log"), "page-" + uuid.uuid4().hex[:6]
    try:
        cwd, env = os.path.join(copy, app), dict(os.environ, PORT=port, HOST="127.0.0.1", NEXT_TELEMETRY_DISABLED="1", ASTRO_TELEMETRY_DISABLED="1")
        bins, x = [], cwd
        while x.startswith(copy):
            bins.append(os.path.join(x, "node_modules", ".bin"))
            x = os.path.dirname(x)
        env["PATH"] = os.pathsep.join(bins + [env["PATH"]])
        if build:
            with open(log, "wb") as f:
                try:
                    code = subprocess.run(build, shell=True, cwd=cwd, env=env, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=a.timeout).returncode
                except subprocess.TimeoutExpired:
                    code = "too slow"
            if code:
                print(open(log, errors="replace").read()[-1500:])
                u.die("the build failed (%s): %s. Log: %s" % (code, build, log))
        cmd = start.replace("{port}", port) if start else "exec node %s serve %s %s" % (shlex.quote(os.path.join(u.HERE, "page.mjs")), shlex.quote(static), port)
        if static and not os.path.isdir(os.path.join(cwd, static)):
            u.die("the build made no folder called " + static)
        if subprocess.run([sys.executable, os.path.join(u.HERE, "ut.py"), "--run", os.path.basename(d), "serve", "--name", served, "--cwd", cwd, "--ready", "http://127.0.0.1:%s/" % port, "--", "sh", "-c", cmd], env=env).returncode:
            u.die("the built app did not start: " + cmd)
        note = "Only the page was started. If it needs an API or a database, start those first, or start it all yourself and run: ut page URL"
        return measure(a, d, ["http://127.0.0.1:%s%s" % (port, x if x.startswith("/") else "/" + x) for x in paths], note + ("" if start else ". The files came from our own small server, so ignore advice about caching"))
    finally:
        u.stop_procs(d, served)
        drop(copy)


def cmd_page(a):
    """Lighthouse on phone and desktop for a web page. --changed builds and measures the pages you changed."""
    d = u.run_dir(a)
    if a.save:
        return save(a, d)
    if a.runs < 1:
        u.die("--runs must be 1 or more")
    if not a.urls and not a.changed:
        u.die("which page? ut page http://localhost:3000/ or ut page --changed")
    sys.exit(1 if (changed_pages(a, d) if a.changed else measure(a, d, a.urls)) else 0)


def register(add):
    add("page", cmd_page, ("urls", {"nargs": "*"}), ("--changed", {"action": "store_true", "help": "build, serve and measure the pages that changed"}),
        ("--runs", {"type": int, "default": 5}), ("--only", {"choices": ["phone", "desktop"]}), ("--storage", {"help": "Playwright storage file, for pages behind a login"}),
        ("--dev-ok", {"action": "store_true", "help": "look at a dev build. Saves nothing"}), ("--allow-host", {"help": "only after the user said yes to this host"}),
        ("--base", {"help": "compare with this commit or branch"}), ("--cwd", {"help": "the app's folder"}), ("--paths", {"nargs": "+", "help": "pages to open, such as / /cart"}),
        ("--build", {"help": "build command"}), ("--start", {"help": "start command, {port} is filled in"}), ("--static", {"help": "folder of built files to serve"}),
        ("--timeout", {"type": float, "default": 600, "help": "seconds the build may take"}), ("--save", {"help": "used by browser.mjs"}))
