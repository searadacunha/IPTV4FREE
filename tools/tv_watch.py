#!/usr/bin/env python3
"""Plays the catalog on the real TV, with the app's own player, whenever nobody uses it. Goes on where it stopped.

    python3 tools/tv_watch.py install --tv TV_IP:PORT | remove | status      # the background job of this user (macOS LaunchAgent)
    python3 tools/tv_watch.py run [--sessions N]                             # the same in this terminal; one process at a time

It starts only when the TV has shown its screen saver for five minutes on end, no HDMI device (the console) is on and nothing
plays; a TV that is off stays off. It turns the sound of the TV down, remembering its level, installs the probe (an app of its
own, tools/media3_check.py: IPTV4FREE, its favourites and its history are not touched), and plays what is due: what failed at
home or on the TV before, then what the TV never played, Portugal, France, sport and children first. What does not play well
next to another one is played again alone, and only that counts. Then the zapping, the next channel opened ahead as in the app.

The first key of a remote, another app coming to the front, or the console waking up stops everything within a second or two:
the probe is closed, the sound is back, and nothing else is touched. A sound level that could not be given back (the TV went
off the network) is given back first thing when it answers again. State, logs, figures: ~/.local/state/iptv4free/tv. The other
jobs read results.json there; this one reads the catalog and what tools/repair.py asks for (repair/tv.txt), nothing else.
"""
import argparse
import collections
import contextlib
import fcntl
import json
import os
import plistlib
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_streams as cs  # noqa: E402
import media3_check as m  # noqa: E402

HOME = Path(os.environ.get("IPTV4FREE_STATE", Path.home() / ".local/state/iptv4free"))
STATE = HOME / "tv"
LABEL = "com.local.iptv4free-tv"
APK = STATE / "probe.apk"  # a copy: the job does not depend on a build folder
QUIET = 300  # seconds of screen saver before anything starts
LOT, SECONDS, ALONE = 24, 20, 40  # channels at a time, seconds of each: two at once (what the TV decodes at 1080p), then alone
SESSION, REST = 2 * 3600, 3600  # a session ends after two hours: the panel cools down
HOUR, DAY = 3600, 86400
GOOD = {"PLAYS", "ZAPS"}
SCHEMA = """
create table if not exists checks(key text, url text, name text, at int, status text, ttff int, stalls int, stalled int, frames int, dropped int, size text, decoder text, audio text, error text, detail text, mode text);
create index if not exists by_key on checks(key, at);
create table if not exists streams(key text primary key, url text, name text, status text, r text default '', at int, next int default 0);
create table if not exists used(at int, host text, what text);
create table if not exists kv(k text primary key, v text);
"""


def log(msg):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    (STATE / "logs").mkdir(parents=True, exist_ok=True)
    with (STATE / "logs" / f"tv-{time.strftime('%Y%m%d')}.log").open("a") as f:
        f.write(line + "\n")


def database(path=None):
    if path is None:
        STATE.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path or STATE / "tv.db", timeout=30)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def get(db, k, default=None):
    r = db.execute("select v from kv where k=?", (k,)).fetchone()
    return json.loads(r[0]) if r else default


def put(db, k, v):
    db.execute("insert or replace into kv values(?,?)", (k, json.dumps(v)))
    db.commit()


# ---------------------------------------------------------------- is the TV free

LOOK = "dumpsys power | grep -m1 mWakefulness=; dumpsys hdmi_control | grep 'Report Power Status' | tail -1; echo playing $(dumpsys media_session | grep -c 'state=3'); cmd media_session volume --stream 3 --get | grep 'volume is'"


def shell(tv, command, timeout=12):
    """What a command prints on the TV; None when the TV does not answer."""
    try:
        r = subprocess.run(["adb", "-s", tv, "shell", command], capture_output=True, text=True, errors="replace", timeout=timeout)
        return r.stdout if r.returncode == 0 or r.stdout else None
    except (subprocess.TimeoutExpired, OSError):
        return None


def connect(tv):
    """Asks for the TV again. One that is off lets adb wait for longer than this: that is no failure of the job."""
    with contextlib.suppress(subprocess.TimeoutExpired, OSError):
        subprocess.run(["adb", "connect", tv], capture_output=True, timeout=15)


def taken(seen):
    """Why the TV is not free, from LOOK; None when it is."""
    if not seen or "mWakefulness=" not in seen:
        return "the TV does not answer"
    playing = re.search(r"playing (\d+)", seen)
    return m.busy(seen, seen) or ("something plays on it" if playing and int(playing.group(1)) else None)


def level(seen):
    """The volume of the TV, from LOOK, or None."""
    r = re.search(r"volume is (\d+)", seen or "")
    return int(r.group(1)) if r else None


class Free:
    """Counts how long the TV has been free, without a hole: one look that says otherwise starts again from zero."""

    def __init__(self):
        self.since = None

    def look(self, why, now):
        self.since = None if why else now if self.since is None else self.since
        return self.since is not None and now - self.since >= QUIET


class Human(threading.Thread):
    """Somebody is there: a key of a real remote (/dev/input: not ours), or an app that is not the probe coming to the front."""

    def __init__(self, tv):
        super().__init__(daemon=True)
        self.why, self.ours = None, False
        self.remote = m.Remote(tv)
        self.p = subprocess.Popen(["adb", "-s", tv, "logcat", "-b", "events", "-v", "brief", "-T", "1", "-s", "wm_set_resumed_activity:I"], stdout=subprocess.PIPE, text=True, errors="replace")
        self.start()

    def run(self):
        for line in self.p.stdout:
            if who := front(line):
                self.ours = self.ours or who == m.PKG
                # before the probe is there, whatever was under the screen saver comes back for a moment; the TV's own app is an input (HDMI)
                if who != m.PKG and (self.ours or who.startswith("com.tcl.tv")):
                    self.why = self.why or f"{who} came to the front"

    def here(self):
        if self.remote.used:
            self.why = self.why or "a key of the remote"
        elif self.p.poll() is not None or self.remote.p.poll() is not None:
            self.why = self.why or "the TV left the network"
        return self.why

    def close(self):
        self.p.terminate()
        self.remote.close()


def front(line):
    """The package a wm_set_resumed_activity event names, or None."""
    r = re.search(r"wm_set_resumed_activity.*\[\d+,([\w.]+)/", line)
    return r.group(1) if r else None


# ---------------------------------------------------------------- a session

def hush(db, tv, volume):
    put(db, "volume", volume)  # first: whatever happens next, the level is known
    shell(tv, "cmd media_session volume --stream 3 --set 0")


def give_back(db, tv, now=True):
    """The sound as it was. At the end of a session ([now]) the probe is closed by the same command, and the level is set whatever it
    is: somebody pressing "louder" starts from ours. Later, only if it is still 0: it was set since. True when done."""
    volume = get(db, "volume")
    restore = "" if volume is None else f"cmd media_session volume --stream 3 --set {volume}" if now else \
        f"[ \"$(cmd media_session volume --stream 3 --get | grep -o 'is [0-9]*')\" = 'is 0' ] && cmd media_session volume --stream 3 --set {volume}"
    seen = shell(tv, f"am force-stop {m.PKG} & {restore}\nwait; cmd media_session volume --stream 3 --get | grep 'volume is'")
    if volume is None or level(seen) is None or level(seen) == 0 < volume:
        return volume is None
    put(db, "volume", None)
    log(f"sound back at {level(seen)}")
    return True


def play(tv, streams, seconds, parallel, human, zap=False, out=None):
    """{address: measures} of the probe for these streams; what was measured before somebody came is kept."""
    folder = f"/sdcard/Android/data/{m.PKG}/files"
    human.ours = False  # what the probe covered comes back while it restarts
    with tempfile.NamedTemporaryFile("w", suffix=".txt") as f:
        f.write("".join(f"{u}\t{n}\n" for u, n in streams))
        f.flush()
        shell(tv, f"am force-stop {m.PKG}; mkdir -p {folder}; rm -f {folder}/probe.jsonl {folder}/*.jpg")
        m.adb("push", f.name, f"{folder}/urls.txt", tv=tv)
    with open(out / "logcat.txt", "a") as sink:
        logcat = subprocess.Popen(["adb", "-s", tv, "logcat", "-v", "time", "-T", "1", "-s", "S4F:I", "ExoPlayerImplInternal:W", "MediaCodecRenderer:W", "MediaCodec:E", "CCodec:E", "ACodec:E", "AudioTrack:E", "AudioFlinger:E", "AndroidRuntime:E"],
                                  stdout=sink, stderr=subprocess.DEVNULL)
        shell(tv, f"input keyevent KEYCODE_WAKEUP; am start -n {m.PKG}/com.local.streaming4free.ProbeActivity --ei seconds {seconds} --ei parallel {parallel} --ez zap {str(zap).lower()}")
        end, lines, look = time.time() + 60 + len(streams) * (seconds + 35) / parallel, [], 0
        while time.time() < end and not human.here():
            time.sleep(0.4)
            if time.time() - look < 5:
                continue
            look = time.time()
            seen = shell(tv, f"cat {folder}/probe.jsonl 2>/dev/null; dumpsys hdmi_control | grep 'Report Power Status' | tail -1") or ""
            lines = [l for l in seen.splitlines() if l.startswith("{")] or lines
            if re.search(r"<Report Power Status> \w\w:90:0[02]", seen):
                human.why = human.why or "an HDMI device woke up"
            if len(lines) >= len(streams):
                break
        logcat.terminate()
    results = {}
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        results[r.pop("url")] = {**r, "status": verdict(r, zap)}
    return results


def verdict(r, zap=False):
    """m.status(), plus what it does not say: a black picture, a channel without sound. A zapped channel plays when its picture came."""
    s = m.status(r)
    if s not in ("PLAYS", "UNSTABLE", "SLATE"):
        return s
    if zap:
        return "ZAPS" if r.get("zap") else "OLD_PROBE"
    if r.get("shots", 0) >= 3 and r.get("black", 0) >= r["shots"]:
        return "BLACK"
    if r.get("played_s", 0) >= 10 and not r.get("audio_buffers"):
        return "NO_SOUND"
    return s


def later(r, now):
    """When to play it on the TV again: soon after a failure, then less and less; what stalled, a week later; what plays, a month."""
    fails = len(r) - len(r.rstrip("0"))
    return now + ([DAY, 3 * DAY, 7 * DAY][min(fails, 3) - 1] if fails else 7 * DAY if r.endswith("u") else 30 * DAY)


def record(db, results, mode, now):
    for url, r in results.items():
        key, dropped = cs.url_key(url), r.get("dropped") or 0
        db.execute("insert into checks values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (key, url, r.get("name", ""), now, r["status"], r.get("ttff_ms"), r.get("stalls"), r.get("stalled_ms"), r.get("frames"), dropped,
                                                                                 r.get("size"), r.get("decoder"), r.get("audio"), r.get("error"), (r.get("detail") or "")[:200], mode))
        if mode == "zap":
            continue
        old = db.execute("select r from streams where key=?", (key,)).fetchone()
        h = ((old["r"] if old else "") + ("1" if r["status"] in GOOD else "u" if r["status"] == "UNSTABLE" else "0"))[-20:]
        db.execute("insert or replace into streams values(?,?,?,?,?,?,?)", (key, url, r.get("name", ""), r["status"], h, now, later(h, now)))
    db.commit()


def session(db, tv, sound):
    """Plays what is due until nothing is, somebody comes, or two hours have passed. Returns how many channels were played."""
    out = STATE / "sessions" / time.strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    n, end, human = 0, time.time() + SESSION, Human(tv)
    try:
        m.adb("install", "-r", "-g", APK, timeout=180, tv=tv)
        if why := taken(shell(tv, LOOK)):  # while it was being installed
            human.why = human.why or why
        else:
            log(f"session: the TV is free, sound {sound} turned down")
            hush(db, tv, sound)
        while time.time() < end and not human.here() and (lot := due(db, time.time())[:LOT]):
            first = play(tv, lot, SECONDS, 2, human, out=out)
            fine = {u: r for u, r in first.items() if r["status"] in GOOD}
            record(db, fine, "pair", round(time.time()))
            again = [(u, r.get("name", "")) for u, r in first.items() if u not in fine]
            alone = play(tv, again, ALONE, 1, human, out=out) if again and not human.here() else {}
            record(db, alone, "alone", round(time.time()))
            n += len(fine) + len(alone)
            log(f"{len(lot)} channels: {len(fine)} play, {dict(collections.Counter(r['status'] for r in alone.values()))} played again alone")
            if not first:
                break  # the probe does not start: not again and again on somebody's TV
            report(db)
        else:
            if not human.here() and (names := zapping(db)):
                record(db, play(tv, names, 4, 1, human, zap=True, out=out), "zap", round(time.time()))
                put(db, "zapped", [round(time.time()), APK.stat().st_mtime])
    finally:
        why = human.here()
        give_back(db, tv)  # one command: the picture stops and the sound comes back
        if not why:
            shell(tv, "input keyevent KEYCODE_HOME; am start -n com.android.systemui/.Somnambulator")  # the screen saver, as it was found
        human.close()
        log(f"session over, {n} channels: {why or 'nothing left to play' if time.time() < end else 'two hours'}")
        m.adb("uninstall", m.PKG, tv=tv)
    return n


# ---------------------------------------------------------------- what to play

def catalog():
    """The newest catalog of the working copies next to this one: [(address, name, row)], first addresses, then the spare ones."""
    best = {"at": -1, "rows": []}
    for f in m.ROOT.parent.glob("IPTV4FREE*/hub/src/main/assets/catalog.json"):
        try:
            c = json.loads(f.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        if (c.get("at", 0), sum(len(r["items"]) for r in c["rows"])) > (best.get("at", 0), sum(len(r["items"]) for r in best["rows"])):
            best = c
    items = [(i, f'{r["cat"]}/{r["row"]}') for r in best["rows"] for i in r["items"]]
    return [(i["u"], i["n"], row) for i, row in items] + [(u, i["n"], "spare/" + row) for i, row in items for u in i.get("a", [])]


ORDER = ("live/pt", "sport/por", "live/fra", "sport/", "live/por", "live/kids", "docs/por", "docs/fra", "movies/por", "movies/fra", "series/")


def rank(row):
    return next((n for n, start in enumerate(ORDER) if row.startswith(start)), len(ORDER) + row.startswith("spare/"))


def due(db, now, channels=None, asked=None):
    """[(address, name)] to play now: what the repair job asks about, what failed here, then what was never played, by rank."""
    if asked is None:
        f = HOME / "repair" / "tv.txt"
        asked = [tuple((l + "\t").split("\t")[:2]) for l in f.read_text("utf-8").splitlines() if l.strip()] if f.is_file() else []
    seen = {r["url"]: r for r in db.execute("select * from streams")}
    todo = {}
    for u, n in asked:
        if u not in seen or seen[u]["next"] <= now:
            todo[u] = (-2, n)
    for u, n, row in channels if channels is not None else catalog():
        s = seen.get(u)
        if not re.match(r"https?://([a-z]+\.)?(youtube\.com|youtu\.be)/", u) and (not s or s["next"] <= now):
            todo.setdefault(u, (-1 if s and s["r"].endswith("0") else rank(row), n))
    return [(u, n) for u, (_, n) in sorted(todo.items(), key=lambda x: x[1][0])]


def zapping(db, channels=None):
    """Twenty Portuguese and sport channels that play on the TV, once per version of the probe, when it knows how to zap."""
    if (get(db, "zapped") or [0, 0])[1] == (APK.stat().st_mtime if APK.is_file() else 0):
        return []
    good = {r["url"] for r in db.execute("select url from streams where r like '%1'")}
    near = [(u, n) for u, n, row in (channels or catalog()) if u in good and row in ("live/pt", "sport/por", "sport/int")]
    return near[:20]


# ---------------------------------------------------------------- what the app says while somebody watches

def listen(tv, stop):
    """Failures and interruptions the app logs while somebody uses it: the server and the reason, never which channel was watched."""
    db = database()
    while not stop.is_set():
        try:
            p = subprocess.Popen(["adb", "-s", tv, "logcat", "-v", "brief", "-T", "1", "-s", "S4F:I"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace")
            for line in p.stdout:
                if get(db, "volume") is None and (found := complaint(line)):
                    db.execute("insert into used values(?,?,?)", (round(time.time()), *found))
                    db.commit()
        except (OSError, sqlite3.Error) as e:
            log(f"app's log: {type(e).__name__}")
        stop.wait(60)


def complaint(line):
    if r := re.search(r"source \d+/\d+ (\S+) failed: (\w+) ?(.*)", line):
        return r.group(1), f"{r.group(2)} {r.group(3)}"[:80].strip()
    return None


# ---------------------------------------------------------------- figures and the job

def report(db):
    rows = [dict(r) for r in db.execute("select * from streams")]
    (STATE / "results.json").write_text(json.dumps({r["url"]: {"status": r["status"], "r": r["r"], "at": r["at"]} for r in rows}, ensure_ascii=False))
    now, count = time.time(), collections.Counter(r["status"] for r in rows)
    bad = [r for r in rows if r["r"].endswith("00")]
    once = [r for r in rows if r["r"].endswith("0") and not r["r"].endswith("00")]
    t = [r[0] for r in db.execute("select ttff from checks where status in ('PLAYS','UNSTABLE') and ttff>=0 order by ttff")]
    z = [r[0] for r in db.execute("select ttff from checks where mode='zap' and status='ZAPS' order by ttff")]
    used = collections.Counter(f"{h} : {w}" for h, w in db.execute("select host, what from used where at>?", (now - 7 * DAY,)))
    left = len(due(db, now))
    (STATE / "BILAN.md").write_text(f"""# Essais sur la TV, {time.strftime('%Y-%m-%d %H:%M')}

| Mesure | Nombre |
|---|---:|
| Adresses jouées sur la TV | {len(rows)} |
| Lisibles sans défaut | {count['PLAYS']} |
| Échec confirmé (deux essais de suite, seule) | {len(bad)} |
| Un échec, à rejouer | {len(once)} |
| Restent à jouer | {left} |
| Première image, médiane | {f'{t[len(t) // 2]} ms sur {len(t)}' if t else 'pas encore'} |
| Zapping, médiane | {f'{z[len(z) // 2]} ms sur {len(z)}' if z else 'pas encore'} |

Dernière raison d'attente : {get(db, 'waiting') or 'aucune'}.

Tous les états : {', '.join(f'{k} {v}' for k, v in count.most_common()) or 'aucun'}.

## Échecs confirmés

""" + ("\n".join(f"- {r['name']} : {r['status']} ({r['url'][:80]})" for r in bad) or "Aucun.") + "\n\n## Pannes relevées pendant l'usage normal (7 jours, serveur et raison seulement)\n\n" + ("\n".join(f"- {k} × {v}" for k, v in used.most_common(20)) or "Aucune.") + "\n", "utf-8")


def bring_in(db):
    """The measures of 2026-12-22, made with the same probe: not played again for nothing."""
    f = HOME / "runs/20261222-iptv/avant/tv-avant.json"
    if get(db, "imported") or not f.is_file():
        return
    for u, r in json.loads(f.read_text("utf-8")).items():
        record(db, {u: {**r, "status": r["status"]}}, "import", r.get("at", 0))
    put(db, "imported", True)
    log("measures of 2026-12-22 brought in")


def work(sessions=0):
    STATE.mkdir(parents=True, exist_ok=True)
    lock = open(STATE / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("already running")
        return 0
    tv, db, free, done, rest = json.loads((STATE / "config.json").read_text())["tv"], database(), Free(), 0, 0
    log(f"started, process {os.getpid()}")
    bring_in(db)
    report(db)
    stop = threading.Event()
    threading.Thread(target=listen, args=(tv, stop), daemon=True).start()
    while True:
        seen = shell(tv, LOOK)
        if seen is None:
            connect(tv)
        elif get(db, "volume") is not None:
            give_back(db, tv, now=False)  # a session that was cut: the sound first
        why = taken(seen) or ("the probe is not built" if not APK.is_file() else "nothing is due" if not due(db, time.time()) else "resting after a session" if time.time() < rest else None)
        if why != get(db, "waiting"):
            put(db, "waiting", why)
            log(f"waiting: {why}" if why else "the TV is free: five minutes of it before anything starts")
            report(db)
        if free.look(why, time.time()):
            begun = time.time()
            try:
                session(db, tv, level(seen) or 0)
            except Exception as e:  # the next session tries again; the sound was given back or will be
                log(f"session failed: {type(e).__name__}: {str(e)[:200]}")
            report(db)
            free, done, rest = Free(), done + 1, time.time() + REST if time.time() - begun > SESSION else 0
            if sessions and done >= sessions:
                stop.set()
                return 0
        for f in sorted((STATE / "logs").glob("tv-*.log"))[:-14]:
            f.unlink()
        for d in sorted((STATE / "sessions").glob("*"))[:-20]:
            shutil.rmtree(d)
        time.sleep(20 if seen else 60)


def job(what, tv=None):
    plist = Path.home() / f"Library/LaunchAgents/{LABEL}.plist"
    target = f"gui/{os.getuid()}"
    run = lambda *c: subprocess.run([str(x) for x in c], capture_output=True, text=True)  # noqa: E731
    if what == "status":
        print("\n".join(l.strip() for l in run("launchctl", "print", f"{target}/{LABEL}").stdout.splitlines() if re.search(r"^\s*(state|pid|runs|last exit code) =", l)) or "not installed")
        print((STATE / "BILAN.md").read_text("utf-8") if (STATE / "BILAN.md").is_file() else "no figures yet")
        return 0
    run("launchctl", "bootout", f"{target}/{LABEL}")
    if what == "remove":
        plist.unlink(missing_ok=True)
        print("removed; the state stays in", STATE)
        return 0
    (STATE / "logs").mkdir(parents=True, exist_ok=True)
    built = max(m.ROOT.parent.glob(f"IPTV4FREE*/{m.APK.relative_to(m.ROOT)}"), key=lambda f: f.stat().st_mtime, default=None)
    if built and (not APK.is_file() or built.stat().st_mtime > APK.stat().st_mtime):
        shutil.copy2(built, APK)
    if tv:
        (STATE / "config.json").write_text(json.dumps({"tv": tv}))
    elif not (STATE / "config.json").is_file():
        sys.exit("--tv TV_IP:PORT the first time")
    python = Path("/Library/Frameworks/Python.framework/Versions/3.13/bin/python3.13")  # under launchd, the one that may read ~/Documents
    with plist.open("wb") as f:
        plistlib.dump({"Label": LABEL, "ProgramArguments": [str(python if python.is_file() else sys.executable), str(Path(__file__).resolve()), "run"],
                       "RunAtLoad": True, "KeepAlive": {"SuccessfulExit": False}, "ThrottleInterval": 60,
                       "EnvironmentVariables": {"PATH": f"{Path.home()}/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"},
                       "StandardOutPath": "/dev/null", "StandardErrorPath": str(STATE / "logs/stderr.txt")}, f)
    r = run("launchctl", "bootstrap", target, plist)
    print(r.stderr.strip() or f"installed: starts at login, restarts after a crash. Figures: {STATE / 'BILAN.md'}")
    return r.returncode


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="what", required=True)
    sub.add_parser("install").add_argument("--tv", help="TV_IP:PORT, authorised in adb; kept outside the repository")
    for name in ("remove", "status"):
        sub.add_parser(name)
    sub.add_parser("run").add_argument("--sessions", type=int, default=0, help="stop after that many (default: never)")
    a = ap.parse_args(argv)
    return work(a.sessions) if a.what == "run" else job(a.what, getattr(a, "tv", None))


if __name__ == "__main__":
    sys.exit(main())
