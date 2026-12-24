#!/usr/bin/env python3
"""Goes through every channel of a line-up that has no free source yet, one by one, and keeps what was searched and what came of it.

    python3 tools/review.py start                      # one row per channel left by tools/lineup.py, never written twice
    python3 tools/review.py names|platforms|lists      # who it is; the free line-ups of the platforms; the public lists
    python3 tools/review.py sites|youtube|browser|repos|play [--minutes 60]   # each may run beside the others, and goes on where it stopped
    python3 tools/review.py run --minutes 600          # those five side by side, started again when they fall
    python3 tools/review.py answers FILE               # what somebody found: names [{n, id, kind, now, ...}] or offers [{channel(s), offers}]
    python3 tools/review.py status | report

No step skips a channel because its brand is sold by subscription. A step already done for a channel is not done again; what
failed for a passing reason comes back after 1, 6 and 24 hours. Everything is in review.db, next to the line-up and outside
the repository, written after each answer: stopping loses the request in progress. The streams found go through the harvest's
own gate, two minutes of playback and recognition (docs/HARVEST.md, docs/LINEUP.md). Never uses adb.
"""
import argparse
import collections
import concurrent.futures
import csv
import datetime
import fcntl
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_streams as cs  # noqa: E402
import harvest as hv  # noqa: E402
import lineup as lu  # noqa: E402
import probe_streams as ps  # noqa: E402
import provenance  # noqa: E402
import registry  # noqa: E402
import sources  # noqa: E402
import sport_watch as sw  # noqa: E402

PLATFORMS = ps.CACHE / "platforms"  # <platform>_<country>.m3u and aps-<platform>.m3u: names only, an address still passes the gate
HOUR = 3600
SCHEMA = """
create table if not exists channels(n integer primary key, name text, grp text, copies int, was text, was_why text, id text default '', norm text default '', country text default '',
  kind text default '', now text default '', site text default '', youtube text default '', note text default '', was_id text default '', unique(name, grp, was_id));
create table if not exists searches(n int, what text, at int, result text, detail text default '', next int default 0, tries int default 1, primary key(n, what));
create table if not exists offers(ref text, url text, kind text, same int, name text, terms text default '', portugal text default '', proof text default '', status text default '', detail text default '', at int, primary key(ref, url));
"""
# "ELIT SINEMA 2", "KURD MOVIES 1", "SHQIP KOMEDI": films in a loop under a genre's name, on a reseller's own server
LOOP = re.compile(r"(?i)\b(movies?|films?|cinemas?|sinema|aflam|filma|seriale?s?|dizi|kom[ae]di|comedy|horror|western|a[ck][ts]ion|drama|thriller|vizyon|netflix|box office|mosalsalat|musl?salat|hekayat|24/7)\b")


def database(label):
    db = sqlite3.connect(lu.folder(label) / "review.db", timeout=60, isolation_level=None)  # each answer written at once: no step holds the others up
    db.row_factory = sqlite3.Row
    db.execute("pragma journal_mode=wal")
    db.executescript(SCHEMA)
    return db


def start(label):
    """The channels the line-up's first comparison left without a free source. Run again, it adds nothing."""
    db, old = database(label), json.loads((lu.folder(label) / "matches-4.1.json").read_text("utf-8"))
    for m in old:
        if m["state"] in (lu.PAY, lu.NONE, lu.UNKNOWN):
            db.execute("insert or ignore into channels(name, grp, copies, was, was_why, id, was_id, country) values(?,?,?,?,?,?,?,?)", (m["name"], m["group"], m["copies"], m["state"], m["reason"], m["id"], m["id"], m.get("country", "")))
    db.commit()
    return db.execute("select count(*) from channels").fetchone()[0]


def filed(db, n, what, result, detail="", failed=False):
    """What a search gave. A passing failure is due again after 1, 6, then 24 hours; the rest is done once."""
    tries = (db.execute("select tries from searches where n=? and what=?", (n, what)).fetchone() or [0])[0] + 1
    db.execute("insert or replace into searches values(?,?,?,?,?,?,?)", (n, what, round(time.time()), result, detail[:600], round(time.time()) + [1, 6, 24][min(tries, 3) - 1] * HOUR if failed and tries < 5 else 0, tries))


def due(db, what, where="1", order="c.n"):
    return db.execute(f"select c.* from channels c left join searches s on s.n=c.n and s.what=? where ({where}) and (s.n is null or s.next>0 and s.next<=?) order by {order}", (what, time.time())).fetchall()


# who comes first: the owner's order of 2026-12-24 (Portuguese sport, DAZN, beIN; other sport; Portugal, France, children; the rest)
FIRST = """case when c.name like 'sport tv%' or c.name like 'sporttv%' or c.name like '%dazn%' or c.name like 'bein%' or c.name like 'be in%' then 0
 when c.name like '%sport%' or c.name like 'espn%' or c.name like '%ufc%' or c.name like '%box%' or c.name like '%fight%' or c.name like 'benfica%' then 1
 when c.grp like '%PORTUGAL' or c.grp like '%FRANCE' or c.name like '%disney%' or c.name like '%nick%' or c.name like '%cartoon%' or c.name like '%kids%' or c.name like '%junior%' then 2 else 3 end, c.n"""


# ---------------------------------------------------------------- who it is

def names(db, label):
    """The tvg-id (iptv-org's, else Wikidata's), present name, site and YouTube account of each channel."""
    base = hv.Base(json.loads(lu.CATALOG.read_text("utf-8")))
    known, told = lu.who({ps.base_id(i["id"]) for i in base.items if i.get("id")} | set(lu.streams_of(sources.context(False))[1])), lu.told(label)
    found = {}
    for r in json.loads((lu.folder(label) / "lineup.json").read_text("utf-8")):  # the rows themselves: their prefix tells the country
        name, group, prefix = lu.tidy(r, known.known)
        found.setdefault((name, r["group"]), known.find(name, group, prefix))
    for c in db.execute("select * from channels").fetchall():
        said = told.get(f"{c['grp']}|{c['name']}")
        cid = said if said is not None else c["id"] if c["was"] != lu.UNKNOWN else found.get((c["name"], c["grp"]), "")
        m = known.meta.get(cid) or {}
        kind = c["kind"] if said is not None or c["kind"] and not cid else "closed" if m.get("closed") else "channel" if cid else ""
        db.execute("update channels set id=?, norm=?, kind=?, now=?, site=?, youtube=? where n=?", (cid, (lu.spellings(c["name"]) or [""])[0], kind, m.get("name") or c["now"], (m.get("website") or c["site"] or "").replace("http://", "https://", 1), m.get("youtube") or c["youtube"], c["n"]))
        filed(db, c["n"], "names", "found" if cid else "nothing", (f"{'recognised by hand' if said else 'Wikidata' if cid.startswith('Q') else 'iptv-org'}: {m.get('name', '')}" + (f", closed {m['closed']}" if m.get("closed") else "")) if cid
              else "no channel of that name in this country in the iptv-org database nor in Wikidata")
    db.commit()
    return dict(db.execute("select kind, count(*) from channels group by kind").fetchall())


# ---------------------------------------------------------------- the platforms' free line-ups, and the public lists

def line_ups():
    """Every channel of the saved line-ups: plain name -> [(platform and country, name, entry)]."""
    out = collections.defaultdict(list)
    for f in sorted(PLATFORMS.glob("*.m3u")):
        for c in ps.parse_m3u(f.read_text("utf-8", "replace"), f.stem.removeprefix("aps-")):
            c["name"] = hv.clean(sources.Lineup.NOISE.sub("", c["name"]))
            if len(ps.plain_name(c["name"])) > 1:
                out[ps.plain_name(c["name"])].append((c["source"], c["name"], c))
    return out


def bare(url):
    """A platform's address without what each viewer's TV fills in for the advertisers, unless it says which channel it is."""
    return url.partition("?")[0] if sources.Harvested.PLATFORMS.search(ps.host_of(url)) and not sources.CHANNEL.search(url) else url


def brand(name):
    """The words that make a sold brand ("Canal+", "Nickelodeon"), or ""."""
    m = ps.PROTECTED.match(name) or lu.BRANDS.match(name)
    return re.sub(r"[\d+ ]+$", "", ps.plain_name(re.sub(r"(?i)\b(sports?|\d+|max|hd)\b.*$", "", m[0]) or m[0])) if m else ""


def platforms(db, label):
    """The free line-ups of the platforms, country by country: this very channel, else the brand's free versions, which are other channels."""
    index, (streams, base, ctx, _) = line_ups(), lu.bench(label)
    total, n = len(list(PLATFORMS.glob("*.m3u"))), collections.Counter()
    versions = collections.defaultdict(list)
    for k, l in index.items():
        for b in {k[:i] for i in range(4, len(k) + 1)}:
            versions[b].append((l[0][1], sorted({p for p, _, _ in l})))
    for c in due(db, "platforms"):
        same = [e for name in {c["name"], c["now"]} if name for e in index.get(ps.plain_name(name), ())]
        word = brand(c["now"] or c["name"]) or brand(c["name"])
        other = sorted(versions.get(word, []) if len(word) > 3 else [])[:40]
        for _, _, e in same:
            if c["id"] and "://jmp2.uk" not in e["url"]:
                n[hv.offer(streams, base, ctx, {**e, "id": c["id"], "url": bare(e["url"])}, "https://" + e["source"])] += 1
        for name, where in other:
            db.execute("insert or ignore into offers(ref, url, kind, same, name, portugal, detail, at) values(?,?,?,?,?,?,?,?)", (c["id"] or f"n{c['n']}", "platform:" + ps.plain_name(name), "fast", 0, name, "unknown", ", ".join(where)[:300], round(time.time())))
        filed(db, c["n"], "platforms", "found" if same else "version" if other else "nothing",
              ("; ".join(sorted({f"{name} ({p})" for p, name, _ in same}))) if same else ("free channels of the brand: " + ", ".join(x for x, _ in other)) if other else f"in none of {total} line-ups")
    streams.commit()
    db.commit()
    return dict(n)


def lists(db, label):
    """The streams the public lists have under this channel, and which of them the origin rule lets play."""
    streams, base, ctx, wanted = lu.bench(label)
    known, may = lu.streams_of(ctx)
    spelt = collections.defaultdict(list)  # a channel no database names may still be in a list
    for a in sources.PUBLIC:
        if not isinstance(a, sources.Harvested):
            for e in a.entries(False):
                spelt[ps.plain_name(e["name"])].append(e)
    n = collections.Counter()
    for c in due(db, "lists"):
        found = known.get(c["id"], []) if c["id"] else []
        if c["id"] and c["id"] not in wanted and c["kind"] != "closed":
            wanted[c["id"]] = 5  # recognised since the last comparison
        for e in found:
            n[hv.offer(streams, base, ctx, {**e, "url": bare(e["url"])}, "https://github.com/iptv-org/iptv" if e["source"] == "iptv-org" else e["source"])] += 1
        near = [] if c["id"] else spelt.get(ps.plain_name(c["name"]), [])
        item = base.channel.get(c["id"].lower()) if c["id"] else None
        filed(db, c["n"], "lists", "catalog" if item else "allowed" if may.get(c["id"]) else "unproven" if found else "name" if near else "nothing",
              f"in the catalog as {item['n']}" if item else f"{len(found)} stream(s) listed, {len(may.get(c['id'], []))} with a proven origin" if found
              else "listed under this name: " + ", ".join(sorted({e["id"] or e["source"] for e in near}))[:200] if near else "in none of the lists")
    streams.commit()
    db.commit()
    return dict(n)


# what the platforms call the kinds of channels, in their countries' languages; the first that fits
GENRES = [(k, re.compile(w, re.I)) for k, w in (
    ("Kids", r"\bkids|bambini|niñ|infantil|jeunesse|\bbarn|børn|enfant|nickelodeon|teen|animation|animaz|어린이"), ("Sports", r"sport|deport|esporte|calcio|fu(ß|ss)ball|스포츠|motori?\b"),
    ("News", r"news|notici|notíci|actualit|nachrichten|nyheter|뉴스"), ("Music", r"mu[sz]i|músic|musik|ambien|음악|relax"),
    ("Documentary", r"docu|doku|natu|history|science|wissen|curios|animals|시사|infotain|travel|voyage|viaj|viagg"), ("Movies", r"movie|film|cin[eé]|pel[ií]cula|western|영화|filme"),
    ("Series", r"seri|séri|drama|novela|sitcom|crim|polici|드라마|anime|sci-?fi|comed|coméd|komed|humor|paranormal|overnat|horror|investig|classic tv|retr|star trek|mtv"))]
SPOKEN = {**dict.fromkeys("gb us ca au nz ie".split(), "eng"), **dict.fromkeys("es mx ar cl co pe".split(), "spa"), **dict.fromkeys("de at".split(), "deu"), "fr": "fra", "br": "por", "pt": "por", "it": "ita", "nl": "nld", "se": "swe", "no": "nor", "dk": "dan", "fi": "fin", "kr": "kor", "ch": "", "in": ""}
NORTH = ("swe", "nor", "dan", "fin", "nld")
GROWN = re.compile(r"(?i)erotic|\beros\b|passione|sinnlich|\bsexy?\b|playboy|adult|after dark|xxx|legami letali|charme")
COUNTRY = re.compile(r"^(?:samsungtvplus_|plutotv_)(\w\w)$|^(?:aps-)?(\w\w)lg$")
SEVERAL = re.compile(r"(?i)\b(english|inglés|en español|espa[nñ]ol|fran[cç]ais|deutsch|italiano|portugu[eê]s|hindi|arabic|عرب)\b")


def final(url, opener=None):
    """Where a third party's short link to a Samsung TV Plus channel leads: the platform's own address, without the viewer's blanks."""
    class Stop(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    try:
        (opener or urllib.request.build_opener(Stop)).open(urllib.request.Request(url, headers={"User-Agent": ps.UA}), timeout=10)
    except urllib.error.HTTPError as e:
        to = e.headers.get("Location") or ""
        return to.partition("?")[0] if to.startswith("https://") else ""
    except OSError:
        return ""
    return ""


def extra(db, label, until):
    """The channels of the platforms' national line-ups (Samsung TV Plus, Pluto TV, LG Channels) the catalog does not have, filed for two
    minutes of playback after the line-up's own; and, for a channel it has without any spare source, the platforms' copies."""
    streams, base, ctx, _ = lu.bench(label)
    streams.execute("create table if not exists resolved(link text primary key, url text, at int)")
    done, n, seen, todo = dict(streams.execute("select link, url from resolved")), collections.Counter(), set(), []
    for f in sorted(PLATFORMS.glob("*.m3u"), key=lambda f: (f.stem[-2:] not in ("fr", "br") and f.stem[4:6] not in ("fr", "br", "pt"), f.stem)):
        m = COUNTRY.match(f.stem.removeprefix("aps-") if f.stem.endswith("lg") else f.stem)
        if not m:
            continue
        cc, platform = m[1] or m[2], "Samsung TV Plus" if f.stem.startswith("samsung") else "Pluto TV" if f.stem.startswith("pluto") else "LG Channels"
        for c in ps.parse_m3u(f.read_text("utf-8", "replace"), platform):
            name = " ".join(re.sub(r"^\d+\s+", "", hv.clean(sources.Lineup.NOISE.sub("", c["name"]))).split())
            plain, lang = ps.plain_name(name), SPOKEN.get(cc, "")
            if said := SEVERAL.search(name):
                lang = {"e": "eng", "i": "eng", "f": "fra", "d": "deu", "p": "por", "h": "hin", "a": "ara"}.get(said[1][0].lower(), lang) if not re.match("(?i)en esp|espa", said[1]) else "spa"
            if len(plain) < 2 or c["drm"] or GROWN.search(name + " " + c["group"]) or ps.sanctioned(name, c["url"]) or not lang and cc not in ("ch", "in"):
                n["left out"] += 1
                continue
            lang = lang or ctx["lang_of"].get(c["url"]) or "eng"
            said = f"{c['group']} {name}"
            kind = next((k for k, w in GENRES if w.search(c["group"])), None) or hv.kind(name, said)
            if kind == "Sports" and lang not in ("fra", "por"):
                lang = "eng"  # the same international feed everywhere, but in the two languages of this house
            cid = ctx["id_named"].get((plain, "uk" if cc == "gb" else cc)) or (ctx["id_index"].get(plain, "") if lang in ctx["langs_of"].get(ps.base_id(ctx["id_index"].get(plain, "")), ()) else "") or (f"{plain}.fast" if lang == "eng" else f"{plain}.{cc}")
            item, _ = base.find(cid, name)
            if (cid, platform) in seen or item and (len(item.get("a", [])) > 0 or ps.is_youtube(item["u"])):
                n["known"] += 1
                continue
            seen.add((cid, platform))
            if lang in NORTH:  # one copy for the five countries, and none of a channel somebody else gives
                if (plain, "north") in seen or base.name.get(plain):
                    continue
                seen.add((plain, "north"))
            # sport, then French and Portuguese, then children, each right after the line-up's own (lineup.rank); the rest of the world after it
            rank = 12 + (lang not in ("fra", "por")) if item else 1.5 if kind == "Sports" else 3.5 if lang in ("fra", "por") else 4.5 if kind == "Kids" else 9 if lang == "eng" and kind != "General" else 10 if lang in ("eng", "spa", "ita") else 11
            todo.append((rank, {"id": item["id"] if item and item.get("id") else cid, "name": item["n"] if item else name, "grp": kind, "lang": lang, "logo": c["logo"] if c["logo"].startswith("https://") else "", "link": c["url"], "upstream": f"{platform} ({cc.upper()})"}))
    todo.sort(key=lambda t: t[0])
    links = [t["link"] for _, t in todo if "jmp2.uk/stvp-" in t["link"] and t["link"] not in done]
    hv.log(f"review, platforms: {len(todo)} streams to file, {len(links)} addresses to ask for; {dict(n)}")
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        for i in range(0, len(links), 60):
            if time.monotonic() > until:
                break
            lot = links[i:i + 60]
            for link, url in zip(lot, pool.map(final, lot)):
                done[link] = url
                streams.execute("insert or replace into resolved values(?,?,?)", (link, url, round(time.time())))
            streams.commit()
    copies = collections.Counter()
    for rank, t in todo:
        copies[t["id"]] += 1
        if copies[t["id"]] > 3:  # the channel and two spares: enough to choose from
            continue
        url = done.get(t["link"], "") if "jmp2.uk/stvp-" in t["link"] else t["link"] if ps.PLUTO_LINK.match(t["link"]) else bare(t["link"]) if not sources.CHANNEL.search(t["link"]) else re.sub(r"[?&][^=&]+=(?:\[|%5B|\{|%7B)[^&]*", "", t["link"])
        k = cs.url_key(url)
        if not url or provenance.key(url) in base.known and not sources.CHANNEL.search(url) or streams.execute("select 1 from streams where key=?", (k,)).fetchone():
            n["no address or known"] += 1
            continue
        s = {"key": k, "url": url, "id": t["id"], "name": t["name"], "grp": t["grp"], "lang": t["lang"], "site": "", "logo": t["logo"], "upstream": t["upstream"], "prio": rank, "added": round(time.time()), "how": "line-up", "page": t["upstream"], "proved": datetime.date.today().isoformat()}
        s["rights"] = hv.rights({"geo": 0, **s})
        streams.execute(f"insert or ignore into streams({','.join(s)}) values({','.join('?' * len(s))})", list(s.values()))
        n["filed" if s["rights"] else "host not a platform's"] += 1
    streams.commit()
    return dict(n)


# ---------------------------------------------------------------- official sites and YouTube accounts

def official_site(url):
    p = urllib.parse.urlsplit(url or "")
    return p.scheme in ("http", "https") and p.hostname and not provenance.SHARED.search(url)


def sites(db, label, until):
    """Reads the official site of each channel, twenty pages at most: the streams it plays and the YouTube accounts it links to."""
    streams, base, ctx, _ = lu.bench(label)
    done, sites_done = 0, dict(streams.execute("select site, shown from sites"))
    for c in due(db, "site", "c.site='' or c.kind='closed'"):
        filed(db, c["n"], "site", "nothing", "closed channel" if c["kind"] == "closed" else "no official site known")
    db.commit()
    while time.monotonic() < until:
        rows = due(db, "site", "c.site<>''", FIRST)
        if not rows:
            break
        by = collections.OrderedDict()
        for c in rows:
            by.setdefault(c["site"], []).append(c)
        lot = [s for s in by if official_site(s) and s not in sites_done][:120]
        if lot:
            hv.sites(streams, base, ctx, round(time.time()), lot)
            sites_done.update(streams.execute(f"select site, shown from sites where site in ({','.join('?' * len(lot))})", lot).fetchall())
        accounts = collections.defaultdict(list)
        for site, account in streams.execute("select site, account from accounts"):
            accounts[site].append(account)
        for s, cs_ in by.items():
            if s not in sites_done and official_site(s):
                continue
            for c in cs_:
                shown = sites_done.get(s) or 0
                filed(db, c["n"], "site", "found" if shown else "nothing", f"{s}: " + (f"plays {shown} stream(s)" if shown else "a social network's page, no player" if not official_site(s) else "no plain stream in its pages")
                      + (f", YouTube {', '.join(accounts[s][:4])}" if accounts.get(s) else ""))
        db.commit()
        done += len(lot)
        hv.log(f"review, sites: {done} read, {len([s for s in by if s not in sites_done])} left")
    return done


LIVE_SINCE = re.compile(r'"startTimestamp":"([^"]+)"')
TITLE = re.compile(r'"videoDetails":\{"videoId":"[\w-]+","title":("(?:[^"\\]|\\.)*")')
# a broadcaster's title for its own antenna, in the languages of the line-up; "Full Episodes | 24/7" is another programme
ANTENNA = re.compile(r"(?i)\blive\b|\bdirect\b|canl[ıi]|yay[ıi]n|en vivo|ao vivo|al vivo|señal|sinal|diretta|livestream|na żywo|uživo|uzivo|наживо|прям|эфир|ефир|في|مباشر|بث|زنده|پخش|লাইভ|সরাসরি|लाइव|لائیو|ਲਾਈਵ|நேரலை|లైవ్|ലൈവ്|直播|생방송|trực tiếp|drejtp|direkt|livesändning")
MARATHON = re.compile(r"(?i)episod|marathon|marat[oó]n|maratona|compilation|24/7 (?!news|live)|full (movie|show)|[ée]pisode|cartoons?\b|b[oö]l[uü]m|cap[ií]tulo|best of|clips|music to|lofi|songs|dessins? anim|desenhos|dibujos")


def account_live(account, get=sw.web):
    """What an official account shows now, as any visitor of this country gets it: {channel, name, verified, video, title, state, since}."""
    path = account if account.startswith(("channel/", "@", "user/", "c/")) else "channel/" + account
    head = get(f"https://www.youtube.com/{path}?hl=en")
    cid = re.search(r'<link rel="canonical" href="https://www\.youtube\.com/channel/(UC[\w-]{22})"', head)
    name = re.search(r'<meta property="og:title" content="([^"]*)"', head)
    out = {"channel": cid[1] if cid else "", "name": sw.html.unescape(name[1]) if name else "", "verified": '"BADGE_STYLE_TYPE_VERIFIED"' in head or '"CHECK_CIRCLE_FILLED"' in head}
    if not cid:
        return out
    live = ps.youtube_live(f"https://www.youtube.com/channel/{cid[1]}/live")
    if live:
        page = get(live[0].replace("www.", "m.") + "&hl=en")
        since = LIVE_SINCE.search(page)
        title = TITLE.search(page)
        out.update(video=live[0], title=json.loads(title[1]) if title else live[1], since=since[1] if since else "", state=sw.video(page)["state"])
    return out


def antenna(title, names):
    """The live is the channel's own programme, as far as its title tells: it says "live" (or names the channel and nothing else), not episodes."""
    words = hv.squeeze(title)
    return not MARATHON.search(title) and (bool(ANTENNA.search(title)) or any(len(hv.squeeze(n)) > 2 and hv.squeeze(n) == words for n in names))


def youtube(db, label, until, workers=3):
    """The official YouTube accounts of the channels: does one show the channel live, here, now, and since when."""
    streams = lu.shared(hv.database(lu.folder(label) / "harvest.db"))
    done = 0
    while time.monotonic() < until:
        accounts = collections.defaultdict(list)
        for site, account, page in streams.execute("select site, account, page from accounts"):
            accounts[site].append((account, page))
        rows = due(db, "youtube", "c.youtube<>'' or exists(select 1 from searches t where t.n=c.n and t.what='site')", FIRST)[:60]
        if not rows:
            break
        def one(c):
            asked = list(dict.fromkeys([*([("channel/" + c["youtube"], "https://www.wikidata.org/wiki/" + c["id"].partition(".")[0] if c["id"].startswith("Q") else "Wikidata")] if c["youtube"] else []), *accounts.get(c["site"], [])[:3]]))
            got = []
            for account, page in asked:
                try:
                    got.append((account, page, account_live(account)))
                except OSError as e:
                    got.append((account, page, {"error": str(e)[:80]}))
                time.sleep(1.5)
            return c, got
        with concurrent.futures.ThreadPoolExecutor(workers) as pool:
            for c, got in pool.map(one, rows):
                linked = {a for a, _ in accounts.get(c["site"], [])}
                for account, page, y in got:
                    if y.get("video") and y.get("state") == "ok" and (account in linked or y["verified"]):
                        db.execute("insert or replace into offers(ref, url, kind, same, name, terms, portugal, proof, status, detail, at) values(?,?,?,?,?,?,?,?,?,?,?)",
                                   (c["id"] or f"n{c['n']}", "https://www.youtube.com/channel/" + y["channel"], "youtube", int(antenna(y["title"], (c["name"], c["now"], y["name"]))), y["name"], "none", "yes", page if account in linked else "verified badge", "live", f"{y['title']} (since {y['since']})", round(time.time())))
                errors = [y["error"] for _, _, y in got if y.get("error")]
                live = [y for _, _, y in got if y.get("video")]
                blocked = any("429" in e for e in errors)
                filed(db, c["n"], "youtube", "live" if any(y["state"] == "ok" for y in live) else "refused" if live else "error" if errors and len(errors) == len(got) else "nothing",
                      "; ".join(f"{y['name']}: {y.get('title')} [{y['state']}]" for y in live) if live else "; ".join(errors) or ("no live on " + ", ".join(y["name"] or a for a, _, y in got) if got else "no official account known"), failed=blocked or bool(errors) and len(errors) == len(got))
                db.commit()  # after each channel: the other steps write here too
                done += bool(got)
                if blocked:
                    until = 0  # YouTube asks to slow down: another time
        hv.log(f"review, YouTube: {done} channels with an account asked, {db.execute('select count(*) from offers where kind=? and status=?', ('youtube', 'live')).fetchone()[0]} live")
    return done


# ---------------------------------------------------------------- sites whose player only speaks in a browser

def browser(db, label, until, at_once=3):
    """Opens the live page of the channels a list knows a stream for but whose site said nothing in plain text, in a browser with an
    empty profile, as a visitor, and files the streams the page plays by itself."""
    streams, base, ctx, _ = lu.bench(label)
    chrome, done = next((c for c in provenance.CHROMES if shutil.which(c)), None), 0
    if not chrome:
        return 0

    def one(site):
        code, final, _, body = ps.fetch(site, 1_500_000)
        pages = provenance.links(final, provenance.plain(body.decode("utf-8", "replace")))[1] if code == 200 else []
        pages.sort(key=lambda u: (not re.search(r"(?i)live|direct|vivo|canli|yayin|online|diretta|ao-?vivo", u), len(u)))
        seen = {}
        for u in [*pages[:1], site]:
            for k in provenance.requested(u, chrome, 14):
                seen.setdefault(k, u)
            if seen:
                break
        return seen
    while time.monotonic() < until:
        rows = due(db, "browser", "c.site<>'' and c.kind<>'closed' and exists(select 1 from searches s1 where s1.n=c.n and s1.what='site' and s1.result='nothing')",
                   "exists(select 1 from searches s2 where s2.n=c.n and s2.what='lists' and s2.result='unproven') desc, " + FIRST)
        by = collections.OrderedDict()
        for c in rows:
            if official_site(c["site"]):
                by.setdefault(c["site"], []).append(c)
            else:
                filed(db, c["n"], "browser", "nothing", "a social network's page")
        lot = list(by)[:at_once * 4]
        if not lot:
            break
        while lu.idle() < 1.5 and time.monotonic() < until:
            time.sleep(15)
        with concurrent.futures.ThreadPoolExecutor(at_once) as pool:
            for site, seen in zip(lot, pool.map(lambda s: cs_safe(one, s), lot)):
                today, new = datetime.date.today().isoformat(), collections.Counter()
                plain = {f"https://{k}": page for k, page in (seen or {}).items() if k.endswith((".m3u8", ".mpd"))}
                for s in streams.execute("select * from streams where site=? and rights=''", (site,)).fetchall():
                    if any(provenance.key(s["url"]) == provenance.key(u) for u in plain):
                        streams.execute("update streams set how='browser', page=?, proved=?, next=0 where key=?", (plain[next(u for u in plain if provenance.key(u) == provenance.key(s["url"]))], today, s["key"]))
                        s = streams.execute("select * from streams where key=?", (s["key"],)).fetchone()
                        streams.execute("update streams set rights=? where key=?", (hv.rights(s), s["key"]))
                        new["proven"] += 1
                ids = ctx["tenants"].get(ps.registrable(ps.host_of(site)), [])
                for url, page in list(plain.items())[:6]:
                    who = ids if len(ids) == 1 else [i for i in ids if hv.named(ctx["channel_meta"][i], url)]
                    if len(who) == 1:
                        m = ctx["channel_meta"][who[0]]
                        new[hv.offer(streams, base, ctx, {"name": m["name"], "id": m["id"], "url": url, "group": "", "headers": False, "drm": False, "site": site}, page, {"how": "browser", "page": page, "proved": today})] += 1
                streams.commit()
                for c in by[site]:
                    filed(db, c["n"], "browser", "found" if new["new"] or new["proven"] else "nothing", f"{site}: " + (f"its player asks for {len(plain)} stream(s) {dict(new)}: {', '.join(ps.host_of(u) for u in plain)}" if plain else "its page asks for no stream by itself"))
                db.commit()
                done += 1
        hv.log(f"review, browser: {done} sites opened, {len(by) - len(lot)} left")
    return done


def cs_safe(f, x):
    try:
        return f(x)
    except Exception as e:  # one broken site must not stop the others
        hv.log(f"{x}: {type(e).__name__}")
        return {}


# ---------------------------------------------------------------- GitHub, in six languages

QUESTIONS = """iptv m3u|iptv playlist|free iptv|fta m3u8|live tv m3u8|canaux tv gratuits|chaînes tv gratuites m3u|liste iptv gratuite|canais tv abertos m3u|lista iptv grátis|tv ao vivo m3u8|canales tv abiertos m3u|
lista iptv gratis|tdt m3u8|canali tv gratis m3u|lista iptv italia|digitale terrestre m3u|kostenlose tv sender m3u|iptv deutschland m3u|öffentlich rechtliche m3u8|iptv türkiye m3u|canlı tv m3u8|iptv turk|iptv albania m3u|tv shqip m3u|iptv exyu m3u|
iptv srbija|iptv hrvatska|iptv bosna|iptv polska m3u|iptv romania m3u|iptv bulgaria m3u|iptv hungary m3u|iptv ukraine m3u|iptv russia m3u|iptv iran m3u|iptv kurdish|iptv kurdistan|iptv arabic m3u|قنوات عربية iptv|iptv egypt|iptv morocco|iptv algeria|iptv iraq|
iptv pakistan m3u|iptv bangladesh m3u|bangla iptv|iptv india m3u|iptv hindi|iptv tamil|iptv telugu|iptv malayalam|iptv punjabi|iptv philippines m3u|pinoy iptv|iptv indonesia m3u|iptv malaysia|iptv thailand|iptv vietnam|iptv korea m3u|iptv nigeria|iptv ghana|iptv senegal|
iptv cameroun|iptv africa m3u|iptv mexico m3u|iptv argentina m3u|iptv colombia m3u|iptv chile m3u|iptv peru m3u|iptv ecuador|iptv venezuela|iptv dominicana|iptv caribbean|iptv usa m3u|us local tv m3u|iptv canada m3u|iptv uk m3u|iptv sweden m3u|iptv norway|iptv denmark|
iptv finland|iptv belgium|iptv netherlands m3u|iptv switzerland|iptv austria|iptv israel m3u|iptv armenia|iptv azerbaijan|iptv georgia m3u|iptv kazakhstan|iptv macedonia|iptv montenegro|iptv slovenia|iptv malta|iptv greece m3u|iptv cyprus|iptv afghanistan|
sports streams m3u official|sports schedule tv api|epg xmltv guide|fast channels playlist|pluto tv m3u|samsung tv plus m3u|plex live tv m3u|roku channel m3u|tubi live m3u|xumo m3u|distrotv m3u|rakuten tv m3u|youtube live to m3u|dailymotion live m3u"""


def repos(db, label, until):
    """The repositories GitHub gives for these questions, and those the harvest knows, read for this line-up's channels, whatever their subject."""
    main_, base, ctx, wanted = lu.bench(label)
    streams = hv.database(lu.folder(label) / "github.db")  # one of its own: a repository takes up to a minute, the other steps write meanwhile
    if not streams.execute("select count(*) from repos").fetchone()[0]:  # those the harvest already found: read again, for other channels
        known = sqlite3.connect(f"file:{hv.STATE.parent.parent / 'harvest/harvest.db'}?mode=ro", uri=True)
        streams.executemany("insert or ignore into repos(name, branch, licence, pushed, lists) values(?,?,?,?,?)", known.execute("select name, branch, licence, pushed, fresh*100+lists from repos").fetchall())
        streams.commit()
    hv.REPOS, hv.CODE = [q.strip() for q in QUESTIONS.replace("\n", "").split("|")], []
    n = 0
    while time.monotonic() < until:
        read = hv.github(streams, base, ctx, round(time.time()))
        n += read
        rows = [tuple(r) for r in streams.execute("select * from streams where rights<>'' and added>=?", (time.time() - 1800,))]
        if rows:
            main_.executemany(f"insert or ignore into streams values({','.join('?' * len(rows[0]))})", rows)
            main_.commit()
        a, b = (streams.execute(q).fetchone()[0] for q in ("select count(*) from repos where checked>0", "select count(*) from repos"))
        hv.log(f"review, GitHub: {a} repositories read of {b} found")
        if not read:
            break
    return n


# ---------------------------------------------------------------- all of it, unattended

LONG = ("sites", "youtube", "browser", "repos", "play")
FLOOR = 12e9  # bytes of disk left free on this computer (its owner's rule)


def run(db, label, until):
    """Keeps the long steps going side by side: one that fell is started again, one that has nothing left rests half an hour, none
    starts while the disk or the memory is short. The state is in the databases: killed at any time, it goes on from there."""
    folder, procs, rest = lu.folder(label), {}, {}
    (folder / "logs").mkdir(exist_ok=True)
    while time.monotonic() < until:
        free, level = shutil.disk_usage(folder).free, hv.run(["sysctl", "-n", "kern.memorystatus_vm_pressure_level"]).stdout.strip()
        for step in LONG:
            p = procs.get(step)
            if p and p.poll() is None:
                if free < FLOOR:
                    p.terminate()
                    hv.log(f"review: {step} stopped, {free / 1e9:.1f} GB of disk left")
                continue
            if p:
                hv.log(f"review: {step} ended ({p.returncode})")
                rest[step], procs[step] = time.monotonic() + (60 if p.returncode else 1800), None
            if time.monotonic() < rest.get(step, 0) or free < FLOOR or level == "4":
                continue
            with (folder / "logs" / f"review-{step}.out").open("a") as out:
                procs[step] = subprocess.Popen([sys.executable, __file__, step, "--label", label, "--minutes", "120"], stdout=out, stderr=out, stdin=subprocess.DEVNULL)
        time.sleep(20)
    return {}


# ---------------------------------------------------------------- what somebody found, and the report

def answers(db, label, path):
    """Files what a person or an agent found. Names: [{n, id or "", kind, now, site, note}]; offers: [{channel or channels, offers: [...]}]."""
    data, told, n = json.loads(Path(path).read_text("utf-8")), lu.told(label), collections.Counter()
    known = None
    for a in data:
        if "n" in a and "offers" not in a:
            c = db.execute("select * from channels where n=?", (a["n"],)).fetchone()
            if not c:
                n["no such row"] += 1
                continue
            known = known or lu.who({ps.base_id(i["id"]) for i in hv.Base(json.loads(lu.CATALOG.read_text("utf-8"))).items if i.get("id")})
            metas, cc = known.meta, (a.get("cc") or "").lower().replace("gb", "uk")
            cid = a.get("id") or (known.here(a["now"], [cc]) or known.more.among(a["now"], [cc], 0) if a.get("now") and cc and a.get("kind") not in ("loop", "event", "radio", "unknown") else "")
            if cid and cid not in metas:
                n["unknown id"] += 1
                cid = ""
            told[f"{c['grp']}|{c['name']}"] = cid
            db.execute("update channels set kind=?, now=?, site=case when ?<>'' then ? else site end, note=? where n=?", (a.get("kind") or ("channel" if cid else ""), a.get("now") or "", a.get("site") or "", a.get("site") or "", a.get("note") or "", c["n"]))
            n["identified" if cid else a.get("kind") or "unknown"] += 1
            continue
        if re.search(r"(?i)non recherch|not searched", a.get("conclusion") or ""):
            n["left to the other steps"] += len(a.get("channels") or [1])
            continue
        names_ = a.get("channels") or [a.get("channel") or ""]
        for name in names_:
            rows = db.execute("select * from channels where lower(name)=lower(?) or id=? and id<>''", (name, a.get("id") or "-")).fetchall() or [c for c in db.execute("select * from channels").fetchall() if ps.plain_name(c["name"]) == ps.plain_name(name)]
            for c in rows:
                for o in a.get("offers") or []:
                    if not str(o.get("url") or "").startswith("http"):
                        continue
                    db.execute("insert or replace into offers(ref, url, kind, same, name, terms, portugal, proof, status, detail, at) values(?,?,?,?,?,?,?,?,?,?,?)",
                               (c["id"] or f"n{c['n']}", o["url"], o.get("type") or "", int(bool(o.get("same_channel"))), o.get("what") or "", o.get("condition") or "", o.get("portugal") or "", o.get("proof") or "", "said", o.get("quote") or "", round(time.time())))
                    n["offers"] += 1
                filed(db, c["n"], "research", "found" if a.get("offers") else "nothing", (a.get("conclusion") or "")[:500])
            n["rows" if rows else "no row for " + name] += len(rows) or 1
    (lu.folder(label) / "names.json").write_text(json.dumps(told, ensure_ascii=False, indent=0, sort_keys=True), "utf-8")
    db.commit()
    return dict(n.most_common(20))


def verdict(c, found, offers, items, played):
    """(state, reason) of a channel, from what was done for it; never better than what was played here."""
    item = items.get(c["id"].lower()) if c["id"] else None
    if item:
        return "integrated", item["n"]
    mine = [o for o in offers if o["same"]]
    if any(o["kind"] == "youtube" and o["status"] == "live" for o in mine):
        return "free on YouTube", next(o["name"] for o in mine if o["kind"] == "youtube" and o["status"] == "live")
    tried = played.get(c["id"], [])
    if any(p["valid"] for p in tried):
        return "played, to be added", ""
    if any(p["r"].endswith("1") for p in tried):
        return "played, not recognised", ""
    if c["kind"] in ("loop", "radio", "event"):
        return {"loop": "not a broadcaster's channel", "radio": "radio", "event": "event slot"}[c["kind"]], c["note"]
    if c["kind"] in ("closed", "renamed") and c["kind"] == "closed":
        return "closed", c["note"] or found.get("names", {}).get("detail", "")
    if tried:
        return "refused here", ", ".join(sorted({p["status"] for p in tried if p["status"]}))
    if found.get("lists", {}).get("result") == "unproven":
        return "only unproven streams", found["lists"]["detail"]
    if not c["id"]:
        return "unknown name", "in no database, line-up nor list"
    return "sold by subscription" if lu.BRANDS.match(c["now"] or c["name"]) or hv.pay(c["now"] or c["name"]) else "no free stream found", ""


def report(db, label):
    """report-4.2.csv: a line per channel, and the figures."""
    items = {ps.base_id(i["id"]).lower(): i for i in hv.Base(json.loads(lu.CATALOG.read_text("utf-8"))).items if i.get("id")}
    streams = hv.database(lu.folder(label) / "harvest.db")
    played, offers, found = collections.defaultdict(list), collections.defaultdict(list), collections.defaultdict(dict)
    for s in streams.execute("select id, status, r, valid from streams where r<>'' and identity not in ('wrong','other')"):
        played[ps.base_id(s["id"])].append(s)
    for o in db.execute("select * from offers"):
        offers[o["ref"]].append(o)
    for s in db.execute("select * from searches"):
        found[s["n"]][s["what"]] = dict(s)
    n, ids = collections.Counter(), collections.defaultdict(set)
    with (lu.folder(label) / "report-4.2.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["n", "original name", "normalised name", "present name", "country", "group", "tvg-id", "state in 4.1", "state in 4.2", "reason", "other free offers", "official site", "searches", "last check (UTC)"])
        for c in db.execute("select * from channels order by n").fetchall():
            s = found[c["n"]]
            o = offers.get(c["id"] or f"n{c['n']}", [])
            state, why = verdict(c, s, o, items, played)
            n[state] += 1
            ids[state].add(c["id"] or c["norm"])
            w.writerow([c["n"], c["name"], c["norm"], c["now"], c["country"].upper(), c["grp"], c["id"], c["was"], state, why, " | ".join(f"{x['name']} [{x['kind']}{', ' + x['terms'] if x['terms'] not in ('', 'none', 'aucune') else ''}]" for x in o if not x["same"])[:400], c["site"],
                        " | ".join(f"{k}: {v['result']} ({v['detail'][:160]})" for k, v in sorted(s.items(), key=lambda x: x[1]["at"])), datetime.datetime.fromtimestamp(max((v["at"] for v in s.values()), default=0), datetime.timezone.utc).strftime("%Y-%m-%d %H:%M") if s else ""])
    return {"rows": sum(n.values()), "examined": sum(bool(v) for v in found.values()), "by state": dict(n.most_common()), "distinct channels": {k: len(v) for k, v in ids.items()}}


def status(db):
    return {"channels": db.execute("select count(*) from channels").fetchone()[0], "kinds": dict(db.execute("select kind, count(*) from channels group by kind").fetchall()),
            "searches": {w: dict(db.execute("select result, count(*) from searches where what=? group by result", (w,)).fetchall()) for (w,) in db.execute("select distinct what from searches").fetchall()}, "offers": dict(db.execute("select kind||' '||status, count(*) from offers group by 1").fetchall())}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("what", choices=["start", "names", "platforms", "lists", "extra", "sites", "youtube", "browser", "repos", "play", "run", "answers", "status", "report"])
    p.add_argument("file", nargs="?")
    p.add_argument("--label", default="reference")
    p.add_argument("--minutes", type=float, default=60)
    a = p.parse_args(argv)
    hv.STATE = lu.folder(a.label)
    db, until = database(a.label), time.monotonic() + a.minutes * 60
    lock = open(lu.folder(a.label) / f"review-{a.what}.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("already running")
    if a.what in ("sites", "youtube", "browser", "repos", "play"):
        os.nice(10)
    if a.what == "play":
        return lu.seek(a.label, "play", a.minutes)
    steps = {"start": lambda: start(a.label), "names": lambda: names(db, a.label), "platforms": lambda: platforms(db, a.label), "lists": lambda: lists(db, a.label), "extra": lambda: extra(db, a.label, until), "sites": lambda: sites(db, a.label, until),
             "youtube": lambda: youtube(db, a.label, until), "browser": lambda: browser(db, a.label, until), "repos": lambda: repos(db, a.label, until), "run": lambda: run(db, a.label, until), "answers": lambda: answers(db, a.label, a.file),
             "status": lambda: status(db), "report": lambda: report(db, a.label)}
    print(json.dumps(steps[a.what](), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
