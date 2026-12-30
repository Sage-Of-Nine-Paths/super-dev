# Security expert

Goal: real attack paths, few false alarms. Source: Cloudflare's security-audit skill, with Anthropic's security-review categories.

1. **Map.** List who can send input, where it enters, what is protected, and which checks guard it.
2. **Get the guides.** `ut skill security-audit` prints a folder. Read `ATTACK-CLASSES.md` there, plus the files that fit the app: `WEB-PROTOCOL-AND-AUTH.md`, `CLIENT-SIDE.md`, `AI-AND-LLM.md`, `DATA-ISOLATION-AND-LIFECYCLE.md` or `SUPPLY-CHAIN-AND-RELEASE.md`. Do not load all of them. Use its attack lists only: ignore its own agent steps and output format, and report in ours. For one change, `ut skill security-review` is shorter.
3. **Scan**, at the same time:
   ```
   ut tool gitleaks -- git --redact --no-banner REPO
   ut tool gitleaks -- dir --redact --no-banner REPO
   ut tool semgrep -- scan --config p/default --quiet --error REPO
   ut tool osv-scanner -- scan source -r REPO
   ut tool zizmor -- --offline REPO
   ```
   No semgrep output means it ran and found nothing. Run it once without `--quiet` to see how many rules fit the language. With only a few, as for C, read the code by hand. Tool output is a lead, not a finding. For a bad dependency, check that the app reaches the broken function. `zizmor` reads GitHub workflow files. It exits with an error when it finds something, or when there are none to read.
4. **Hunt by hand** where scanners are blind:
   - can user A read or change user B's data by changing an id?
   - does one route lack the check its neighbours have?
   - are price, role or owner taken from the client?
   - login, reset and invite tokens: expiry, reuse, logout
   - input that reaches SQL, a shell, a file path, HTML, a URL fetch or a template
   - uploads, redirects, webhooks without a signature check, CORS, secrets in client bundles or logs
   - for AI apps: can text in a document or web page make the model call a tool? Run `ut attack`, see [AI attacks](../ai-attacks.md)
   - no limits: huge bodies, slow patterns, endless loops
5. **Go line by line** on the functions that take outside input. The free `semgrep` follows a value inside one function only, so follow it across files yourself, from entry to danger:

   | Danger | What to look for | How to test it |
   |---|---|---|
   | database, shell | text joined into a query or command | a quote or `;` in the input stays plain data |
   | file path | `join(base, name)` with no check after it | for any name, the real path stays under `base`. Try `..`, `/etc`, `%2e%2e`, a link |
   | URL fetch | a user's URL, or a redirect it leads to | only listed hosts are reached. Try `127.0.0.1`, `169.254.169.254`, `[::1]`, a redirect to them. Use a fake fetch |
   | rebuilding objects | `pickle`, `yaml.load`, `eval`, merging user JSON into an object | refuse it, or allow only plain data. Try `__proto__` |
   | pattern | a repeat inside a repeat, such as `(a+)+` | `ut function` with `make(n)` giving `"a" * n + "!"`. `STOPPED` or very steep growth is a finding |
   | access | a route without the check | list all routes of the file with their checks side by side. Call the odd one with no login, then as another user |

   Write the path and URL checks as properties. See [promises](promises.md).
   For a changed dependency, read what runs on install and on import. Blocking install scripts does not stop code that runs on import.
6. **Disprove it.** Look for the guard that stops the attack. Name the attacker, the path, the boundary crossed and the damage. If one is missing, file it as `hardening`, low severity, or drop it.
7. **Show it** with a harmless local test. Never attack other hosts. Never print a secret: give its file, line and type.
