#!/usr/bin/env python3
"""Source Discovery Engine: every list IPTV4FREE takes candidate streams from, behind one interface (SourceAdapter).

    python3 tools/sources.py [--refresh] [--lab DIR]     # what each source offers and how much of it is authorised

An adapter states where its list is, why its streams may be used (scope), which entries become candidates (select)
and which candidates may enter the app (authorised). Lists are downloaded conditionally (ETag, Last-Modified) into
tools/.cache/sources/; the previous copy is kept when a download fails or loses more than half its entries, so a
broken mirror never empties the catalog. tools/probe_streams.py probes the candidates (HLS, DASH with media
segments), re-probing only what is new or older than a day, and builds the catalog; tools/registry.py maps the
priority channels onto it. Lists may be M3U, JSON (probe_streams.parse_list) or TDTChannels' Markdown tables. Adding a
source is one class below; the app needs no change. No LLM anywhere.
"""
import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import probe_streams as ps  # noqa: E402
import provenance  # noqa: E402

CACHE = ps.CACHE / "sources"
LANG_LISTS = ("fra", "por", "eng", "spa", "deu", "ita", "ara")  # iptv-org per-language lists, to know each stream's language
EVERY_LANGUAGE = {"Kids", "Animation", "Family", "Sports", "Documentary", "Science", "News"}  # kept whatever the language
GENERAL = {"General", "Public", "Culture", "Education", "Business", "Entertainment"}  # generalists, in the languages above only
WRONG = json.loads((Path(__file__).resolve().parent / "identity.json").read_text("utf-8"))["wrong"]  # seen to show another channel
LUSO = ("pt", "br", "ao", "mz", "mo", "cv", "st", "gw", "tl")
# one programme under several ids: the lists' own, or the wrong feed's. Told by their pictures, looked at the same minute,
# or by the name the provider gives the feed in its address (2026-12-21). The second id is the channel's.
SAME = {
    "euronews.tdt": "EuronewsSpanish.fr", "euronewsespanol.fast": "EuronewsSpanish.fr", "euronewsfrancais.fast": "EuronewsFrench.fr",
    "euronewsdeutsch.fast": "EuronewsGerman.fr", "euronewsitaliano.fast": "EuronewsItalian.fr", "euronewslive.fast": "EuronewsPortuguese.fr",
    "africanews.fast": "AfricanewsEnglish.fr", "SkyNews.uk": "SkyNewsInternational.uk",
    "France24English.fr": "France24.fr@English", "France24French.fr": "France24.fr@French", "France24Espanol.fr": "France24.fr@Spanish",
    "France24Arabic.fr": "France24.fr@Arabic", "DWEnglish.de": "DW.de@English", "DW.de": "DW.de@English", "dw.fast": "DW.de@English", "dwen.tdt": "DW.de@English",
    "CGTNFrancais.cn": "CGTNFrench.cn", "CGTNEspanol.cn": "CGTNSpanish.cn",
    "BloombergTV.us": "BloombergTV.us@Plus", "bloombergeurope.tdt": "BloombergTV.us@Europe", "bloombergoriginals.tdt": "BloombergOriginals.us",
    "FIFAPlus.uk": "FIFAPlus.uk@Portuguese",  # M3UPT, Rakuten TV and Plex all carry the Portuguese version, under the bare id
    "stadium.tdt": "Stadium.us", "cnninternacional.tdt": "CNNInternational.us", "horse.tdt": "HorseTV.it", "nauticalchannel.tdt": "NauticalChannel.it",
    "fashion.tdt": "FashionTVEurope.fr", "fashion.fast": "FashionTVEurope.fr", "fashiontv.fast": "FashionTVEurope.fr",
    "TraceLatina.uk": "TraceLatina.fr", "OReinoInfantil.us": "OReinoInfantil.us@Brazil", "DetetivesMedicos.us": "DetetivesMedicos.us@BR",
    "euronewsendirect.fr": "EuronewsFrench.fr", "euronewsportugues.br": "EuronewsPortuguese.fr", "caze.br": "CazeTV.br", "FUELTV.at": "FUELTV.pt@EMEA",
    "veja+.br": "VEJAPlusTV.br@HD", "cindie.br": "CINDIETV.br@HD", "sftcombat.fast": "sftcombat.br", "sobrevivi.fast": "sobrevivi.br", "ohomemqueveiodoceu.fast": "ohomemqueveiodoceu.br",
    "BondiRescue.us": "BondiRescue.us@CA", "RakutenViki.us@Poland": "RakutenViki.us"}
MAX_LIST = 64 * 1024 * 1024


def _get(url, headers):
    req = urllib.request.Request(url, headers={"User-Agent": ps.UA, **headers})
    try:
        with ps.OPENER.open(req, timeout=60) as r:  # the probe's opener: http(s) only, public addresses only
            body = r.read(MAX_LIST + 1)
            return r.status, body, r.headers
    except urllib.error.HTTPError as e:
        return e.code, b"", e.headers
    except OSError as e:
        return 0, str(e).encode(), {}


def m3u_entries(text):
    return text.count("#EXTINF") if text.lstrip("\ufeff").startswith("#EXTM3U") else 0


def fetch_list(name, url, refresh=True, get=_get, now=time.time, entries=m3u_entries):
    """Text of a list: downloaded only when it changed (304 otherwise); the cached copy when the download fails, is
    not a playlist, is truncated or has lost more than half its entries ([entries] counts them, 0 for anything that is
    not the expected format). Raises only when there is no copy at all."""
    path, meta_path = CACHE / f"{name}.m3u", CACHE / f"{name}.json"
    old = path.read_text("utf-8", "replace") if path.is_file() else ""
    meta = json.loads(meta_path.read_text()) if meta_path.is_file() and old else {}
    if old and not refresh:
        return old
    cond = {k: meta[m] for k, m in (("If-None-Match", "etag"), ("If-Modified-Since", "modified")) if meta.get(m)}
    code, body, headers = get(url, cond)
    meta["checked"] = round(now())
    new = body.decode("utf-8", "replace") if code == 200 else ""
    if code == 304:
        meta["unchanged"] = meta.get("unchanged", 0) + 1
    elif code == 200 and len(body) <= MAX_LIST and entries(new) > 0 and entries(new) * 2 >= entries(old):
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(new, "utf-8")
        tmp.replace(path)  # atomic: a reader never sees half a list
        meta.update(etag=headers.get("ETag"), modified=headers.get("Last-Modified"), changed=meta["checked"], entries=entries(new), error=None)
        old = new
    else:
        meta["error"] = f"HTTP {code}" if code else body.decode("utf-8", "replace")[:120]
        if not old:
            raise RuntimeError(f"{name}: no usable copy ({meta['error']}) {url}")
    CACHE.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps(meta))
    return old


class SourceAdapter:
    name = url = scope = ""
    public = True  # False: lab only (personal lists), never in the public catalog
    report_only = False  # probed for docs/SOURCES.md, never copied into the app

    def text(self, refresh):
        return fetch_list(self.name, self.url, refresh)

    def entries(self, refresh):
        return ps.parse_list(self.text(refresh), self.name)

    def select(self, c, ctx):
        return True

    def lang(self, c, ctx):
        return ctx["lang_of"].get(c["url"]) or "eng"

    def rights(self, c):
        """Why the stream may be used, in a word kept in the catalog's report; "" when nothing shows it."""
        return "official list"

    def authorised(self, c):
        """Provenance gate, applied before any ranking: a stream that fails it never reaches the app."""
        return not self.report_only and not ps.bare_ip(c["url"]) and not ps.RELAYS.search(ps.host_of(c["url"])) \
            and not ps.sanctioned(c["name"], c["url"]) and provenance.key(c["url"]) not in WRONG and bool(self.rights(c))

    def discover(self, ctx, refresh=False):
        entries = self.entries(refresh)
        out = []
        for c in entries:
            if self.select(c, ctx):
                c["id"] = SAME.get(c["id"], c["id"])
                c = {**c, "lang": self.lang(c, ctx), "scope": self.scope, "site": ctx.get("site_of", {}).get(ps.base_id(c["id"])) or c.get("web", "")}
                c["rights"] = self.rights(c)
                c["authorised"] = self.authorised(c)
                out.append(c)
        return entries, out


class M3UPT(SourceAdapter):
    name, url = "M3UPT", "https://m3upt.com/iptv"
    scope = "Portuguese and lusophone broadcasters' own streams, listed by M3UPT"

    def select(self, c, ctx):
        known = ctx["id_of"].get(provenance.key(c["url"]), "")
        if known and ps.country(known) not in (ps.country(c["id"]), *LUSO):  # "TVE24h.pt" is Spain's 24 Horas: the address tells which channel it is
            c["id"] = known
        # TVI's group comes from its own site (tools/official.m3u): the passes M3UPT republishes in files of its own are refused once old
        return c["group"] == "TV" and "/LITUATUI/M3UPT/main/M3U/" not in c["url"]

    def lang(self, c, ctx):
        if ps.country(c["id"]) in LUSO:
            return "por"
        said = c["name"] + " " + c["id"]  # "Euronews PT EuronewsPortuguese.fr": the id's country is the company's, not the language
        if re.search(r"Portugu|\bPT\b|Bra[sz]il", said):
            return "por"
        other = re.search(r"English|Espa[nñ]ol|Spanish|Arabic|Deutsch|German|Italian|\b(EN|ES|IT|DE|AR)\b|Fashion|Latina", said)
        return ctx["lang_of"].get(c["url"]) or ("fra" if ps.country(c["id"]) == "fr" and not other or re.search(r"Fran[cç]ais|French|\bFR\b", said) else "eng")


class Official(SourceAdapter):
    name = "Officiel"
    scope = "broadcasters' own streams checked by hand (tools/official.m3u, in the repository)"

    def text(self, refresh):
        return ps.OFFICIAL.read_text("utf-8")

    def lang(self, c, ctx):
        return "por" if ps.country(c["id"]) == "pt" else "fra"


class FreeTV(SourceAdapter):
    name, url = "Free-TV", "https://raw.githubusercontent.com/Free-TV/IPTV/master/playlist.m3u8"
    scope = "no licence stated: probed for the report only; the TV downloads this list itself"
    report_only = True

    def select(self, c, ctx):
        return c["group"] in ps.FREETV_GROUPS

    def lang(self, c, ctx):
        return ps.FREETV_GROUPS[c["group"]]


class TDTChannels(SourceAdapter):
    """Markdown tables of the repository (| channel | [m3u8 # GEO](url) - [youtube](url) | [web](site) | [logo](url) | EPG id | info |)."""
    name, url = "TDTChannels", "https://raw.githubusercontent.com/LaQuay/TDTChannels/master/TELEVISION.md"
    scope = "Spanish and international broadcasters' own streams, reviewed by TDTChannels (Apache-2.0)"
    GROUPS = {"Informativos": "News", "Deportivos": "Sports", "Infantiles": "Kids", "Deportivos Int.": "Sports", "Musicales": "Music",
              "Nacionales": "General", "Autonómicos": "General", "Int. Europa": "General", "Int. América": "General", "Int. Otros": "General"}
    ROW = re.compile(r"^\|\s*([^|]+?)\s*\|([^|]*)\|([^|]*)\|([^|]*)\|", re.M)
    LINK = re.compile(r"\[([^\]]*)\]\((https?://[^)\s]+)\)")
    LANG = {"EN": "eng", "FR": "fra", "PT": "por", "DE": "deu", "IT": "ita", "AR": "ara"}
    COUNTRIES = {"Alemania": "de", "Andorra": "ad", "Argentina": "ar", "Bélgica": "be", "Brasil": "br", "Chile": "cl", "Colombia": "co", "Cuba": "cu",
                 "Ecuador": "ec", "Estados Unidos": "us", "Francia": "fr", "Internacional": "", "Irlanda": "ie", "Italia": "it", "México": "mx", "Perú": "pe",
                 "Portugal": "pt", "Reino Unido": "uk", "Suiza": "ch", "Uruguay": "uy", "Venezuela": "ve", "USA": "us", "Albania": "al", "Australia": "au",
                 "China": "cn", "Costa Rica": "cr", "Croacia": "hr", "Honduras": "hn", "India": "in", "Islandia": "is", "Marruecos": "ma", "Montenegro": "me",
                 "Nicaragua": "ni", "Paraguay": "py", "Polonia": "pl", "República Dominicana": "do", "Rumanía": "ro", "Turquía": "tr", "Ucrania": "ua"}  # "La7 Italia" is La7, Italy
    BARE = re.compile(r"(?i)canal \d+|cnn|se[nñ]al|tv")  # a name that says nothing without its country: "Canal 11 Honduras" is not Portugal's Canal 11
    TOKEN = re.compile(r"[?&](token|auth|sig|signature|hdnts|p|password)=", re.I)  # a personal or expiring address is never copied

    def text(self, refresh):
        return fetch_list(self.name, self.url, refresh, entries=lambda t: len(self.parse(t)))

    def entries(self, refresh):
        return self.parse(self.text(refresh))

    def parse(self, text):
        out = []
        for part in re.split(r"^## ", text, flags=re.M)[1:]:
            section = part.split("\n", 1)[0].strip()
            for name, links, web, logo in self.ROW.findall(part):
                several = len({t for kind, _ in self.LINK.findall(links) for t in [next((t.strip() for t in kind.split("#") if t.strip() in self.LANG), "")]}) > 1
                for kind, url in self.LINK.findall(links):
                    tags = [t.strip() for t in kind.split("#")]
                    if section in self.GROUPS and tags[0] in ("m3u8", "mpd") and not self.TOKEN.search(url):  # YouTube: hub/src/main/assets/youtube.json
                        site, image = self.LINK.search(web), self.LINK.search(logo)
                        where = next((k for k in self.COUNTRIES if section.endswith("Int.") + section.startswith("Int.") and name.endswith(" " + k)), None)
                        short = name[:-len(where) - 1] if where and not self.BARE.fullmatch(name[:-len(where) - 1]) else name
                        out.append({"name": short + next((" " + t for t in tags if several and t in self.LANG), ""), "row": name, "source": self.name, "cc": self.COUNTRIES[where] if where else
                                    "es" if "Int." not in section else "", "id": "", "url": url, "group": self.GROUPS[section], "headers": False, "drm": False,
                                    "logo": image.group(2) if image else "", "web": site.group(2) if site else "",
                                    "geo": "GEO" in tags or "GEOCAT" in tags, "said": next((self.LANG[t] for t in tags if t in self.LANG), "")})
        return out

    def select(self, c, ctx):
        # the tvg-id iptv-org gives this very address, else this very name in this country: for the guide and the fallbacks
        # else one of its own: the addresses of a row of the table are one channel and its fallbacks, not as many channels
        c["id"] = ctx["id_of"].get(provenance.key(c["url"])) or ctx["id_named"].get((ps.plain_name(c["name"]), c["cc"])) or ps.plain_name(c["name"]) + ".tdt"
        return c["group"] != "Music"

    def lang(self, c, ctx):
        return c["said"] or ctx["lang_of"].get(c["url"]) or "spa"

    def discover(self, ctx, refresh=False):
        """The addresses of a row are one channel and its fallbacks (per language): an id known for one is the id of all."""
        entries, out = super().discover(ctx, refresh)
        known = {}
        for c in out:
            if not c["id"].endswith(".tdt"):
                known.setdefault((c["row"], c["said"]), c["id"])
        for c in out:
            c["id"] = known.get((c["row"], c["said"]), c["id"])
        return entries, out


class IptvOrg(SourceAdapter):
    name, url = "iptv-org", "https://iptv-org.github.io/iptv/index.m3u"
    scope = "iptv-org index: only streams of an official platform, of the channel's own domain, or shown by its official site"

    def __init__(self):
        self.proofs = provenance.load()

    def select(self, c, ctx):
        lang, groups = ctx["lang_of"].get(c["url"]), set(c["group"].split(";"))
        return lang in ("fra", "por") or "Sports" in groups or (lang is not None and bool(groups & (EVERY_LANGUAGE | GENERAL))) \
            or (lang in ("eng", "spa") and any(k in ps.THEMES for k in groups))

    def rights(self, c):
        if ps.official(c["name"], c["url"]):
            return "official platform" if ps.FAST_HOSTS.search(ps.host_of(c["url"])) else "own domain"
        if ps.hosted(c["name"], c["url"]):
            return "its own space at a streaming provider"
        if not provenance.allowed(c):
            return ""
        if c.get("site") and ps.registrable(ps.host_of(c["url"])) == ps.registrable(ps.host_of(c["site"])) and not ps.ANONYMOUS_HOSTS.search(ps.host_of(c["url"])) \
                and not provenance.SHARED.search(c["site"]) and ps.registrable(ps.host_of(c["url"])) not in ps.UNLICENSED | ps.SUBSCRIBERS:
            return "official site's domain"
        return "shown by the official site" if provenance.key(c["url"]) in self.proofs else ""


RENAMED = {"The World Poker Tour": "WorldPokerTour.us", "Strongman Champions": "StrongmanChampionsLeague.uk", "FRANCE 24": "France24.fr@English", "Euronews": "EuronewsEnglish.fr",
           "France 24 FAST English": "France24.fr@English"}  # the same channel under the platform's own name


def same_channel(c, ctx, *countries):
    """The tvg-id of the only listed channel of that name (in those countries first): the platform's copy becomes its
    fallback. A channel no list knows gets an id of its own, the same on both platforms ("man city 24/7" is one channel)."""
    name = ps.plain_name(c["name"])
    return RENAMED.get(c["name"]) or next((i for i in (ctx["id_named"].get((name, cc)) for cc in countries) if i), "") \
        or ctx["id_index"].get(name) or name + ".fast"


class Plex(SourceAdapter):
    """Plex's free live channels, as its server offers them to a visitor of this country (no account, no DRM channel kept)."""
    name, url = "Plex", "https://epg.provider.plex.tv/lineups/plex/channels"
    scope = "Plex's own free live TV, in the line-up its server gives this country"
    GENRES = {"genre_620143f98578b9238e1cdb8a": "Sports", "genre_6006cc1c610ee2002c74f378": "Music", "genre_6006cc1d610ee2002c74f37a": "News",
              "genre_6074b802507c8d42cf7e1678": "Kids", "genre_620143f98578b9238e1cdb89": "Movies", "genre_6529021f0f3f142ea6049ecb": "Series",
              "genre_6006cc1a610ee2002c74f33f": "Documentary", "genre_6074b802507c8d42cf7e22eb": "Documentary"}
    LANGS = {"en": "eng", "pt": "por", "fr": "fra", "es": "spa", "de": "deu", "it": "ita"}
    SPORT = re.compile(r"(?i)\b(deportes|combatv|lucha|speedvision|powernation)\b")  # filed under "Spanish" or "Lifestyle" there

    def text(self, refresh):
        return fetch_list(self.name, self.url, refresh, entries=lambda t: t.count('"gridKey"'),
                          get=lambda u, h: _get(u + "?X-Plex-Token=" + ps.plex_token(), {**h, "Accept": "application/json"}))

    def entries(self, refresh):
        return self.parse(self.text(refresh))

    def parse(self, text):
        out = []
        for c in json.loads(text)["MediaContainer"]["Channel"]:
            m = c["Media"][0]
            group = next((self.GENRES[g] for g in c.get("genreRatingKeys", []) if g in self.GENRES), "General")
            out.append({"name": c["title"], "source": self.name, "id": "", "url": "https://epg.provider.plex.tv" + m["Part"][0]["key"], "logo": c.get("thumb", ""),
                        "group": "Sports" if self.SPORT.search(c["title"]) else group, "headers": False, "drm": bool(m.get("drm")), "said": self.LANGS.get(c.get("language"), "eng")})
        return out

    def select(self, c, ctx):
        c["id"] = same_channel(c, ctx, "us", "uk")
        return True

    def lang(self, c, ctx):
        return c["said"]

    def rights(self, c):
        return "official platform"


class Rakuten(Plex):
    """Rakuten TV's free live channels of Portugal, from the same API as its site."""
    name, url = "Rakuten TV", ps.RAKUTEN_API + "live_channels"
    scope = "Rakuten TV Portugal's own free live channels"
    TAGS = {"Sports": "Sports", "Música": "Music", "Novidades": "News", "Kids": "Kids", "Docs & Factual": "Documentary", "Crime & Mystery": "Documentary",
            "Filmes": "Movies", "Programas de TV": "Series"}
    LANGS = {"POR": "por", "BRL": "por", "ENG": "eng", "SPA": "spa", "FRA": "fra", "DEU": "deu", "ITA": "ita"}
    ENGLISH = {"africanews-eng", "the-reuters-60"}  # labelled Portuguese and German there, in English on the screen (2026-12-21)

    def text(self, refresh):
        def pages(url, headers):
            """The API gives fifty channels a page: one JSON list of them all."""
            out, page, total = [], 1, 1
            while page <= total <= 20:
                code, body, h = _get(url + "?" + urllib.parse.urlencode({**ps.RAKUTEN_VIEW, "page": page, "per_page": 50}), {"Accept": "application/json"})
                if code != 200:
                    return code, body, h
                d = json.loads(body)
                out, total, page = out + d["data"], d["meta"]["pagination"]["total_pages"], page + 1
            return 200, json.dumps(out).encode(), {}
        return fetch_list(self.name, self.url, refresh, get=pages, entries=lambda t: t.count('"channel_number"'))

    def parse(self, text):
        out = []
        for c in json.loads(text):
            tags = [t["name"] for t in c["labels"].get("tags", [])]
            lang = next((l["id"] for l in c["labels"].get("languages", [])), "ENG")
            out.append({"name": c["title"], "source": self.name, "id": "", "url": f'https://www.rakuten.tv/pt/live_channels/{c["id"]}#{lang}',
                        "logo": (c.get("images") or {}).get("artwork_negative") or (c.get("images") or {}).get("artwork", ""), "headers": False, "drm": False,
                        "group": next((self.TAGS[t] for t in sorted(tags, key=lambda t: t != "Sports") if t in self.TAGS), "General"), "said": "eng" if c["id"] in self.ENGLISH else self.LANGS.get(lang, "eng")})
        return out

    def select(self, c, ctx):
        c["id"] = same_channel(c, ctx, "pt", "us", "uk")
        return True


class Lineup(SourceAdapter):
    """The free line-up one country gets on a maker's or a sport platform's TVs (LG Channels, Samsung TV Plus, Free Live
    Sports), as apsattv.com lists it: the platform's own ad-funded addresses, no account. Kept only on the hosts such
    platforms use. The channel number says the kind (each platform files its channels by blocks of numbers)."""
    HOSTS = re.compile(r"(^|\.)(its-newid\.net|fast\.rakuten\.tv|ottera\.tv|daiconnect\.com|mediatailor\.[\w-]+\.amazonaws\.com)$")
    NOISE = re.compile(r"(?i)\s*(\([^)]*\)|\balt\b|\bh265\b|\bvia pluto\b|\bsubstituto\b.*$)")  # "(BR)", "(UK / IE)", "(Substituto LG)": the same channel
    SPORT = re.compile(r"(?i)sport|desport|deporte|futebol|f[uú]tbol|soccer|football|tennis|padel|golf|racing|racer|motor|rally|speed ?sport|speedvision|boxing|boxe|fight|"
                       r"wrestl|\bmma\b|\bufc\b|\bpfl\b|kickbox|billiard|poker|bowling|surf|cycling|rugby|cricket|hockey|\bn[bfh]l\b|\bnba\b|\bmlb\b|fifa|"
                       r"real madrid|bar[cç]a|man city|inter 24|after foot|red bull|fuel tv|unbeaten|strongman|darts|equest|horse")

    OTHER = re.compile(r"(?i)osteen|american stories|commune|cirque du soleil|popular science|rvtv|omstars|mvmt|powertube|stories network")  # filed under sport by Free Live Sports
    ENGLISH = {"Space Live", "wildearth", "Wild Earth", "Love Nature", "Terra Mater WILD", "Mark Rober TV", "Waterbear", "CBS News 24/7", "USA TODAY News", "This Old House", "Just for Laughs Gags", "We Play", "NatureVision", "Arirang", "Powernation", "Breaking News By Leadstory",
               "Refresh my Soul CBS", "Luxe Fireplace Vibes", "NEW KFOOD", "Sky News International Americas", "DW", "YTN", "Brat TV", "NewsWorld", "INTER 24/7", "Man City 24/7", "BBC Earth", "Food52", "This Is Happening", "The Asylum", "Shark TV", "KBS World", "NEW KPOP", "NEW KMOVIES", "PBS Digital Studios",
               "ducktv", "WeatherSpy", "My Little Pet", "Weekly Idol", "SMTOWN", "Travelxp", "Fuel TV", "FUEL TV", "Red Bull TV", "GLORY Kickboxing", "PFL MMA", "K-STAR GOLF"}  # in English in every line-up

    MUSIC = re.compile(r"(?i)^(stingray(?!.*(france|chanson|portugal|fado|hinos|brasil|latin))|that.s |zenlife|qello|qwest)")  # hardly a word is said there
    FEEDS = {"fr": ("FR", "France"), "br": ("BR", "Brazil")}

    def __init__(self, name, file, lang, blocks, cc=(), sport_only=False):
        self.name, self.url, self.said, self.blocks, self.cc, self.sport_only = name, f"https://www.apsattv.com/{file}.m3u", lang, blocks, cc, sport_only
        self.scope = f"{name}: the platform's own free ad-funded line-up" + (", its sport channels" if sport_only else "")

    def entries(self, refresh):
        out = []
        for c in ps.parse_list(self.text(refresh), self.name):
            m = re.match(r"(\d+)\s+(.+)", c["name"])
            number, name = (int(m.group(1)), m.group(2)) if m else (0, c["name"])
            # the TV fills these in for the advertisers: without a value they say nothing, and brackets are no address
            head, _, query = c["url"].partition("?")
            query = "&".join(q for q in query.split("&") if q and not re.search(r"[\[\]{}]|%5B|%7B", q, re.I))
            name = self.NOISE.sub("", name).strip().replace("Pacdel", "Padel")  # a slip of the list
            group = "Music" if name.startswith("Stingray") else "General" if self.OTHER.search(name) else "Sports" if self.SPORT.search(name) \
                else next((g for top, g in self.blocks if number <= top), "General")
            out.append({**c, "name": name, "url": head + ("?" + query if query else ""), "group": group})
        return out

    def select(self, c, ctx):
        """Its tvg-id: the one the lists give that very address, else the listed channel of its name. In a country's own
        language, that channel must speak it too: "TV Flow" of Brazil is not Britain's, nor a dubbed series its original."""
        c["id"] = ctx.get("id_of", {}).get(provenance.key(c["url"])) or same_channel(c, ctx, *self.cc, "us", "uk")
        base = ps.base_id(c["id"])
        c["said"], known = self.speaks(c), ctx.get("langs_of", {}).get(base, ())
        if c["group"] == "Sports" and known and c["said"] not in known:
            c["said"] = min(known)  # a sport channel is the same one everywhere, a film or series channel is dubbed
        elif self.said != "eng" and c["said"] == self.said:
            feed = next((f"{base}@{f}" for f in self.FEEDS[self.cc[0]] if f"{base}@{f}" in ctx.get("ids", ())), "")  # the list has this country's own feed of it
            if feed or ps.country(c["id"]) != self.cc[0] and self.said not in known:
                c["id"] = feed or f'{ps.plain_name(c["name"])}.{self.cc[0]}'
        return c["group"] == "Sports" or not self.sport_only

    def lang(self, c, ctx):
        return c["said"]

    def speaks(self, c):
        """The line-up's language, except for the channels other countries' line-ups carry too: those are in English."""
        return "eng" if c["name"] in self.ENGLISH or self.MUSIC.match(c["name"]) or ps.plain_name(c["name"]) in shared_names() else self.said

    def rights(self, c):
        host = ps.host_of(c["url"])
        return "official platform" if ps.official(c["name"], c["url"]) or self.HOSTS.search(host) and not ps.PROTECTED.match(c["name"]) else ""


# (last channel number of the block, kind), read on the line-ups of 2026-12-22
LG_PT = [(299, "Movies"), (399, "Series"), (499, "General"), (699, "Documentary"), (799, "Sports"), (839, "Series"), (879, "Kids"), (979, "Music"), (997, "News"), (999, "Movies")]
LG_FR = [(299, "Movies"), (399, "Series"), (499, "General"), (699, "Documentary"), (799, "Sports"), (899, "Series"), (946, "Kids"), (979, "Music"), (999, "News")]
LG_BR = [(157, "News"), (189, "Series"), (299, "General"), (399, "Documentary"), (599, "General"), (661, "Kids"), (836, "Sports"), (869, "Music"), (896, "Series"), (999, "Movies")]
SAMSUNG_BR = [(2001, "Sports"), (2082, "News"), (2125, "Series"), (2199, "General"), (2231, "Documentary"), (2293, "Kids"), (2307, "General"), (2345, "Sports"),
              (2460, "Music"), (2599, "Series"), (2799, "Movies")]
LINEUPS = [Lineup("LG Channels PT", "ptlg", "eng", LG_PT, ("pt",)), Lineup("LG Channels FR", "frlg", "fra", LG_FR, ("fr",)),
           Lineup("LG Channels BR", "brlg", "por", LG_BR, ("br",)), Lineup("Samsung TV Plus BR", "ssungbra", "por", SAMSUNG_BR, ("br",)),
           Lineup("Free Live Sports", "freelivesports", "eng", [(0, "Sports")]),
           Lineup("Xiaomi TV+", "xiaomi", "eng", [], (), True), Lineup("TCL TV+", "tclplus", "eng", [], (), True)]
_shared = []


def shared_names():
    """Names at least three national line-ups have in common, and sport channels of an English one: international, in English."""
    if not _shared:
        seen = {ps.plain_name(c["name"]): {1, 2, 3} for a in LINEUPS if a.said == "eng" for c in a.entries(False) if c["group"] == "Sports" and c["name"] != "FIFA+"}
        for a in LINEUPS[:4]:
            for c in a.entries(False):
                seen.setdefault(ps.plain_name(c["name"]), set()).add(a.name.rpartition(" ")[2])
        _shared.append({n for n, where in seen.items() if len(where) >= 3})
    return _shared[0]


class LabLists(SourceAdapter):
    """The owner's personal lists (docs/LAB.md): counted and checked locally, never part of the public catalog."""
    name, public = "lab", False
    scope = "personal lists the owner is entitled to (lab folder): lab build only"

    def __init__(self, folder):
        self.folder = Path(folder)

    def text(self, refresh):
        return "\n".join(f.read_text("utf-8", "replace") for f in sorted((self.folder / "assets/tv").glob("*.m3u")))

    def authorised(self, c):
        return False  # never public, whatever it holds


PUBLIC = [Official(), M3UPT(), TDTChannels(), FreeTV(), IptvOrg(), Rakuten(), Plex(), *LINEUPS]  # order = preference when a channel has several streams


def language_index(refresh=False):
    """Stream URL -> language, from iptv-org's per-language lists."""
    lang_of = {}
    for lang in LANG_LISTS:
        for c in ps.parse_m3u(fetch_list(lang, f"https://iptv-org.github.io/iptv/languages/{lang}.m3u", refresh), lang):
            lang_of.setdefault(c["url"], lang)
    return lang_of


def context(refresh=False):
    """What adapters share: each stream's language and tvg-id (iptv-org lists), each channel's official site (its database)."""
    import registry
    index = ps.parse_m3u(IptvOrg().text(refresh), "iptv-org")
    database, named = registry.download("channels", False), {}
    for c in database:
        for n in {ps.plain_name(x) for x in (c["name"], *c.get("alt_names", []))}:
            k = (n, c["country"].lower())
            named[k] = "" if k in named else c["id"]  # a name two channels of a country share names neither
    by_name = {}
    for c in index:  # a name only one listed channel has, whatever its country and its feeds
        if c["id"]:
            by_name.setdefault(ps.plain_name(c["name"]), {}).setdefault(ps.base_id(c["id"]), c["id"])
    lang_of, langs_of = language_index(refresh), {}
    for c in index:
        if c["id"] and c["url"] in lang_of:
            langs_of.setdefault(ps.base_id(c["id"]), set()).add(lang_of[c["url"]])
    return {"lang_of": lang_of, "langs_of": langs_of, "ids": {c["id"] for c in index}, "id_of": {provenance.key(c["url"]): c["id"] for c in index if c["id"]}, "id_named": named,
            "id_index": {n: next(iter(ids.values())) for n, ids in by_name.items() if len(ids) == 1},
            "site_of": {c["id"]: c["website"] for c in database if c.get("website")}}


def discover_all(refresh=False, adapters=PUBLIC):
    """(entries per source, candidates) of every adapter; candidates carry lang, scope, site, rights and authorised."""
    ctx = context(refresh)
    lists, cand = {}, []
    for a in adapters:
        lists[a.name], found = a.discover(ctx, refresh)
        cand += found
    return lists, cand


def self_check():
    ctx = {"lang_of": {"https://jmp2.uk/plu-1.m3u8": "deu", "https://a.example/x.m3u8": "deu", "https://b.example/y.m3u8": "eng"}}
    org = IptvOrg()
    kid = {"name": "Nick Jr. Pluto TV", "url": "https://jmp2.uk/plu-1.m3u8", "group": "Kids", "id": "x.de"}
    assert org.select(kid, ctx) and org.authorised(kid)  # a German kids FAST channel: discovered and authorised
    german = {"name": "Tele Eins", "url": "https://a.example/x.m3u8", "group": "General", "id": "TeleEins.de"}
    assert org.select(german, ctx) and not org.authorised(german)  # a German generalist is a candidate, on an unknown host it stays out
    assert org.authorised({**german, "site": "https://www.a.example/live"})  # its official site is on that very domain
    org.proofs = {"cdn.host.example/eins/live.m3u8": {}}
    assert org.authorised({**german, "url": "https://cdn.host.example/eins/live.m3u8?token=1"})  # shown by its official site (provenance.json)
    assert not org.authorised({**german, "name": "TF1", "url": "https://cdn.host.example/eins/live.m3u8"})  # never for a protected channel
    assert not org.select({**german, "group": "Shop"}, ctx)
    relay = {**kid, "name": "Cartoon Network", "url": "http://151.80.18.177:86/cn/index.m3u8"}
    assert not org.authorised(relay)  # a bare IP relay never passes, whatever the channel
    impostor = "https://" + next(iter(WRONG))
    assert not M3UPT().authorised({"name": "x", "url": impostor + "?token=1", "group": "TV"})  # whoever lists it
    assert not FreeTV().authorised({"name": "x", "url": "https://x.example/a.m3u8"})
    row = "## Deportivos\n| Canal | M3U8 | Web | Logo | EPG ID | Info |\n| - | - | - | - | - | - |\n" \
          "| Real Madrid TV | [m3u8 # ES](https://x.example/es.m3u8) - [m3u8 # EN # GEO](https://x.example/en.m3u8) - [youtube](https://y.example) | [web](https://w.example) | [logo](https://l.example/a.png) | RM.TV | - |"
    es, en = TDTChannels().parse(row)
    assert (es["name"], es["group"], es["web"], es["geo"], en["name"], en["said"], en["geo"]) == ("Real Madrid TV", "Sports", "https://w.example", False, "Real Madrid TV EN", "eng", True)
    abroad = "## Int. América\n" + "".join(f"| {n} | [m3u8](https://x.example/{i}.m3u8) | - | - | - | - |\n" for i, n in enumerate(("Court TV USA", "Canal 11 Honduras")))
    assert [(c["name"], c["cc"]) for c in TDTChannels().parse(abroad)] == [("Court TV", "us"), ("Canal 11 Honduras", "hn")]
    fifa = {"name": "FIFA+", "url": "https://f7ccf7fc.wurl.com/x.m3u8", "id": SAME["FIFAPlus.uk"]}
    assert M3UPT().lang(fifa, ctx) == "por"  # the Portuguese version, whatever its company's country
    sport = {"name": "TRT Spor", "url": "https://tv.trt.com.tr/x.m3u8", "group": "Sports", "id": "TRTSpor.tr"}
    assert org.select(sport, ctx) and not org.select({**sport, "group": "General"}, ctx)  # sport counts in any language, even one no list states
    names = {"id_named": {("ufc", "us"): ""}, "id_index": {"pflmma": "PFLMMA.us@SD"}}
    plex = Plex().parse(json.dumps({"MediaContainer": {"Channel": [
        {"title": t, "language": "en", "genreRatingKeys": ["genre_620143f98578b9238e1cdb8a"], "gridKey": "1", "thumb": "https://l/a.png",
         "Media": [{"drm": t == "Locked", "Part": [{"key": "/library/parts/5e20-66cc.m3u8"}]}]} for t in ("UFC", "PFL MMA", "Locked")]}}))
    for c in plex:
        Plex().select(c, names)
    assert [(c["id"], c["group"], c["drm"]) for c in plex] == [("ufc.fast", "Sports", False), ("PFLMMA.us@SD", "Sports", False), ("locked.fast", "Sports", True)]
    assert ps.PLEX_LINK.match(plex[0]["url"]) and Plex().authorised(plex[0])
    red = Rakuten().parse(json.dumps([{"id": "red-bull-tv-eu-new", "title": "Red Bull TV", "channel_number": 1, "images": {},
                                       "labels": {"tags": [{"name": "Novidades"}, {"name": "Sports"}], "languages": [{"id": "ENG"}]}}]))[0]
    assert ps.RAKUTEN_LINK.match(red["url"]).groups() == ("red-bull-tv-eu-new", "ENG") and red["group"] == "Sports" and red["said"] == "eng"
    class Listed(Lineup):
        def text(self, refresh):
            return "#EXTM3U\n" + "".join(f'#EXTINF:-1 tvg-logo="https://l/a.png",{n}\n{u}\n' for n, u in (
                ("804 Canal X (BR)", "https://a1.playouts.now.amagi.tv/x/playlist.m3u8?ads.app=[APP]&ads.net=lg&did=%7BID%7D"),
                ("903 Cine W (BR)", "https://a2.amagi.tv/w.m3u8"), ("852 Stingray Hinos de Futebol", "https://b.wurl.com/s.m3u8"),
                ("901 Cine Y alt (BR)", "http://151.80.18.177/y.m3u8"), ("902 Canal+ Sport", "https://c.amagi.tv/z.m3u8"), ("2 Golf Z", "https://unknown.example/z.m3u8")))
    _shared.append(set())
    listed = {ps.plain_name("Canal X"): "X.uk", ps.plain_name("Cine W"): "W.uk", ps.plain_name("Stingray Hinos de Futebol"): "Hinos.us"}
    x, w, music, relay, paid, unknown = Listed("LG Channels BR", "x", "por", LG_BR, ("br",)).discover(
        {"id_named": {}, "id_index": listed, "langs_of": {"X.uk": {"eng"}, "W.uk": {"eng"}, "Hinos.us": {"por"}}})[1]
    _shared.clear()
    assert (x["name"], x["group"], x["url"]) == ("Canal X", "Sports", "https://a1.playouts.now.amagi.tv/x/playlist.m3u8?ads.net=lg")
    assert [(c["id"], c["lang"]) for c in (x, w, music)] == [("X.uk", "eng"), (ps.plain_name("Cine W") + ".br", "por"), ("Hinos.us", "por")]  # a sport channel is the same everywhere, a film channel is dubbed
    assert (music["group"], relay["name"], relay["group"]) == ("Music", "Cine Y", "Movies")
    assert [c["authorised"] for c in (x, w, music, relay, paid, unknown)] == [True, True, True, False, False, False]  # a bare address, a pay channel, a host no platform uses
    calls = []

    def get(url, headers):
        calls.append(headers)
        return (304, b"", {}) if headers else (200, b"#EXTM3U\n#EXTINF:-1,A\nhttps://a.example/a.m3u8\n", {"ETag": "e1"})
    global CACHE
    saved, CACHE = CACHE, Path(__import__("tempfile").mkdtemp())
    try:
        assert "A" in fetch_list("t", "https://x/l.m3u", get=get) and fetch_list("t", "https://x/l.m3u", get=get).count("#EXTINF") == 1
        assert calls[1] == {"If-None-Match": "e1"}  # second time: conditional, 304, the copy kept
        broken = lambda url, headers: (200, b"#EXTM3U\n", {})
        assert fetch_list("t", "https://x/l.m3u", get=broken).count("#EXTINF") == 1  # emptied mirror: old copy kept
    finally:
        CACHE = saved


def main(argv=None):
    self_check()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--refresh", action="store_true", help="ask every source for changes (conditional requests)")
    ap.add_argument("--lab", type=Path, help="also count the lab lists (never published)")
    a = ap.parse_args(argv)
    adapters = PUBLIC + ([LabLists(a.lab)] if a.lab else [])
    lists, cand = discover_all(a.refresh, adapters)
    for ad in adapters:
        mine = [c for c in cand if c["source"] == ad.name]
        print(f"{ad.name:11} entries {len(lists[ad.name]):6}  candidates {len(mine):6}  authorised {sum(c['authorised'] for c in mine):6}  {ad.scope}")


if __name__ == "__main__":
    main()
