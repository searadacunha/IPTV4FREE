#!/usr/bin/env python3
"""Plays the whole catalog again and again, and mends it, in the background, with no AI call.

    python3 tools/repair.py install | remove | status      # the background job of this user (macOS LaunchAgent)
    python3 tools/repair.py run [--rounds N]                # the same in this terminal; one process at a time
    python3 tools/repair.py apply CATALOG OUT               # a catalog plus what is in tools/repairs.json

A round: (1) the catalog of the branch below (version 4.0 and what tools/harvest.py added) is taken in; (2) what is due is played two
minutes from this line, what failed first, then Portugal, France and sport: dead, stalling, black, still, silent, a notice instead
of the channel; (3) a channel whose address failed twice in a row gets the best of its spare ones, else one tools/harvest.py
validated or an adapter of tools/sources.py authorises for the same tvg-id, played two minutes first; what the TV refused twice
(tools/tv_watch.py) counts as failed; (4) without any, the channel is marked down: the app hides it, its favourites stay, and it is
played again after 6 hours, 1, 3 and 7 days; (5) names, tvg-ids, logos and rows are compared with iptv-org's database; (6) the
catalog, tools/repairs.json and the health file are tested, committed and pushed to this branch. Never merged, never forced, never adb.

State: ~/.local/state/iptv4free/repair (BILAN.md); the figures of the three jobs together: ~/.local/state/iptv4free/BILAN.md.
"""
import argparse
import collections
import concurrent.futures
import contextlib
import fcntl
import io
import json
import os
import plistlib
import re
import sqlite3
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harvest as h  # noqa: E402  (same folder; its readers, its eyes and its rules, not copied)
import sources  # noqa: E402

cs, ps, ROOT = h.cs, h.ps, h.ROOT
HOME = h.STATE.parent
STATE = HOME / "repair"
MANIFEST = ROOT / "tools/repairs.json"
CATALOG, REGISTRY = h.ASSETS
HEALTH = "hub/src/main/assets/health-home.json"  # what the app hides and prefers, by hash of the address
BELOW = "feat/audited-public-pt-sport-20261222"  # the branch this one completes
LABEL = "com.local.iptv4free-repair"
HOUR, DAY = 3600, 86400
TV_REFUSES = {"CODEC", "NOT_MEDIA", "BLACK", "NO_SOUND", "SLATE", "DRM"}  # about the TV itself; a refusal or a time-out there is the network's
SCHEMA = """
create table if not exists streams(url text primary key, r text default '', status text default '', at int default 0, next int default 0, seconds int default 0, size text default '', ttff real, text text default '', new int default 0);
create table if not exists logos(url text primary key, ok int, at int);
create table if not exists events(at int, channel text, what text, url text);
create table if not exists kv(k text primary key, v text);
"""


def log(msg):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    (STATE / "logs").mkdir(parents=True, exist_ok=True)
    with (STATE / "logs" / f"repair-{time.strftime('%Y%m%d')}.log").open("a") as f:
        f.write(line + "\n")


def database(path=None):
    if path is None:
        STATE.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path or STATE / "repair.db", timeout=30)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def channels(catalog):
    return [(f'{r["cat"]}/{r["row"]}', i) for r in catalog["rows"] for i in r["items"]]


def below():
    """The catalog of the branch below, as committed: before any repair."""
    return json.loads(h.git("show", f"{BELOW}:{CATALOG}"))


# ---------------------------------------------------------------- (2) playing

def fault(r):
    """What is wrong with a stream that was played, or "" when nothing is."""
    if r["status"] not in ("PLAYS", "DECODES"):
        return r["status"]
    media = r.get("media") or 0
    if r["status"] == "PLAYS" and media:
        for what in ("black", "silent"):  # a still picture with its sound is a radio or a camera, and SLATE says when both stop
            if (r.get(what) or 0) >= 0.9 * media:
                return what.upper()
    return ""


def later(r, now):
    """When to play it again: soon after a failure, then less and less; tomorrow when it stalled; a week later when it plays."""
    fails = len(r) - len(r.rstrip("0"))
    return now + ([20 * 60, 6 * HOUR, DAY, 3 * DAY, 7 * DAY][min(fails, 5) - 1] if fails else DAY if r.endswith("u") else 7 * DAY)


def record(db, url, status, now, r=None, text=None):
    r, old = r or {}, db.execute("select r from streams where url=?", (url,)).fetchone()
    history = ((old["r"] if old else "") + ("1" if not status else "u" if status == "UNSTABLE" else "0"))[-30:]
    db.execute("insert or ignore into streams(url) values(?)", (url,))
    db.execute("update streams set r=?, status=?, at=?, next=?, seconds=max(seconds,?), size=coalesce(nullif(?,''),size), ttff=coalesce(?,ttff), text=coalesce(?,text) where url=?",
               (history, status or "PLAYS", now, later(history, now), round(r.get("media") or 0), r.get("size") or "", r.get("ttff"), text, url))
    db.commit()


def rank(row):
    order = ("live/pt", "sport/por", "live/fra", "sport/", "live/por", "live/kids", "docs/por", "docs/fra", "movies/por", "movies/fra", "series/por", "series/fra")
    return next((n for n, start in enumerate(order) if row.startswith(start)), len(order))


def due(db, catalog, now):
    """The addresses to play now, the most useful first: what failed, then what was never played two minutes, by rank; the spare ones after the first ones."""
    seen, todo = {s["url"]: s for s in db.execute("select * from streams")}, {}
    for row, i in channels(catalog):
        for n, u in enumerate([i["u"], *i.get("a", [])]):
            s = seen.get(u)
            if not ps.is_youtube(u) and (not s or s["next"] <= now):
                failed = bool(s) and s["r"][-1:] == "0"
                todo.setdefault(u, (not failed, n > 0, bool(s) and s["seconds"] >= h.SECONDS - 5, rank(row), s["at"] if s else 0))
    todo.update({s["url"]: (False, False, False, -1, 0) for s in seen.values() if s["new"] and not s["r"]})  # a replacement is waited for
    return sorted(todo, key=todo.get)


def notice(url):
    """What the pictures of a stream say when it is a card and not the channel, else ""."""
    try:
        video, _, hls = cs.variant(url)
    except cs.PlutoUnavailable as error:
        return False, f"notice check unavailable: {error}"
    folder = STATE / "frames"
    folder.mkdir(parents=True, exist_ok=True)
    key = cs.url_key(url)
    h.ffmpeg(video, hls, "-an", "-vf", "fps=1/8,scale='min(1280,iw)':-2", "-frames:v", "3", "-q:v", "4", "-y", f"{folder}/{key}_%d.jpg", timeout=70)
    pictures = sorted(folder.glob(f"{key}_*.jpg"))
    texts = [re.sub(r"(?m)^\d+ \d+\t", "", t) for t in h.read_text(pictures)]
    for p in pictures[1:]:
        p.unlink()
    said = " | ".join(" ".join(t.split())[:120] for t in texts)
    return sum(bool(h.CARD.search(t)) for t in texts) >= 2, said


def play(db, catalog, now, minutes=10):
    """Plays what is due for some minutes. Returns how many streams were played."""
    todo = due(db, catalog, now)[:60]
    if not todo:
        return 0
    n, why = h.room()
    if not n:  # before anything is asked to anybody
        log(f"paused: {why}")
        return 0
    if not cs.local_network_ok() or h.here() != "PT":
        log("not played: this line is down or does not come out in Portugal")
        return 0
    with contextlib.redirect_stderr(io.StringIO()):
        fast = ps.probe_all(todo, 12)
    if not cs.local_network_ok():
        return 0
    ready, count = [], collections.Counter()
    for u in todo:
        if fast[u]["status"] == "OK":
            ready.append(u)
        else:
            record(db, u, cs.cause(fast[u]["status"], fast[u].get("detail", "")), now)
            count[fast[u]["status"]] += 1
    end, done = time.monotonic() + minutes * 60, 0
    while ready and time.monotonic() < end:
        n, why = h.room()
        if not n:
            log(f"paused: {why}")
            break
        lot, ready = ready[:n], ready[n:]
        with contextlib.redirect_stderr(io.StringIO()):
            results = cs.run_deep(lot, h.SECONDS, n, {u for u in lot if fast[u].get("detail", "").startswith("DASH")})
        fine = [u for u in lot if not fault(results[u])]
        with concurrent.futures.ThreadPoolExecutor(n) as pool:
            cards = dict(zip(fine, pool.map(notice, fine)))
        for u in lot:
            if results[u]["status"] == cs.LOCAL:
                continue
            card, said = cards.get(u, (False, None))
            what = "CARD" if card else fault(results[u])
            record(db, u, what, round(time.time()), results[u], said)
            count[what or "PLAYS"] += 1
            done += 1
    log(f"{sum(count.values())} addresses: {dict(count.most_common())}")
    return done


# ---------------------------------------------------------------- (3) mending

def refused(tv, url):
    """The TV itself could not play it, twice in a row and alone."""
    t = tv.get(url) or {}
    return t.get("r", "").endswith("00") and t.get("status") in TV_REFUSES


def mend(catalog, seen, tv, found):
    """({first address: {"u", "a"}} of the channels to change, [first address] of those with nothing that plays). [seen]: address ->
    its history of 1 (plays), u (stalls), 0; [found]: identity -> validated addresses. The old first address always stays, last: a
    favourite saved with it finds its channel, and it is played again."""
    changed, down = {}, []
    dead = lambda u: seen.get(u, "").endswith("00") or refused(tv, u)  # noqa: E731
    plays = lambda u: seen.get(u, "")[-1:] in ("1", "u") and seen.get(u, "") != "" and not refused(tv, u)  # noqa: E731
    known = {u for _, i in channels(catalog) for u in [i["u"], *i.get("a", [])]}
    for _, i in channels(catalog):
        first, spare = i["u"], i.get("a", [])
        if ps.is_youtube(first):
            continue
        more = [u for u in found.get(ps.identity(i.get("id", "")), []) if u not in known and plays(u)] if i.get("id") else []
        good = [u for u in spare if plays(u)]
        if not dead(first):
            if spare and any(map(dead, spare)) and more:  # a dead spare one gives its place
                a = [u for u in spare if not dead(u)] + more
                changed[first] = {"u": first, "a": a[:3]}
            continue
        best = sorted([*good, *more], key=lambda u: (seen[u].endswith("u"), -min(len(seen[u]) - len(seen[u].rstrip("1")), 3)))
        if not best:
            down.append(first)
            continue
        rest = [u for u in best[1:]] + [u for u in spare if u not in best and not dead(u)]
        changed[first] = {"u": best[0], "a": [*rest[:2], first]}
    return changed, down


def look_for(db, catalog, ctx, now):
    """Validated or authorised addresses for the channels with nothing left, by identity; the ones never played here are filed to be played."""
    seen = {s["url"]: s["r"] for s in db.execute("select url, r from streams")}
    found = collections.defaultdict(list)
    hdb = sqlite3.connect(f"file:{h.STATE}/harvest.db?mode=ro", uri=True, timeout=30)
    hdb.row_factory = sqlite3.Row
    for s in hdb.execute("select * from streams where rights<>'' and valid=1 order by length(r) desc"):
        found[ps.identity(s["into_id"] or s["id"])].append(s["url"])
        if s["url"] not in seen:  # its two minutes were measured by the same tools
            p = json.loads(s["played"])
            db.execute("insert or ignore into streams(url, r, status, at, next, seconds, size, ttff) values(?,?,?,?,?,?,?,?)", (s["url"], s["r"], "PLAYS", p["at"], later(s["r"], p["at"]), p["seconds"], p.get("size", ""), p.get("ttff")))
    hdb.close()
    db.commit()
    _, down = mend(catalog, seen, tv_results(), found)
    wanted = {ps.identity(i["id"]) for _, i in channels(catalog) if i["u"] in set(down) and i.get("id")}
    if wanted and now - h.get(db, "lists") > 12 * HOUR:
        known = {h.provenance.key(u) for _, i in channels(catalog) for u in [i["u"], *i.get("a", [])]}
        with contextlib.redirect_stderr(io.StringIO()):
            _, cand = sources.discover_all(refresh=True)
        for c in cand:
            if ps.identity(c["id"]) in wanted and c["authorised"] and not c["drm"] and not c["headers"] and c["url"].startswith("http") and h.provenance.key(c["url"]) not in known:
                db.execute("insert or ignore into streams(url, new) values(?,1)", (c["url"],))
                db.execute("insert into events values(?,?,?,?)", (now, ps.identity(c["id"]), "candidate", c["url"]))
        h.put(db, "lists", now)
    for ident, url in db.execute("select distinct channel, url from events where what='candidate'"):
        found[ident].append(url)
    return found


def tv_results():
    f = HOME / "tv/results.json"
    return json.loads(f.read_text("utf-8")) if f.is_file() else {}


# ---------------------------------------------------------------- (5) names, ids, logos, rows

def tidy_name(name):
    """The name without flags, dots, superscripts and list marks; anything else of it stays."""
    return " ".join(re.sub(r"ᴴᴰ|ᴿᴬᵂ|[\U0001F000-\U0001FFFF\u2600-\u27BF\uFE0F\u200d]|\[[^\]]*\]", " ", name).split()) or name


def labels(catalog, ctx, logo_ok):
    """{first address: what to correct among n, id, l, row}. A tvg-id is only given when iptv-org has one channel of that name, in the
    same country or, for a channel of no country, itself on a free platform (not Japan's pay Golf Network), and when the catalog does not
    have it: a Brazilian version never takes the id of the American channel."""
    metas, out = ctx["channel_meta"], {}
    free = {ps.base_id(cid) for address, cid in ctx["id_of"].items() if h.GATE.PLATFORMS.search(address.split("/")[0])}
    taken = {ps.base_id(i.get("id", "")).lower() for _, i in channels(catalog)}
    for row, i in channels(catalog):
        fix, cid = {}, i.get("id", "")
        if (n := tidy_name(i["n"])) != i["n"]:
            fix["n"] = n
        base = ps.base_id(cid)
        if base not in metas:
            who = ctx["bearers"].get(h.squeeze(h.clean(i["n"])), set())
            new = next(iter(who)) if len(who) == 1 else ""
            home = ps.country(cid)
            if new and new.lower() not in taken and (metas[new]["country"].lower() == home if home else base.endswith(".fast") and new in free):
                fix["id"] = new + ("@" + cid.split("@")[1] if "@" in cid else "")
                taken.add(new.lower())
        base = ps.base_id(fix.get("id", cid))
        if not i.get("l") or logo_ok.get(i["l"]) == 0:
            logo = ctx["logos"].get(base, "")
            if logo and logo != i.get("l") and logo_ok.get(logo) != 0:
                fix["l"] = logo
        if row in ("live/int", "live/other") and base in metas:  # filed as general though the database knows better
            cats = [c.title() for c in metas[base].get("categories") or []]
            theme = next((ps.THEMES[c] for c in cats if c in ps.THEMES), None)
            special = next((ps.LIVE_ROWS[c] for c in cats if c in ps.LIVE_ROWS), None)
            where = f"{theme}/int" if theme else {"kids": "live/kids_int", "news": "live/news"}.get(special)  # as ps.row_of(): the music row is for Portuguese and French
            if where and where != row:
                fix["row"] = where
        if fix:
            out[i["u"]] = fix
    return out


def look_at_logos(db, catalog, ctx, now, n=150):
    """Whether the logos answer with a picture, a few at a time, each one every two weeks; a logo that failed, two days later."""
    at = {r["url"]: r for r in db.execute("select * from logos")}
    urls = {i["l"] for _, i in channels(catalog) if i.get("l", "").startswith("http")} | {ctx["logos"].get(ps.base_id(i.get("id", "")), "") for _, i in channels(catalog)} - {""}
    todo = sorted((u for u in urls if u not in at or now - at[u]["at"] > (14 * DAY if at[u]["ok"] else 2 * DAY)), key=lambda u: at[u]["at"] if u in at else 0)[:n]

    def answers(u):
        code, _, kind, body = ps.fetch(u, 1 << 16)
        head = body[:300].lstrip().lower()
        picture = head[:4] in (b"\x89png", b"riff", b"gif8") or head[:3] == b"\xff\xd8\xff" or b"<svg" in head
        return 1 if code == 200 and picture else 0 if code in (404, 410) or code == 200 else -1  # a refusal or a time-out proves nothing
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        for u, ok in zip(todo, pool.map(answers, todo)):
            if ok >= 0 or u not in at:
                db.execute("insert or replace into logos values(?,?,?)", (u, abs(ok), now))
    db.commit()
    return len(todo)


# ---------------------------------------------------------------- (6) delivery

def apply(catalog, fixes):
    """Puts the repairs in a catalog, by first address. A channel only ever moves, changes or gains; none is removed. Returns how many changed."""
    n, rows, moved = 0, {(r["cat"], r["row"]): r for r in catalog["rows"]}, []
    for r in catalog["rows"]:
        kept = []
        for i in r["items"]:
            fix = fixes.get(i["u"])
            if not fix:
                kept.append(i)
                continue
            n += 1
            for k in ("n", "id", "l", "u", "a"):
                if k in fix:
                    i[k] = fix[k]
            where = tuple(fix.get("row", "").split("/"))
            if len(where) == 2 and where != (r["cat"], r["row"]):
                moved.append((where, i))
            else:
                kept.append(i)
        r["items"] = kept
    for where, i in moved:
        if where not in rows:
            rows[where] = {"cat": where[0], "row": where[1], "items": []}
            catalog["rows"].append(rows[where])
        rows[where]["items"].append(i)
    catalog["rows"] = [r for r in catalog["rows"] if r["items"]]
    return n


def health(db, catalog, tv, now):
    """The health file of the app: the last result of each address played or probed in the week; what the TV refused is not playable."""
    s = {}
    urls = {u for _, i in channels(catalog) for u in [i["u"], *i.get("a", [])]}
    for r in db.execute("select url, r, status, at from streams where r<>''"):
        if r["url"] in urls and now - r["at"] < 7 * DAY:
            once = r["r"].endswith("0") and not r["r"].endswith("00")  # one failure is no proof: it is played again within the hour
            s[cs.url_key(r["url"])] = tv[r["url"]]["status"] if refused(tv, r["url"]) else "UNSTABLE" if once and len(r["r"]) > 1 else r["status"]
    return {"v": 1, "vantage": "home-pt", "checked": now * 1000, "s": dict(sorted(s.items()))}


def write(catalog, fixes, state):
    MANIFEST.write_text(json.dumps(fixes, ensure_ascii=False, indent=1, sort_keys=True) + "\n", "utf-8")
    (ROOT / CATALOG).write_text(json.dumps(catalog, ensure_ascii=False, separators=(",", ":")) + "\n", "utf-8")
    (ROOT / HEALTH).write_text(json.dumps(state, separators=(",", ":")) + "\n", "utf-8")


def tests():
    for step in (["tools/registry.py", "--catalog", CATALOG, "--out", REGISTRY], ["-m", "unittest", "discover", "-s", "tools/tests", "-p", "test_*.py"]):
        r = h.run([sys.executable, *step], 900)
        if r.returncode:
            raise RuntimeError(f"{' '.join(step[:2])}: {r.stderr.strip()[-300:]}")


def take_in():
    """Merges the branch below when it moved. The catalog, the registry and the health file are made again from it: theirs is taken as it is."""
    if h.git("status", "--porcelain", "--untracked-files=no"):
        raise RuntimeError("local changes in this working copy: a person looks")
    if not h.run(["git", "merge-base", "--is-ancestor", BELOW, "HEAD"]).returncode:
        return False
    if h.run(["git", "merge", "--no-edit", "-q", BELOW]).returncode:
        files = h.git("diff", "--name-only", "--diff-filter=U", check=False).split()
        if not files or set(files) - {CATALOG, REGISTRY, HEALTH}:
            h.run(["git", "merge", "--abort"])
            raise RuntimeError(f"{BELOW} does not combine by itself: {files or '?'}")
        h.git("checkout", "--theirs", "--", *files)
        h.git("add", "--", *files)
        h.git("commit", "-q", "--no-edit")
    log(f"{BELOW} taken in")
    return True


def deliver(db, ctx, now):
    """Two hours apart at least: the repairs of the moment on the catalog below, tested, committed, pushed."""
    if now - h.get(db, "delivered") < 2 * HOUR:
        return
    take_in()
    head = h.git("rev-parse", BELOW)
    new = head != h.get(db, "base", "")
    catalog, tv = below(), tv_results()
    seen = {s["url"]: s["r"] for s in db.execute("select url, r from streams")}
    changed, down = mend(catalog, seen, tv, look_for(db, catalog, ctx, now))
    fixes = labels(catalog, ctx, {r["url"]: r["ok"] for r in db.execute("select url, ok from logos")})
    for u, fix in changed.items():
        fixes[u] = {**{k: v for k, v in fixes.get(u, {}).items() if k != "id"}, **fix}  # never a new address and a new id at once: the favourites follow by one of them
    before = json.loads(MANIFEST.read_text("utf-8")) if MANIFEST.is_file() else {}
    size = len(channels(catalog))
    if fixes == before and not new and now - h.get(db, "delivered") < DAY and set(down) == set(h.get(db, "down", [])):
        return
    if len(down) > size / 10:
        raise RuntimeError(f"{len(down)} channels of {size} down: this line or this computer more likely than the channels; nothing delivered")
    old = {f: (ROOT / f).read_bytes() if (ROOT / f).is_file() else None for f in (CATALOG, REGISTRY, HEALTH, str(MANIFEST.relative_to(ROOT)))}
    apply(catalog, fixes)
    write(catalog, fixes, health(db, catalog, tv, now))
    try:
        tests()
    except Exception:
        for f, was in old.items():
            (ROOT / f).write_bytes(was) if was is not None else (ROOT / f).unlink(missing_ok=True)
        raise
    for u in set(changed) - {k for k, v in before.items() if "u" in v and v["u"] != k}:
        if changed[u]["u"] != u:
            db.execute("insert into events values(?,?,?,?)", (now, next(i["n"] for _, i in channels(below()) if i["u"] == u), "mended", changed[u]["u"]))
    h.put(db, "down", down)
    h.git("add", "--", *old)
    f = figures(db, catalog, fixes, down)
    h.git("commit", "-q", "-m", f"Catalog repaired: {f['mended']} channels on another source, {f['corrected']} entries corrected, {f['down']} hidden\n\nPlayed from the home line (tools/repair.py).", "--", *old)
    h.push()
    h.put(db, "delivered", now)
    h.put(db, "base", head)
    (HOME / "repair/tv.txt").write_text("".join(f"{changed[u]['u']}\t{i['n']}\n" for _, i in channels(below()) if (u := i["u"]) in changed and changed[u]["u"] != u), "utf-8")
    log(f"delivered: {f}")


# ---------------------------------------------------------------- figures

def figures(db, catalog, fixes, down):
    s = {r["url"]: r for r in db.execute("select * from streams")}
    all_ = channels(catalog)
    works = lambda i: any((x := s.get(u)) and x["r"][-1:] in ("1", "u") for u in [i["u"], *i.get("a", [])])  # noqa: E731
    long = sum(bool((x := s.get(i["u"])) and x["seconds"] >= h.SECONDS - 5) for _, i in all_)
    kinds = collections.Counter(k for f in fixes.values() for k in ("n", "id", "l", "row") if k in f)
    return {"channels": len(all_), "works": sum(works(i) for _, i in all_), "unstable": sum(bool((x := s.get(i["u"])) and x["r"].endswith("u")) for _, i in all_), "long": long,
            "mended": sum("u" in v and v["u"] != u for u, v in fixes.items()), "corrected": sum(bool(set(f) & {"n", "id", "l", "row"}) for f in fixes.values()), "names": kinds["n"], "ids": kinds["id"], "logos": kinds["l"], "rows": kinds["row"],
            "down": len(down), "spares": sum(len(i.get("a", [])) for _, i in all_), "with_spare": sum(bool(i.get("a")) for _, i in all_),
            "faults": dict(collections.Counter(s[i["u"]]["status"] for _, i in all_ if i["u"] in s and s[i["u"]]["r"][-1:] == "0").most_common(12)), "played": sum(r["seconds"] >= h.SECONDS - 5 for r in s.values())}


def report(db, ctx, now):
    catalog = json.loads((ROOT / CATALOG).read_text("utf-8"))
    fixes, down = json.loads(MANIFEST.read_text("utf-8")) if MANIFEST.is_file() else {}, h.get(db, "down", [])
    f, name = figures(db, catalog, fixes, down), {i["u"]: i["n"] for _, i in channels(below())}
    harvest = json.loads((h.STATE / "bilan.json").read_text("utf-8")) if (h.STATE / "bilan.json").is_file() else {}
    tv = tv_results()
    known = sqlite3.connect(f"file:{h.STATE}/harvest.db?mode=ro", uri=True, timeout=30).execute("select count(*) from streams where identity not in ('','wrong','other')").fetchone()[0]
    played_tv = {u for u, t in tv.items() if t["at"] > 0}
    bad_tv = [u for u, t in tv.items() if t["r"].endswith("00")]
    mended = [f"- {name.get(u, '?')} : {v['u'][:90]}" for u, v in fixes.items() if "u" in v and v["u"] != u]
    stamp = time.strftime("%Y-%m-%d %H:%M")
    table = f"""| Mesure | Nombre |
|---|---:|
| Chaînes du catalogue | {f['channels']} |
| Fonctionnelles (la première adresse ou un secours joue) | {f['works']} |
| dont coupures relevées | {f['unstable']} |
| Première adresse jouée 120 s | {f['long']} |
| **Chaînes réparées** (passées sur une autre source) | **{f['mended']}** |
| **Fiches corrigées** (noms {f['names']}, tvg-id {f['ids']}, logos {f['logos']}, rubriques {f['rows']}) | **{f['corrected']}** |
| Sources de secours, chaînes qui en ont | {f['spares']}, {f['with_spare']} |
| Masquées, rejouées à 20 min, 6 h, 1, 3 et 7 jours | {f['down']} |"""
    faults = ", ".join(f"{k} {v}" for k, v in f["faults"].items()) or "aucun"
    hidden = "\n".join(f"- {name.get(u, '?')} : {u[:90]}" for u in down) or "Aucune."
    (STATE / "BILAN.md").write_text(f"# Réparation du catalogue, {stamp}\n\n{table}\n\nÉchecs de la première adresse au dernier essai : {faults}.\n\n## Réparées\n\n" + ("\n".join(mended) or "Aucune pour le moment.") + f"\n\n## Masquées pour le moment\n\n{hidden}\n", "utf-8")
    (STATE / "bilan.json").write_text(json.dumps({**f, "at": stamp}, ensure_ascii=False, indent=1))
    (HOME / "BILAN.md").write_text(f"""# IPTV4FREE, les trois missions, {stamp}

| | Nombre |
|---|---:|
| Nouvelles chaînes fonctionnelles | {len(harvest.get('new_channels', []))} |
| Chaînes réparées | {f['mended']} |
| Flux reconnus (texte, logo, son, page officielle, œil) | {known} |
| Sources de secours ajoutées | {harvest.get('spares', 0)} |
| Adresses jouées sur la vraie TV | {len(played_tv)} |
| **Restent à résoudre :** chaînes masquées | {f['down']} |
| flux lus mais à reconnaître | {harvest.get('to_look_at', 0)} |
| échecs confirmés sur la TV | {len(bad_tv)} |

Détails : `harvest/BILAN.md`, `repair/BILAN.md`, `tv/BILAN.md`, dans `{HOME}`.
""", "utf-8")
    told = h.get(db, "told", {})
    if now - told.get("at", 0) < 6 * HOUR:
        return
    body = h.run(["gh", "pr", "view", "--json", "body", "-q", ".body"]).stdout.strip()
    if body:
        en = f"""<!-- repair:start -->
## State of the catalog ({stamp}, written by `tools/repair.py`)

| | |
|---|---:|
| Channels | {f['channels']} |
| Working, first address or a spare one | {f['works']} |
| First address played for two minutes | {f['long']} |
| **On another source than before** | **{f['mended']}** |
| Entries corrected (names {f['names']}, ids {f['ids']}, logos {f['logos']}, rows {f['rows']}) | {f['corrected']} |
| Hidden for now, played again later | {f['down']} |

Failures of first addresses at their last check: {faults.replace('aucun', 'none')}.
<!-- repair:end -->"""
        h.run(["gh", "pr", "edit", "--body-file", "-"], stdin=en + "\n\n" + re.sub(r"<!-- repair:start -->.*?<!-- repair:end -->\n*", "", body, flags=re.S))
    if sys.platform == "darwin":
        h.run(["osascript", "-e", f'display notification "{len(harvest.get("new_channels", []))} nouvelles, {f["mended"]} réparées, {f["down"]} masquées, {len(played_tv)} adresses jouées sur la TV" with title "IPTV4FREE, les trois missions"'])
    h.put(db, "told", {"at": now})


# ---------------------------------------------------------------- the job

def bring_in(db):
    """The playbacks of the last days (tools/check_streams.py): what failed or was short is played first, nothing twice for nothing."""
    files = [HOME / "runs/20261222-iptv/fusion/history-home-pt.json", HOME / "health/history-home-pt.json"]
    f = next((f for f in files if f.is_file()), None)
    if h.get(db, "imported") or not f:
        return
    for u, e in json.loads(f.read_text("utf-8")).items():
        p = e.get("played") or {}
        r = e.get("r", "")[-30:]
        if p.get("status") == "UNSTABLE" and r.endswith("1"):
            r = r[:-1] + "u"
        s = round(p.get("seconds") or 0)
        db.execute("insert or ignore into streams(url, r, status, at, next, seconds, size, ttff) values(?,?,?,?,?,?,?,?)",
                   (u, r, "PLAYS" if e.get("status") == "OK" and p else e.get("status", ""), e.get("checked", 0), later(r, e.get("checked", 0)) if s >= h.SECONDS - 5 and r.endswith("1") else 0, s, p.get("size", ""), p.get("ttff")))
    h.put(db, "imported", True)
    log("playbacks of the last days brought in")


def one_round(db):
    now, busy = round(time.time()), 0
    ctx, catalog = h.context(False), json.loads((ROOT / CATALOG).read_text("utf-8"))
    for name, step in (("play", lambda: play(db, catalog, round(time.time()))), ("logos", lambda: look_at_logos(db, catalog, ctx, now)), ("deliver", lambda: deliver(db, ctx, round(time.time()))), ("report", lambda: report(db, ctx, round(time.time())))):
        try:
            done = step() or 0
            busy += done if name == "play" else 0  # the logos alone are no reason to come back within the minute
        except Exception as e:  # logged, and the next step still runs
            db.rollback()
            log(f"{name} failed: {type(e).__name__}: {str(e)[:300]} ({traceback.extract_tb(e.__traceback__)[-1].lineno})")
    return busy


def work(rounds):
    STATE.mkdir(parents=True, exist_ok=True)
    lock = open(STATE / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("already running")
        return 0
    os.nice(10)
    h.log = log  # what the borrowed functions say goes to this log
    log(f"started, process {os.getpid()}")
    db, n = database(), 0
    bring_in(db)
    while True:
        busy = one_round(db)
        n += 1
        for f in sorted((STATE / "logs").glob("repair-*.log"))[:-14]:
            f.unlink()
        if rounds and n >= rounds:
            return 0
        time.sleep(20 if busy else 600)


def job(what):
    plist, target = Path.home() / f"Library/LaunchAgents/{LABEL}.plist", f"gui/{os.getuid()}"
    if what == "status":
        r = h.run(["launchctl", "print", f"{target}/{LABEL}"])
        print("\n".join(l.strip() for l in r.stdout.splitlines() if re.search(r"^\s*(state|pid|runs|last exit code) =", l)) or "not installed")
        print((STATE / "BILAN.md").read_text("utf-8") if (STATE / "BILAN.md").is_file() else "no figures yet")
        return 0
    h.run(["launchctl", "bootout", f"{target}/{LABEL}"])
    if what == "remove":
        plist.unlink(missing_ok=True)
        print("removed; the state stays in", STATE)
        return 0
    python = Path("/Library/Frameworks/Python.framework/Versions/3.13/bin/python3.13")  # under launchd, the one that may read ~/Documents
    (STATE / "logs").mkdir(parents=True, exist_ok=True)
    with plist.open("wb") as f:
        plistlib.dump({"Label": LABEL, "ProgramArguments": [str(python if python.is_file() else sys.executable), str(Path(__file__).resolve()), "run"],
                       "RunAtLoad": True, "KeepAlive": {"SuccessfulExit": False}, "ThrottleInterval": 60,
                       "EnvironmentVariables": {"PATH": f"{Path.home()}/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"},
                       "StandardOutPath": "/dev/null", "StandardErrorPath": str(STATE / "logs/stderr.txt")}, f)
    r = h.run(["launchctl", "bootstrap", target, plist])
    print(r.stderr.strip() or f"installed: starts at login, restarts after a crash. Figures: {STATE / 'BILAN.md'}")
    return r.returncode


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="what", required=True)
    for name in ("install", "remove", "status"):
        sub.add_parser(name)
    sub.add_parser("run").add_argument("--rounds", type=int, default=0, help="stop after that many (default: never)")
    p = sub.add_parser("apply")
    p.add_argument("catalog", type=Path)
    p.add_argument("out", type=Path)
    a = ap.parse_args(argv)
    if a.what == "run":
        return work(a.rounds)
    if a.what == "apply":
        catalog = json.loads(a.catalog.read_text("utf-8"))
        n = apply(catalog, json.loads(MANIFEST.read_text("utf-8")))
        a.out.write_text(json.dumps(catalog, ensure_ascii=False, separators=(",", ":")) + "\n", "utf-8")
        print(f"{n} channels changed -> {a.out}")
        return 0
    return job(a.what)


if __name__ == "__main__":
    sys.exit(main())
