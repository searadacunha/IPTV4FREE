#!/usr/bin/env python3
"""IPTV4FREE maintenance, with no AI call: run by hand or daily by tools/schedule.sh (launchd).

    python3 tools/maintain.py catalog   # sources -> incremental probe -> registry, from this home line; a PR if it changed
    python3 tools/maintain.py health    # fast check of the lab lists -> lab/assets/tv/health.json (lab build)
    python3 tools/maintain.py build     # tests, public + lab APKs, signatures, leak check -> state/deployed/<date>/
    python3 tools/maintain.py deploy    # adb install -r of the lab APK, only when the TV is idle (invisible)
    python3 tools/maintain.py all       # the four, in that order; one failing step is logged, the next still runs

The catalog step works in its own git worktree (state/maint-repo, branch auto/catalog-refresh): the developer's
checkout is never touched. It keeps the previous catalog when the new one lost more than 40 % of its channels (a
network failure is not a catalog), commits, pushes and opens a pull request; it never merges. Disk: builds go
through diskguard without --accord, so they are skipped under the floor. Logs: state/logs/maintain-<date>.log,
last results: state/maintain.json. Never prints a URL of the lab lists.
"""
import datetime
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STATE = Path(os.environ.get("IPTV4FREE_STATE", Path.home() / ".local/state/iptv4free"))
LAB = Path(os.environ.get("IPTV4FREE_LAB", STATE / "lab"))
WORK = STATE / "maint-repo"
TV = os.environ.get("IPTV4FREE_TV", "")  # host:port of the TV (adb), lab setting only; deploy is skipped without it
BRANCH = "auto/catalog-refresh"
DISKGUARD = Path.home() / ".local/lib/disk-guard/diskguard.py"
ENV = {**os.environ, "JAVA_HOME": os.environ.get("JAVA_HOME", str(Path.home() / ".local/share/jdk-17/Contents/Home")),
       "ANDROID_HOME": os.environ.get("ANDROID_HOME", "/opt/homebrew/share/android-commandlinetools")}
PY = sys.executable
LOG = None


def log(msg):
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    if LOG:
        with LOG.open("a") as f:
            f.write(line + "\n")


def run(cmd, cwd=REPO, timeout=7200, check=True):
    log("$ " + " ".join(str(c) for c in cmd)[:160])
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, env=ENV, capture_output=True, text=True, errors="replace", timeout=timeout)
    tail = (r.stdout + r.stderr).strip().splitlines()[-3:]
    for t in tail:
        log("  " + t[:200])
    if check and r.returncode:
        raise RuntimeError(f"exit {r.returncode}: {cmd[0]} {cmd[1] if len(cmd) > 1 else ''}")
    return r


def channels(path):
    try:
        return sum(len(r["items"]) for r in json.loads(Path(path).read_text())["rows"])
    except (OSError, ValueError, KeyError):
        return 0


def keep_catalog(new, old, ratio=0.6):
    """The anomaly guard: a refresh that lost more than 40 % of the channels is a network failure, not a catalog."""
    return old == 0 or new >= ratio * old


def catalog():
    run(["git", "fetch", "-q", "origin"])
    if not WORK.exists():
        run(["git", "worktree", "add", "--detach", WORK, "origin/main"])
    if run(["git", "status", "--porcelain"], cwd=WORK).stdout.strip():
        raise RuntimeError(f"{WORK} has local changes: left as is")
    remote = run(["git", "ls-remote", "--heads", "origin", BRANCH], cwd=WORK).stdout.strip()
    run(["git", "checkout", "-q", "-B", BRANCH, f"origin/{BRANCH}" if remote else "origin/main"], cwd=WORK)
    if remote and run(["git", "merge", "-q", "--no-edit", "origin/main"], cwd=WORK, check=False).returncode:
        run(["git", "merge", "--abort"], cwd=WORK, check=False)  # main and the bot branch disagree: a human looks
        raise RuntimeError(f"{BRANCH} does not merge main cleanly: fix it by hand")
    asset = WORK / "hub/src/main/assets/catalog.json"
    before = channels(asset)
    run([PY, "tools/probe_streams.py"], cwd=WORK)
    after = channels(asset)
    if not keep_catalog(after, before):
        run(["git", "checkout", "--", "hub/src/main/assets/catalog.json", "docs/SOURCES.md"], cwd=WORK)
        raise RuntimeError(f"catalog fell from {before} to {after} channels: previous one kept")
    run([PY, "tools/registry.py"], cwd=WORK)
    run([PY, "-m", "unittest", "discover", "-s", "tools/tests", "-p", "test_*.py"], cwd=WORK)
    if not run(["git", "status", "--porcelain"], cwd=WORK).stdout.strip():
        return {"channels": after, "changed": False}
    day = datetime.date.today().isoformat()
    run(["git", "add", "-A", "hub/src/main/assets", "docs/SOURCES.md"], cwd=WORK)
    run(["git", "commit", "-q", "-m", f"Catalog refresh {day}: {before} -> {after} channels (home line, tools/maintain.py)"], cwd=WORK)
    run(["git", "push", "-q", "origin", BRANCH], cwd=WORK)  # a fast-forward of the bot branch, never main, never forced
    if run(["gh", "pr", "list", "--head", BRANCH, "--json", "number", "--jq", "length"], cwd=WORK).stdout.strip() in ("", "0"):
        run(["gh", "pr", "create", "--base", "main", "--head", BRANCH, "--title", f"Catalog refresh {day}",
             "--body", f"Automatic refresh from the home line: {before} -> {after} channels. Review, then merge by hand."], cwd=WORK, check=False)
    return {"channels": after, "changed": True}


def health():
    lists = LAB / "assets/tv"
    if not lists.is_dir():
        return {"skipped": "no lab lists"}
    out = STATE / "health"
    run([PY, "tools/check_streams.py", "--lists", lists, "--no-deep", "--out", out], check=False)
    produced = out / "health-home-pt.json"
    if produced.is_file():
        tmp = lists / "health.tmp"
        tmp.write_bytes(produced.read_bytes())
        tmp.replace(lists / "health.json")
    return {"health": produced.is_file()}


def build():
    hub = (WORK if WORK.exists() else REPO) / "hub"  # main plus the refreshed catalog, never the developer's checkout
    r = run([PY, DISKGUARD, "run", "--need", "1.5G", "--", "./gradlew", "--no-daemon", "-q", "testPublicDebugUnitTest",
             "assemblePublicRelease", "assembleLabRelease"], cwd=hub, check=False)
    if r.returncode:
        return {"built": False, "why": "gradle or disk guard (see the log)"}
    out = STATE / "deployed" / f"{datetime.date.today():%Y%m%d}-auto"
    out.mkdir(parents=True, exist_ok=True)
    for v in ("public", "lab"):
        (out / f"IPTV4FREE-{v}.apk").write_bytes((hub / f"build/outputs/apk/{v}/release/streaming4free-hub-{v}-release.apk").read_bytes())
    run([PY, "tools/check_apk.py", out / "IPTV4FREE-public.apk"])  # raises on any leak
    return {"built": True, "dir": str(out)}


def tv_idle(state):
    """Invisible install only: screen off or screensaver, nothing playing, the HDMI device in standby, IPTV4FREE not shown."""
    awake = re.search(r"mWakefulness=(\w+)", state["power"])
    playing = "state=PlaybackState {state=3" in state["media"]
    power = re.findall(r"<Report Power Status> \w\w:90:0(\d)", state["cec"])  # the HDMI device's last answer: 0 on, 1 standby
    hdmi_on = bool(power) and power[-1] == "0"
    return (awake and awake.group(1) in ("Asleep", "Dozing", "Dreaming")) and not playing and not hdmi_on \
        and "com.local.streaming4free" not in state["focus"]


def deploy():
    if not TV:
        return {"skipped": "IPTV4FREE_TV not set"}
    sh = lambda *c: subprocess.run(["adb", "-s", TV, "shell", *c], capture_output=True, text=True, timeout=60).stdout
    subprocess.run(["adb", "connect", TV], capture_output=True, timeout=30)
    state = {"power": sh("dumpsys", "power"), "media": sh("dumpsys", "media_session"), "focus": sh("dumpsys", "window", "windows"),
             "cec": sh("dumpsys", "hdmi_control")}
    if not tv_idle(state):
        return {"skipped": "TV in use or awake"}
    apk = sorted((STATE / "deployed").glob("*/IPTV4FREE-lab.apk"))[-1]
    run(["adb", "-s", TV, "install", "-r", apk])  # -r: data kept; never an uninstall
    return {"installed": apk.parent.name}


def main(argv=None):
    global LOG
    steps = {"catalog": catalog, "health": health, "build": build, "deploy": deploy}
    what = (argv or sys.argv[1:] or ["all"])[0]
    todo = list(steps) if what == "all" else [what]
    if any(t not in steps for t in todo):
        sys.exit(__doc__)
    (STATE / "logs").mkdir(parents=True, exist_ok=True)
    LOG = STATE / "logs" / f"maintain-{datetime.date.today():%Y%m%d}.log"
    lock = STATE / "maintain.lock"
    try:
        lock.mkdir()
    except FileExistsError:
        if time.time() - lock.stat().st_mtime < 6 * 3600:
            sys.exit("another maintenance run is going on")
    result = {"started": datetime.datetime.now().isoformat(timespec="seconds")}
    try:
        for name in todo:
            try:
                result[name] = steps[name]()
            except Exception as e:  # logged; the next step still runs
                result[name] = {"error": str(e)[:300]}
                log(f"{name} failed: {e}")
    finally:
        lock.rmdir()
        (STATE / "maintain.json").write_text(json.dumps(result, indent=1))
    log(json.dumps(result)[:400])
    return 1 if any("error" in v for v in result.values() if isinstance(v, dict)) else 0


if __name__ == "__main__":
    sys.exit(main())
