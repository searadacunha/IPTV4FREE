#!/usr/bin/env python3
"""Sport en direct: which channels of the international TV guides show the competitions of tools/sport.json, and how
IPTV4FREE opens each (a free stream of the catalog, an official app, a TV operator, or nothing). No AI, no key.

    python3 tools/sport_grids.py            # fixtures of the next 3 days (ESPN) against the guides (epgshare01, as the app reads them)
    python3 tools/sport_grids.py --cached   # the guides already downloaded (tools/.cache/sources)

Writes hub/src/main/assets/sport.json (tools/sport.json, plus what the guides showed) and docs/SPORT-GRIDS.md. The app
applies the same matching to the guides it loads (Sport.kt): this run only finds the broadcasters of other countries.
"""
import argparse
import collections
import datetime
import gzip
import io
import json
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sources  # noqa: E402  conditional downloads through the probe's opener (public http(s) only)

ROOT = Path(__file__).resolve().parent.parent
ESPN = "https://site.api.espn.com/apis/site/v2/sports/"
EPG = "https://epgshare01.online/epgshare01/epg_ripper_{}.xml.gz"
COUNTRY = {"PT1": "pt", "BR1": "br", "BR2": "br", "BEIN1": "qa", "US_SPORTS1": "us", "SA2": "sa", "AE1": "ae", "FR1": "fr",
           "ES1": "es", "UK1": "uk", "IT1": "it"}
# words too common to name a team alone; the whole name still matches ("real madrid", "man united")
STOP = {"club", "clube", "futebol", "football", "soccer", "united", "city", "real", "athletic", "atletico", "deportivo",
        "olympique", "saint", "borussia", "internacional", "sport", "sports", "town", "rovers", "wanderers", "the"}
QUALITY = re.compile(r"\b(u?hd|fhd|sd|4k|uhd)\b")


def key(s):
    """Lowercase, no accents, words separated by one space, padded: ' man united '."""
    s = "".join(c for c in unicodedata.normalize("NFD", s.lower()) if not unicodedata.combining(c))
    return " " + " ".join(re.sub(r"[^a-z0-9]+", " ", s).split()) + " "


def compact(name):
    """A channel's name without spaces nor quality tag: 'SPORT TV1 HD' and 'Sport TV 1' are both 'sporttv1'."""
    return QUALITY.sub(" ", key(name)).replace(" ", "")


def phrases(team, aliases):
    """What a guide may write for a team: its names, their aliases, and their distinctive words."""
    whole = {key(n) for n in team if n.strip()}
    whole |= {key(a) for n in list(whole) for a in aliases.get(n.strip(), [])}
    return whole | {f" {w} " for n in whole for w in n.split() if len(w) >= 4 and w not in STOP}


def shows(event, title):
    """True when a programme's title names this event: both teams of a match, UFC for a UFC card."""
    t = key(title)
    if event["kind"] == "card":
        return " ufc " in t
    return all(any(p in t for p in side) for side in event["sides"])


def on_air(event, start, stop):
    """The programme is on air 15 minutes after kick-off (a match), or during the first six hours (a card)."""
    if event["kind"] == "card":
        return start < event["start"] + 6 * 3600 and stop > event["start"]
    return start <= event["start"] + 900 < stop


def get_json(url):
    code, body, _ = sources._get(url, {})
    if code != 200:
        raise OSError(f"HTTP {code} {url}")
    return json.loads(body)


def events_of(payload, feed, aliases, only=None):
    """ESPN scoreboard or team schedule to events: id, league, start, the two teams' phrases (or a UFC card)."""
    out = []
    for e in payload.get("events", []):
        c = e["competitions"][0]
        teams = [x.get("team") or {} for x in c.get("competitors", [])]
        start = datetime.datetime.fromisoformat(e["date"].replace("Z", "+00:00")).timestamp()
        league = (e.get("league") or {}).get("slug")
        ev = {"id": e["id"], "feed": f"{feed.split('/')[0]}/{league}" if league else feed, "name": e.get("name", ""), "start": start}
        if feed.startswith("mma/"):
            out.append({**ev, "kind": "card"})
        elif len(teams) == 2 and (only is None or {t.get("id") for t in teams} & only):
            names = [[t.get(k, "") for k in ("displayName", "shortDisplayName", "name", "location")] for t in teams]
            out.append({**ev, "kind": "match", "teams": [n[0] for n in names], "sides": [phrases(n, aliases) for n in names]})
    return out


def fixtures(conf, days, today):
    """The events of the next [days] days: each league's match days from its calendar, then the followed teams."""
    window = {(today + datetime.timedelta(d)).strftime("%Y%m%d") for d in range(days)}
    found = {}
    for f in conf["feeds"]:
        only = set(f["teams"]) if f.get("teams") else None
        try:
            first = get_json(ESPN + f["k"] + "/scoreboard")
            cal = first["leagues"][0].get("calendar", [])
            dates = sorted({d[:10].replace("-", "") for d in cal if isinstance(d, str)} & window)
            pages = [first] if f["k"].startswith("mma/") else [get_json(ESPN + f["k"] + f"/scoreboard?dates={d}") for d in dates]
        except (OSError, ValueError, KeyError, IndexError) as e:
            print(f"{f['k']}: {e}", file=sys.stderr)
            continue
        for p in pages:
            found.update((e["id"], e) for e in events_of(p, f["k"], conf["aliases"], only))
    for t in conf["teams"]:
        try:
            found.update((e["id"], e) for e in events_of(get_json(ESPN + f"{t['sport']}/all/teams/{t['id']}/schedule?fixture=true"), f"{t['sport']}/all", conf["aliases"]))
        except (OSError, ValueError, KeyError) as e:
            print(f"team {t['id']}: {e}", file=sys.stderr)
    end = datetime.datetime.combine(today, datetime.time(), datetime.timezone.utc).timestamp() + days * 86400
    return [e for e in found.values() if e["start"] < end]


def guide(code, cached):
    """(channels id -> display name, programmes (channel, start, stop, title)) of an epgshare01 file."""
    def get(url, headers):
        code_, body, h = sources._get(url, headers)
        return code_, gzip.decompress(body) if code_ == 200 else body, h
    text = sources.fetch_list(f"guide-{code}", EPG.format(code), refresh=not cached, get=get, entries=lambda t: t.count("<programme"))
    if "<!ENTITY" in text[:65536]:  # a downloaded file: no entity may expand (billion laughs); expat never fetches a DTD
        raise ET.ParseError("entity declarations refused")
    chans, progs = {}, []
    for _, el in ET.iterparse(io.BytesIO(text.encode("utf-8"))):  # element by element: a guide inflates to tens of MB
        if el.tag == "channel":
            chans[el.get("id")] = el.findtext("display-name") or el.get("id")
            el.clear()
        elif el.tag == "programme":
            t = lambda a: datetime.datetime.strptime(el.get(a), "%Y%m%d%H%M%S %z").timestamp()
            progs.append((el.get("channel"), t("start"), t("stop"), el.findtext("title") or ""))
            el.clear()
    return chans, progs


def merged(counter):
    """One row per channel: a city's copy ("São Paulo/SP  ESPN 4 HD") is the channel ("ESPN 4"), under its shortest name."""
    best = {}
    for (c, n, gid), k in counter.items():
        key_ = (c, compact(re.sub(r"^.*/\w\w\s+", "", n)))
        old = best.get(key_)
        if old is None or len(n) < len(old[0][1]):
            best[key_] = ((c, n, gid), max(k, old[1] if old else 0))
        else:
            best[key_] = (old[0], max(k, old[1]))
    return sorted(best.values(), key=lambda x: -x[1])


def how(name, gid, catalog, registry, brands):
    """How the app opens a channel: 'free' (a stream of the catalog), 'app:<id>', 'operators', or '' (it does not)."""
    if compact(name) in catalog:
        return "free"
    e = registry.get(gid) or registry.get(compact(name))
    if e and e.get("status") == "AVAILABLE":
        return "free"
    if e and e.get("app"):
        return "app:" + e["app"]
    if e and e.get("operators") or brands.get(name) in ("btv", "eurosport", "sporttv", "dazn"):
        return "operators"
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cached", action="store_true", help="the guides already downloaded")
    ap.add_argument("--days", type=int, default=3, help="days of fixtures: the guides hold three to seven")
    a = ap.parse_args()
    conf = json.loads((ROOT / "tools/sport.json").read_text("utf-8"))
    today = datetime.datetime.now(datetime.timezone.utc).date()
    events = fixtures(conf, a.days, today)
    print(f"{len(events)} events in {a.days} days", file=sys.stderr)
    catalog = {compact(i["n"]) for r in json.loads((ROOT / "hub/src/main/assets/catalog.json").read_text("utf-8"))["rows"] for i in r["items"]}
    reg = json.loads((ROOT / "hub/src/main/assets/registry.json").read_text("utf-8"))["channels"]
    registry = {e.get("epg"): e for e in reg if e.get("epg")} | {compact(e["name"]): e for e in reg}
    brand_re = {b: re.compile(r, re.I) for b, r in conf["brands"].items()}
    seen = collections.defaultdict(collections.Counter)  # feed -> (country, channel, guide id) -> matches
    for code in conf["guides"]:
        try:
            chans, progs = guide(code, a.cached)
        except (RuntimeError, ET.ParseError, OSError) as e:
            print(f"guide {code}: {e}", file=sys.stderr)
            continue
        for ev in events:
            hit = {(COUNTRY[code], chans.get(ch, ch), ch) for ch, start, stop, title in progs if on_air(ev, start, stop) and shows(ev, title)}
            for h in hit:
                seen[ev["feed"]][h] += 1
        print(f"guide {code}: {len(chans)} channels, {len(progs)} programmes", file=sys.stderr)
    brand = lambda n: next((b for b, r in brand_re.items() if r.search(n)), "")
    out = {k: v for k, v in conf.items() if k not in ("about", "guides", "brands")}
    out["checked"] = today.isoformat()
    # the press's broadcaster first (the app lists them in this order), then what the Portuguese guide showed, most seen first
    seen_pt = lambda f: collections.Counter({brand(n): k for (c, n, _), k in seen.get(f, {}).items() if c == "pt"})
    out["pt"] = {f: list(dict.fromkeys(conf["pt"].get(f, []) + [b for b, _ in seen_pt(f).most_common() if b])) for f in sorted(set(conf["pt"]) | set(seen))}
    out["pt"] = {f: v for f, v in out["pt"].items() if v}
    out["seen"] = {f: [{"c": c, "n": n, "k": k, "how": how(n, gid, catalog, registry, {n: brand(n)})} for (c, n, gid), k in merged(cnt)]
                   for f, cnt in sorted(seen.items())}
    (ROOT / "hub/src/main/assets/sport.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", "utf-8")
    report(out, events, conf)
    return 0


def report(out, events, conf):
    words = {"free": "free stream in the catalog", "operators": "TV operator apps (NOS, MEO, Vodafone)", "": "none"}
    lines = [f"# Sport en direct: who shows what ({out['checked']})", "",
             f"Made by `tools/sport_grids.py`: {len(events)} fixtures of the next days (ESPN's public API) matched against "
             f"{len(conf['guides'])} TV guides (epgshare01: {', '.join(conf['guides'])}). A channel is listed when one of its "
             "programmes names both teams and is on air 15 minutes after kick-off. The app does the same on the guides it "
             "loads (Portugal always), so the Portuguese column is checked match by match on the TV.", "",
             "Usual broadcaster in Portugal (`pt`), from the press of December 2026 and the guides: " +
             "; ".join(f"{f}: {', '.join(v)}" for f, v in out["pt"].items()) + ".", ""]
    for f, rows in out["seen"].items():
        lines += [f"## {f}", "", "| Country | Channel | Matches | In IPTV4FREE |", "|---|---|---:|---|"]
        lines += [f"| {r['c']} | {r['n']} | {r['k']} | {words.get(r['how'], 'official app ' + r['how'][4:])} |" for r in rows] + [""]
    (ROOT / "docs/SPORT-GRIDS.md").write_text("\n".join(lines) + PRESS, "utf-8")


PRESS = """
## Sources of the usual broadcasters (December 2026)

- Premier League and LaLiga on DAZN in Portugal, Serie A, Ligue 1 and the Saudi Pro League on SPORT TV:
  [Marketeer, DAZN ou Sport TV? 2026/27](https://marketeer.sapo.pt/dazn-ou-sport-tv-o-guia-para-escolher-onde-ver-desporto-em-2026-27/).
- Champions League: SPORT TV's first two picks, DAZN the others:
  [RTP](https://www.rtp.pt/noticias/futebol-internacional/dazn-reforca-direitos-da-liga-dos-campeoes-sporttv-com-primeiras-escolhas_d1738135).
- Saudi Pro League abroad: Band, Canal GOAT (YouTube) and SporTV in Brazil, Xsports two matches a round, Thmanyah in the
  Middle East, free YouTube streams in some markets: [SportBusiness](https://www.sportbusiness.com/news/spl-turns-to-creators-in-footballco-tie-up/),
  [Sportcal](https://www.sportcal.com/media/xsports-adds-saudi-pro-league-to-soccer-rights-stable/).
- LiveModeTV, free on YouTube in Portugal (CazéTV's company): [ECO](https://eco.sapo.pt/descodificador/o-que-e-a-livemodetv-e-porque-a-erc-ameaca-multar-um-canal-de-youtube/).
  Its official channel is `@livemodetv_pt` (verified, about a million subscribers); `@LiveModeTV` and
  `@LiveModeTVPortugal` are not it.
- "51 Kuwait": the listings name it for Kuwait's own league (KTV Sport), not for Al-Nassr; no guide of this run shows it.
- AFC Champions League Elite: Canal 11, named for Portugal by [the AFC itself](https://www.the-afc.com/en/club/afc_champions_league/where_to_watch.html).
  Its free international feed carried the same live show as Canal 11's guide on 2026-12-21; a match may still be left out of
  it, so it stays "to be confirmed". The AFC shows Al Nassr - Al Wasl (27 December) on YouTube, everywhere but in Portugal.
- UFC: no source names a broadcaster for Portugal (ufc.com, the press, SPORT TV's and DAZN's schedules, 2026-12-21). The app says
  "no known source", not that there is none.

## What the app reads itself

The fixtures (ESPN), [SPORT TV's guide page](https://www.sporttv.pt/guia) (ten days, live programmes only), DAZN Portugal's
schedule (seven days, with what is free with an account and what is pay-per-view) and the light page of 94 official YouTube
accounts (`assets/youtube.json`). Hours are kept in UTC and shown in the TV's time zone; checked on 2026-12-21 against ESPN for
the matches both announce.
"""


if __name__ == "__main__":
    sys.exit(main())
