#!/usr/bin/env python3
"""The matches and fights anybody in Portugal may watch for free, looked for all the time, with no AI call.

    python3 tools/sport_watch.py install | remove | status   # the background job of this user (macOS LaunchAgent), every 15 minutes
    python3 tools/sport_watch.py run                         # one pass in this terminal

A pass: (1) reads what the broadcasters announce themselves: SPORT TV's guide, DAZN Portugal's schedule, RTP Play's event
channels, the Portuguese TV guide for the free channels of the catalog, and the lives scheduled by the official YouTube
accounts (hub/src/main/assets/youtube.json, plus those the official sites of tools/sport_sites.json link to); (2) puts
together the sources of one event; (3) checks each before the event and while it is on: YouTube plays it in Portugal, the
stream gives a picture and a sound (two minutes, tools/check_streams.py), DAZN still says it is free; (4) a source that
fails gives way to the next, and its broadcasters are read again at the next pass; (5) writes state/BILAN.md and
state/sport-live.json, what the app reads.

A pay channel is never a free source. SPORT TV+ costs no SPORT TV subscription but needs a TV operator: it is said so.
Requests are few: each page has its own age limit, a failure waits longer each time, and nothing is checked when this line
does not come out in Portugal. Everything is in state/state.json, replaced after each step, so a stop loses nothing.
sport-live.json leaves this computer only when the job was installed with IPTV4FREE_PUBLISH=1, as tools/maintain.py does.
Never uses adb. State: ~/.local/state/iptv4free/sport.
"""
import argparse
import datetime
import fcntl
import html
import json
import os
import plistlib
import re
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.parse
import zoneinfo
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_streams as cs  # noqa: E402
import probe_streams as ps  # noqa: E402
import sport_grids as sg  # noqa: E402

ROOT = ps.ROOT
STATE = Path(os.environ.get("IPTV4FREE_STATE", Path.home() / ".local/state/iptv4free")) / "sport"
LABEL = "com.local.iptv4free-sport"
LISBON = zoneinfo.ZoneInfo("Europe/Lisbon")
MIN, HOUR, DAY = 60, 3600, 86400
AHEAD = 60 * MIN  # sources are checked from an hour before the event
LOOKS = (24 * HOUR, 3 * HOUR, 30 * MIN, 0)  # before a match only pay channels announce: when everybody is asked again for a free broadcast
PAGE = 4 << 20
WEB = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
SPORTTV = "https://www.sporttv.pt/guia"
DAZN = "https://epg.discovery.indazn.com/eu/v5/Epg?country=pt&languageCode=pt&openBrowse=true&timeZoneOffset=0&date="
RTP = "https://www.rtp.pt/play/direto"
PLUS = 7133  # SPORT TV+: "em canal aberto, e sem subscrição" (sporttv.pt/perguntas-frequentes), through the TV operators
# the Portuguese guide's names of the catalog's free channels
FREE_TV = {"RTP.1.HD.pt": "RTP1.pt", "RTP.2.HD.pt": "RTP2.pt", "RTP.Açores.pt": "RTPAcores.pt", "RTP.Madeira.pt": "RTPMadeira.pt",
           "RTP.África.pt": "RTPAfrica.pt", "RTP.Internacional.pt": "RTPMundo.pt", "RTP.Notícias.HD.pt": "RTPNoticias.pt", "TVI.HD.pt": "TVI.pt",
           "V+TVI.pt": "VPlusTVI.pt", "Porto.Canal.HD.pt": "PortoCanal.pt", "Canal.11.HD.pt": "Canal11.pt"}
VERSUS = re.compile(r"\s+(?:–|x|vs?\.?|@)\s+", re.I)
STUDIO = re.compile(r"informa|antevis|rescaldo|not[ií]cias|magazine|resumo", re.I)
# a title with two names that is not their match: a replay, or people talking over a match they cannot show
NOT_LIVE = re.compile(r"re-?air|replay|re-?run|recorded|rediff|gravado|highlights|resumo|(jogo|partido|match) (completo|complet|entier)|full (match|game|event|fight(?! card))|"
                      r"watch ?-?(party|parties|along)|sem imagens|sin im[aá]genes|sans images|no (footage|pictures)|\b(r[aá]dio|[aá]udio|relato)\b|react|rea[cç]|"
                      r"simula|e-?football|\bea ?(sports )?fc\b|gameplay|podcast|antevis|rescaldo|preview|24/7", re.I)
# a live under the match's own title whose description says that people tell it, without its pictures (A BOLA, 2026-12-29): Sport.TOLD in the app
TALK = re.compile(r"\brelato (do|da|em|ao|completo)\b|watch ?-?(party|parties|along)|sem imagens|sin im[aá]genes|sans images|no (footage|pictures)|\baudio only\b", re.I)
RESERVE = re.compile(r"\bb\b|\bsub[- ]?\d\d|\bu-?\d\d\b|femin|\bfem\b|frauen|women|\(f\)|next gen", re.I)
SPORTISH = re.compile(r"futebol|futsal|voleibol|andebol|basquet|h[oó]quei|r[aâ]guebi|rugby|t[eé]nis|boxe|liga|ta[cç]a|campeonato|mundial|europeu|supertaca", re.I)
OWN = re.compile(r"liga 3|liga bpi|campeonato de portugal|ta[cç]a de portugal|liga placard|next gen|sele[cç][aã]o", re.I)  # the federation's own: Canal 11 shows them everywhere
FIGHT = re.compile(r"\bbox(e|ing|eo)\b(?! day)|\bmma\b|\bufc\b|kickbox|muay|artes marciais|\bpfl\b|\bbkfc\b|\bboxxer\b|matchroom|top rank|queensberry|glory", re.I)
PT_FOOT = re.compile(r"liga portugal|ta[cç]a (de portugal|da liga)|supertaça|supertaca|liga 3|liga bpi|campeonato de portugal|liga next gen", re.I)
MAJOR = re.compile(r"champions|campe[oõ]es|europa league|liga europa|conference|premier league(?! -)|la ?liga ea|bundesliga|serie a\b|ligue 1|world cup|mundial|\beuro 20|nations|nações|saudi", re.I)
MONTHS = {m: i for i, m in enumerate("JAN FEV MAR ABR MAI JUN JUL AGO SET OUT NOV DEZ".split(), 1)}


def log(msg):
    print(f"{datetime.datetime.now():%m-%d %H:%M:%S} {msg}", flush=True)


def write(path, text):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, "utf-8")
    tmp.replace(path)


def web(url):
    """A public page as a browser gets it; raises on anything but a complete answer."""
    code, body, _ = sg.sources._get(url, {"User-Agent": WEB, "Accept-Language": "en", "Cookie": "SOCS=CAI"})
    if code != 200 or not body:
        raise OSError(f"HTTP {code} {url[:90]}")
    return body[:PAGE].decode("utf-8", "replace")


def here():
    """The country this line comes out in: a check made elsewhere (a VPN) says nothing about Portugal."""
    _, _, _, body = ps.fetch("https://www.cloudflare.com/cdn-cgi/trace")
    m = re.search(rb"^loc=(\w\w)", body, re.M)
    return m.group(1).decode() if m else ""


# ---------- what the broadcasters announce ----------

def sides(title):
    """The two names of a match or a fight, without what surrounds them, or []: the app's Sport.sides()."""
    p = VERSUS.split(title)
    if len(p) != 2:
        return []
    a = re.split(r"\||(?: - |: )", p[0])[-1]
    b = re.split(r"\||(?: - |: | \()", p[1])[0]
    a, b = re.sub(r"^\W+", "", a).strip(), b.strip()  # "🔴 O'Malley"
    return [a, b] if a and b else []


def pretty(name):
    """'CD NACIONAL' as people write it: 'CD Nacional'."""
    return " ".join(w if w in ("AFS", "AVS", "UD", "UE", "AC", "AS", "AD") or len(w) <= 3 and not re.search("[AEIOUÁÉÍÓÚÂÊÔÃÕ]", w) or w in ("SC", "II", "B") else w.capitalize() for w in name.split())


def airing(start, stop, title, league, sport, kind, name, url, sure=True, alts=()):
    """kind: youtube and stream cost nothing; dazn asks for a free account; operators for a TV operator; paid is never offered."""
    return {"start": int(start), "stop": int(stop), "title": title, "league": league, "sport": sport, "sure": sure,
            "src": {"k": kind, "n": name, "u": url, "alts": list(alts)}}


def sporttv(page):
    """SPORT TV's guide: one flat JSON array whose objects point to its other elements by index."""
    i = page.index('id="__NUXT_DATA__"')
    i = page.index(">", i) + 1
    a = json.loads(page[i:page.index("</script>", i)])
    at = lambda o, k: a[o[k]] if isinstance(o, dict) and type(o.get(k)) is int and 0 <= o[k] < len(a) else None
    out = []
    for o in a:
        if not isinstance(o, dict) or "descricao" not in o or "canal" not in o or at(o, "tipoEmissao") != "DIRETO":
            continue
        league, title, start = at(at(o, "agregador2"), "nome") or "", str(at(o, "descricao") or ""), at(o, "data")
        if not start or STUDIO.search(league) or STUDIO.search(title) or not sides(title):
            continue
        cid = at(at(o, "canal"), "id")
        out.append(airing(start / 1000, (start + (at(o, "duracao") or 2 * HOUR * 1000)) / 1000, " – ".join(map(pretty, sides(title))), league.rsplit(" - ", 1)[0].title(),
                          at(at(o, "modalidade"), "nomeModalidade") or "", "operators" if cid == PLUS else "paid", "SPORT TV+" if cid == PLUS else at(at(o, "canal"), "nome") or "SPORT TV",
                          f"https://sporttv.pt/live/canal/{cid}/"))
    return out


def utc(s):
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def dazn(day):
    out = []
    for t in day.get("Tiles", []):
        if t.get("IsLinear") or t.get("Type") not in ("Live", "UpComing") or not t.get("Start") or not sides(t.get("Title", "")):
            continue
        name = lambda k: ((t.get(k) or {}).get("Title") or "").strip()
        start = utc(t["Start"])
        out.append(airing(start, utc(t["End"]) if t.get("End") else start + 3 * HOUR, t["Title"].strip(), name("Competition"), name("Sport"),
                          "dazn" if t.get("IsPlayForFree") else "paid", "DAZN", "https://www.dazn.com/pt-PT/fixture/ContentId:" + str(t.get("EventId"))))
    return out


def rtp(page, now):
    """RTP Play's event channels: 'RTP Desporto 1 - 13 JAN | 16H30 Sérvia x Uruguai | IHF ...'; without a date, it is on now."""
    out = []
    for m in re.finditer(r'<a\s+title="([^"]*)"\s+href="/play/direto/rtpdesporto(\d+)"', page):
        text, n = html.unescape(m[1]), m[2]
        text = text.split(f"RTP Desporto {n} - ", 1)[-1].strip()
        d = re.match(r"(\d{1,2}) (\w{3}) \| (\d{1,2})H(\d\d)\s+(.+)", text, re.I)
        if d and d[2].upper() in MONTHS:
            today = datetime.datetime.fromtimestamp(now, LISBON)
            when = datetime.datetime(today.year, MONTHS[d[2].upper()], int(d[1]), int(d[3]), int(d[4]), tzinfo=LISBON)
            start, text = (when if when.timestamp() > now - 30 * DAY else when.replace(year=today.year + 1)).timestamp(), d[5]
        else:
            start = now
        if not sides(text):
            continue
        league = text.split(" | ", 1)[1] if " | " in text else ""
        out.append(airing(start, start + 2.5 * HOUR, text.split(" | ")[0], league, league, "stream", f"RTP Desporto {n}",
                          f"https://streaming-live.rtp.pt/liverepeater/smil:desporto{n}HD.smil/playlist.m3u8"))
    return out


def guide(programmes, catalog, now):
    """The Portuguese guide's matches on the catalog's free channels. RTP writes no 'Direto': such a match is only likely.
    So is a match of others on Canal 11 (the AFC's): the free feed is its international one, which may leave it out. What
    the federation owns was seen there at the guide's hour (2026-12-22)."""
    out = []
    for ch, start, stop, title in programmes:
        item = catalog.get(FREE_TV.get(ch, ""))
        live = "(direto)" in title.lower()
        if not item or stop < now or not sides(title) or not (live or ch.startswith("RTP") and SPORTISH.search(title)):
            continue
        league = VERSUS.split(title)[0].rsplit(" - ", 1)
        out.append(airing(start, stop, " – ".join(sides(title)), league[0] if len(league) == 2 else "", league[0], "stream", item["n"], item["u"],
                          live and (ch != "Canal.11.HD.pt" or bool(OWN.search(title))), item.get("a", [])))
    return out


def at_home(conf, cat, now, get=sg.get_json):
    """The home matches of the clubs whose rights a free broadcaster holds (tools/sport.json "home"), a month ahead (ESPN's
    fixtures). One of its channels shows each: the guide only names it the day before, so all are given."""
    out = []
    for feed, clubs in conf["home"].items():
        days = sorted({d[:10].replace("-", "") for d in get(sg.ESPN + feed + "/scoreboard")["leagues"][0]["calendar"]
                       if now - DAY < utc(d[:10] + "T00:00:00Z") < now + 30 * DAY})
        found = {e["id"]: e for d in days for e in sg.events_of(get(sg.ESPN + f"{feed}/scoreboard?dates={d}"), feed, conf["aliases"])}
        for e in found.values():
            # ESPN's own name is "away at home"
            for club, channels in clubs.items():
                if e["name"].endswith(" at " + club):
                    items = [cat[c[3:]] for c in channels if c[3:] in cat]
                    out += [airing(e["start"], e["start"] + 2 * HOUR, f"{club} – {e['name'].removesuffix(' at ' + club)}", "Liga Portugal", "Futebol", "stream", i["n"], i["u"], alts=i.get("a", [])) for i in items]
    return out


def catalog():
    rows = json.loads((ROOT / "hub/src/main/assets/catalog.json").read_text("utf-8"))["rows"]
    return {i["id"].split("@")[0]: i for r in rows for i in r["items"] if i.get("id")}


def kept(st, name, ttl, read, now):
    """What a grid said, read again after [ttl]; a failure keeps the last answer and waits longer each time."""
    g = st["grids"].setdefault(name, {"at": 0, "next": 0, "fails": 0, "l": []})
    if now >= g["next"]:
        try:
            g.update(l=read(), at=now, next=now + ttl, fails=0, error="")
        except Exception as e:  # a site that changed or does not answer never stops the pass; BILAN.md says so
            g.update(fails=g["fails"] + 1, next=now + min(DAY, 15 * MIN * 2 ** g["fails"]) - MIN, error=f"{type(e).__name__}: {e}"[:200])
            log(f"{name}: {g['error']}")
    return g["l"]


def grids(st, now):
    day = lambda d: datetime.datetime.fromtimestamp(now + d * DAY, datetime.timezone.utc).strftime("%Y-%m-%d")
    out = kept(st, "SPORT TV", 3 * HOUR, lambda: sporttv(web(SPORTTV)), now) + kept(st, "RTP Play", 30 * MIN, lambda: rtp(web(RTP), now), now)
    out += kept(st, "TV guide", 12 * HOUR, lambda: guide(sg.guide("PT1", False)[1], catalog(), now), now)
    conf = json.loads((ROOT / "tools/sport.json").read_text("utf-8"))
    out += kept(st, "TVI (Moreirense)", 12 * HOUR, lambda: at_home(conf, catalog(), now), now)
    for d in range(7):
        out += kept(st, "DAZN " + day(d), HOUR if d == 0 else 6 * HOUR, lambda d=d: dazn(json.loads(web(DAZN + day(d)))), now)
    for old in [k for k in st["grids"] if k.startswith("DAZN ") and k[5:] < day(-1)]:
        del st["grids"][old]
    return out


# ---------- the official YouTube accounts ----------

def discover(st, now, sites, get=web, limit=2):
    """The YouTube accounts an official site links to: that link is the proof. Two sites a pass, each once a week."""
    for s in sorted(sites, key=lambda s: st["sites"].get(s["u"], 0))[:limit]:
        if now - st["sites"].get(s["u"], 0) < 7 * DAY:
            break
        st["sites"][s["u"]] = now
        try:
            page = get(s["u"])
            for link in list(dict.fromkeys(re.findall(r"youtube\.com/(channel/UC[\w-]{22}|@[\w.-]+|(?:user|c)/[\w.-]+)", page)))[:20]:  # a league links to its clubs
                if any(link == "channel/" + c or link == f.get("link") for c, f in st["found"].items()):
                    continue
                about = get(f"https://www.youtube.com/{link}?hl=en")
                cid, name = (re.search(x, about) for x in (r'<link rel="canonical" href="https://www\.youtube\.com/channel/(UC[\w-]{22})"', r'<meta property="og:title" content="([^"]+)"'))
                if cid and name:
                    st["found"][cid[1]] = {"n": html.unescape(name[1]), "c": cid[1], "g": "sport", "l": s["l"], "proof": s["u"], "link": link}
                time.sleep(1)
        except OSError as e:
            log(f"{s['n']}: {e}")


def scheduled(page):
    """(video id, title) of what a channel's page of lives shows on air or to come (English page)."""
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", page, re.S)
    if not m:
        raise OSError("YouTube page without its data")
    out = []

    def walk(o):
        if isinstance(o, dict):
            v = o.get("lockupViewModel")
            if v:
                text = json.dumps(v)
                if re.search(r'"(Scheduled for |Upcoming"|LIVE"|\d[\d.,KM]* watching)', text):
                    out.append((v.get("contentId", ""), v["metadata"]["lockupMetadataViewModel"]["title"]["content"]))
            for x in o.values():
                walk(x)
        elif isinstance(o, list):
            for x in o:
                walk(x)
    walk(json.loads(m[1]))
    return out


def video(page):
    """What the light page of a video says from this country: state ok, waiting, refused, talk (no pictures of the match) or over; its start (0: unknown)."""
    status = (re.search(r'"playabilityStatus":\{"status":"(\w+)"', page) or [0, ""])[1]
    start = int((re.search(r'"scheduledStartTime":"(\d+)"', page) or [0, "0"])[1])
    where, countries = re.search(r'"GL":"(\w\w)"', page), re.search(r'"availableCountries":\[([^\]]*)]', page)
    if not status:
        raise OSError("YouTube video page without a status")
    if status not in ("OK", "LIVE_STREAM_OFFLINE") or where and countries and f'"{where[1]}"' not in countries[1]:
        return {"state": "refused", "start": start}
    if TALK.search(json.loads('"' + (re.search(r'"shortDescription":"((?:[^"\\]|\\.)*)"', page) or [0, ""])[1] + '"')):
        return {"state": "talk", "start": start}
    if status == "OK":
        return {"state": "ok" if '"isLive":true' in page or '"isLiveNow":true' in page else "over", "start": start}
    return {"state": "waiting", "start": start}


def official(st):
    """The official accounts: those of the application, and those found on official sites."""
    return {**st["found"], **{c["c"]: c for c in json.loads((ROOT / "hub/src/main/assets/youtube.json").read_text("utf-8"))["channels"] if c["g"] == "sport"}}


def due_accounts(known, history, now, limit):
    """Reserve half the pass for priority broadcasters, then give the oldest due accounts a turn."""
    def late(cid):
        previous = history.get(cid, {})
        return now - previous.get("at", 0) - (HOUR if previous.get("match") else 6 * HOUR)

    ordered = sorted((cid for cid in known if late(cid) >= 0), key=late, reverse=True)
    brands = [cid for cid in ordered if cs.priority_brand(known[cid]["n"]) or known[cid]["n"] == "LiveModeTV"]
    first = brands[:(limit + 1) // 2]
    return (first + [cid for cid in ordered if cid not in first])[:limit]


def youtube(st, now, get=web, accounts=10, videos=20):
    """The accounts that already announced a match every hour, the others every six; a video again near its hour."""
    known = official(st)
    for cid in due_accounts(known, st["yt"], now, accounts):
        y = st["yt"].setdefault(cid, {})
        y["at"] = now
        try:
            l = scheduled(get(f"https://www.youtube.com/channel/{cid}/streams?hl=en"))
        except (OSError, ValueError, KeyError) as e:
            y["error"] = str(e)[:160]
            log(f"YouTube {known[cid]['n']}: {e}")
            continue
        y.pop("error", None)
        for vid, title in l:
            if sides(title) and not NOT_LIVE.search(title):
                y["match"] = True
                v = st["videos"].setdefault(vid, {"at": 0, "start": 0, "state": "new"})
                v.update(title=title, who=known[cid]["n"])
        time.sleep(1)
    due = [v for v in st["videos"] if now - st["videos"][v]["at"] >= (10 * MIN if st["videos"][v]["start"] < now + AHEAD else 12 * HOUR)]
    for vid in sorted(due, key=lambda v: st["videos"][v]["start"])[:videos]:
        v = st["videos"][vid]
        try:
            v.update(video(get(f"https://m.youtube.com/watch?v={vid}&hl=en")), at=now)
        except OSError as e:
            v["at"] = now  # keeps what it said; asked again at the next pass
            log(f"YouTube {vid}: {e}")
        time.sleep(1)
    for vid in [k for k, v in st["videos"].items() if v["state"] == "over" or NOT_LIVE.search(v["title"]) or v["start"] and v["start"] < now - (8 * HOUR if v["state"] == "ok" else 3 * HOUR)]:
        del st["videos"][vid]
    out = []
    for vid, v in st["videos"].items():
        if v["state"] in ("ok", "waiting"):
            start = v["start"] or now
            a = airing(start, max(start + 3 * HOUR, now + 15 * MIN if v["state"] == "ok" else 0), " – ".join(sides(v["title"])), " · ".join(p.strip() for p in VERSUS.split(v["title"])[1].split("|")[1:]), "", "youtube", v["who"], "https://www.youtube.com/watch?v=" + vid)
            a["src"]["state"], a["src"]["at"] = v["state"], v["at"]
            out.append(a)
    return out


# ---------- events ----------

def tier(title, league, sport):
    """0 Cristiano Ronaldo and Portugal, 1 Portuguese football, 2 boxing and MMA, 3 the great competitions, 4 the rest."""
    text = f"{title} {league}"
    young = RESERVE.search(text)
    if re.search(r"al[ -]?nassr\b|ronaldo", text, re.I) or not young and " portugal " in [sg.key(s) for s in sides(title)] and not re.search(r"andebol|futsal|basquet|voleibol|h[oó]quei|r[aâ]guebi", text + sport, re.I):
        return 0
    if PT_FOOT.search(text):
        return 1
    if FIGHT.search(f"{text} {sport}"):
        return 2
    return 3 if MAJOR.search(league) and not young and " - " not in league.split(" | ")[0] else 4


def same(e, a):
    """The airing shows this event: both names, around the same hour (YouTube opens up to two hours before), the same team."""
    return -150 * MIN <= a["start"] - e["start"] <= 150 * MIN and bool(RESERVE.search(e["title"] + e["league"])) == bool(RESERVE.search(a["title"] + a["league"])) \
        and sg.shows(e, a["title"])


def events(airings, aliases, now):
    """One event per match or fight, with every source; the broadcasters' own hour before YouTube's early opening."""
    out = []
    for a in sorted((a for a in airings if a["stop"] > now), key=lambda a: (a["src"]["k"] == "youtube", a["start"])):
        e = next((e for e in out if same(e, a)), None)
        if not e:
            e = {"kind": "match", "start": a["start"], "stop": a["stop"], "title": a["title"], "league": a["league"], "sport": a["sport"],
                 "sides": [sg.phrases([s], aliases) for s in sides(a["title"])], "sources": []}
            out.append(e)
        e["stop"] = max(e["stop"], a["stop"])
        if all(s["u"] != a["src"]["u"] for s in e["sources"]):
            e["sources"].append({**a["src"], "sure": a["sure"]})
    for e in out:
        e["tier"] = tier(e["title"], e["league"], e["sport"])
    return sorted(out, key=lambda e: (e["start"], e["tier"]))


def look_again(st, evs, now, names):
    """The matches that matter (tier 3 at most) and that nobody shows for free yet: a day, three hours, half an hour before, and at the
    start, every schedule is due again, with the YouTube accounts that show matches or bear a team's name. True when one was due."""
    asked, due = st.setdefault("asked", {}), False
    for e in evs:
        if e["tier"] > 3 or free(e):
            continue
        k, step = f"{e['title']} {e['start'] // DAY}", sum(now >= e["start"] - t for t in LOOKS)
        if step <= asked.get(k, {}).get("n", 0):
            continue
        asked[k], due = {"n": step, "at": now, "start": e["start"]}, True
        for c, name in names.items():
            if st["yt"].get(c, {}).get("match") or any(p in sg.key(name) for side in e["sides"] for p in side):
                st["yt"].setdefault(c, {})["at"] = 0
    if due:
        for g in st["grids"].values():
            g["next"] = min(g["next"], now) if not g["fails"] else g["next"]
    st["asked"] = {k: a for k, a in asked.items() if a["start"] > now - DAY}
    return due


def check_stream(st, s, started, now, probe=ps.probe, deep=cs.deep):
    """The first address that works, the catalog's spares after it. Once the event is on, two minutes are played, once an hour."""
    for url in [s["u"], *s["alts"]]:
        r = probe(url)
        if r["status"] != "OK":
            continue
        s["u"], s["alts"] = url, [u for u in [s["u"], *s["alts"]] if u != url]
        if not started:
            return "ok"
        old = st["played"].get(url, {})
        if now - old.get("at", 0) > HOUR or old.get("status") not in cs.WORKING:
            d = deep(url, 120)
            st["played"][url] = old = {"at": now, "status": d["status"], "size": d.get("size"), "seconds": round(d.get("media") or 0), "stalls": d.get("stalls")}
        if old["status"] in cs.WORKING:
            return "ok"
        if old["status"] == cs.LOCAL:
            return "waiting"  # this computer's network, not the stream
    return "down" if started else "waiting"  # an event channel is empty until its event


def verify(st, evs, now, check=check_stream):
    """Checks the sources of what is on or starts within the hour; whoever fails has its broadcasters read again."""
    for e in evs:
        if e["start"] > now + AHEAD:
            continue
        for s in e["sources"]:
            if s["k"] == "stream":
                s["state"], s["at"] = check(st, s, now > e["start"] + 5 * MIN, now), now
            if s.get("state") != "down":
                continue
            log(f"{e['title']}: {s['n']} is down, looking for another source")
            for g in st["grids"].values():
                g["next"] = min(g["next"], now + 10 * MIN) if not g["fails"] else g["next"]
            for y in st["yt"].values():
                if y.get("match"):
                    y["at"] = min(y["at"], now - HOUR)
    st["played"] = {u: p for u, p in st["played"].items() if now - p["at"] < 7 * DAY}


FREE, ACCOUNT = ("youtube", "stream"), "dazn"
usable = lambda s: s["sure"] and s.get("state") not in ("down", "refused")
free = lambda e: [s for s in e["sources"] if s["k"] in FREE and usable(s)]


def live(evs):
    """What the app reads: the events free without an account. It reads DAZN's and SPORT TV's own schedules itself."""
    return [{"t": e["title"], "l": e["league"][:120], "s": e["sport"], "a": e["start"] * 1000, "z": e["stop"] * 1000,
             "x": [{"k": s["k"], "n": s["n"], "u": s["u"], "alts": s["alts"]} for s in free(e)]} for e in evs if free(e)]


def bilan(st, evs, now):
    when = lambda t, f="%d/%m %H:%M": datetime.datetime.fromtimestamp(t, LISBON).strftime(f)
    words = {"youtube": "YouTube", "stream": "lecture directe", "dazn": "appli DAZN, compte gratuit", "operators": "avec MEO, NOS ou Vodafone"}
    states = {"ok": "vérifié", "waiting": "annoncé", None: "annoncé", "down": "EN PANNE", "refused": "refusé au Portugal"}

    def rows(l):
        return ["| Heure (Portugal) | Rencontre | Compétition | Où |", "|---|---|---|---|"] + [
            f"| {when(e['start'])} | {e['title'].replace('|', '/')} | {e['league'][:70].replace('|', '/')} | " + "; ".join(
                f"{s['n']} ({words[s['k']]}, {states[s.get('state')] if s['sure'] else 'à confirmer'})" for s in e["sources"] if s["k"] != "paid") + " |" for e in l]
    any_ = lambda e, *k: any(s["k"] in k and usable(s) for s in e["sources"])
    nothing = [e for e in evs if e["tier"] <= 3 and not free(e) and not any_(e, "dazn", "operators") and any(s["k"] == "paid" for s in e["sources"])]
    f = [e for e in evs if free(e)]
    d = [e for e in evs if not free(e) and any_(e, "dazn")]
    o = [e for e in evs if not free(e) and any_(e, "operators")]
    likely = [e for e in evs if not any(usable(s) and s["k"] != "paid" for s in e["sources"]) and any(s["k"] != "paid" and not s["sure"] for s in e["sources"])]
    out = [f"# Sport gratuit au Portugal, {when(now, '%Y-%m-%d %H:%M')}", "", f"{len(f)} rencontres gratuites sans compte, {len(d)} avec un compte DAZN gratuit, {len(o)} chez les opérateurs (SPORT TV+), {len(likely)} à confirmer.", ""]
    out += ["## En direct", ""] + rows([e for e in f + d + o if e["start"] <= now]) + ["", "## Gratuit, sans compte", ""] + rows([e for e in f if e["start"] > now])
    out += ["", "## SPORT TV+ (sans abonnement SPORT TV, opérateur TV nécessaire)", ""] + rows([e for e in o if e["start"] > now])
    out += ["", "## Probable, à confirmer", ""] + rows(likely) + ["", "## Gratuit avec un compte DAZN, les plus importants d'abord", ""] + rows(sorted((e for e in d if e["start"] > now), key=lambda e: (e["tier"], e["start"]))[:25])
    looks = lambda e: st.get("asked", {}).get(f"{e['title']} {e['start'] // DAY}", {}).get("n", 0)
    out += ["", "## Seulement sur une chaîne payante, rien de gratuit trouvé (cherché 24 h, 3 h, 30 min avant et au début)", ""] + [
        f"- {when(e['start'])} {e['title']} ({e['league'][:70]}) : " + ", ".join(dict.fromkeys(s["n"] for s in e["sources"] if s["k"] == "paid")) + (f" ; {looks(e)} recherche{'s' * (looks(e) > 1)} sur 4" if looks(e) else "") for e in sorted(nothing, key=lambda e: (e["tier"] > 0, e["start"]))[:40]]
    bad = [f"- {k} : {g['error']} ({g['fails']} échecs)" for k, g in st["grids"].items() if g["fails"]] + [f"- YouTube {c} : {y['error']}" for c, y in st["yt"].items() if y.get("error")]
    out += ["", "## Lecture de deux minutes", ""] + [f"- {u} : {p['status']}, {p['size']}, {p['seconds']} s, coupures {p['stalls']}" for u, p in st["played"].items()]
    out += ["", f"## Relevés ({len(st['yt'])} comptes YouTube lus, {len(st['found'])} trouvés sur {len(st['sites'])} sites officiels)", ""] + (bad or ["- aucun échec"])
    return "\n".join(out) + "\n"


# ---------- the job ----------

def publish(st, evs, now):
    """sport-live.json: written here each pass; pushed on the branch `health` when it changed, or every six hours, if asked to."""
    l = live(evs)
    text = json.dumps({"at": now * 1000, "events": l}, ensure_ascii=False, separators=(",", ":")) + "\n"
    write(STATE / "sport-live.json", text)
    if os.environ.get("IPTV4FREE_PUBLISH") != "1" or l == st.get("published") and now - st.get("published_at", 0) < 6 * HOUR:
        return

    def git(*a, **env):
        return subprocess.run(["git", *map(str, a)], cwd=ROOT, env={**os.environ, **env}, capture_output=True, text=True, timeout=120, check=True).stdout.strip()
    git("fetch", "-q", "origin", "health")
    head = git("rev-parse", "FETCH_HEAD")
    with tempfile.TemporaryDirectory() as d:
        git("read-tree", head, GIT_INDEX_FILE=f"{d}/i")
        blob = git("hash-object", "-w", STATE / "sport-live.json")
        git("update-index", "--add", "--cacheinfo", f"100644,{blob},sport-live.json", GIT_INDEX_FILE=f"{d}/i")
        tree = git("write-tree", GIT_INDEX_FILE=f"{d}/i")
    git("push", "-q", "origin", git("commit-tree", tree, "-p", head, "-m", "Free sport events") + ":refs/heads/health")  # a fast-forward, never forced
    st["published"], st["published_at"] = l, now


def one_pass():
    STATE.mkdir(parents=True, exist_ok=True)
    lock = (STATE / "lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("another pass is running")
        return 0
    path = STATE / "state.json"
    st = {"grids": {}, "sites": {}, "found": {}, "yt": {}, "videos": {}, "played": {}, **(json.loads(path.read_text("utf-8")) if path.is_file() else {})}
    save = lambda: write(path, json.dumps(st, ensure_ascii=False))
    if here() != "PT":
        log("this line does not come out in Portugal, or is down: nothing read")
        return 0
    now = int(time.time())
    a = grids(st, now)
    save()
    discover(st, now, json.loads((ROOT / "tools/sport_sites.json").read_text("utf-8"))["sites"])
    a += youtube(st, now)
    save()
    aliases = json.loads((ROOT / "tools/sport.json").read_text("utf-8"))["aliases"]
    evs = events(a, aliases, now)
    if look_again(st, evs, now, {c: f["n"] for c, f in official(st).items()}):
        evs = events(grids(st, now) + youtube(st, now, accounts=40, videos=40), aliases, now)
    verify(st, evs, now)
    write(STATE / "BILAN.md", bilan(st, evs, now))
    save()
    log(f"{len(evs)} events, {len(live(evs))} free without an account, {sum(any(s['k'] == ACCOUNT for s in e['sources']) for e in evs)} free on DAZN")
    try:
        publish(st, evs, now)
    except (subprocess.SubprocessError, OSError) as e:
        log(f"not published: {getattr(e, 'stderr', '') or e}")
    save()
    return 0


def job(what):
    plist, target = Path.home() / f"Library/LaunchAgents/{LABEL}.plist", f"gui/{os.getuid()}"
    launchctl = lambda *a: subprocess.run(["launchctl", *map(str, a)], capture_output=True, text=True)
    if what == "status":
        r = launchctl("print", f"{target}/{LABEL}")
        print("\n".join(l.strip() for l in r.stdout.splitlines() if re.search(r"^\s*(state|pid|runs|last exit code|run interval) =", l)) or "not installed")
        print((STATE / "BILAN.md").read_text("utf-8") if (STATE / "BILAN.md").is_file() else "no figures yet")
        return 0
    launchctl("bootout", f"{target}/{LABEL}")
    if what == "remove":
        plist.unlink(missing_ok=True)
        print("removed; the state stays in", STATE)
        return 0
    python = Path("/Library/Frameworks/Python.framework/Versions/3.13/bin/python3.13")  # under launchd, the one that may read ~/Documents
    (STATE / "logs").mkdir(parents=True, exist_ok=True)
    env = {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin", "PYTHONDONTWRITEBYTECODE": "1"}
    if os.environ.get("IPTV4FREE_PUBLISH") == "1":
        env["IPTV4FREE_PUBLISH"] = "1"
    with plist.open("wb") as f:
        plistlib.dump({"Label": LABEL, "ProgramArguments": [str(python if python.is_file() else sys.executable), str(Path(__file__).resolve()), "run"],
                       "RunAtLoad": True, "StartInterval": 15 * MIN, "Nice": 10, "EnvironmentVariables": env,
                       "StandardOutPath": str(STATE / "logs/sport.log"), "StandardErrorPath": str(STATE / "logs/sport.log")}, f)
    r = launchctl("bootstrap", target, plist)
    print(r.stderr.strip() or f"installed: every 15 minutes, again after a restart. Figures: {STATE / 'BILAN.md'}")
    return r.returncode


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("what", choices=("run", "install", "remove", "status"))
    a = ap.parse_args()
    if a.what != "run":
        return job(a.what)
    logs = STATE / "logs/sport.log"
    if logs.is_file() and logs.stat().st_size > 5 << 20:
        logs.write_text("", "utf-8")  # launchd appends to it: emptied in place
    try:
        return one_pass()
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
