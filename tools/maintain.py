#!/usr/bin/env python3
"""IPTV4FREE maintenance, with no AI call: by hand, or every six hours by tools/schedule.sh (launchd).

    python3 tools/maintain.py catalog          # look for sources, probe what is new or due, rank, compare with the last good catalog
    python3 tools/maintain.py priority         # a minute of real playback of the priority channels, the failing and the longest unplayed first
    python3 tools/maintain.py health           # fast check of the lab lists -> lab/assets/tv/health.json (lab build)
    python3 tools/maintain.py guide            # the TV guide of the catalog's channels in one small file (tools/guide.py)
    python3 tools/maintain.py publish          # to GitHub, only with IPTV4FREE_PUBLISH=1: what the app downloads, and a pull request
    python3 tools/maintain.py build            # tests, public + lab APKs, signatures, leak check -> state/deployed/<date>/
    python3 tools/maintain.py deploy           # adb install -r of the lab APK, only when the TV is idle (invisible)
    python3 tools/maintain.py all              # the seven, in that order; one failing step is logged, the next still runs
    python3 tools/maintain.py restore [STAMP]  # back to the last catalog before this one, or to a dated one

Everything stays on this computer unless IPTV4FREE_PUBLISH=1. The catalog lives in state/catalog/current (catalog.json,
registry.json, SOURCES.md), also copied into the lab folder for the next lab build; the repository is never written. A
refresh that lost too many channels, a whole row or the priority channels is refused and kept aside in
state/catalog/refused: the last good one stays (an evening without network is not a catalog). When the priority channels
play worse after a refresh than before, the catalog before it comes back by itself. The last 28 catalogs (a week) are in
state/catalog/backups, one line of figures per run in state/catalog/performance.jsonl. Builds go through diskguard
without --accord, so they are skipped under the floor. Logs: state/logs/maintain-<date>.log, last results:
state/maintain.json. Never prints a URL of the lab lists.
"""
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STATE = Path(os.environ.get("IPTV4FREE_STATE", Path.home() / ".local/state/iptv4free"))
LAB = Path(os.environ.get("IPTV4FREE_LAB", STATE / "lab"))
CATALOG = STATE / "catalog"
CURRENT = CATALOG / "current"
BACKUPS = CATALOG / "backups"
HEALTH = STATE / "health"
WORK = STATE / "maint-repo"
ASSETS = REPO / "hub/src/main/assets"
TV = os.environ.get("IPTV4FREE_TV", "")  # host:port of the TV (adb), lab setting only; deploy is skipped without it
PUBLISH = os.environ.get("IPTV4FREE_PUBLISH") == "1"
BRANCH = "auto/catalog-refresh"
DISKGUARD = Path.home() / ".local/lib/disk-guard/diskguard.py"
ENV = {**os.environ, "JAVA_HOME": os.environ.get("JAVA_HOME", str(Path.home() / ".local/share/jdk-17/Contents/Home")),
       "ANDROID_HOME": os.environ.get("ANDROID_HOME", "/opt/homebrew/share/android-commandlinetools")}
PY = sys.executable
KEEP = 28  # catalogs kept: a week of runs
LOG = None


def log(msg):
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    if LOG:
        with LOG.open("a") as f:
            f.write(line + "\n")


def run(cmd, cwd=REPO, timeout=7200, check=True, env=None, stdin=None):
    log("$ " + " ".join(str(c) for c in cmd)[:160])
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, env={**ENV, **(env or {})}, capture_output=True, text=True, errors="replace", timeout=timeout, input=stdin)
    tail = (r.stdout + r.stderr).strip().splitlines()[-3:]
    for t in tail:
        log("  " + t[:200])
    if check and r.returncode:
        raise RuntimeError(f"exit {r.returncode}: {cmd[0]} {cmd[1] if len(cmd) > 1 else ''}")
    return r


def rows(folder):
    """{row: {channel: address}} of the catalog in a folder; {} when there is none."""
    try:
        d = json.loads((Path(folder) / "catalog.json").read_text("utf-8"))
        return {f'{r["cat"]}/{r["row"]}': {i.get("id") or i["u"]: i["u"] for i in r["items"]} for r in d["rows"]}
    except (OSError, ValueError, KeyError):
        return {}


def available(folder):
    """Priority channels (P0) of the registry in a folder that have a source."""
    try:
        return {c["id"] for c in json.loads((Path(folder) / "registry.json").read_text("utf-8"))["channels"] if c["priority"] == "P0" and c["status"] == "AVAILABLE"}
    except (OSError, ValueError, KeyError):
        return set()


def regressions(old, new):
    """Why the catalog in [new] must not replace the one in [old]: an empty list when it may."""
    a, b = rows(old), rows(new)
    n, m = sum(map(len, a.values())), sum(map(len, b.values()))
    why = []
    if not m:
        why.append("no channel")
    elif m < 0.6 * n:
        why.append(f"{n} -> {m} channels")
    why += [f"row {k}: {len(v)} -> {len(b.get(k, {}))}" for k, v in a.items() if len(v) >= 10 and len(b.get(k, {})) < 0.5 * len(v)]
    lost = available(old) - available(new)
    if len(lost) >= 3 and len(lost) > 0.2 * len(available(old)):
        why.append(f"{len(lost)} priority channels lost their source: {', '.join(sorted(lost)[:6])}")
    return why


def current():
    """The folder of the catalog in use: the maintained one, else the repository's."""
    return CURRENT if rows(CURRENT) else ASSETS


def stamp(folder):
    """When a catalog was built: the name of its backup."""
    return datetime.datetime.fromtimestamp((folder / "catalog.json").stat().st_mtime).strftime("%Y%m%d-%H%M%S")


def promote(new, bad=False):
    """Puts the folder [new] in place of the current catalog, which goes to the backups, or to `refused` when it is [bad];
    one with the same channels and sources is simply overwritten. The lab build takes the new one too."""
    BACKUPS.mkdir(parents=True, exist_ok=True)
    if CURRENT.is_dir():
        if bad:
            shutil.rmtree(CATALOG / "refused", ignore_errors=True)
            CURRENT.rename(CATALOG / "refused")
        elif (BACKUPS / stamp(CURRENT)).exists() or rows(new) == rows(CURRENT):
            shutil.rmtree(CURRENT)
        else:
            CURRENT.rename(BACKUPS / stamp(CURRENT))
    Path(new).rename(CURRENT)
    for old in sorted(BACKUPS.iterdir())[:-KEEP]:
        shutil.rmtree(old)
    if (LAB / "assets").is_dir():
        for f in (CURRENT / "catalog.json", CURRENT / "registry.json", HEALTH / "health-home-pt.json"):
            if f.is_file():
                shutil.copy2(f, LAB / "assets" / f.name.replace("-home-pt", "-home"))


def rebuild(*options):
    """Builds a catalog next to the current one and takes it if it is no regression. Returns the figures of the run."""
    CATALOG.mkdir(parents=True, exist_ok=True)
    was = current()
    new = Path(tempfile.mkdtemp(prefix="new-", dir=CATALOG))
    run([PY, "tools/probe_streams.py", "--out", new, "--previous", was / "catalog.json", "--history", HEALTH / "history-home-pt.json", *options])
    run([PY, "tools/registry.py", "--catalog", new / "catalog.json", "--out", new / "registry.json"])
    why, before, after = regressions(was, new), sum(map(len, rows(was).values())), sum(map(len, rows(new).values()))
    if why:
        shutil.rmtree(CATALOG / "refused", ignore_errors=True)
        new.rename(CATALOG / "refused")
        raise RuntimeError("refused, the last good catalog stays: " + "; ".join(why))
    moved = sum(u != rows(was).get(r, {}).get(k, u) for r, l in rows(new).items() for k, u in l.items())
    promote(new)
    return {"channels": after, "before": before, "sources_replaced": moved, "priority_available": len(available(CURRENT))}


def catalog():
    proofs = STATE / "provenance.json"  # official sites read again once a week, for the candidates nothing shows to be the broadcaster's
    if not proofs.is_file() or time.time() - proofs.stat().st_mtime > 7 * 86400:
        run([PY, "tools/provenance.py", "--out", proofs, "--browser", "60"], check=False)
    return rebuild()


def playing(results):
    """(priority channels that play, checked) of a run of tools/check_streams.py."""
    s = [e["status"] for e in results["entries"] if e["prio"] and e["status"] != "LOCAL"]
    return sum(x in ("OK", "PLAYS", "UNSTABLE", "DECODES") for x in s), len(s)


def worse(before, after):
    """True when clearly fewer priority channels play than in the run before, out of as many (a tenth of them, at least five)."""
    (a, n), (b, m) = before, after
    return n >= 20 and m >= 20 and a / n - b / m > max(0.1, 5 / m)


def priority():
    """Plays the priority channels due, ranks their sources again with what it saw, and undoes a refresh that made things worse."""
    HEALTH.mkdir(parents=True, exist_ok=True)
    seen = HEALTH / "home-pt.json"
    before = playing(json.loads(seen.read_text("utf-8"))) if seen.is_file() else (0, 0)
    r = run([PY, "tools/check_streams.py", "--catalog", current() / "catalog.json", "--catalog-only", "--prio-only", "--fast-from", REPO / "tools/.cache/probe.json",
             "--due", "20", "--max-deep", "90", "--seconds", "60", "--readers", "12", "--out", HEALTH], check=False)
    if r.returncode == 3:
        return {"suspect": "far fewer streams than last time, most likely this line: nothing changed"}
    if r.returncode:
        raise RuntimeError("check_streams failed")
    after = playing(json.loads(seen.read_text("utf-8")))
    out = {"playing": after[0], "checked": after[1]}
    if worse(before, after) and BACKUPS.is_dir() and any(BACKUPS.iterdir()):
        return {**out, "restored": restore(bad=True), "why": f"{before[0]}/{before[1]} priority channels played before this catalog"}
    return {**out, **rebuild("--reuse")}


def restore(name=None, bad=False):
    """Puts a backup back: the one called [name], else the newest built before the current catalog."""
    kept = sorted(d for d in BACKUPS.iterdir() if rows(d)) if BACKUPS.is_dir() else []
    now = stamp(CURRENT) if rows(CURRENT) else "9"
    pick = next((d for d in reversed(kept) if (d.name == name if name else d.name < now)), None)
    if not pick:
        raise RuntimeError(f"no such backup; there are: {', '.join(d.name for d in kept) or 'none'}")
    copy = Path(tempfile.mkdtemp(prefix="new-", dir=CATALOG))
    shutil.copytree(pick, copy, dirs_exist_ok=True)  # dates kept: it stays the catalog of that day
    promote(copy, bad)
    return pick.name


def health():
    lists = LAB / "assets/tv"
    if not lists.is_dir():
        return {"skipped": "no lab lists"}
    out = STATE / "health-lists"
    run([PY, "tools/check_streams.py", "--lists", lists, "--no-deep", "--out", out], check=False)
    produced = out / "health-home-pt.json"
    if produced.is_file():
        tmp = lists / "health.tmp"
        tmp.write_bytes(produced.read_bytes())
        tmp.replace(lists / "health.json")
    return {"health": produced.is_file()}


def guide():
    run([PY, "tools/guide.py", "--catalog", current() / "catalog.json", "--out", STATE / "guide.txt.gz"])
    return {"bytes": (STATE / "guide.txt.gz").stat().st_size}


def publish():
    """The checks and the guide go to the branch `health` (one commit on top of it, no checkout); the catalog is offered as a
    pull request from a bot branch, and reaches the TVs from there (tools/catalog_sync.py, its only writer on `health`). Never main, never forced, never merged."""
    if not PUBLISH:
        return {"skipped": "IPTV4FREE_PUBLISH is not 1: nothing leaves this computer"}
    if not rows(CURRENT):
        return {"skipped": "no maintained catalog yet"}
    run(["git", "fetch", "-q", "origin", "health"])
    with tempfile.TemporaryDirectory() as d:
        index = {"GIT_INDEX_FILE": f"{d}/index"}
        run(["git", "read-tree", "FETCH_HEAD"], env=index)
        for name, f in (("health-home.json", HEALTH / "health-home-pt.json"), ("guide.txt.gz", STATE / "guide.txt.gz")):
            if f.is_file():
                blob = run(["git", "hash-object", "-w", f]).stdout.strip()
                run(["git", "update-index", "--add", "--cacheinfo", f"100644,{blob},{name}"], env=index)
        tree = run(["git", "write-tree"], env=index).stdout.strip()
        if tree != run(["git", "rev-parse", "FETCH_HEAD^{tree}"]).stdout.strip():
            commit = run(["git", "commit-tree", tree, "-p", "FETCH_HEAD", "-m", f"Catalog and home checks {datetime.datetime.now(datetime.timezone.utc):%Y-%m-%dT%H:%MZ}"]).stdout.strip()
            run(["git", "push", "-q", "origin", f"{commit}:refs/heads/health"])
    return {"published": True, "pull_request": pull_request()}


def pull_request():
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
    for name, dest in (("catalog.json", "hub/src/main/assets"), ("registry.json", "hub/src/main/assets"), ("SOURCES.md", "docs")):
        shutil.copy2(CURRENT / name, WORK / dest / name)
    run([PY, "-m", "unittest", "discover", "-s", "tools/tests", "-p", "test_*.py"], cwd=WORK)
    if not run(["git", "status", "--porcelain"], cwd=WORK).stdout.strip():
        return "nothing new"
    day, n = datetime.date.today().isoformat(), sum(map(len, rows(CURRENT).values()))
    run(["git", "add", "-A", "hub/src/main/assets", "docs/SOURCES.md"], cwd=WORK)
    run(["git", "commit", "-q", "-m", f"Catalog refresh {day}: {n} channels (home line, tools/maintain.py)"], cwd=WORK)
    run(["git", "push", "-q", "origin", BRANCH], cwd=WORK)  # a fast-forward of the bot branch, never main, never forced
    if run(["gh", "pr", "list", "--head", BRANCH, "--json", "number", "--jq", "length"], cwd=WORK).stdout.strip() in ("", "0"):
        run(["gh", "pr", "create", "--base", "main", "--head", BRANCH, "--title", f"Catalog refresh {day}",
             "--body", f"Automatic refresh from the home line: {n} channels. Review, then merge by hand."], cwd=WORK, check=False)
    return "updated"


def build():
    if run(["git", "status", "--porcelain", "--", "hub", "src", "cinefuse"], check=False).stdout.strip():
        return {"built": False, "why": "the app's sources have uncommitted changes: an unfinished app never reaches the TV by itself"}
    key = run(["git", "rev-parse", "HEAD"]).stdout.strip() + (stamp(CURRENT) if rows(CURRENT) else "")
    mark = STATE / "deployed/built.txt"
    if mark.is_file() and (mark.read_text() == key or time.time() - mark.stat().st_mtime < 20 * 3600):
        return {"built": False, "why": "nothing new, or already built today"}
    hub = REPO / "hub"
    r = run([PY, DISKGUARD, "run", "--need", "1.5G", "--", "./gradlew", "--no-daemon", "-q", "testPublicDebugUnitTest",
             "assemblePublicRelease", "assembleLabRelease"], cwd=hub, check=False)
    if r.returncode:
        return {"built": False, "why": "gradle or disk guard (see the log)"}
    out = STATE / "deployed" / f"{datetime.date.today():%Y%m%d}-auto"
    out.mkdir(parents=True, exist_ok=True)
    for v in ("public", "lab"):
        (out / f"IPTV4FREE-{v}.apk").write_bytes((hub / f"build/outputs/apk/{v}/release/streaming4free-hub-{v}-release.apk").read_bytes())
    run([PY, "tools/check_apk.py", out / "IPTV4FREE-public.apk"])  # raises on any leak
    mark.write_text(key)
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
    apks = sorted((STATE / "deployed").glob("*-auto/IPTV4FREE-lab.apk"))
    mark = STATE / "deployed/installed.txt"
    if not apks or mark.is_file() and mark.read_text() == apks[-1].parent.name:
        return {"skipped": "nothing new to install"}
    sh = lambda *c: subprocess.run(["adb", "-s", TV, "shell", *c], capture_output=True, text=True, timeout=60).stdout
    subprocess.run(["adb", "connect", TV], capture_output=True, timeout=30)
    state = {"power": sh("dumpsys", "power"), "media": sh("dumpsys", "media_session"), "focus": sh("dumpsys", "window", "windows"),
             "cec": sh("dumpsys", "hdmi_control")}
    if not tv_idle(state):
        return {"skipped": "TV in use, awake or not reachable"}
    run(["adb", "-s", TV, "install", "-r", apks[-1]])  # -r: data kept; never an uninstall
    mark.write_text(apks[-1].parent.name)
    return {"installed": apks[-1].parent.name}


def take_lock(lock):
    """One run at a time; a lock whose process is gone (power cut, reboot) is taken over."""
    try:
        lock.mkdir()
    except FileExistsError:
        try:
            os.kill(int((lock / "pid").read_text()), 0)
            return False
        except (OSError, ValueError):
            pass
    (lock / "pid").write_text(str(os.getpid()))
    return True


def main(argv=None):
    global LOG
    steps = {"catalog": catalog, "priority": priority, "health": health, "guide": guide, "publish": publish, "build": build, "deploy": deploy}
    args = argv if argv is not None else sys.argv[1:]
    what = (args or ["all"])[0]
    if what != "restore" and what != "all" and what not in steps:
        sys.exit(__doc__)
    (STATE / "logs").mkdir(parents=True, exist_ok=True)
    LOG = STATE / "logs" / f"maintain-{datetime.date.today():%Y%m%d}.log"
    lock = STATE / "maintain.lock"
    if not take_lock(lock):
        sys.exit("another maintenance run is going on")
    result = {"started": datetime.datetime.now().isoformat(timespec="seconds")}
    try:
        if what == "restore":
            result["restore"] = {"restored": restore(args[1] if len(args) > 1 else None)}
        for name in list(steps) if what == "all" else [what] if what in steps else []:
            try:
                result[name] = steps[name]()
            except Exception as e:  # logged; the next step still runs
                result[name] = {"error": str(e)[:300]}
                log(f"{name} failed: {e}")
    finally:
        shutil.rmtree(lock, ignore_errors=True)
        (STATE / "maintain.json").write_text(json.dumps(result, indent=1))
        CATALOG.mkdir(parents=True, exist_ok=True)
        with (CATALOG / "performance.jsonl").open("a") as f:
            f.write(json.dumps({**result, "rows": {k: len(v) for k, v in rows(current()).items()}}) + "\n")
    log(json.dumps(result)[:400])
    return 1 if any("error" in v for v in result.values() if isinstance(v, dict)) else 0


if __name__ == "__main__":
    sys.exit(main())
