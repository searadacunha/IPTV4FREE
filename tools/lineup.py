#!/usr/bin/env python3
"""A TV line-up as a list of wants: which of its channels IPTV4FREE already plays free, which have an authorised free stream
nobody has played yet, which are sold by subscription, which nobody knows.

    python3 tools/lineup.py account                # the owner's own account, ~/.config/iptv4free/lineup.json
    python3 tools/lineup.py read FILE [--label X]  # an M3U list, or JSON [{group, name, logo, epg}]
    python3 tools/lineup.py match [--label X]      # report.csv and matches.json in the state folder
    python3 tools/lineup.py sites|play [--label X] [--minutes 20]
    python3 tools/lineup.py seen KEY [--wrong] [--id tvg-id]   # somebody looked at frames/KEY_*.jpg
    python3 tools/lineup.py check|deliver [--label X]

Only names, groups, logos and guide ids are read and kept. No stream address of the line-up, no account and no password is
ever written: not to a file, not to the log. A line-up says what is wanted, never where to take it: every stream comes from
the project's own sources, under their rules (docs/SOURCE-ENGINE.md), and is played before it counts (docs/HARVEST.md).
The line-ups stay in the state folder, outside the repository.
"""
import argparse
import collections
import concurrent.futures
import csv
import json
import os
import re
import sys
import tempfile
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_streams as cs  # noqa: E402
import harvest as hv  # noqa: E402
import probe_streams as ps  # noqa: E402
import provenance  # noqa: E402
import registry  # noqa: E402
import sources  # noqa: E402
import wikidata  # noqa: E402

STATE = hv.STATE.parent / "lineup"
CATALOG, MANIFEST = ps.ROOT / "hub/src/main/assets/catalog.json", sources.Wanted.manifest
GATE = sources.Wanted()
ACCOUNT = Path(os.environ.get("IPTV4FREE_LINEUP", Path.home() / ".config/iptv4free/lineup.json"))
ARAB = "ae bh dz eg iq jo kw lb ly ma mr om ps qa sa sd so sy tn ye".split()
LATIN = "ar bo cl co cr cu do ec gt hn mx ni pa pe pr py sv uy ve us es".split()
INDIA = "in lk bd pk uk".split()
BALKAN = "rs hr ba si me mk xk".split()
CARIBBEAN = "ag ai aw bb bm bs bq cw dm do gd gp gy ht jm kn ky lc mq ms pr sr sx tc tt vc vg vi cv us".split()
# what line-ups write instead of a country's code: before a name ("ALB - RTK 1") or as a group ("EU | POLONIA")
PLACES = {**{k: [v] for k, v in {
    "gb": "uk", "eng": "uk", "england": "uk", "usa": "us", "ie": "ie", "arg": "ar", "arm": "am", "aze": "az", "afg": "af", "ukr": "ua", "ukrain": "ua", "sw": "se", "bu": "bg", "pn": "pa",
    "rdom": "do", "dominican": "do", "polonia": "pl", "hungarian": "hu", "slo": "si", "cafr": "ca", "caf": "ca", "camaroon": "cm", "kor": "kr", "southkorea": "kr", "uae": "ae", "ger": "de",
    "ita": "it", "esp": "es", "fra": "fr", "por": "pt", "bra": "br", "tur": "tr", "gre": "gr", "ned": "nl", "bel": "be", "sui": "ch", "aus": "au", "ppv": "us", "makedonia": "mk"}.items()},
    "alb": ["al", "xk", "mk"], "albania": ["al", "xk", "mk"], "exyu": BALKAN, "ar": ["ar", *ARAB], "arabic": ARAB, "osn": ARAB, "myhd": ARAB, "bein": ["qa", *ARAB], "latin": LATIN, "latino": LATIN,
    "ku": ["iq", "tr", "ir", "sy", "de", "se", "uk"], "kurdish": ["iq", "tr", "ir", "sy", "de", "se", "uk"], "car": CARIBBEAN, "caribbean": CARIBBEAN, "ir": ["ir", "uk", "us", "ae", "tr"], "iran": ["ir", "uk", "us", "ae", "tr"],
    **{k: INDIA for k in "tamil telugu telgu hindi bengali bangla malayalam mal punjabi marathi gujarati kannada bhojpuri english sports".split()}, "americas": ["ca", "us"]}
QUALITY = r"(?:f?u?hd|sd|4k|8k|hevc|h ?26[45]|raw|lq|hq|vip|hdr|multi|backup|bk|full hd|\d{3,4}p|\d\d ?fps|b\d|test|new|live)"
# rows that are not a channel: an event's slot, a separator, a message
SLOT = re.compile(r"^\W*$|#{3,}|^(?:ppv\b|(?:nfl|nba|mlb|nhl|ncaa\w*|mls|ufc|mma|boxing|wrestling|bellator|espn plus|dazn event|baseball event|event|match|game|multi ?sports?|a la carte|canalplay)\W*(?:game|event|pass|teams?)?\W*\d+$|"
                  r"(?:nfl|nba|mlb|nhl) teams?\b|corona ?virus|.*\bstats$|test\b|no event)", re.I)
# renamed since the line-up was written, or known here under another name: (country, name without spaces) -> tvg-id
RENAMED = {("fr", "equipe21"): "LEquipe.fr", ("fr", "planete"): "PlanetePlus.fr", ("fr", "planeteci"): "PlanetePlusCrime.fr", ("fr", "planeteaande"): "PlanetePlusAventure.fr", ("fr", "infosport"): "InfosportPlus.fr",
           ("pt", "tvi24"): "CNNPortugal.pt", ("pt", "axnblack"): "AXNMovies.pt", ("pt", "tvei"): "TVEInternacionalEurope.es", ("pt", "tve24h"): "24Horas.es", ("pt", "tvgalicia"): "GaliciaTVEuropa.es",
           ("pt", "ftv"): "FashionTVEurope.fr", ("pt", "bloomberg"): "BloombergTV.us", ("pt", "tcvcabo"): "TCV.cv", ("pt", "afromusic"): "AfroMusicChannel.ao", ("fr", "neutical"): "NauticalChannel.it", ("fr", "djazz"): "StingrayDJAZZ.ca",
           ("br", "sbt"): "SBTNacional.br"}
# sold by subscription wherever they are, whatever the database knows of them: only said of a channel without a free source
BRANDS = re.compile(r"^(?:canal ?\+|canal (?:cin[eé]ma|sport|family|decale|s[eé]ries|news)|cin[eé] ?\+|cine (?:premier|club|classic|emotion|frisson|famiz)|c more|cartoon ?network|boomerang|nick(?:elodeon|toons| jr| junior)?\b|"
                    r"disney|discovery|animal planet|nat(?:ional)? geo|investigation discovery|id investigation|hbo|cinemax|showtime|starz|telecine|fox (?:life|movies|crime|comedy|premium|cinema|action|classics?|family)|fox$|fx[xm]?$|"
                    r"axn|syfy|amc$|tnt|tbs|tcm|warner|paramount|comedy central|sony|star (?:sports|gold|plus|movies|world)|zee |colors |super ?sport|ten \d|willow|viasat|filmbox|extreme sports|bbc (?:earth|first|brit)|"
                    r"tv ?cine|orange cinema|ocs|telefoot|rmc sport|be?in |bein|sky (?!news)|polsat (?:sport|film)|eleven ?sports?|canal\+|digi (?:sport|film|gold|world|life)|arena ?sport|sport ?klub|match! |yes \d|osn|art (?:kino|sport)|"
                    r"mtv(?! leban|3)|vh1|e!|tlc|dtx|h2$|history|a&e|lifetime|hallmark|sundance|espn|nfl|nba|nhl|mlb|tyc|win sports|goltv|premiere|combate|sportv|globo(?!vis)|gnt|multishow|megapix|play sports|voo ?sport|ziggo|movistar|vamos)", re.I)
SPOKEN = {"fr": "french francais france", "pt": "portugal portugues", "br": "brasil brazil", "uk": "english uk", "us": "usa english", "de": "deutsch german deutschland", "es": "espanol espana spanish", "it": "italia italy",
          "tr": "turkiye turk turkce", "pl": "polska poland", "ro": "romania ro", "am": "armenia am", "in": "india", "pk": "pakistan", "bd": "bangla bangladesh", "ae": "arabic", "ru": "russia"}
TAIL = re.compile(r"(?i)\s+(?:plus|europ[ae]|international|usa|uk|live|kurd|" + "|".join(sorted({w for v in SPOKEN.values() for w in v.split()} | {"ro", "am", "sat"})) + r")$")
HOMONYMS = {("af", "watan"), ("us", "abcnews")}  # Afghanistan's and America's are not Egypt's and Australia's, the only ones the database has
NUMBERS = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "un": "1", "deux": "2", "trois": "3", "uno": "1", "dos": "2"}
OPEN = ("GEO_RESTRICTED", "DRM_UNSUPPORTED", "PROVIDER_INTEGRATION_UNAVAILABLE")  # the registry's word for a channel that is free, but only in its country or in its own app: not a pay one
FREE, VERSION, PLAYABLE, PAY, NONE, UNKNOWN = "free", "free in another version", "to play", "subscription", "no free source", "unknown name"
EVERYWHERE = {"emea", "europe", "eu", "international", "world", "global", "row"}  # feeds made for abroad: the same channel for a viewer here
GENERIC = re.compile(r"^(?:the )?(?:channel|canal|chaine|kanal|kanali|televisi\w+|tv|sports?|news|movies?|kids|music|prime|plus|gold|drama|cartoons?|cinema|big brother)(?: ?tv)? ?\d*$", re.I)


# ---------------------------------------------------------------- reading a line-up

def rows_of(entries):
    """Entries reduced to what may be kept: a logo only when it says nothing of the account."""
    out = []
    for e in entries:
        logo = e.get("logo") or ""
        p = urllib.parse.urlsplit(logo)
        keep = p.scheme == "https" and p.hostname and p.username is None and not (p.query or p.fragment or p.port) and not ps.bare_ip(logo) and p.hostname != e.get("server")
        out.append({"group": " ".join((e.get("group") or "").split()), "name": " ".join((e.get("name") or "").split()), "logo": logo if keep else "", "epg": (e.get("epg") or "").strip()})
    return [r for r in out if r["name"]]


def read(path):
    text = Path(path).read_text("utf-8", "replace")
    if text.lstrip("\ufeff").startswith("#EXTM3U"):
        return rows_of({**c, "epg": c["id"]} for c in ps.parse_m3u(text, "line-up"))
    return rows_of({"group": r.get("group") or r.get("bouquet"), "name": r.get("name") or r.get("line"), "logo": r.get("logo"), "epg": r.get("epg")}
                   for r in json.loads(text) if not r.get("bold"))


# Only the probe's public-address HTTPS transport. No redirect, proxy or other URL handler.
_ACCOUNT_OPENER = urllib.request.OpenerDirector()
_ACCOUNT_OPENER.add_handler(ps._HTTPSHandler())


def account(conf, fetch=None):
    """Read an authorised account's channel metadata. Never report the URL, response text or transport error."""
    def get(url):
        try:
            if fetch is not None:
                return fetch(url)
            req = urllib.request.Request(url, headers={"User-Agent": ps.UA})
            with _ACCOUNT_OPENER.open(req, timeout=60) as response:
                code = response.status
                if code == 200:
                    body = response.read(sources.MAX_LIST + 1)
        except Exception:
            raise RuntimeError("could not read the account securely") from None
        if code != 200:
            raise RuntimeError(f"the account's server answered {code}")
        if len(body) > sources.MAX_LIST:
            raise RuntimeError("the account's list is too large")
        return body.decode("utf-8", "replace")

    if not isinstance(conf, dict) or not (conf.get("m3u") or (conf.get("server") and conf.get("username") and conf.get("password"))):
        raise RuntimeError("fill in server, username and password, or m3u")
    url = conf.get("m3u") or conf["server"]
    try:
        p = urllib.parse.urlsplit(url)
        if (ps.ALLOW_PRIVATE or p.scheme != "https" or not p.hostname or p.username is not None or p.port == 0
                or re.search(r"[\x00-\x20\x7f\s\\#]", url) or "%" in p.netloc or ("?" in url and not conf.get("m3u"))):
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        raise RuntimeError("use a direct public HTTPS account URL or read an authorised local file") from None
    try:
        if conf.get("m3u"):
            text = get(url)
            if not text.lstrip("\ufeff").startswith("#EXTM3U"):
                raise RuntimeError("the account's list is not an M3U")
            return rows_of({**c, "epg": c["id"], "server": p.hostname} for c in ps.parse_m3u(text, "line-up"))
        base = f"{url.rstrip('/')}/player_api.php?{urllib.parse.urlencode({'username': conf['username'], 'password': conf['password']})}"
        groups = {str(g["category_id"]): g["category_name"] for g in json.loads(get(base + "&action=get_live_categories"))}
        live = json.loads(get(base + "&action=get_live_streams"))
        return rows_of({"group": groups.get(str(c.get("category_id")), ""), "name": c.get("name"), "logo": c.get("stream_icon"), "epg": c.get("epg_channel_id"),
                        "server": p.hostname} for c in live)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise RuntimeError("the account's server gave no usable channel list") from None


# ---------------------------------------------------------------- which channel a row is

def ascii_words(text):
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


def places(text, known):
    """The countries a prefix or a group means, [] when it means none."""
    for w in (re.sub(r"[^a-z]", "", ascii_words(text)), *(re.sub(r"[^a-z]", "", x) for x in re.split(r"[|/\[\]]|\bvip\b", ascii_words(text)))):
        if w in PLACES or w in known:
            return PLACES.get(w) or known[w]
    return []


def tidy(row, known):
    """(name without prefix nor quality, countries of its group then of its prefix)."""
    name, group = row["name"].replace("–", "-").replace("—", "-"), row["group"]
    where, prefix = places(group.partition("|")[2] or group, known), []
    if m := re.match(r"\s*\|?\s*([A-Za-z][A-Za-z ]{1,9}?)\s*(?:\|\s*[A-Za-z]{2}\s*)?[-:|]+\s*(?=\S)", name):
        prefix = places(m[1], known)
        if prefix or re.fullmatch(r"(?i)(vip|sports?|ppv)", m[1]):
            name = name[m.end():]
    name = re.sub(rf"(?i)[\[(]\s*(?:{QUALITY}|[a-z]{{1,4}}|kurd|not 24|[a-z]*[ -]?sub|test only)\s*[\])]", " ", name)
    name = re.sub(rf"(?i)(?:\s*\|)?\s*\b{QUALITY}\b(?=\W|$)", " ", name)
    name = re.sub(r"(?i)\s*\+\s*\d+\s*h?\s*$|\s*\|.*$", " ", name)  # an hour later is the same channel
    name = re.sub(r"[\s.|:;-]+$|^[\s.|:;-]+", "", " ".join(name.split()))
    return name, where, [c for c in prefix if c not in where]


def spellings(name):
    """Keys of a name, the closest first: as written, with figures for numbers, without "TV", in the singular ("BT Sports 1")."""
    plain = re.sub(r"[^a-z0-9+&]+", " ", ascii_words(name).replace("&", " and ")).split()
    figures = [NUMBERS.get(w, w) for w in plain]
    bare = [w for w in figures if w not in ("tv", "the", "channel", "la", "le", "television")]
    single = "".join(re.sub(r"(?<=[a-z]{4})s$", "", w) for w in bare).replace("+", "")
    return list(dict.fromkeys(k for k in ("".join(plain), "".join(figures), "".join(bare), "".join(bare).replace("+", ""), single) if len(k) > 1))


class Names:
    """The channels of the iptv-org database by name; closed and adult ones are known, never wanted."""

    def __init__(self, channels, countries=(), prefer=(), more=None):
        self.meta, self.prefer, self.more = {**{c["id"]: c for c in channels}, **(more.meta if more else {})}, prefer, more  # prefer: between two channels of one name, one that has a free stream; more: the names tried after these
        self.known = {c["code"].lower(): [c["code"].lower()] for c in countries} | {re.sub(r"[^a-z]", "", ascii_words(c["name"])): [c["code"].lower()] for c in countries}
        self.land = {c["code"].lower(): c["name"] for c in countries}
        self.by = [collections.defaultdict(set) for _ in range(5)]
        for c in channels:
            for n in hv.names(c):
                for level, k in enumerate(spellings(hv.clean(n) or n)):
                    self.by[level][k].add(c["id"])

    def find(self, name, *lands):
        """The one channel of that name: in the group's countries, then the prefix's, else anywhere when only one bears it. Tried
        as written, then without what follows (a town, "Plus", a language), then with the country's language. The second list
        (Wikidata's, tools/wikidata.py) is asked last, in these countries only, as its aliases are those of whole networks, and never
        without the town: "NBC 10 (Knoxville)" is not the NBC 10 it knows."""
        return self.here(name, *lands) or self.abroad(name, *lands) or (self.more.among(name, next(filter(None, lands)), 0) if self.more and any(lands) and "(" not in name else "")

    def here(self, name, *lands):
        short = re.sub(r"\s*\([^)]*\)", "", name).strip()
        for n in dict.fromkeys(filter(None, (name, short, TAIL.sub("", short)))):
            for where in filter(None, lands):
                if found := RENAMED.get((where[0], "".join(spellings(n)[:1]))) or self.among(n, where) \
                        or next((i for w in SPOKEN.get(where[0], "").split() if (i := self.among(f"{n} {w}", where) or self.anywhere(f"{n} {w}"))), ""):
                    return found
        return ""

    def abroad(self, name, *lands):
        short = re.sub(r"\s*\([^)]*\)", "", name).strip()
        if any((c, k) in HOMONYMS for where in lands for c in where[:1] for k in spellings(short)):
            return ""
        return self.anywhere(name) or self.anywhere(short)

    def among(self, name, where, sure=4):
        """[sure]: how many of the spellings are enough by themselves; with the others, a short name counts in the group's own country only."""
        keys = spellings(name)
        for n, k in enumerate(keys):
            for by in self.by:
                hit = [i for i in by.get(k, ()) if self.meta[i]["country"].lower() in where]
                hit = [i for i in hit if not self.meta[i].get("closed")] or hit
                for better in (lambda i: self.meta[i]["country"].lower() == where[0], lambda i: spellings(self.meta[i]["name"])[:1] == keys[:1], lambda i: i in self.prefer):
                    if len(hit) > 1:
                        hit = [i for i in hit if better(i)] or hit
                if len(hit) == 1 and (n < sure or len(k) >= 8 or self.meta[hit[0]]["country"].lower() == where[0]):
                    return hit[0]
        return ""

    def anywhere(self, name):
        """Whatever the country: "Sky News" of a Portuguese group is Britain's; "Channel 24" or "Prime" could be anybody's."""
        keys = spellings("" if GENERIC.match(name) else name)
        hit = [i for i in self.by[0].get(keys[0], ()) if not self.meta[i].get("closed")] if keys and len(keys[0]) >= 5 else []
        hit = [i for i in hit if i in self.prefer] or hit if len(hit) > 1 else hit
        return hit[0] if len(hit) == 1 else ""


def who(prefer):
    """Every channel by name: iptv-org's, then Wikidata's."""
    base, countries = registry.download("channels", False), registry.download("countries", False)
    return Names(base, countries, prefer, Names(wikidata.merged(base, spellings), countries, prefer))


def told(label):
    """{group|name: tvg-id} of the rows somebody recognised (tools/review.py answers), next to the line-up; "" says it is no channel."""
    path = folder(label) / "names.json"
    return json.loads(path.read_text("utf-8")) if path.is_file() else {}


# ---------------------------------------------------------------- what is free of it

def streams_of(ctx, refresh=False):
    """tvg-id without feed -> (its streams, those that may be played). Of iptv-org, which lists anybody's streams, only what the
    harvest's own rule accepts: the broadcaster's domain, an official platform, or a stream its site shows. A shared CDN is none
    of these: beyond the languages this project knows, nobody listed the pay channels that are relayed there."""
    known, may = collections.defaultdict(list), collections.defaultdict(list)
    for a in sources.PUBLIC:
        if a.report_only or isinstance(a, sources.Harvested):
            continue
        for c in a.entries(refresh):
            cid = ps.base_id(sources.SAME.get(c["id"], c["id"]))
            meta = ctx["channel_meta"].get(cid)
            if not meta or meta.get("is_nsfw") or c.get("headers") or c.get("drm"):
                continue
            c = {**c, "id": sources.SAME.get(c["id"], c["id"]), "lang": ctx["lang_of"].get(c["url"]) or "", "site": (ctx["site_of"].get(cid) or "").replace("http://", "https://", 1)}
            gate = GATE if a.name == "iptv-org" else a
            known[cid].append(c)
            if gate.authorised(c):  # a pay brand's name alone refuses nothing: the gate asks its own site for a proof
                may[cid].append(c)
    return known, may


def held(base, names, cid, name, where):
    """(the catalog's entry for a channel, whether it is another version of it): another town's station of an American network,
    another language, the same an hour later. A platform's channel, whose country nobody says, only counts when no other bears that name."""
    spoken = {w for c in where for w in SPOKEN.get(c, "").split()} | set(where)
    feeds = [i for i in base.items if cid and ps.base_id(i.get("id", "")).lower() == cid.lower()]
    if feeds:
        ours = [i for i in feeds if ps.identity(i["id"]) == cid.lower() or i["id"].partition("@")[2].lower() in EVERYWHERE | spoken]
        item = (ours or feeds)[0]
        # The international feed shares the national guide identifier but has different rights and programmes.
        international = cid.lower() == "canal11.pt" and "internacional" in item["n"].lower() and "internacional" not in name.lower()
        return item, not ours or international
    item, _ = base.find(cid or f"{hv.squeeze(name)}.{(where or [''])[0]}", name)
    if not item:
        return None, False
    theirs = ps.base_id(item.get("id", ""))
    if item.get("c"):
        return (item, bool(cid) and theirs in names.meta) if item["c"] in ([ps.country(cid)] if cid else where) else (None, False)
    if re.match(r"(?i)(abc|nbc|cbs|fox|cw|pbs) ?\d", name):  # an American town's station: its free stream is its news desk's, not its broadcast
        return item, True
    if GENERIC.match(name) or hv.squeeze(name) not in (hv.squeeze(item["n"]), hv.squeeze(item["n"] + "tv")) or len(hv.squeeze(name)) < 6 or cid and len(names.by[0].get(spellings(name)[0], ())) > 1:
        return None, False
    return item, False


def match(rows, names, base, free, listed, reasons, told=None):
    """One line per channel of the line-up: what it is, and what of it is free. Copies in several qualities count once. PAY says how
    the channel is sold, not that nothing of it is free: sites() and play() look for it like for the others."""
    out = collections.OrderedDict()
    for r in rows:
        name, group, prefix = tidy(r, names.known)
        if SLOT.match(name) or SLOT.match(r["name"]):
            out.setdefault(("slot", name.lower(), r["group"]), {"name": name or r["name"], "group": r["group"], "id": "", "state": "", "copies": 0})["copies"] += 1
            continue
        cid = (told or {}).get(f"{r['group']}|{name}") or names.find(name, group, prefix)
        meta = names.meta.get(cid) or {}
        land = meta.get("country", "").lower() or (prefix or group or [""])[0]
        k = (cid,) if cid else (hv.squeeze(name) or name, land)
        if k in out:
            out[k]["copies"] += 1
            continue
        item, version = held(base, names, cid, meta.get("name") or name, group + prefix)
        reason, state = "", UNKNOWN
        if item:
            state, reason = (VERSION, item["n"]) if version else (FREE, "")
        elif free.get(cid):
            state = PLAYABLE
        elif reasons.get(cid) == "SUBSCRIPTION_REQUIRED" or reasons.get(cid) not in OPEN and (hv.pay(meta.get("name") or name) or BRANDS.match(meta.get("name") or name) or BRANDS.match(name)):
            state, reason = PAY, "SUBSCRIPTION_REQUIRED"
        elif cid:
            state, reason = NONE, "CLOSED" if meta.get("closed") else reasons.get(cid) or ("SOURCE_NOT_AUTHORIZED" if cid in listed else "NO_SOURCE")
        out[k] = {"name": meta.get("name") or name, "group": r["group"], "id": cid, "country": land, "state": state, "reason": reason, "copies": 1, "kinds": meta.get("categories") or [],
                  "catalog": item["n"] if item else "", "catalog_id": item.get("id", "") if item else "",
                  "sources": 1 + len(item.get("a", [])) if item else len({provenance.key(c["url"]) for c in free.get(cid, [])}), "logo": r["logo"], "epg": r["epg"]}
    return list(out.values())


def played(found, streams):
    """What playing said of the channels without a source in the catalog: a stream that passed the origin rule and refuses here is
    no source, and its answer is the reason. streams: (tvg-id, status, results, valid) of each one opened."""
    by = collections.defaultdict(list)
    for cid, status, r, valid in streams:
        by[ps.base_id(cid)].append((valid or r.endswith("1"), status))
    for m in found:
        if m["state"] in (PLAYABLE, NONE, PAY) and by.get(m["id"]):
            good = any(ok for ok, _ in by[m["id"]])
            if m["state"] == PAY and not good:
                continue
            m.update(state=PLAYABLE if good else NONE, reason="" if good else by[m["id"]][0][1])
    return found


def rank(m):
    """Put the requested sports providers before the geographic groups, without changing eligibility."""
    if cs.priority_brand(m.get("name", ""), m.get("id", "")):
        return -1
    kinds, land = set(m.get("kinds") or []), m.get("country", "")
    return 0 if land == "pt" else 1 if "sports" in kinds else 2 if land in sources.LUSO else 3 if land == "fr" else 4 if kinds & {"kids", "animation", "family"} else 5


def summary(matches):
    slots = sum(m["copies"] for m in matches if not m["state"])
    count = collections.Counter(m["state"] for m in matches if m["state"])
    return {"rows": sum(m["copies"] for m in matches), "slots": slots, "channels": sum(count.values()), "identified": sum(bool(m["id"]) for m in matches), **{s: count[s] for s in (FREE, VERSION, PLAYABLE, PAY, NONE, UNKNOWN)}}


def folder(label):
    return STATE / (re.sub(r"[^\w-]+", "-", label) or "lineup")


def save(label, name, data):
    d = folder(label)
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    (d / name).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", "utf-8")


def write_report(path, found):
    """Keep the original fields in matches.json and quote formula-like text only in the spreadsheet export."""
    def cell(value):
        if isinstance(value, str) and re.match(r"^[\s\x00-\x1f\ufeff]*[=+@\-\t\r\n＝＋＠－]", value):
            return "'" + value
        return value

    # Replace even an existing, less restrictive report with a fresh owner-only file.
    f = tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8-sig", newline="", delete=False)
    tmp = Path(f.name)
    try:
        with f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["channel", "country", "group", "state", "reason", "sources", "in the catalog as", "tvg-id", "copies in the line-up"])
            for m in found:
                row = [m["name"], m.get("country", "").upper(), m["group"], m["state"] or "not a channel", m.get("reason", ""),
                       m.get("sources", ""), m.get("catalog", ""), m["id"], m["copies"]]
                w.writerow(map(cell, row))
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def compare(label):
    """Reads the saved line-up, writes matches.json and report.csv next to it."""
    rows = json.loads((folder(label) / "lineup.json").read_text("utf-8"))
    ctx = sources.context(False)
    base, (listed, free) = hv.Base(json.loads(CATALOG.read_text("utf-8"))), streams_of(ctx)
    names = who({ps.base_id(i["id"]) for i in base.items if i.get("id")} | set(free))
    reasons = {c["id"]: c["status"] for c in json.loads((ps.ROOT / "hub/src/main/assets/registry.json").read_text("utf-8"))["channels"]}
    found = match(rows, names, base, free, listed, reasons, told(label))
    if (folder(label) / "harvest.db").is_file():
        db = hv.database(folder(label) / "harvest.db")
        found = played(found, db.execute("select id, status, r, valid from streams where rights<>'' and r<>'' and identity not in ('wrong','other')").fetchall())
    found.sort(key=lambda m: (not m["state"], rank(m), m.get("country", ""), m["name"].lower()))
    save(label, "matches.json", found)
    write_report(folder(label) / "report.csv", found)
    return found


# ---------------------------------------------------------------- looking for what is missing, and playing it

def bench(label):
    """The harvest's own steps (tools/harvest.py) on a database of this line-up, for its channels only."""
    wanted = {m["id"]: rank(m) for m in json.loads((folder(label) / "matches.json").read_text("utf-8")) if m["id"] and m["state"] in (PLAYABLE, NONE, PAY) and m["reason"] != "CLOSED"}
    hv.STATE, hv.FRAMES, hv.GATE = folder(label), folder(label) / "frames", GATE
    hv.focus = lambda meta, lang: None if {"xxx", "shop"} & set(meta.get("categories") or []) else wanted.get(meta["id"])  # instead of the harvest's own subjects
    return shared(hv.database(folder(label) / "harvest.db")), hv.Base(json.loads(CATALOG.read_text("utf-8"))), complete(hv.context(False), wanted), wanted


def shared(db):
    """Several steps write to this database at once: each statement is kept by itself, so none waits for another's network."""
    db.execute("pragma journal_mode=wal")
    db.isolation_level = None
    return db


def complete(ctx, wanted):
    """What the harvest's steps read, plus the wanted channels only Wikidata knows, under their country's usual language."""
    common = collections.defaultdict(collections.Counter)
    for cid, lang in ctx["speaks"].items():
        if cid in ctx["channel_meta"]:
            common[ctx["channel_meta"][cid]["country"]][lang] += 1
    for m in wikidata.merged(registry.download("channels", False), spellings):
        cid = m["id"]
        if cid not in wanted:
            continue
        site = m.get("website") or ""
        if cid not in ctx["channel_meta"]:
            m = {**m, "alt_names": [n for n in m["alt_names"] if len(hv.squeeze(n)) > 3]}
            ctx["written"][cid] = {hv.squeeze(n) for n in hv.names(m)}
            for n in hv.names(m):
                ctx["bearers"][hv.squeeze(hv.clean(n))].add(cid)
            ctx["speaks"][cid] = next((lang for lang, _ in common[m["country"]].most_common(1)), "")
        elif ctx["channel_meta"][cid].get("website") or not site:
            continue
        ctx["channel_meta"][cid] = m if cid not in ctx["channel_meta"] else {**ctx["channel_meta"][cid], "website": site}
        if site and cid not in ctx["tenants"][ps.registrable(ps.host_of(site))]:
            ctx["tenants"][ps.registrable(ps.host_of(site))].append(cid)
            ctx["site_of"][cid] = site
    return ctx


def seek(label, what, minutes):
    """sites: files the listed streams of the channels wanted, then reads those channels' official sites, for the streams they
    show. play: plays two minutes of what may be played. Each for some minutes; both may run at once."""
    import fcntl
    folder(label).mkdir(parents=True, exist_ok=True)
    lock = open(folder(label) / f"{what}.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("already running")
    os.nice(10)
    db, base, ctx, wanted = bench(label)
    if what == "sites":
        new = collections.Counter()
        for cid, streams in streams_of(ctx)[0].items():
            for c in streams if cid in wanted else ():
                new[hv.offer(db, base, ctx, c, "https://github.com/iptv-org/iptv" if c["source"] == "iptv-org" else c["source"])] += 1
        db.commit()
        hv.log(f"{len(wanted)} channels wanted; listed streams: {dict(new)}")
    end, idle, step = time.monotonic() + minutes * 60, 0, {"sites": hv.sites, "play": play}[what]
    while time.monotonic() < end and idle < 3:
        n = step(db, base, ctx, round(time.time())) or 0
        hv.log(f"{what}: {n}")
        idle = 0 if n else idle + 1
        time.sleep(0 if n else 60)


def idle():
    """Processors really free. macOS's load average counts what waits for the network, and this work is mostly that."""
    return (os.cpu_count() or 4) - sum(float(x) for x in hv.run(["ps", "-axo", "pcpu="]).stdout.replace(",", ".").split()) / 100


def at_once():
    """Streams to play at once: the harvest's count, or eight while two processors and a half are free, fourteen while four are, for
    somebody waits for this one."""
    n, free = hv.room()[0], idle()
    return n and (14 if free > 4 else 8 if free > 2.5 else max(n, 3))


def play(db, base, ctx, now, most=60):
    """The harvest's two minutes, its look and its record, but each reader goes on by itself: a slow server keeps one place, not
    the whole lot. Returns how many streams were played."""
    if not cs.local_network_ok() or hv.here() != "PT":
        hv.log("not played: this line is down or does not come out in Portugal")
        return 0
    due = [dict(s) for s in db.execute("select * from streams where rights<>'' and identity not in ('wrong','other') and next<=? order by prio, r<>'', added limit ?", (now, most))]
    fast, ready, running = ps.probe_all([s["url"] for s in due], 12), [], {}
    for s in due:
        r = fast[s["url"]]
        ready.append(s) if r["status"] == "OK" else hv.record(db, s, {"status": cs.cause(r["status"], r.get("detail", ""))}, now)

    def one(s):
        r = cs.run_deep([s["url"]], hv.SECONDS, 1, {s["url"]} if fast[s["url"]].get("detail", "").startswith("DASH") else frozenset())[s["url"]]
        try:
            return r, hv.look(s, r, base, ctx)
        except Exception as e:  # recognised another time: what it played is kept
            return r, {"text": f"not looked at: {type(e).__name__}"}
    done = 0
    with concurrent.futures.ThreadPoolExecutor(14) as pool:
        while ready or running:
            for _ in range(min(len(ready), max(0, at_once() - len(running)))):
                s = ready.pop(0)
                running[pool.submit(one, s)] = s
            for f in concurrent.futures.wait(running, 10, concurrent.futures.FIRST_COMPLETED)[0]:
                s, (r, seen) = running.pop(f), f.result()
                if seen.get("identity") == "page" and crowded(db, s):
                    seen = {**seen, "identity": ""}
                if s["how"] == "line-up" and hv.passes(r) and not seen.get("status") and not seen.get("identity") and not base.find(s["id"], s["name"])[0]:
                    seen = {**seen, "identity": "line-up"}  # the platform's own list says which channel it is, as for Plex and Rakuten TV
                if r["status"] != cs.LOCAL:
                    hv.record(db, s, r, round(time.time()), seen)
                    hv.log(f"{s['name']} ({s['id']}): {seen.get('status') or r['status']} {r.get('size', '')} {round(r.get('media') or 0)} s, {r.get('stalls', 0)} stall(s), channel: {seen.get('identity') or s['identity'] or '?'}")
                    done += 1
    return done or len(due)


def crowded(db, s):
    """The site shows several streams under one channel's name: they are its sister channels as well, and the page alone does not
    say which is which (AzTV's shows its sport and culture channels too). Somebody has to look."""
    return db.execute("select count(*) from streams where rights<>'' and lower(id||'@') like ?", (ps.base_id(s["id"]).lower() + "@%",)).fetchone()[0] > 1


def seen(label, key, ok, cid=""):
    """Files what somebody saw on the pictures of a stream (frames/KEY_*.jpg), under the right tvg-id when it is a sister channel."""
    db, base, ctx, _ = bench(label)
    s = db.execute("select * from streams where key=?", (key,)).fetchone()
    if not s:
        sys.exit("no such stream")
    if not cid and (s["how"] == "line-up" or not ok):
        valid = int(ok and s["r"].endswith("1") and bool(s["rights"]))
        db.execute("update streams set identity=?, valid=?, first_valid=? where key=?",
                   ("seen" if ok else "wrong", valid, s["first_valid"] or round(time.time()) if valid else 0, key))
        db.commit()
        return f"{s['name']} ({s['id']}): {'seen' if ok else 'left out'}"
    cid = cid or s["id"]
    meta = ctx["channel_meta"].get(ps.base_id(cid)) or sys.exit(f"{cid}: not in the iptv-org database")
    kinds = [k.title() for k in meta.get("categories") or []]
    db.execute("update streams set id=?, name=?, logo=?, grp=?, lang=?, identity=?, valid=?, into_id='', first_valid=? where key=?",
               (cid, meta["name"], ctx["logos"].get(ps.base_id(cid), s["logo"] if cid == s["id"] else ""), next((k for k in ("Sports", "Kids", "Animation") if k in kinds), kinds[0] if kinds else "General"),
                hv.tongue(cid, meta["country"], s["url"], ctx), "seen" if ok else "wrong", int(ok and s["r"].endswith("1")), round(time.time()) if ok else 0, key))
    db.commit()
    return f"{meta['name']} ({cid}): {'ok' if ok else 'left out'}"


def check_urls(items, matches):
    """Match the exact catalog ID preserved by match(). Legacy reports may have ambiguous titles."""
    by_name = collections.defaultdict(list)
    by_id = collections.defaultdict(list)
    for item in items:
        by_name[item["n"]].append(item)
        if item.get("id"):
            by_id[item["id"]].append(item)
    for m in sorted(matches, key=rank):
        if m["state"] not in (FREE, VERSION):
            continue
        if m.get("catalog_id"):
            candidates = by_id[m["catalog_id"]]
        else:
            candidates = by_name[m["catalog"]]
            if len(candidates) > 1 and m.get("id"):
                candidates = [i for i in candidates if ps.identity(i.get("id", "")) == ps.identity(m["id"])]
        if len(candidates) == 1:
            yield candidates[0]["u"]
            yield from candidates[0].get("a", [])


def check(label, seconds, minutes):
    """Plays every source of the channels already free, the spare ones too, and keeps what each did (checks.json): what the
    line-up really has today, not what a list says. Started again, it goes on where it stopped (results of the last 12 hours)."""
    kept, now = folder(label) / "checks.json", time.time()
    done = {u: r for u, r in (json.loads(kept.read_text("utf-8")) if kept.is_file() else {}).items() if now - r["at"] < 12 * 3600}
    base = hv.Base(json.loads(CATALOG.read_text("utf-8")))
    matches = json.loads((folder(label) / "matches.json").read_text("utf-8"))
    urls = check_urls(base.items, matches)
    todo = [u for u in dict.fromkeys(urls) if u not in done and not ps.is_youtube(u)]
    hv.STATE = folder(label)
    fast = ps.probe_all(todo, 12)
    for u in todo:
        if fast[u]["status"] != "OK":
            done[u] = {"at": round(time.time()), "status": cs.cause(fast[u]["status"], fast[u].get("detail", ""))}
    ready, end = [u for u in todo if u not in done], time.monotonic() + minutes * 60
    while ready and time.monotonic() < end:
        n = at_once()
        if not n:
            time.sleep(30)
            continue
        lot, ready = ready[:n * 2], ready[n * 2:]
        for u, r in cs.run_deep(lot, seconds, n, {u for u in lot if fast[u].get("detail", "").startswith("DASH")}).items():
            if r["status"] != cs.LOCAL:
                done[u] = {"at": round(time.time()), **{k: r[k] for k in ("status", "media", "stalls", "size", "kbps", "ttff") if r.get(k) is not None}}
        kept.write_text(json.dumps(done, indent=0), "utf-8")
        print(f"{len(done)} played, {len(ready)} left  [{n} at once]", flush=True)
    kept.write_text(json.dumps(done, indent=0), "utf-8")
    return collections.Counter(r["status"] for r in done.values())


def deliver(label):
    """Keep earlier deliveries. A platform listing alone does not establish what is on screen."""
    db, base, ctx, _ = bench(label)
    want = [hv.entry(s) for s in hv.chosen(db, base)
            if sources.address(s["url"]) not in base.known and s["identity"] == "seen"
            and s["r"].endswith("1") and json.loads(s["played"])["seconds"] >= 120]
    catalog = json.loads(CATALOG.read_text("utf-8"))
    new, spare = hv.merge(catalog, want)
    if not new + spare:
        return 0, 0
    kept = {u for i in hv.Base(catalog).items for u in [i["u"], *i.get("a", [])]}
    added = [e for e in want if e["url"] in kept]
    if len(added) != new + spare:
        raise ValueError("catalog and manifest changes disagree")
    previous = json.loads(MANIFEST.read_text("utf-8")) if MANIFEST.exists() else []
    manifest = {sources.address(e["url"]): e for e in previous + added}
    MANIFEST.write_text(json.dumps(list(manifest.values()), ensure_ascii=False, indent=1) + "\n", "utf-8")
    now = round(time.time())
    catalog.update(checked=time.strftime("%Y-%m-%d"), at=now)
    health = CATALOG.with_name("health-home.json")
    if health.exists():
        h = json.loads(health.read_text("utf-8"))
        h["s"].update({cs.url_key(e["url"]): "PLAYS" for e in added})
        h["s"] = dict(sorted(h["s"].items()))
        h["checked"] = now * 1000
        health.write_text(json.dumps(h, separators=(",", ":")) + "\n", "utf-8")
    CATALOG.write_text(json.dumps(catalog, ensure_ascii=False, separators=(",", ":")) + "\n", "utf-8")
    return new, spare


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("what", choices=["account", "read", "match", "sites", "play", "seen", "check", "deliver"])
    p.add_argument("file", nargs="?", help="read: the list; seen: the key of a stream")
    p.add_argument("--wrong", action="store_true", help="seen: not that channel, or not one to keep")
    p.add_argument("--id", default="", help="seen: the tvg-id it really is")
    p.add_argument("--label", default="lineup")
    p.add_argument("--minutes", type=float, default=20)
    p.add_argument("--seconds", type=int, default=30, help="check: how long each source is played")
    a = p.parse_args(argv)
    if a.what in ("sites", "play"):
        return seek(a.label, a.what, a.minutes)
    if a.what == "seen":
        return print(seen(a.label, a.file, not a.wrong, a.id))
    if a.what == "check":
        return print(dict(check(a.label, a.seconds, a.minutes)))
    if a.what == "deliver":
        return print("{} new channels, {} spare sources".format(*deliver(a.label)))
    if a.what == "read":
        rows = read(a.file)
    elif a.what == "account":
        try:
            if ACCOUNT.stat().st_mode & 0o077:
                sys.exit("the account file must be readable by its owner only (chmod 600)")
            rows = account(json.loads(ACCOUNT.read_text("utf-8")))
        except (OSError, ValueError, RecursionError):
            sys.exit("cannot read the private account configuration")
        except RuntimeError as error:
            sys.exit(str(error))
    if a.what != "match":
        save(a.label, "lineup.json", rows)
        print(f"{len(rows)} rows, {len({r['group'] for r in rows})} groups -> {folder(a.label)}")
        return
    t = time.time()
    found = compare(a.label)
    print(json.dumps(summary(found), indent=1), f"{time.time() - t:.0f} s", folder(a.label) / "report.csv")


if __name__ == "__main__":
    main()
