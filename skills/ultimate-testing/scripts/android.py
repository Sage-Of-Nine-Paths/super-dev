"""Android: set up Google's emulator, start it, and measure an app on it. Taps, screenshots and video are in phone.mjs."""
import glob
import json
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import time

import ut as u

API = 36
NEED_GB = 12  # tools, Android image and the emulator's own disk
AVD = "ultimate-testing"


def arch():
    return "arm64-v8a" if platform.machine() in ("arm64", "aarch64") else "x86_64"


def image():
    return "system-images;android-%d;default;%s" % (API, arch())  # "default" allows root, which the GC numbers need


def own_sdk():
    return os.path.join(u.CACHE, "android-sdk")


def sdks():
    named = [os.environ.get(k) for k in ("ANDROID_HOME", "ANDROID_SDK_ROOT")]
    return [p for p in named + [os.path.expanduser("~/Library/Android/sdk"), os.path.expanduser("~/Android/Sdk"), own_sdk()] if p and os.path.isdir(p)]


def find(name, folder):
    return next((p for p in [os.path.join(s, folder, name) for s in sdks()] if os.access(p, os.X_OK)), None) or shutil.which(name)


def env():
    """Tool paths and settings for every Android command."""
    e = dict(os.environ, ANDROID_AVD_HOME=os.environ.get("ANDROID_AVD_HOME") or os.path.join(u.CACHE, "android-avd"),
             MAESTRO_CLI_NO_ANALYTICS="1", MAESTRO_CLI_ANALYSIS_NOTIFICATION_DISABLED="true")
    e["UT_ADB"] = os.environ.get("UT_ADB") or find("adb", "platform-tools") or u.die("no adb. Run: ut android setup")
    return e


def with_maestro(e):
    e["UT_MAESTRO"] = os.environ.get("UT_MAESTRO") or shutil.which("maestro") or u.tool_path("maestro")[0]
    return e


def devices(adb):
    out = subprocess.run([adb, "devices"], capture_output=True, text=True, timeout=60).stdout
    return [l.split("\t")[0] for l in out.splitlines() if l.endswith("\tdevice")]


def pick(adb, wanted, allowed):
    """An emulator by default. A real phone holds someone's data, so it needs the user's yes."""
    on = devices(adb)
    if wanted and wanted not in on:
        u.die("%s is not connected. Connected: %s" % (wanted, ", ".join(on) or "none"))
    serial = wanted or next((s for s in on if s.startswith("emulator-")), None)
    if not serial:
        u.die("no emulator is running. Run: ut android start" + (". A real phone is connected: ask the user, then pass --device" if on else ""))
    if not serial.startswith("emulator-") and allowed != serial:
        u.die("refused: %s is a real phone. Get the user's OK, then add --allow-device %s" % (serial, serial))
    return serial


def setup(a):
    sdk, img = own_sdk(), image()
    ready = {"adb": find("adb", "platform-tools"), "emulator": find("emulator", "emulator"),
             "image": next(iter(glob.glob(os.path.join(sdk, *img.split(";"), "system.img"))), None),
             "java": shutil.which("java")}
    for k, v in ready.items():
        print("%-9s %s" % (k, v or "missing"))
    print("disk free %.1f GB, a new setup needs %d GB" % (u.free_gb(), NEED_GB))
    if not a.accept_licenses:
        print("To install: show the user https://developer.android.com/studio/terms and the space it needs. After their yes, add --accept-licenses")
        return
    if not ready["java"]:
        u.die("needs Java 17 or newer")
    if u.free_gb() < NEED_GB:
        u.die("not enough disk space. Free some first")
    tools = os.path.dirname(u.tool_path("sdkmanager")[0])
    e = env_for_setup()
    run = lambda *c, text: subprocess.run(list(c), input=text, text=True, env=e, check=True)
    run(os.path.join(tools, "sdkmanager"), "--sdk_root=" + sdk, "--licenses", text="y\n" * 40)
    run(os.path.join(tools, "sdkmanager"), "--sdk_root=" + sdk, "platform-tools", "emulator", img, text="y\n" * 40)
    os.makedirs(e["ANDROID_AVD_HOME"], exist_ok=True)
    run(os.path.join(tools, "avdmanager"), "create", "avd", "--force", "--name", AVD, "--package", img, "--device", "pixel_6", text="no\n")
    print("ready. Next: ut android start")


def env_for_setup():
    return dict(os.environ, ANDROID_HOME=own_sdk(), ANDROID_SDK_ROOT=own_sdk(),
                ANDROID_AVD_HOME=os.environ.get("ANDROID_AVD_HOME") or os.path.join(u.CACHE, "android-avd"))


def start(a):
    """Start the emulator without a window. `ut finish` stops it."""
    d, e = u.run_dir(a), env()
    emulator = find("emulator", "emulator") or u.die("no emulator. Run: ut android setup")
    names = subprocess.run([emulator, "-list-avds"], capture_output=True, text=True, env=e).stdout.split()
    name = a.avd or (AVD if AVD in names else None) or u.die("no virtual phone called %s. Yours: %s. Pick one with --avd, or run: ut android setup" % (AVD, ", ".join(names) or "none"))
    port = next((p for p in range(5554, 5586, 2) if "emulator-%d" % p not in devices(e["UT_ADB"])), None) or u.die("too many emulators")
    serial, log = "emulator-%d" % port, os.path.join(d, "logs", "emulator.log")
    # -read-only: several can run at once, and nothing a test does is kept
    with open(log, "ab") as f:
        p = subprocess.Popen([emulator, "-avd", name, "-port", str(port), "-read-only", "-no-window", "-no-audio", "-no-boot-anim", "-no-snapshot-save"],
                             stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=e, start_new_session=True)
    u.append(os.path.join(d, "procs.jsonl"), {"name": serial, "pid": p.pid, "sig": u.proc_sig(p.pid)})
    end = time.time() + a.timeout
    while time.time() < end:
        if p.poll() is not None:
            print(open(log, errors="replace").read()[-1500:])
            u.die("the emulator stopped")
        if sh(e["UT_ADB"], serial, "getprop sys.boot_completed", check=False).strip() == "1":
            print("ready %s, log %s" % (serial, os.path.relpath(log, d)))
            return
        time.sleep(1)
    u.die("the emulator did not start in %d s. See %s" % (a.timeout, log))


def sh(adb, serial, cmd, check=True, timeout=60):
    try:
        p = subprocess.run([adb, "-s", serial, "shell", cmd], capture_output=True, text=True, errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        if check:
            u.die("the phone did not answer: " + cmd)
        return ""
    if check and p.returncode:
        u.die("%s failed: %s" % (cmd, (p.stderr or p.stdout).strip()[-300:]))
    return p.stdout


# ---------- reading what Android prints

UNIT = {"ns": 1e-6, "us": 1e-3, "ms": 1.0, "s": 1e3, "m": 6e4, "h": 3.6e6}


def millis(text):
    """Android's own style: 5.6us, 12ms, 1.2s, 1m3.5s or a bare 0."""
    return sum(float(n) * UNIT[unit] for n, unit in re.findall(r"([\d.]+)(ns|us|ms|s|m|h)", text))


def read_gc(trace, pid=None):
    """GC totals since the app started, from the runtime's own dump."""
    if pid and "pid %s " % pid in trace:
        trace = trace.split("pid %s " % pid)[-1]
    n = re.search(r"^Total GC count: (\d+)", trace, re.M)
    if not n:
        return None
    total = re.search(r"^Total mutator paused time: (\S+)", trace, re.M)
    longest = [millis(m) for m in re.findall(r"paused:\s+Sum: .*? Max: (\S+)", trace)]
    return {"count": int(n.group(1)), "pause_ms": millis(total.group(1)) if total else 0.0, "max_ms": max(longest, default=0.0)}


def read_frames(text):
    n = re.search(r"Total frames rendered: (\d+)", text)
    slow = re.search(r"Janky frames: (\d+) \(([\d.]+)%\)", text)
    p95 = re.search(r"^95th percentile: (\d+)ms", text, re.M)
    if not n or not slow or not int(n.group(1)):
        return None
    return {"frames": int(n.group(1)), "slow_pct": float(slow.group(2)), "p95_ms": int(p95.group(1)) if p95 else None}


def read_memory(text):
    m = re.search(r"TOTAL PSS:\s+(\d+)", text) or re.search(r"^\s*TOTAL\s+(\d+)", text, re.M)
    return round(int(m.group(1)) / 1024, 1) if m else None


def read_rss(text):
    """Every page the app has in memory, shared ones too. PSS counts only its share of those."""
    m = re.search(r"TOTAL RSS:\s+(\d+)", text)
    return round(int(m.group(1)) / 1024, 1) if m else None


def read_debuggable(text, package):
    """True, False, or None when the phone's answer has no flags to read."""
    text = text.split("Package [%s]" % package)[-1]
    flags = re.search(r"^\s*(?:pkgFlags|flags)=\[(.*?)\]", text, re.M)
    return "DEBUGGABLE" in flags.group(1).split() if flags else None


def read_trouble(text, package, since):
    """Crashes and freezes of this app in Android's event log. None when the log has no lines at all."""
    rows = re.findall(r"^\s*(\d+\.\d+)\s.*?\b(am_crash|am_anr)\s*:\s*\[(.*)$", text, re.M)
    mine = [(kind, rest) for t, kind, rest in rows if float(t) >= since and package in [x.split(":")[0] for x in rest.split(",")[:4]]]
    if not re.search(r"^\s*\d+\.\d+\s", text, re.M):
        return None
    return {"crashes": sum(k == "am_crash" for k, _ in mine), "freezes": sum(k == "am_anr" for k, _ in mine), "what": [r[:200] for _, r in mine[:5]]}


def app_size(adb, serial, package):
    """MB on the phone. An app can come as several files."""
    sizes = [sh(adb, serial, "stat -c %%s '%s'" % l[8:].strip(), check=False).strip() for l in sh(adb, serial, "pm path " + package, check=False).splitlines() if l.startswith("package:")]
    return round(sum(map(int, sizes)) / 1048576, 2) if sizes and all(x.isdigit() for x in sizes) else None


def reopen(adb, serial, screen, times):
    """Open the app again while it still runs. Android says which kind of start it was, so only those are counted."""
    got = {"WARM": [], "HOT": []}
    for kind, flags in (("WARM", "-f 0x10008000 "), ("HOT", "")):  # new task + clear task: the screen is built again, the process stays
        for _ in range(times):
            sh(adb, serial, "input keyevent HOME", check=False)
            time.sleep(0.5)
            text = sh(adb, serial, "am start -W %s-n '%s'" % (flags, screen), check=False)
            m, state = re.search(r"TotalTime: (\d+)", text), re.search(r"LaunchState: (\w+)", text)
            if m and state and state.group(1) == kind:
                got[kind].append(int(m.group(1)))
    return got


def gc_now(adb, serial, package):
    """Ask the runtime for its GC totals. Needs root, so it works on Google's plain images and not on most phones."""
    pid = sh(adb, serial, "pidof " + package, check=False).split()
    if not pid:
        return None
    newest = lambda: (sh(adb, serial, "ls -t /data/anr", check=False).split() or [None])[0]
    old = newest()
    sh(adb, serial, "kill -3 " + pid[0], check=False)
    for _ in range(20):
        time.sleep(0.25)
        name = newest()
        if name and name != old:
            got = read_gc(sh(adb, serial, "cat /data/anr/" + name, check=False), pid[0])
            if got:
                return dict(got, pid=pid[0])
    return None


def measure(a):
    """Time to open, slow frames, memory, crashes and garbage collection while a flow runs."""
    d, e = u.run_dir(a), env()
    package = a.package or u.die("which app? ut android measure com.example.shop --flow buy.json")
    if not re.fullmatch(r"[A-Za-z][\w.]*", package):
        u.die("not a package name: " + package)
    adb, serial = e["UT_ADB"], pick(e["UT_ADB"], a.device, a.allow_device)
    if not sh(adb, serial, "pm path " + package, check=False).strip():
        u.die("%s is not installed on %s" % (package, serial))
    screen = (sh(adb, serial, "cmd package resolve-activity --brief " + package).split() or [""])[-1]
    if "/" not in screen:
        u.die(package + " has no screen to open")
    debug = read_debuggable(sh(adb, serial, "dumpsys package " + package, check=False), package)
    if debug and not a.debug_ok:
        u.die("%s is a debug build. It runs slower than what users get, so its times mean nothing. Install a release build, or pass --debug-ok to look anyway" % package)
    since = float((re.findall(r"^\d+$", sh(adb, serial, "date +%s", check=False), re.M) or [0])[0])
    opens, said = [], ""
    for _ in range(a.starts):
        sh(adb, serial, "am force-stop " + package)
        said = sh(adb, serial, "am start -W -n '%s'" % screen)
        m = re.search(r"TotalTime: (\d+)", said)
        if m:
            opens.append(int(m.group(1)))
    if a.starts > 0 and not opens:
        u.die("%s did not open, so nothing was measured. The phone said: %s" % (package, " ".join(said.split())[-300:] or "nothing"))
    again = reopen(adb, serial, screen, min(a.starts, 3))
    out = {"device": serial, "build": {True: "DEBUG: these numbers do not count", False: "release", None: "could not tell if this is a debug build"}[debug],
           "opens_ms": opens, "warm_ms": again["WARM"] or "not measured", "hot_ms": again["HOT"] or "not measured"}
    name = (a.name or package.split(".")[-1]) + ("-debug" if debug else "")  # its own name, so it is never compared with a release build
    if opens:
        u.save_metric(d, name + ".cold_start", statistics.median(opens), "ms")
    for kind, v in again.items():
        if v:
            u.save_metric(d, "%s.%s_start" % (name, kind.lower()), statistics.median(v), "ms")
    size = app_size(adb, serial, package)
    out["app_size_mb"] = size if size is not None else "not measured"
    if size is not None:
        u.save_metric(d, name + ".app_size", size, "MB")
    root = False
    if serial.startswith("emulator-"):
        subprocess.run([adb, "-s", serial, "root"], capture_output=True, timeout=60)
        subprocess.run([adb, "-s", serial, "wait-for-device"], capture_output=True, timeout=60)
        root = sh(adb, serial, "id -u", check=False).strip() == "0"
    sh(adb, serial, "dumpsys gfxinfo %s reset" % package)
    before = gc_now(adb, serial, package) if root else None
    began = time.time()
    if a.flow:
        with_maestro(e)
        for i in range(a.repeat):
            if subprocess.run(["node", os.path.join(u.HERE, "phone.mjs"), a.flow, "--device", serial, "--keep",
                               "--out", os.path.join(d, "raw", "phone-%s-%d" % (u.slug(name), i))], env=e, stdout=sys.stderr).returncode:
                u.die("the flow failed on round %d" % (i + 1))
    else:
        time.sleep(a.seconds)
    took = time.time() - began
    after = gc_now(adb, serial, package) if root else None
    used = sh(adb, serial, "dumpsys meminfo " + package)
    frames, memory, rss = read_frames(sh(adb, serial, "dumpsys gfxinfo " + package)), read_memory(used), read_rss(used)
    trouble = read_trouble(sh(adb, serial, "logcat -d -b events -v epoch", check=False), package, since) if since else None
    out.update(seconds=round(took, 1), frames=frames or "not measured", memory_mb=memory if memory is not None else "not measured", rss_mb=rss if rss is not None else "not measured", trouble=trouble or "not checked: the phone's event log could not be read")
    if frames:
        u.save_metric(d, name + ".slow_frames", frames["slow_pct"], "%")
        if frames["p95_ms"] is not None:
            u.save_metric(d, name + ".frame_p95", frames["p95_ms"], "ms")
    if memory:
        u.save_metric(d, name + ".memory", memory, "MB")
    if rss:
        u.save_metric(d, name + ".rss", rss, "MB")
    if trouble:
        u.save_metric(d, name + ".crashes", trouble["crashes"], "count")
        u.save_metric(d, name + ".freezes", trouble["freezes"], "count")
    if before and after and before["pid"] == after["pid"]:
        gc = {"count": after["count"] - before["count"], "pause_ms": round(after["pause_ms"] - before["pause_ms"], 3), "max_ms": after["max_ms"]}
        u.save_gc(d, name, gc["count"], gc["pause_ms"], gc["max_ms"], took)
        out["gc"] = gc
    else:
        out["gc"] = "not measured: " + ("the app restarted or crashed during the flow" if before and after else
                                        "the app is not running any more" if before else "this phone does not allow it. Use an emulator made by `ut android setup`")
    print(json.dumps(out, indent=2))
    if trouble and (trouble["crashes"] or trouble["freezes"]):
        print("THE APP CRASHED OR FROZE %d TIMES while it was measured" % (trouble["crashes"] + trouble["freezes"]))


def cmd_android(a):
    """Set up the Android emulator, start it, or measure an app on it."""
    {"setup": setup, "start": start, "measure": measure}[a.action](a)


def register(add):
    add("android", cmd_android, ("action", {"choices": ["setup", "start", "measure"]}), ("package", {"nargs": "?", "help": "app id, for measure"}),
        ("--accept-licenses", {"action": "store_true", "help": "only after the user said yes to Google's terms"}), ("--avd", {}),
        ("--timeout", {"type": float, "default": 240}), ("--device", {}), ("--debug-ok", {"action": "store_true", "help": "measure a debug build. Its numbers are kept apart"}), ("--allow-device", {"help": "a real phone, only after the user said yes"}),
        ("--name", {}), ("--flow", {}), ("--repeat", {"type": int, "default": 1}), ("--starts", {"type": int, "default": 5}), ("--seconds", {"type": float, "default": 20}))
