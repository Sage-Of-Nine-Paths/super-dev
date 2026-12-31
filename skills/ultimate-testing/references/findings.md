# How to report a finding

Send JSON on stdin. A list works too. "May repeat" in the reply means another finding sits next to it in the code. Check whether the cause is the same. In a list, good items are saved and refused ones are named, so send only those again. On the board, "disputed" means nobody has agreed yet. Every new finding starts there.

`ut` is short for `python3 {SKILL}/scripts/ut.py --run RUN_ID`. `{SKILL}` is this skill's folder.

Use your own file names and lines in place of these:

```
ut finding <<'JSON'
{"expert": "memory", "title": "Session map never shrinks", "kind": "memory", "severity": "high",
 "file": "src/session.ts", "line": 41, "quote": "sessions.set(id, data)",
 "claim": "Every login adds an entry and nothing deletes it, so the server runs out of memory.",
 "evidence": ["heap after GC rose 4.1 MB/min over 60 s at 50 req/s", "logs/leak-3f2a.log"],
 "fix": "Delete the entry on logout and expire it after the session ends.",
 "flows": ["login"], "fix_files": ["src/session.ts"],
 "function": "saveSession", "error": "RangeError: Map maximum size exceeded"}
JSON
```

- `kind`: flow, bug, security, performance, memory, dead-code, incomplete, simplify, prompt, ux, hardening. `flow` is a user path that fails. `bug` is other wrong behavior. All but flow, ux, performance and memory need `file` and `line`.
- `severity`: **critical** = a main flow is broken, or data or money is lost, now. **high** = will hit many users or is a real attack path. **medium** = hits some users or needs unusual conditions. **low** = small.
- `quote`: the code at that line, copied. Needed with every `line`. A script looks for it in the file, refuses the finding when it is not there, and corrects a wrong line number. For something missing, quote the place where it belongs. This proves that the code exists, not that the claim is right.
- `evidence`: what you ran or read. Cite log names, so they are kept after cleanup.
- `flows`: ids from `flows.json` that this bug breaks. Without it the "what was measured" table still shows them as working.
- `fix_files`: every file the fix would change. This drives the "ask first" warning.
- `cause` and `expected`: why it happens, at which line, and the right result. The main agent can add them with `ut verdict`. A bug without them cannot be fixed or taught.
- `function` and `error`: optional, but give them when you have them. They let the skill know the same bug again later. Copy the error text as it was printed.

Before you send:

1. Can you name who is hurt and how? If not, drop it.
2. Did you look for the guard that makes it false?
3. Did the team choose this? Read the comments, the history of the line and the tests. If they did, drop it, unless it loses data or money or opens a hole.
4. Is one cause reported once? Ten symptoms of one bug are one finding.
5. Is the number from a real run? A guess goes in the claim as a guess, at low severity.

Run commands through `ut exec --name NAME -- COMMAND`, so they are logged and timed. Start apps with `ut serve --name EXPERT-app`, so names do not clash and cleanup can stop them. `ut stop NAME` stops one. Do not put one `ut exec` inside another.

"LOOKS LIKE OLD BUG" in the reply means the memory holds a bug like this one. Run `ut recall --files FILE`, read the old cause and fix, and compare. If it is the same bug, run `ut remember --same NEW OLD`. See [memory of bugs](memory-of-bugs.md).

Read `ut board` before you file. If the cause is already there, vote `confirm` on it and add your evidence as the reason.

When voting, read the code yourself. "Looks right" is not a reason. Vote `unsure` when you cannot check.
