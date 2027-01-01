#!/usr/bin/env python3
"""Looks for new channels and spare sources all the time, in the background, with no AI call.

    python3 tools/harvest.py install | remove | status     # the background job of this user (macOS LaunchAgent)
    python3 tools/harvest.py run [--rounds N]              # the same in this terminal; one process at a time
    python3 tools/harvest.py seen KEY ok|wrong [what] [--group Sports|Kids|Movies|Music|News|...]   # after a look at state/frames/KEY_*.jpg
    python3 tools/harvest.py merge CATALOG OUT             # a catalog plus what was validated: nothing it holds changes

A round: (1) the free platforms' line-ups, the lists of AuditedPublic and Doubo, all of iptv-org's repository (every country, language and
kind), and some GitHub repositories more, give addresses; (2) an address is
only a candidate once iptv-org's database, or a free platform, names its channel and says what it shows; (3) its origin is checked: the broadcaster's own domain, a
free platform, or the channel's official site showing that very stream (tools/provenance.py), which also gives streams no
list has; (4) what is allowed is played for two minutes from this line (tools/check_streams.py: picture, sound, stalls,
codecs of the TV), and only while this line is in Portugal; (5) the channel is recognised: its name on the picture, the
same sound at the same minute as the catalog's own source, the logo of a stream already recognised (tools/logos.py), the
official page, or the broadcaster's own server when it has one channel or the address names it; otherwise its pictures wait for somebody's look; (6) what passed all of it goes to tools/harvested_sources.json, tested, committed and pushed to this
branch, never to another one, never forced, never merged.

An address found is not a working channel: only (6) counts as one. A failure is tried again after 6 hours, then 1, 3 and 7
days. Everything is in state/harvest.db, written after each stream, so a stop loses two minutes at most. Other work on
this computer comes first: five readers at most while something else uses FFmpeg or Gradle, one when memory or processors
are short, none under 2 GB of free disk. Never uses adb. State: ~/.local/state/iptv4free/harvest.
"""
import argparse
import array
import base64
import collections
import concurrent.futures
import contextlib
import datetime
import difflib
import fcntl
import io
import json
import math
import os
import plistlib
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import traceback
import unicodedata
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_streams as cs  # noqa: E402
import logos  # noqa: E402
import probe_streams as ps  # noqa: E402
import provenance  # noqa: E402
import registry  # noqa: E402
import sources  # noqa: E402

ROOT = ps.ROOT
STATE = Path(os.environ.get("IPTV4FREE_STATE", Path.home() / ".local/state/iptv4free")) / "harvest"
FRAMES = STATE / "frames"
LOGOS = STATE / "logos"  # the logo of every stream whose channel is known, <tvg-id>/<key>.npz
MANIFEST = sources.Harvested.manifest
LABEL = "com.local.iptv4free-harvest"
NEXT = "main"  # where versions arrive: taken in when it moves
ASSETS = ["hub/src/main/assets/catalog.json", "hub/src/main/assets/registry.json"]
SECONDS = 120
HOUR, DAY = 3600, 86400
RULES = 2  # one more when what offer() accepts changes: every list already read is then read again
FLOOR = 2e9  # bytes of disk left free: playing writes next to nothing, but a full disk would break the databases (owner's choice, 2026-12-23; 12 GB before)
BATTERY = 75  # % kept when the Mac is unplugged: in the night of 2026-12-28 playing emptied it, and every job on it stopped for seven hours
OTHERS = re.compile(r"ffmpeg|gradle|(check_streams|probe_streams|media3_check|maintain)\.py", re.I)
SEEN_REPOS = {"iptv-org/iptv", "Free-TV/IPTV", "LaQuay/TDTChannels", "LITUATUI/M3UPT", "streamline-iptv/iptv-playlists"}  # adapters of their own
LETTERS = str.maketrans({"ß": "ss", "ø": "o", "æ": "ae", "œ": "oe", "đ": "d", "ł": "l", "ı": "i", "þ": "th", "ð": "d"})  # those Unicode does not take apart


def fold(text):
    """Letters as anybody types them, a letter held down counted once: "Fußball" is fussball, "FÚTBOL" futbol, "Scooore" score. Words are
    looked for in folded text, in any alphabet."""
    text = "".join(c for c in unicodedata.normalize("NFKD", text.casefold().translate(LETTERS)) if not unicodedata.combining(c))
    return re.sub(r"([^\W\d_])\1{2,}", r"\1", text)


def words(text):
    """A pattern for folded text, from one written without accents; other alphabets are folded here."""
    return re.compile(re.sub(r"[^\x00-\x7f]+", lambda m: fold(m[0]), re.sub(r"\s*\n\s*", "", text)))


FIGHT_FOOT = words(r"""(?<!big)foot(?!age|hill|step|loose|print)|futebol|futbol|futsal|soccer|fussball|calcio|voetbal|fodbold|fotball|fotboll|jalkapallo|pilka nozna|\bfotbal\b|nogomet|fudbal|labdarugas|
    sepak ?bola|bong da|fifa|\buefa\b|\bgoal|\bgo+l(es|azo|eada)?\b|\bscores?\b|bundesliga|\bla ?liga\b|liga (portugal|mx|nos)|premier league|\bserie a\b|\bligue [12]\b|eredivisie|champions league|
    europa league|super ?lig\b|libertadores|\bbox(e|ing|eo|en|kampf|nation)\b|(?<!fire)(?<!light )fight|combat|\b(mma|ufc|pfl)\b|wrestl|kickbox|\blucha libre|jiu.?jitsu|
    \bdazn\b|\bbein\b|real madrid|\bbarca\b|juventus|\binter 24|man(chester)? city|liverpool fc|benfica|
    футбол|бокс|ποδοσφαιρο|كرة القدم|ملاكمة|כדורגל|축구|サッカー|ボクシング|足球|ฟุตบอล|มวย""")
SPORT = words(r"""sport|\bspor\b|desport|deporte|urheilu|idrott|idraet|idrett|tennis|\btenis\b|padel|golf(?!o)|racing|racer|motor|motogp|motocross|rally|cycling|cyclisme|ciclismo|radsport|wielren|rugby|cricket|hockey|
    jaakiekko|billiard|snooker|\bdarts?\b|poker|surf(?!ace)|\bski(ing)?\b|schaats|biathlon|olymp(?!us)|horse|equestr|equita|equidia|hippi(que|sme)|pferde|handbal|handbol|balonmano|andebol|
    volley|voleibol|voleybol|\bvolei\b|pallavolo|basket|baloncesto|basquete|pallacanestro|baseball|\b(nba|nfl|nhl|mlb|wwe|f1)\b|formula 1|nascar|\bhoops?\b|league|\bstadium\b|snowboard|skate|strongman|
    athlet|atletismo|petanque|\bfite\b|team usa|pickleball|red bull tv|
    спорт|σπορ|αθλητ|رياض|ספורט|스포츠|야구|농구|골프|당구|スポーツ|野球|体育|體育|กีฬา|क्रिकेट|खेल""")
# what a guide says of a channel that shows sport and calls itself something else: a competition, not a word ("Fight to Survive", "Olive et
# Tom, champions de foot" are none)
EVENT = words(r"""bundesliga|premier league|premiership|\bla ?liga\b|liga portugal|primeira liga|\bserie a\b|coppa italia|\bligue 1\b|eredivisie|champions league|liga dos campeoes|europa league|
    conference league|super ?lig\b|kupasi|copa (del rey|america|libertadores|sudamericana|do brasil)|brasileirao|(fifa|cricket|rugby|football|soccer) world cup|coupe du monde|copa do mundo|
    weltmeisterschaft|europameisterschaft|\b(uefa|fifa|nba|nfl|nhl|mlb|ufc|atp|wta|motogp)\b|\bncaa|college football|six nations|formula [1e]\b|formule 1|formel 1|grand prix|sportschau|telesport|
    (football|soccer|fussball|futebol|futbol|calcio|voetbal|basket\w*|handball|hockey|rugby|tennis)\W.*\b(vs?|x|contre|gegen)\b\W|
    \b(live|direct|direto|directo|diretta|ao vivo|en vivo)\b.*(football|soccer|fussball|futebol|futbol|calcio|basket|handball|tennis|boxe|boxing)""")
KIDS = re.compile(r"(?<!wife and )kid(?!s in the hall)|child|cartoon|toon|infan|crian|enfant|jeunesse|dessin|baby|junior|animat|kinder|bambin|ragazz|키즈|어린이|キッズ", re.I)
NAMED = [  # what a platform channel is, by its own name; what only a list's heading says ("Sports" over a horror channel) is not taken
    ("Kids", KIDS), ("News", re.compile(r"\bnews\b|noticias|not[ií]cias|weather|bloomberg", re.I)), ("Music", re.compile(r"music|\bhits\b|vevo|karaoke|concert", re.I)),
    ("Movies", re.compile(r"movie|cin[eé]|film|horror|thriller|western|wild west|sci-?fi|kung ?fu|\baction\b", re.I)),
    ("Series", re.compile(r"series|crime|novela|sitcom|drama|\bkrimi\b", re.I)),
    ("Documentary", re.compile(r"histor|\bwar\b|nature|travel|wild|planet|science|document|space", re.I))]
FICTION = {"movies": words(r"movie|film|cine|peliculas"), "series": words(r"serie|crime|drama|telenovela|novela|sitcom|reality|divertissement"), "shop": words(r"\bshop|compras|achat"), "religious": words(r"relig|\bfaith\b|gospel")}
EVENTS = 3  # different competitions or matches a guide announces before a channel is one that shows sport
MARKETS = set("us ca uk ie fr be ch de at es it nl pt br mx ar cl co pe dk se no fi pl tr in jp kr sg au nz za ae".split())  # where the free platforms are
CARD = re.compile(r"not available in your|n[aã]o (est[aá] )?dispon[ií]vel|no (est[aá] )?disponible|indispon[ií]vel|(currently|temporarily) unavailable|"
                  r"geo.?(block|restrict)|no signal|sem sinal|off.?air|be (right )?back|volt(a|amos) (j[aá]|em breve)|technical (difficult|problem)|"
                  r"stream (has )?(ended|offline)|channel (is )?(closed|offline)|(coming|starting) soon|subscribe to (watch|continue)", re.I)
WAITING = re.compile(r"^\W*pluto ?tv\W*$|commercial break|we.?ll be (right )?back|bleib dran|gleich geht|\bwerbung\b|publicidad|volvemos|[aà] tout de suite|\bpub\b|intervalo comercial", re.I)  # between two programmes, or instead of them
LISTS = re.compile(r"\.m3u8?$|(^|/)(channels|streams|playlist|iptv|tv|canais|chaines)[\w-]*\.json$", re.I)
NEAR = re.compile(r"portug|brasil|brazil|luso|franc|sport|desport|foot|futebol|box|kids|infant|crian|(^|[/_.-])(pt|br|fr|por|fra)([/_.-]|$)", re.I)
ADDRESS = re.compile(r"https://[^\s\"'<>\\|,;()]+?\.m3u8(?![\w?])")  # with a query it is mostly a visitor's token: never taken
REPOS = [q for q in """iptv portugal|m3u portugal|canais portugal|tdt portugal|lista iptv|iptv brasil|m3u brasil|canais abertos|tv aberta|canais brasil m3u8|
iptv angola|iptv moçambique|iptv cabo verde|iptv lusofonia|iptv português|iptv france|m3u france|tnt france m3u8|chaines tv m3u|iptv français|
free sports iptv|sports m3u8|football iptv|futebol m3u|futebol iptv|boxing iptv|boxe m3u|combat sports m3u|fast channels sports|kids iptv|kids m3u|cartoon m3u|
infantil iptv|free tv m3u|fta iptv|free-to-air m3u8|legal iptv|public iptv playlist|fast channels m3u|samsung tv plus m3u|lg channels m3u|amagi m3u8|
scooore|sportdigital|samsung tv plus|samsungtvplus m3u|pluto tv m3u|plex m3u|rakuten tv m3u|roku m3u|xumo m3u|vidaa m3u|whale tv m3u|distrotv m3u|apsattv|jmp2.uk|free live sports m3u|
iptv deutschland|iptv österreich|iptv schweiz|fussball iptv|iptv italia|calcio iptv|iptv españa|tdt españa m3u|futbol m3u|futbol iptv|iptv argentina|iptv mexico|iptv nederland|voetbal m3u|iptv belgique|iptv polska|
iptv turkiye|spor iptv|iptv romania|iptv greece|iptv srbija|iptv sverige|iptv danmark|iptv arabic|iptv korea|iptv japan|iptv india m3u|iptv thailand|iptv indonesia|sepak bola m3u|iptv vietnam|bong da m3u|
topic:iptv|topic:m3u|topic:m3u8|topic:m3u-playlist|topic:iptv-playlist|topic:iptv-channels|topic:iptv-m3u|topic:free-iptv|topic:fast-channels|topic:livetv"""
         .replace("\n", "").split("|")]
CODE = [q + " extension:" + e for q in ("rtp.pt", "ebc.com.br", "futebol", "boxing", "kids portugal", "canais portugal", "tvg-country PT", "tvg-country BR", "amagi.tv sports",
                                        "sport france", "angola", "mocambique", "jmp2.uk stvp", "scooore", "liga portugal") for e in ("m3u", "m3u8")]
SCHEMA = """
create table if not exists repos(name text primary key, branch text, licence text, pushed text, lists int default 0, entries int default 0, fresh int default 0, checked int default 0, seen text);
create table if not exists blobs(sha text primary key);
create table if not exists asked(q text primary key, at int);
create table if not exists sites(site text primary key, at int, shown int);
create table if not exists accounts(site text, account text, page text, at int, primary key(site, account));
create table if not exists kv(k text primary key, v text);
create table if not exists lineups(platform text, number text, url text, name text, said text default '', verdict text default '', first int, last int, primary key(platform, number, url));
create table if not exists changes(at int, platform text, what text, name text, url text);
create table if not exists checks(key text, at int, status text, seconds real, stalls int, stalled real, size text, kbps int, ttff real);
create table if not exists streams(key text primary key, url text, id text, name text, grp text, lang text, site text, logo text, upstream text, prio int, added int, geo int default 0,
  rights text default '', how text default '', page text default '', proved text default '', status text default '', r text default '', next int default 0,
  played text default '', identity text default '', text text default '', into_id text default '', valid int default 0, first_valid int default 0);
"""
GATE = sources.Harvested()  # the rule the catalog applies again to what this tool delivers


def log(msg):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    (STATE / "logs").mkdir(parents=True, exist_ok=True)
    with (STATE / "logs" / f"harvest-{time.strftime('%Y%m%d')}.log").open("a") as f:
        f.write(line + "\n")


def run(cmd, timeout=120, cwd=ROOT, stdin=None):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, errors="replace", timeout=timeout, cwd=cwd, input=stdin)


def git(*args, timeout=120, check=True):
    r = run(["git", *args], timeout)
    if check and r.returncode:
        raise RuntimeError(f"git {args[0]}: {(r.stderr or r.stdout).strip()[-200:]}")
    return r.stdout.strip()


def database(path=None):
    if path is None:
        STATE.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path or STATE / "harvest.db", timeout=120)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def get(db, k, default=0):
    r = db.execute("select v from kv where k=?", (k,)).fetchone()
    return json.loads(r[0]) if r else default


def put(db, k, v):
    db.execute("insert or replace into kv values(?,?)", (k, json.dumps(v)))
    db.commit()


# ---------------------------------------------------------------- what the catalog already has

def alike(a, b):
    """Two squeezed names that are one, a letter or two apart; a number makes another channel (Premier Sports 2)."""
    return min(len(a), len(b)) >= 8 and a[:3] == b[:3] and abs(len(a) - len(b)) <= 2 and re.sub(r"\D", "", a) == re.sub(r"\D", "", b) \
        and difflib.SequenceMatcher(None, a, b).ratio() > 0.92


GENERIC = set("tv the channel canal chaine network hd fhd uhd sd fast live free 24 7 247 en in de of la le el y and by official presented".split())


def signature(name):
    """A name down to the words that tell the channel apart: "beIN SPORTS XTRA en Español" and "Bein Sports Xtra Espanol" are one."""
    said = re.findall(r"[^\W_]+", fold(name))
    return frozenset(w for w in said if w not in GENERIC) or frozenset(said)


class Base:
    """The catalog to complete, by address, by channel and by name."""

    def __init__(self, catalog):
        self.items = [i for r in catalog["rows"] for i in r["items"]]
        self.known = {sources.address(u) for i in self.items for u in [i["u"], *i.get("a", [])]}
        self.identity, self.channel, self.name, self.signed = {}, {}, {}, {}
        for i in self.items:
            if i.get("id"):
                self.identity.setdefault(ps.identity(i["id"]), i)
                self.channel.setdefault(ps.base_id(i["id"]).lower(), i)
            self.name.setdefault(ps.plain_name(i["n"]), i)
            self.signed.setdefault(signature(i["n"]), i)

    def find(self, cid, name):
        """(its item, True when it is the same feed): else another feed of the channel, or one of that name; (None, False) for a new channel."""
        if i := self.identity.get(ps.identity(cid)):
            return i, True
        i, plain = self.channel.get(ps.base_id(cid).lower()), ps.plain_name(name)
        if not i and (i := self.name.get(plain) or next((x for n, x in self.name.items() if alike(n, plain)), None) or self.signed.get(signature(name))) and i.get("c") and ps.country(cid) not in ("", i["c"]):
            i = None  # Canal 11 of Honduras is not Portugal's
        return i, False

    def near(self, name):
        """Channels that may be this one under a longer or shorter name (Golazo Network, CBS Sports Golazo Network): only the ear tells."""
        words = lambda s: s - {"sport", "sports"} or s  # noqa: E731
        mine = words(signature(name))
        return [i for s, i in self.signed.items() if (mine <= words(s) or words(s) <= mine) and any(len(w) > 4 for w in mine & words(s))][:3]


def baseline():
    """The lab's catalog as the TVs read it (branch health, fetched each round by prepare()): a new channel is one it does not have. The
    last copy read when git does not give it."""
    kept = STATE / "baseline.json"
    with contextlib.suppress(RuntimeError, ValueError, KeyError):
        text = git("show", "origin/health:catalog-lab.json")
        catalog = json.loads(text)
        if sum(len(r["items"]) for r in catalog["rows"]) > 500:
            kept.write_text(text, "utf-8")
            return catalog
    return json.loads(kept.read_text("utf-8"))


# ---------------------------------------------------------------- which channel an address is

def squeeze(text):
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", text.casefold().translate(LETTERS)).encode("ascii", "ignore").decode())


def names(meta):
    """A channel's names in Latin letters: of "Euronews по-русски" only "Euronews" would be left, which is another channel."""
    latin = lambda n: all(x.isascii() or not x.isalpha() for x in unicodedata.normalize("NFKD", n))  # noqa: E731
    return [n for n in (meta["name"], *(meta.get("alt_names") or [])) if n and latin(n)]


# what lists put before or after a channel's name: its heading, its country, how many times they have it
BEFORE = re.compile(r"(?i)^(?:sports?(?: ?& ?(?:outdoors?|auto))?|deportes?|esportes?|calcio|fu(?:ß|ss)ball|motori e sport|boxing|latino|animation|animazione e bambini|bambini|kids|infantil|ni[nñ]os|news|music|movies|crime|"
                    r"comedy|reality|entertainment|competencia|great britain|united kingdom|united states|canada|germany|austria|switzerland|france|italy|spain|india|south korea|brazil|mexico|norway|sweden|denmark)\s?:\s?(?=\S)")
AFTER = re.compile(r"(?i)\s*[|-]\s*(?:(?:eua|usa|us|uk|tg|brasil|m[eé]xico|canad[aá]|alemanha|fran[cç]a|it[aá]lia|espanha|dinamarca|noruega|su[eé]cia|fuso|samsung tv|galxy tv)\.?(?:\s*\d+)?)\s*$|\s+samsung\.$")


def clean(name):
    """A list's name without its decorations: "US | Fight TV FHD [24/7]" is Fight TV, "Sport: Scooore" and "Scooore | EUA 2" are Scooore."""
    name = re.sub(r"\[[^\]]*\]|\([^)]*\)|ᴴᴰ|ᴿᴬᵂ|⁶⁰ᶠᵖˢ|#?EXTINF.*?,|\S+=\"[^\"]*\"", " ", ps.label(name)[0])
    name = re.sub(r"[^\w\s&+'’!.:/|°ºª@#$%-]", " ", name).strip()  # flags and coloured dots
    name = AFTER.sub("", BEFORE.sub("", name))
    name = re.sub(r"^(?:\d{1,5}\s*[.|:-]\s+|\d{2}\.(?=[^\W\d])|(?!(?:247|360|365)\b)\d{3,5}\s+(?=[^\W\d]))", "", name)  # its number on a platform: "700 FIFA+", "2. POP"
    name = re.sub(r"(?i)\s*[-|]\s*(link \d+|tcl|reino unido|sportstribal|xumo|samsung|lg|roku|plex|stirr)\s*$", "", name)
    name = re.sub(r"^\W*(?:(?:US|USA|UK|GB|FR|PT|BR|ES|IT|DE|CA|AU|NZ|NL|BE|CH|IE|MX|AR|IN|INT|EU)\s*[:|-]\s*)?", "", name)
    name = re.sub(r"(?i)\b(fhd|uhd|hd|sd|4k|hevc|h26[45]|\d{3,4}p)\b|\s+via\s.*$|(\s+(geo|alt|check|backup|test))+\s*$", " ", name)
    return " ".join(name.split()).strip(" -|:")


def resolve(c, ctx):
    """The tvg-id of an entry of somebody's list, or "": the one iptv-org gives this very address when the name agrees; else the
    entry's own id or the only channel of that name, when the two do not disagree. A name several channels have (Smithsonian
    Channel in four countries) tells nothing, unless one of them has its site on the stream's domain. Fight TV is not Fight."""
    name, metas = ps.plain_name(c["name"]), ctx["channel_meta"]
    if len(name) < 2:
        return ""

    def agrees(cid):
        meta = metas.get(ps.base_id(cid or ""))
        return bool(meta) and any(name in n or n in name for n in map(ps.plain_name, names(meta)) if len(n) > 1)
    listed = ctx["id_of"].get(provenance.key(c["url"]))
    if agrees(listed):
        return listed
    given, who = {ps.base_id(c["id"])} if agrees(c["id"]) else set(), ctx["bearers"].get(squeeze(clean(c["name"])), set())
    if given and who <= given:
        return c["id"]
    if len(given | who) > 1:
        who = {i for i in given | who if ps.registrable(ps.host_of(metas[i].get("website") or "")) == ps.registrable(ps.host_of(c["url"]))}
    found = next(iter(who)) if len(who) == 1 else ""
    written = [n for n in names(metas[found]) if squeeze(clean(n)) == squeeze(clean(c["name"]))] if found and found not in given else []
    if written and "+" not in c["name"] and all("+" in n for n in written):
        return ""  # Africanews, of Euronews, is not Cameroon's Africa+ News
    if found and found not in given and GATE.PLATFORMS.search(ps.host_of(c["url"])) and metas[found]["country"].lower() not in MARKETS:
        return ""  # Cartoon TV of Angola, MBS of Madagascar: another channel of that name, on a platform that is not there
    return found


def kind(name, said):
    """The iptv-org category of a platform channel, from its own name; "General" when only its list called it a sport one."""
    if SPORT.search(fold(name)) or FIGHT_FOOT.search(fold(name)):
        return "Sports"
    return next((k for k, words in NAMED if words.search(name)), "Kids" if KIDS.search(said) else "General")


def subject(name, group="", about="", events=0):
    """("sports", "kids" or "", what says it) of a channel, the surest first: its name, its heading, its description, its programmes. One
    word is not enough in a description ("news, sport and weather"), nor one match in a guide."""
    sport = lambda text: {m[0] for rx in (FIGHT_FOOT, SPORT) for m in rx.finditer(fold(text))}  # noqa: E731
    for by, text in (("name", name), ("heading", group)):
        if sport(text):
            return "sports", by
        if KIDS.search(text):
            return "kids", by
    if len(sport(about)) > 1:
        return "sports", "description"
    return ("sports", "guide") if events >= EVENTS else ("", "")


def platform_channel(c, ctx=None):
    """The channel of an entry no database names, on a free platform: what its name, heading, description and programmes say, for sport
    and children; any kind in Portuguese or French. It counts once that name was read on the picture, or seen by somebody."""
    name, lined = clean(c["name"]), c.get("lined")
    if len(squeeze(name)) < 3 and not (lined and fold(name).strip()) or not (lined or platform(c["url"])):
        return None
    what, by = subject(name, c["group"], c.get("about", ""), (ctx or {}).get("events", {}).get(c.get("number"), 0))
    if not what and c.get("said") not in ("por", "fra") and not c.get("whole"):
        return None
    if by == "heading" and not lined and kind(name, "") not in ("Sports", "Kids", "General"):
        return None  # "Sports" over a news channel, in somebody's list
    group = "Sports" if what == "sports" and lined and by in ("heading", "description") else kind(name, f'{c["group"]} {c["name"]}')
    cats = [what] if what else [next((k for k, rx in FICTION.items() if rx.search(fold(f'{c["group"]} {name}'))), group).lower()]
    return {"id": (ps.plain_name(name) or c.get("number") or cs.url_key(c["url"])[:10]).lower() + ".fast", "name": name, "country": "", "categories": cats, "website": "", "group": group, "by": by}  # the id sources.same_channel() gives


def focus(meta, lang, events=0):
    """What is looked for first, 0 to 4; None for what is not looked for. A channel without a category, or a generalist, is a sport one when
    its name says so or when the guides show it airing sport."""
    cats, cc = set(meta.get("categories") or []), meta["country"].lower()
    if meta.get("closed") or meta.get("is_nsfw") or cats & {"movies", "series", "xxx", "shop", "religious"}:
        return None
    if cc == "pt":
        return 0
    if not cats - {"general", "public", "culture", "entertainment"} and subject(" ".join(names(meta)), events=events)[0] == "sports":
        cats.add("sports")
    if "sports" in cats:
        return 1 if FIGHT_FOOT.search(fold(" ".join(names(meta)))) else 2
    if cc in sources.LUSO or lang == "por":
        return 2
    if cc == "fr" or lang == "fra" or cats & {"kids", "animation"}:
        return 3
    return None


def rest(meta, lang):
    """The place in the queue of what focus() leaves out, for a repository taken whole (owner's choice, 2026-12-29: no limit of kind, country or
    language): films and series, shopping and faith included. None for a closed channel and for adults' ones: children use this app."""
    if meta.get("closed") or meta.get("is_nsfw") or "xxx" in (meta.get("categories") or []):
        return None
    cc = meta["country"].lower()
    return 0 if cc == "pt" else 2 if cc in sources.LUSO or lang == "por" else 3 if cc == "fr" or lang == "fra" else 4


def pay(name):
    return bool(ps.PROTECTED.match(name.strip()) or sources.Doubo.ambiguous.match(name.strip()))


def named(meta, url):
    """The address itself carries the channel's name (Wurl writes it in base64)."""
    p = urllib.parse.urlsplit(url)
    text = f"{p.hostname}{p.path}"
    for part in re.findall(r"[A-Za-z0-9_-]{16,}", p.path):
        try:
            text += base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)).decode("ascii")
        except ValueError:
            pass
    return any(len(n) >= 4 and n in squeeze(text) for n in map(ps.plain_name, names(meta)))


def folder(url):
    """Where a stream is on its server, however the address is written: its renditions (master_500, x.stream_720p) and Wowza's
    spellings (smil:x.smil, _definst_) are one stream, and no spare of each other. Where only the channel's number tells (a platform's
    own servers), that number does."""
    if GATE.OWN.match(url) or "?" in sources.address(url):
        return sources.address(url)
    path = provenance.key(url).rpartition("/")[0].replace("/_definst_", "")
    return re.sub(r"_(all|source|high|low|hd|sd|\d{3,4}p?)$", "", re.sub(r"/(smil|ngrp|mp4|flv):", "/", path), flags=re.I)


def candidate(s):
    """A row of the database in the form the source adapters use."""
    return {"name": s["name"], "id": s["id"], "group": s["grp"], "lang": s["lang"], "url": s["url"], "site": s["site"], "logo": s["logo"], "upstream": s["upstream"],
            "geo": bool(s["geo"]), "headers": False, "drm": False, **({"proof": {"id": s["id"], "how": s["how"], "page": s["page"], "date": s["proved"]}} if s["how"] else {})}


def rights(s):
    c = candidate(s)
    return GATE.rights(c) if GATE.authorised(c) else ""


def tongue(cid, country, url, ctx):
    """The language of a channel: its country's, iptv-org's, or that of the country a platform names in the address."""
    market = re.search(r"[-_.](br|pt|fr)[-_./\d]", url)
    return "por" if country.lower() in sources.LUSO else ctx["speaks"].get(ps.base_id(cid)) or {"br": "por", "pt": "por", "fr": "fra"}.get(market and market.group(1)) or "eng"


def platform(url):
    """The address is on a free platform's own servers."""
    return bool(GATE.PLATFORMS.search(ps.host_of(url)) or GATE.OWN.match(url))


def refused(c):
    """Why the address of an entry is not to be opened, or "". A free platform's address is first written as it is without its adverts
    (sources.bare): it may lack an extension (Samsung TV Plus) or name its channel in a parameter (Ottera, Xumo)."""
    if c.get("lined") or platform(c["url"]):
        c["url"] = sources.bare(re.sub("^http:", "https:", c["url"].partition("|")[0]))
        if c["drm"] or not re.match(r"https://[^/@]+/", c["url"]):
            return "unusable"
    elif not sources.Doubo.plain_manifest(c):  # https, no token, no required header, no key
        return "unusable"
    url, host = c["url"], ps.host_of(c["url"])
    if ps.bare_ip(url) or ps.RELAYS.search(host) or ps.ANONYMOUS_HOSTS.search(host) or ps.registrable(host) in ps.UNLICENSED | ps.SUBSCRIBERS or provenance.key(url) in sources.WRONG:
        return "relay"
    return ""


def offer(db, base, ctx, c, upstream, proof=None):
    """Files an entry of a list as a candidate; says what became of it."""
    if why := refused(c):
        return why
    url, k = c["url"], cs.url_key(c["url"])
    old = db.execute("select rights from streams where key=?", (k,)).fetchone()
    if sources.address(url) in base.known or old and (old[0] or not proof):
        return "known"
    cid = resolve(c, ctx)
    meta = ctx["channel_meta"].get(ps.base_id(cid)) or platform_channel(c, ctx)
    if not meta:
        return "unknown channel"
    cid = cid or meta["id"]
    if c.get("lined") and subject(c["name"], c["group"], c.get("about", ""))[0] == "sports":  # the platform says what the database does not
        meta = {**meta, "categories": [*(meta.get("categories") or []), "sports"]}
    lang = c["said"] if c.get("lined") and not meta["country"] else tongue(cid, meta["country"], url, ctx)
    prio = focus(meta, lang, ctx.get("events", {}).get(ps.base_id(cid), 0))
    if prio is None and c.get("whole"):
        prio = rest(meta, lang)
    if prio is None:
        return "off topic"
    if not proof and (pay(c["name"]) or pay(meta["name"])):  # a list's word is worth nothing here; what the channel's own site plays goes on to the gate
        return "pay channel"
    item, _ = base.find(cid, meta["name"])
    mates = [u for (u,) in db.execute("select url from streams where key<>? and lower(id||'@') like ?", (k, ps.base_id(cid).lower() + "@%"))] + ([item["u"], *item.get("a", [])] if item else [])
    if folder(url) in map(folder, mates):
        return "known"
    cats = [x.title() for x in meta.get("categories") or []]
    s = {"key": k, "url": url, "id": cid, "name": meta["name"], "grp": meta.get("group") or next((x for x in ("Sports", "Kids", "Animation") if x in cats), cats[0] if cats else "General"), "lang": lang,
         "site": (c.get("site") or meta.get("website") or "").replace("http://", "https://", 1), "logo": ctx["logos"].get(ps.base_id(cid), "") or (c["logo"] if c.get("lined") else ""), "upstream": upstream, "prio": prio,
         "geo": int(ps.label(c["name"])[1] or bool(re.search(r"(?i)\bgeo\b", c["name"]))),  # a list says it is closed to some countries: opened from here as it is, or not at all
         "added": round(time.time()), "how": "", "page": "", "proved": "", **(proof or {})}
    s["rights"] = rights(s)
    db.execute(f"insert or replace into streams({','.join(s)}) values({','.join('?' * len(s))})", list(s.values()))
    return "new"


def context(refresh, events=None):
    """sources.context() plus each channel's language and logo, the channels of each site and of each name, names as a picture gives them,
    and [events], how many competitions or matches the guides announce on a channel."""
    ctx = sources.context(refresh)
    ctx["speaks"] = {}
    for f in registry.download("feeds", False):
        if f.get("languages") and (f.get("is_main") or f["channel"] not in ctx["speaks"]):
            ctx["speaks"][f["channel"]] = f["languages"][0]
    ctx["logos"] = {}
    for l in registry.download("logos", False):
        if l.get("format") in ("PNG", "JPEG", "WebP") and l["url"].startswith("https://"):
            ctx["logos"].setdefault(l["channel"], l["url"])
    ctx["tenants"], ctx["bearers"], ctx["written"] = collections.defaultdict(list), collections.defaultdict(set), {}
    for m in ctx["channel_meta"].values():
        if m.get("closed"):
            continue
        if m.get("website"):
            ctx["tenants"][ps.registrable(ps.host_of(m["website"]))].append(m["id"])
        for n in names(m):
            ctx["bearers"][squeeze(clean(n))].add(m["id"])
        ctx["written"][m["id"]] = {squeeze(n) for n in names(m)}
    ctx["events"] = events or {}
    return ctx


# ---------------------------------------------------------------- (1) lists and repositories

def lists(db, base, ctx, now):
    """The audited list and the licensed directory of the pull request, asked again every six hours."""
    if now - get(db, "lists") < 6 * HOUR:
        return
    for a, home in (sources.AuditedPublic(), ""), (sources.Doubo(), "streamline-iptv/iptv-playlists"):
        n = collections.Counter(offer(db, base, ctx, c, c.get("upstream") or f"https://github.com/{home}") for c in a.entries(True))
        log(f"{a.name}: {dict(n)}")
    put(db, "lists", now)


def whole(db, base, ctx, now):
    """Every six hours, all of iptv-org's repository. `lineups` keeps the day each of its lines was first and last there, `changes` what
    appeared, left, came back or was edited: a stream that failed is played again at once when its line comes back or changes, and a
    channel's new address before the others."""
    if now - get(db, "whole", {"at": 0})["at"] < 6 * HOUR:
        return
    a, n, rows = sources.IptvOrgWhole(), collections.Counter(), {}
    known = {r["url"]: r for r in db.execute("select number, name, url, last from lineups where platform=?", (a.name,))}
    for c in a.entries(True):
        c.update(whole=True, url=re.sub(r"^http://([^/:]+)/", r"https://\1/", c["url"]))  # many answer both; the others fail as any stream does
        said = c["name"]
        verdict = offer(db, base, ctx, c, "https://github.com/iptv-org/iptv")
        n[verdict] += 1
        rows[c["url"]] = (a.name, c["id"] or squeeze(said) or said, c["url"], said, "", verdict, now, now)
    latest = max((r["last"] for r in known.values()), default=0)
    before = {u for u, r in known.items() if r["last"] == latest}
    fresh, gone, back = rows.keys() - known.keys(), before - rows.keys(), rows.keys() & known.keys() - before
    edited = {u for u in rows.keys() & before if rows[u][3] != known[u]["name"]}
    left = {known[u]["number"] for u in gone}
    moved = {u for u in fresh if rows[u][1] in left}
    db.execute("delete from lineups where platform=? and url in (select value from json_each(?))", (a.name, json.dumps([u for u in rows if u in known and known[u]["number"] != rows[u][1]])))  # the same address under another id
    db.executemany("insert into lineups values(?,?,?,?,?,?,?,?) on conflict(platform, number, url) do update set name=excluded.name, verdict=excluded.verdict, last=excluded.last", rows.values())
    if known:  # the first reading is no news
        for what, l in ("appeared", fresh - moved), ("moved", moved), ("left", gone), ("came back", back), ("edited", edited):
            db.executemany("insert into changes values(?,?,?,?,?)", [(now, a.name, what, (rows[u][3] if u in rows else known[u]["name"]), u) for u in sorted(l)])
        db.executemany("update streams set next=0 where key=? and valid=0 and r like '%0'", [(cs.url_key(u),) for u in back | edited])
    put(db, "whole", {"at": now, "read": len(rows), "verdicts": n, "moved": [cs.url_key(u) for u in moved], "changes": {"apparues": len(fresh - moved) if known else 0, "changées d'adresse": len(moved), "disparues": len(gone), "revenues": len(back), "modifiées": len(edited)}})
    log(f"{a.name}: {len(rows)} streams, {dict(n)}, {len(fresh)} not seen before, {len(gone)} gone, {len(back)} back, {len(edited)} edited")
    return n["new"]


def platforms(db, base, ctx, now):
    """Twice a day, the free platforms' line-ups of every country, read whole: each channel is a candidate with the line-up as its proof,
    whatever calls it. A channel that appears there and one that moves to another address are told apart from the rest."""
    if now - get(db, "platforms") < 12 * HOUR:
        return

    def read(a):
        try:
            return a, a.entries(True)
        except (OSError, RuntimeError, ValueError, KeyError) as e:  # one line-up less must not stop the others
            log(f"{a.name}: not read, {type(e).__name__}: {e}")
            return a, []
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        read_now = list(pool.map(read, [*sources.DIRECTORIES, *sources.COUNTRIES]))
    spoken = collections.defaultdict(set)  # a channel several languages' line-ups carry is an international one, in English
    for a, found in read_now:
        for c in found:
            c["said"] = {sources.SPOKEN.get(cc, "eng") for cc in c["markets"]} if "markets" in c else {a.said}
            spoken[ps.plain_name(clean(c["name"]))] |= c["said"]
    known, seen, today = collections.defaultdict(set), collections.defaultdict(set), datetime.date.today().isoformat()
    for r in db.execute("select platform, number, url from lineups"):
        known[r["platform"], r["number"]].add(r["url"])
    old, rows, n, said = {p for p, _ in known}, [], collections.Counter(), collections.Counter()
    for a, found in read_now:
        for c in found:
            langs = spoken[ps.plain_name(clean(c["name"]))]
            c.update(lined=True, said=min(langs) if len(langs) == 1 else "eng")
            verdict = offer(db, base, ctx, c, a.url, {"how": "line-up", "page": a.url, "proved": today})
            by = subject(clean(c["name"]), c["group"], c.get("about", ""), ctx["events"].get(c.get("number"), 0))
            n[verdict], said[by] = n[verdict] + 1, said[by] + 1
            channel = a.name, c.get("number") or squeeze(c["name"]) or c["name"]
            seen[channel].add(c["url"])
            rows.append((*channel, c["url"], clean(c["name"]), " ".join(by), verdict, now, now))
    db.executemany("insert into lineups values(?,?,?,?,?,?,?,?) on conflict(platform, number, url) do update set name=excluded.name, said=excluded.said, verdict=excluded.verdict, last=excluded.last", rows)
    db.executemany("update streams set proved=? where url=? and how='line-up'", [(today, r[2]) for r in rows])
    fresh = sorted({f"{r[3]} ({r[0]})" for r in rows if r[0] in old and r[:2] not in known})
    moved = [r for r in rows if r[:2] in known and r[2] not in known[r[:2]] and not known[r[:2]] & seen[r[:2]]]
    put(db, "moved", [cs.url_key(r[2]) for r in moved])  # played first: the catalog may still hold the address they left
    put(db, "lineup", {"at": now, "read": len(rows), "channels": len({ps.plain_name(r[3]) or r[1] for r in rows}), "verdicts": n, "said": {" ".join(k).strip() or "nothing about sport or children": v for k, v in said.items()},
                       "fresh": fresh[:200], "moved": sorted({f"{r[3]} ({r[0]})" for r in moved})[:200]})
    put(db, "platforms", now)
    log(f"platforms: {len(rows)} entries, {dict(n)}, {len(fresh)} new there, {len(moved)} at another address")
    return n["new"]


def guides(db, base, ctx, now):
    """Once a week, the guides of the platforms and of sixty countries: which channels show sport and do not say so. shortcut: a channel
    found this way is a candidate the next time a list names it, not before."""
    if now - get(db, "guides") < 7 * DAY:
        return
    judged, events = {}, collections.defaultdict(set)

    def read(where, programmes):
        try:
            for number, name, _, title in programmes:
                if title not in judged:
                    judged[title] = bool(EVENT.search(fold(title)))
                if judged[title]:
                    ids = {number} if not where else {i for i in ctx["bearers"].get(squeeze(clean(name)), ()) if ctx["channel_meta"][i]["country"].lower() == where}
                    if len(ids) == 1:
                        events[ids.pop()].add(title)
        except Exception as e:  # one broken guide must not stop the others, nor have them all read again at each round
            log(f"guide {where or 'of a platform'}: {type(e).__name__}: {e}")
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for done in [pool.submit(read, "", a.guide()) for a in sources.DIRECTORIES] + [pool.submit(read, cc, sources.guide(url)) for cc, url in sources.GUIDES.items()]:
            done.result()
    ctx["events"] = get(db, "events", {}) | {i: len(titles) for i, titles in events.items() if len(titles) >= EVENTS}  # now and then: what one week showed stays known
    put(db, "events", ctx["events"])
    put(db, "guides", now)
    log(f"guides: {len(ctx['events'])} channels announce sport")


class Spent(Exception):
    """GitHub refuses for now: its quota is spent."""


def gh(path, **q):
    """GitHub's API through gh and its own login; None when it does not answer. A refusal for the quota is told by its words: the
    counter of rate_limit still showed 4 975 calls left while every call was refused (2026-12-28)."""
    r = run(["gh", "api", "-X", "GET", path, *(x for k, v in q.items() for x in ("-f", f"{k}={v}"))], cwd=STATE)
    if r.returncode and "rate limit" in (r.stdout + r.stderr).lower():
        raise Spent(path)
    try:
        return json.loads(r.stdout) if not r.returncode else None
    except ValueError:
        return None


def playlists(repo, seen):
    """([sha of each playlist read], how many entries, those whose address may be opened) of a repository: what no other one had (GitHub gives
    equal files the same sha). Only the network and this memory: several repositories at once. None once GitHub's quota is spent: that
    says nothing of the repository, which stays to be read."""
    try:
        tree = gh(f"repos/{repo['name']}/git/trees/{urllib.parse.quote(repo['branch'] or 'HEAD', safe='')}", recursive=1)
    except Spent:
        return None
    files = [f for f in (tree or {}).get("tree", []) if f["type"] == "blob" and LISTS.search(f["path"]) and 100 < f.get("size", 0) < 8 << 20 and f["sha"] not in seen]
    files.sort(key=lambda f: (not NEAR.search(f["path"]), f["path"].count("/"), -f["size"]))
    shas, entries, kept, end = [], 0, {}, time.monotonic() + 60
    for f in files[:25]:
        if time.monotonic() > end:
            break
        code, _, _, body = ps.fetch(f"https://raw.githubusercontent.com/{repo['name']}/{urllib.parse.quote(repo['branch'] or 'HEAD')}/{urllib.parse.quote(f['path'])}", 8 << 20)
        if code != 200:
            continue
        shas.append(f["sha"])
        try:
            found = [c for c in ps.parse_list(body.decode("utf-8", "replace"), repo["name"]) if c["url"].startswith("http")]
        except (ValueError, RecursionError):  # some other JSON file
            continue
        entries += len(found)
        for c in found:
            with contextlib.suppress(ValueError):  # not an address
                if not refused(c):
                    kept.setdefault((c["url"], c["name"]), c)
    return shas, entries, list(kept.values())


def questions(db, now):
    """Asks GitHub a few of its questions, the longest unasked first: repositories to read."""
    since = (datetime.date.today() - datetime.timedelta(days=180)).isoformat()
    asked = dict(db.execute("select q, at from asked"))
    for q in sorted((q for q in REPOS if now - asked.get(q, 0) > DAY), key=lambda q: asked.get(q, 0))[:4]:
        for page in (1, 2, 3):
            d = gh("search/repositories", q=f"{q} pushed:>{since} archived:false", sort="updated", per_page=100, page=page)
            if d is None:
                break
            for i in d["items"]:
                db.execute("insert into repos(name, branch, licence, pushed) values(?,?,?,?) on conflict(name) do update set branch=excluded.branch, licence=excluded.licence, pushed=excluded.pushed",
                           (i["full_name"], i["default_branch"], (i.get("license") or {}).get("spdx_id") or "", i["pushed_at"]))
            if len(d["items"]) < 100:
                break
        if d is not None:
            db.execute("insert or replace into asked values(?,?)", (q, now))
    for q in sorted((q for q in CODE if now - asked.get(q, 0) > 3 * DAY), key=lambda q: asked.get(q, 0))[:2]:
        if (d := gh("search/code", q=q, per_page=100)) is not None:
            for i in d["items"]:
                db.execute("insert or ignore into repos(name, branch, licence, pushed) values(?,?,?,?)", (i["repository"]["full_name"], "", "", "code"))
            db.execute("insert or replace into asked values(?,?)", (q, now))


def github(db, base, ctx, now):
    """A few questions, then the repositories not read since their last change."""
    with contextlib.suppress(Spent):  # searches have a quota of their own
        questions(db, now)
    db.commit()
    if get(db, "rules") != RULES:  # what was turned away by the rules before may be let in by these: every list is read again
        db.execute("delete from blobs")
        db.execute("update repos set checked=0")
        put(db, "rules", RULES)
    todo = [dict(r) for r in db.execute("select * from repos where checked=0 or (seen<>pushed and checked<?) order by checked>0, fresh desc, lists desc, pushed desc limit 60", (now - DAY,)) if r["name"] not in SEEN_REPOS][:24]
    seen = {sha for (sha,) in db.execute("select sha from blobs")}
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        for r, got in zip(todo, pool.map(lambda r: playlists(r, seen), todo)):
            if got is None:
                continue
            shas, entries, kept = got
            n = collections.Counter(offer(db, base, ctx, c, f"https://github.com/{r['name']}") for c in kept)
            db.executemany("insert or ignore into blobs values(?)", [(sha,) for sha in shas])
            db.execute("update repos set lists=lists+?, entries=entries+?, fresh=fresh+?, checked=?, seen=pushed where name=?", (len(shas), entries, n["new"], round(time.time()), r["name"]))
            db.commit()
            if n["new"]:
                log(f"{r['name']}: {entries} entries, {dict(n)}")
    return len(todo)


# ---------------------------------------------------------------- (3) official sites

ACCOUNT = re.compile(r"youtube\.com/(?:embed/live_stream\?channel=)?(channel/UC[\w-]{22}|UC[\w-]{22}|@[\w.-]{3,}|(?:user|c)/[\w.-]{3,})")


def read_site(site, wanted, accounts=None):
    """({wanted address: page that shows it}, {plain stream address: page}) of an official site, read as a visitor. [accounts]
    receives the YouTube accounts it links to, each with the page."""
    shown = {}

    def reading(url, limit):
        code, final, kind, body = ps.fetch(url, limit)
        body = re.sub(rb":443(?=\\?/)", b"", body)  # the same address, written in full
        text = provenance.plain(body.decode("utf-8", "replace"))
        for a in ADDRESS.findall(text):
            shown.setdefault(a, url)
        for a in ACCOUNT.findall(text) if accounts is not None else ():
            accounts.setdefault("channel/" + a if a.startswith("UC") else a, url)
        return code, final, kind, body
    hits = provenance.search(site, wanted or ["https://none.invalid/-"], reading)
    return {u: page for u, (page, how) in hits.items() if how == "stream"}, shown


def sites(db, base, ctx, now, asked=None):
    """Looks for the candidates on their channels' sites, then reads the sites of channels the catalog lacks. A few at a time;
    [asked]: these sites instead (tools/review.py)."""
    at = dict(db.execute("select site, at from sites"))
    waiting = collections.defaultdict(list)
    for s in db.execute("select * from streams where site<>'' and identity not in ('wrong','other') and (rights='' or how<>'' and proved<?) order by prio", ((datetime.date.today() - datetime.timedelta(days=20)).isoformat(),)):
        waiting[s["site"]].append(s)
    todo = [u for u in waiting if now - at.get(u, 0) > 14 * DAY] if asked is None else asked
    if len(todo) < 40 and asked is None:
        lacking = []
        for m in ctx["channel_meta"].values():
            site = (m.get("website") or "").replace("http://", "https://", 1)
            prio = focus(m, ctx["speaks"].get(m["id"], ""))
            if site and prio is not None and now - at.get(site, 0) > 30 * DAY and not provenance.SHARED.search(site) and not pay(m["name"]) and not base.find(m["id"], m["name"])[0]:
                lacking.append((prio, site))
        todo += [u for _, u in sorted(set(lacking))]
    todo = [u for u in dict.fromkeys(todo) if not provenance.SHARED.search(u)][:240 if len(waiting) > 240 else 40]  # reading costs little, and nothing is played without an origin
    chrome, accounts = next((c for c in provenance.CHROMES if shutil.which(c)), None), collections.defaultdict(dict)

    def one(site):
        try:
            return read_site(site, [s["url"] for s in waiting.get(site, [])], accounts[site])
        except Exception as e:  # one broken site must not stop the others
            log(f"{site}: {type(e).__name__}")
            return {}, {}
    with concurrent.futures.ThreadPoolExecutor(24 if asked is None else 48) as pool:
        found = dict(zip(todo, pool.map(one, todo)))
    db.executemany("insert or ignore into accounts values(?,?,?,?)", [(site, a, page, now) for site, l in accounts.items() for a, page in l.items()])
    silent = [u for u in todo if not found[u][0] and not found[u][1]]
    today, browsed = datetime.date.today().isoformat(), 0
    for site in todo:
        hits, shown, how = *found[site], "stream"
        if site in silent and chrome and browsed < 3 and room()[0] > 1:  # its player says it only in a browser
            browsed += 1
            keys = provenance.requested(site, chrome, 15)
            hits, shown, how = {s["url"]: site for s in waiting.get(site, []) if provenance.key(s["url"]) in keys}, {f"https://{k}": site for k in keys if k.endswith(".m3u8")}, "browser"
        for url, page in hits.items():
            db.execute("update streams set how=?, page=?, proved=?, next=0 where key=?", (how, page, today, cs.url_key(url)))
            s = db.execute("select * from streams where key=?", (cs.url_key(url),)).fetchone()
            db.execute("update streams set rights=? where key=?", (rights(s), s["key"]))
        ids = ctx["tenants"].get(ps.registrable(ps.host_of(site)), [])
        new = 0
        for url, page in list(shown.items())[:6]:
            script = urllib.parse.urlsplit(page).path.endswith(".js")  # players' libraries carry their makers' demonstrations
            who = ids if len(ids) == 1 and not script else [i for i in ids if named(ctx["channel_meta"][i], url)]
            if len(who) == 1 and url not in hits:
                m = ctx["channel_meta"][who[0]]
                entry = {"name": m["name"], "id": m["id"], "url": url, "group": "", "headers": False, "drm": False, "site": site}
                new += offer(db, base, ctx, entry, page, {"how": how, "page": page, "proved": today}) == "new"
        db.execute("insert or replace into sites values(?,?,?)", (site, now, len(hits) + new))
        db.commit()
        if hits or new:
            log(f"{site}: shows {len(hits)} candidate(s), {new} stream(s) of its own")
    return len(todo)


# ---------------------------------------------------------------- (4) two minutes of playback

def room():
    """(streams that may be decoded at once now, why): eight on a quiet Mac, five while other work plays or builds, fewer as it is loaded, none
    under the disk floor, on a battery that has begun to empty, or between the two times of the file state/quiet (a match this Mac watches)."""
    with contextlib.suppress(OSError, ValueError):
        start, end = map(float, (STATE / "quiet").read_text().split())
        if start <= time.time() < end:
            return 0, "quiet hours until " + time.strftime("%H:%M", time.localtime(end))
    parent, commands = {}, {}
    for line in run(["ps", "-axo", "pid=,ppid=,pcpu=,command="]).stdout.splitlines():
        pid, ppid, busy, command = (line.split(None, 3) + [""])[:4]
        parent[int(pid)], commands[int(pid)] = int(ppid), command if "ffmpeg" in command or float(busy.replace(",", ".")) >= 1 else ""  # not an idle Gradle daemon

    def mine(pid):
        while pid > 1:
            if pid == os.getpid():
                return True
            pid = parent.get(pid, 0)
        return False
    others = sum(1 for pid, c in commands.items() if parent[pid] > 1 and OTHERS.search(c) and not mine(pid))
    level = run(["sysctl", "-n", "kern.memorystatus_vm_pressure_level"]).stdout.strip()
    load, free = os.getloadavg()[0], shutil.disk_usage(STATE).free
    battery = charge(run(["pmset", "-g", "batt"]).stdout)
    return readers(others, int(level) if level.isdigit() else 1, load, free, os.cpu_count() or 4, battery), f"{others} other jobs, memory level {level}, load {load:.0f}, {free / 1e9:.0f} GB free, battery {battery} %"


def charge(text):
    """The % left when `pmset -g batt` says this Mac is unplugged, else 100."""
    m = re.search(r"(\d+)%", text) if "Battery Power" in text else None
    return int(m[1]) if m else 100


def readers(others, level, load, free, cpus, battery=100):
    if free < FLOOR or level >= 4 or battery < BATTERY:
        return 0
    if level > 1:
        return 1
    return max(1, min(5 if others else 8, int(cpus + 2 - load)))


def here():
    """The country this line comes out in: elsewhere than Portugal (a VPN, a phone abroad) a check says nothing about it."""
    _, _, _, body = ps.fetch("https://www.cloudflare.com/cdn-cgi/trace")
    m = re.search(rb"^loc=(\w\w)", body, re.M)
    return m.group(1).decode() if m else ""


def passes(r):
    """Two minutes without a stall, with a picture that moves and a sound that is heard."""
    media = r.get("media") or 0
    return r["status"] == "PLAYS" and media >= SECONDS - 5 and max(r.get("silent") or 0, r.get("frozen") or 0, r.get("black") or 0) < media / 2


def later(r, now, valid):
    """When to play it again: sooner after a failure, then less and less often; what works before its week is over."""
    fails = len(r) - len(r.rstrip("0"))
    return now + ([6 * HOUR, DAY, 3 * DAY, 7 * DAY][min(fails, 4) - 1] if fails else 6 * HOUR if len(r) == 1 else 4 * DAY if valid else 3 * DAY)


def turn(s, spare):
    """Who is played first: what was delivered, then new channels before spare sources, the most wanted first. An address that failed comes after
    what nobody opened yet, but for a wanted sport one: 750 dead addresses kept 2 000 new ones waiting on 2026-12-29."""
    fails = len(s["r"]) - len(s["r"].rstrip("0"))
    return not s["valid"], spare, s["prio"] + 2.5 * min(fails, 2), s["r"] != "", s["added"]


def play(db, base, ctx, now):
    """Plays what is due for some minutes: what was delivered, then channels the catalog lacks, then spare sources, the most wanted
    first. Returns how many streams were played."""
    n, why = room()
    if not n:  # before anything is asked to anybody: a pause of hours must not probe the same servers every minute
        log(f"paused: {why}")
        return 0
    if not cs.local_network_ok() or here() != "PT":
        log("not played: this line is down or does not come out in Portugal")
        return 0
    spares = collections.Counter(s[0] for s in db.execute("select into_id from streams where valid=1 and into_id<>''"))
    waiting = [(dict(s), base.find(s["id"], s["name"])[0]) for s in db.execute("select * from streams where rights<>'' and identity not in ('wrong','other') and next<=?", (now,))]
    moved = {*get(db, "moved", []), *get(db, "whole", {}).get("moved", [])}
    waiting.sort(key=lambda w: turn(w[0], w[1] is not None and w[0]["key"] not in moved))
    due, per = [], collections.Counter()
    for s, item in waiting:
        channel = ps.base_id(item["id"] if item else s["id"]).lower()
        if per[channel] >= 2 or not s["valid"] and item and len(item.get("a", [])) + spares[item["id"]] >= 3:
            continue  # it has its three spare sources, or its turn this round
        per[channel] += 1
        due.append(s)
    due = due[:96 if len(waiting) > 480 else 48]
    if not due:
        return 0
    with contextlib.redirect_stderr(io.StringIO()):
        fast = ps.probe_all([s["url"] for s in due], 12)
    if not cs.local_network_ok():
        return 0
    ready = []
    for s in due:
        r = fast[s["url"]]
        if r["status"] == "OK":
            ready.append(s)
        elif r["status"].endswith("429"):  # its server asks to wait: that says nothing of the channel
            db.execute("update streams set next=? where key=?", (now + HOUR, s["key"]))
            db.commit()
        else:
            record(db, s, {"status": cs.cause(r["status"], r.get("detail", ""))}, now)
    end, done = time.monotonic() + (40 if len(waiting) > 480 else 20 if len(waiting) > 48 else 8) * 60, 0  # a long queue: more playing, less looking for more
    while ready and time.monotonic() < end:
        n, why = room()
        if not n:
            log(f"paused: {why}")
            break
        lot, ready = ready[:n], ready[n:]
        with contextlib.redirect_stderr(io.StringIO()):
            results = cs.run_deep([s["url"] for s in lot], SECONDS, n, {s["url"] for s in lot if fast[s["url"]].get("detail", "").startswith("DASH")})

        def eyes(s):
            try:
                return look(s, results[s["url"]], base, ctx)
            except Exception as e:  # recognised another time: what it played is kept
                log(f"{s['name']}: not looked at, {type(e).__name__}: {e}")
                return {}
        with concurrent.futures.ThreadPoolExecutor(n) as pool:
            looks = list(pool.map(eyes, lot))
        for s, seen in zip(lot, looks):
            r = results[s["url"]]
            if r["status"] != cs.LOCAL:
                record(db, s, r, round(time.time()), seen)
                log(f"{s['name']} ({s['id']}): {seen.get('status') or r['status']} {r.get('size', '')} {round(r.get('media') or 0)} s, {r.get('stalls', 0)} stall(s), channel: {seen.get('identity') or s['identity'] or '?'}  [{n} at once]")
                done += 1
    return done


def record(db, s, r, now, seen=None):
    """Files a result. A stream leaves the valid ones after two failures in a row, not one."""
    seen = seen or {}
    status = seen.get("status") or r["status"]
    ok = passes(r) and not seen.get("status")
    history = (s["r"] + ("1" if ok else "0"))[-30:]
    identity = seen.get("identity") or s["identity"]
    valid = int(identity not in ("", "wrong", "other") and (ok or bool(s["valid"]) and not history.endswith("00")))
    played = json.dumps({"at": now, "seconds": round(r["media"]), "status": "PLAYS", "vantage": "home-pt", **{k: r[k] for k in ("size", "kbps", "ttff", "stalls") if r.get(k) is not None}}) if ok else s["played"]
    db.execute("update streams set status=?, r=?, next=?, played=?, identity=?, text=?, into_id=?, valid=?, first_valid=? where key=?",
               (status, history, later(history, now, valid), played, identity, seen.get("text", s["text"]), seen.get("into", s["into_id"]), valid, s["first_valid"] or (now if valid else 0), s["key"]))
    if "media" in r:
        db.execute("insert into checks values(?,?,?,?,?,?,?,?,?)", (s["key"], now, status, r["media"], r.get("stalls"), r.get("stalled"), r.get("size"), r.get("kbps"), r.get("ttff")))
    db.commit()


# ---------------------------------------------------------------- (5) is it the channel it says

def ffmpeg(url, hls, *options, timeout=150):
    """FFmpeg on a stream with the TV's user agent; b"" when it fails."""
    if not ps.public_url(url):
        return b""
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", *(["-extension_picky", "0"] if hls else []), "-user_agent", ps.UA, "-rw_timeout", "15000000", "-i", url, *options]
    try:
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout).stdout
    except subprocess.TimeoutExpired:
        return b""


def read_text(pictures):
    """What is written on each picture (tools/ocr.js: macOS's own text recognition, on this computer); [] elsewhere."""
    if not pictures or sys.platform != "darwin":
        return []
    r = run(["osascript", "-l", "JavaScript", ROOT / "tools/ocr.js", *pictures], 90)
    if r.returncode:
        log(f"no text recognition: {r.stderr.strip()[-200:]}")
    return r.stdout.split("\f")[:len(pictures)] if not r.returncode else []


LOOKALIKE = str.maketrans("АВЕКМНОРСТХУЅІЈавекмнорстхуѕіј", "ABEKMHOPCTXYSIJabekmhopctxysij")  # Cyrillic letters read in a Latin logo


def written(text):
    """The words of a picture (tools/ocr.js), squeezed, each with its place: [((x, y), "fifa")]."""
    out = []
    for line in text.splitlines():
        at, tab, said = line.rpartition("\t")
        x, y = (at.split() + ["0", "0"])[:2]
        out.append(((int(x), int(y)), squeeze(said.translate(LOOKALIKE))))
    return out


def near(name, text):
    """[name] is in [text], a letter misread out of seven at most ("motorjtro" is Motoretrò); never a digit for another."""
    if name in text:
        return True
    n = len(name)
    return n >= 7 and any(difflib.SequenceMatcher(None, name, w).ratio() >= 0.85 and re.sub(r"\D", "", w) == re.sub(r"\D", "", name)
                          for size in (n - 1, n, n + 1) for w in (text[i:i + size] for i in range(len(text) - size + 1)))


def envelope(pcm, step=800):
    """How loud, ten times a second, 8 kHz mono sound is."""
    s = array.array("h", pcm[:len(pcm) // 2 * 2])
    return [math.log1p(sum(map(abs, s[i:i + step])) / step) for i in range(0, len(s) - step + 1, step)]


def likeness(a, b, shift=600, least=300):
    """Best correlation (-1 to 1) of two loudness curves over shifts of up to a minute: two CDNs are seconds apart. Different
    programmes stay under 0.4 over thirty seconds, the same one is above 0.8."""
    a, b = ([y - x for x, y in zip(e, e[1:])] for e in (a, b))
    best = 0.0
    for lag in range(-shift, shift + 1):
        x, y = (a[lag:], b) if lag >= 0 else (a, b[-lag:])
        n = min(len(x), len(y))
        if n < least:
            continue
        x, y = x[:n], y[:n]
        mx, my = sum(x) / n, sum(y) / n
        sxy, sxx, syy = sum(p * q for p, q in zip(x, y)) - n * mx * my, sum(p * p for p in x) - n * mx * mx, sum(q * q for q in y) - n * my * my
        if sxx > 0 and syy > 0:
            best = max(best, sxy / math.sqrt(sxx * syy))
    return best


def same_sound(one, two):
    """Whether the two addresses play the same programme now; None when one of them gives no sound to compare."""
    def listen(url):
        video, audio, hls = cs.variant(url)
        return envelope(ffmpeg(audio or video, hls, "-map", "0:a:0", "-t", "75", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"))
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        a, b = pool.map(listen, (one, two))
    return likeness(a, b) > 0.6 if min(len(a), len(b)) > 300 else None


def on_picture(cid, name, texts, ctx):
    """The channel's name stays on the screen: read on two pictures taken ten seconds apart or more; one of three or four letters
    (POP, FIFA+) has to be a word of its own at the same place of three pictures. A name that is part of another channel's
    (Euronews, of Euronews Portuguese) does not tell which one it is."""
    pages = [written(t) for t in texts]
    joined = ["".join(w for _, w in page) for page in pages]
    names = {n.removesuffix("tv") if len(n) >= 9 else n for n in ctx["written"].get(cid) or {squeeze(name)}}

    def stays(n):
        if len(n) >= 5:
            return sum(near(n, t) for t in joined) >= 2
        places = [[at for at, w in page if w == n] for page in pages]
        return len(n) >= 3 and any(sum(any(abs(x - a) < 4 and abs(y - b) < 4 for a, b in page) for page in places) >= 3 for page in places for x, y in page)
    return any(not any(n != other and n in other for i, ws in ctx["written"].items() if i != cid for other in ws) for n in names if stays(n))


def shelf(cid, name):
    return LOGOS / (squeeze(name) or squeeze(cid) or "x")


def known_logo(cid, name, found, skip=""):
    """How much this logo is the one of a stream already recognised as that channel."""
    if found is None:
        return 0.0
    return max((logos.alike(found, logos.load(f)) for f in shelf(cid, name).glob("*.npz") if f.stem != skip), default=0.0)


def look(s, r, base, ctx):
    """What the pictures and the sound of a stream that played tell: {status: CARD} for a notice instead of the channel, else
    the way it was recognised (identity) and the catalog's channel it is a spare source of (into)."""
    if not passes(r):
        return {}
    FRAMES.mkdir(parents=True, exist_ok=True)
    for _ in range(2):  # jmp2.uk may take nine seconds to say where a channel is: once more
        video, _, hls = cs.variant(s["url"])
        ffmpeg(video, hls, "-an", "-vf", "fps=1/10,scale='min(1280,iw)':-2", "-frames:v", "4", "-q:v", "4", "-y", f"{FRAMES}/{s['key']}_%d.jpg", timeout=100)
        if pictures := sorted(FRAMES.glob(f"{s['key']}_*.jpg")):
            break
    texts = read_text(pictures)
    texts, plain = texts, [re.sub(r"(?m)^\d+ \d+\t", "", t) for t in texts]
    text = " | ".join(" ".join(t.split())[:120] for t in plain)
    if sum(bool(CARD.search(t)) for t in plain) >= 2 or len(plain) > 2 and all(WAITING.search(" ".join(t.split())) for t in plain):
        return {"status": "CARD", "text": text}
    logo = logos.logo(pictures)

    def learn():
        if logo is not None:
            logos.save(shelf(s["id"], s["name"]) / f"{s['key']}.npz", logo)
    if s["identity"]:
        learn()
        for p in pictures[1:]:
            p.unlink()
        return {"text": text}
    meta = ctx["channel_meta"].get(ps.base_id(s["id"]), {"name": s["name"]})
    item, same_feed = base.find(s["id"], s["name"])
    how = "picture" if on_picture(ps.base_id(s["id"]), s["name"], texts, ctx) else ""
    if not how and known_logo(s["id"], s["name"], logo, s["key"]) >= logos.SAME:
        how = "logo"
    if item and (not how or not same_feed) and not ps.is_youtube(item["u"]):
        same = same_sound(s["url"], item["u"])
        how = "sound" if same else how if same_feed else "other" if same is False else ""  # another feed only counts when it plays the same thing
    if not how and (s["how"] in ("stream", "browser") or s.get("rights") in ("broadcaster's own domain", "own domain")) and not item and (len(ctx["tenants"].get(ps.registrable(ps.host_of(s["site"])), [])) == 1 or named(meta, s["url"])):
        how = "page" if s["how"] else "domain"  # the channel's own page plays this very stream, or its own server has no other channel
    near = [i for i in base.near(s["name"]) if not ps.is_youtube(i["u"])] if how and not item else []
    twin = next((i for i in near if same_sound(s["url"], i["u"])), None)
    if near and not twin:
        return {"identity": "", "text": text}  # Golazo Network, CBS Sports Golazo Network: one platform starts each viewer elsewhere, so the ear cannot say no; somebody looks
    if how:
        if how != "other":
            learn()
        for p in pictures[1:]:
            p.unlink()
    return {"identity": how, "into": (item or twin or {}).get("id", "") if how not in ("", "other") else "", "text": text}  # a twin's id is not its own: chosen() leaves it out


# ---------------------------------------------------------------- (6) delivery

def chosen(db, base):
    """The valid streams to deliver, the best first: a new channel and its three spare ones, or what an old one lacks of three."""
    out, count, rows = [], collections.Counter(), []
    for s in map(dict, db.execute("select * from streams where valid=1")):
        item, same_feed = base.find(s["id"], s["name"])
        if s["into_id"] and ps.identity(s["id"]) != ps.identity(s["into_id"]):
            continue  # a simulcast or a shared logo is no proof of the same feed
        if not s["into_id"] and item and sources.address(s["url"]) not in base.known:  # the catalog gained this channel since
            if not same_feed:
                continue  # another feed of a channel it has: neither new nor spare
            s["into_id"] = item["id"]
        if rights(s):
            rows.append(s)
    ours, taken = {s["url"] for s in rows}, collections.defaultdict(set)
    height = lambda s: int((json.loads(s["played"]).get("size") or "0x0").split("x")[1])  # noqa: E731
    for s in sorted(rows, key=lambda s: (s["prio"], ps.identity(s["into_id"] or s["id"]), -int(ps.reliability(s) * 4), -min(height(s), 1080), s["added"])):
        if not s["into_id"]:
            for x in out:
                if x["into_id"] or x["lang"] != s["lang"] or not (s["id"].endswith(".fast") or x["id"].endswith(".fast")):
                    continue
                if alike(squeeze(x["name"]), squeeze(s["name"])):
                    s["id"] = x["id"]
                    break
        k = ps.identity(s["into_id"] or s["id"])
        item = base.identity.get(k) if s["into_id"] else None
        has = [u for u in [item["u"], *item.get("a", [])] if u not in ours] if item else []
        if folder(s["url"]) in taken[k] | set(map(folder, has)):
            continue  # the same stream under another spelling
        if count[k] < 4 - max(len(has), bool(item)):
            count[k] += 1
            taken[k].add(folder(s["url"]))
            out.append(s)
    return out


def entry(s):
    c = candidate(s)
    return {k: v for k, v in {**{k: c[k] for k in ("name", "id", "group", "lang", "url", "site", "logo", "upstream", "geo")}, "id": s["into_id"] or s["id"],
                              "proof": {**c["proof"], "id": s["into_id"] or s["id"]} if "proof" in c else None, "recognised": s["identity"], "played": json.loads(s["played"])}.items() if v}


def merge(catalog, entries):
    """Adds validated streams to a catalog: a spare source (three at most) to a channel it has, else a new channel. Nothing it
    holds is removed, moved or replaced. Returns (channels added, spare sources added)."""
    base, rows, new, spare = Base(catalog), {(r["cat"], r["row"]): r for r in catalog["rows"]}, 0, 0
    for e in entries:
        item = base.identity.get(ps.identity(e["id"]))
        if sources.address(e["url"]) in base.known:
            continue
        if item:
            if len(item.get("a", [])) >= 3 or ps.is_youtube(e["url"]):
                continue
            item.setdefault("a", []).append(e["url"])
            spare += 1
        else:
            c = {**e, "logo": e.get("logo", ""), "source": "Harvested", "cats": [e["group"]], "probe": {"quality": (e["played"].get("size") or "").rpartition("x")[2] + "p"}}
            item, where = ps.item_of(c), ps.row_of(c)
            if where not in rows:
                rows[where] = {"cat": where[0], "row": where[1], "items": []}
                catalog["rows"].append(rows[where])
            rows[where]["items"].append(item)
            base.identity[ps.identity(e["id"])] = item
            new += 1
        base.known.add(sources.address(e["url"]))
    return new, spare


def figures(db, base):
    one = lambda q, *a: db.execute(q, a).fetchone()[0]  # noqa: E731
    valid = chosen(db, base)
    status = collections.Counter(dict(db.execute("select status, count(*) from streams where rights<>'' and valid=0 and r<>'' group by status")))
    return {"at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "catalog": len(base.items),
            "repos": one("select count(*) from repos where checked>0"), "repos_known": one("select count(*) from repos"), "lists": one("select coalesce(sum(lists),0) from repos"),
            "entries": one("select coalesce(sum(entries),0) from repos"), "sites": one("select count(*) from sites"), "candidates": one("select count(*) from streams"),
            "authorised": one("select count(*) from streams where rights<>''"), "opened": one("select count(*) from streams where r<>''"), "played": one("select count(distinct key) from checks where seconds>=?", SECONDS - 5),
            "minutes": round(one("select coalesce(sum(seconds),0) from checks") / 60), "new_channels": sorted({s["name"] for s in valid if not s["into_id"]}),
            "spares": sum(bool(s["into_id"]) for s in valid) + sum(n - 1 for n in collections.Counter(ps.identity(s["id"]) for s in valid if not s["into_id"]).values()),
            "to_look_at": one("select count(*) from streams where valid=0 and identity='' and played<>'' and r like '%1'"), "failing": dict(status.most_common(12)), "delivered": len(json.loads(MANIFEST.read_text("utf-8"))) if MANIFEST.is_file() else 0}


def complete():
    """Adds the manifest to this branch's catalog, then runs the tests; the catalog is put back when one fails. In new processes: main
    may just have changed the tools."""
    steps = [["-m", "unittest", "discover", "-s", "tools/tests", "-p", "test_*.py"]]
    if "def row_of(" in (ROOT / "tools/probe_streams.py").read_text("utf-8"):
        steps = [["tools/harvest.py", "merge", *ASSETS[:1] * 2], ["tools/registry.py", "--catalog", ASSETS[0], "--out", ASSETS[1]], *steps]
    for step in steps:
        r = run([sys.executable, *step], 900)
        if r.returncode:
            git("checkout", "--", *ASSETS)
            raise RuntimeError(f"{' '.join(step[:2])}: {r.stderr.strip()[-300:]}")


def deliver(db, base, ctx, now):
    """Writes the manifest when the choice changed or its dates grow old, runs the tests, commits that one file and pushes this branch."""
    want = [entry(s) for s in chosen(db, base)]
    have = json.loads(MANIFEST.read_text("utf-8")) if MANIFEST.is_file() else []
    old = min((e["played"]["at"] for e in have), default=now)
    if {(e["id"], e["url"], e["group"]) for e in want} == {(e["id"], e["url"], e["group"]) for e in have} and now - old < 6 * DAY or now - get(db, "delivered") < 2 * HOUR and have:
        return
    before = MANIFEST.read_text("utf-8") if MANIFEST.is_file() else None
    MANIFEST.write_text(json.dumps(want, ensure_ascii=False, indent=1) + "\n", "utf-8")
    try:
        complete()
    except Exception:
        MANIFEST.write_text(before, "utf-8") if before is not None else MANIFEST.unlink()
        raise
    f = figures(db, base)
    git("add", "--", MANIFEST, *ASSETS)
    git("commit", "-q", "-m", f"Validated sources: {len(f['new_channels'])} new channels, {f['spares']} spare sources\n\nEach one played two minutes from the home line, picture, sound and channel checked (tools/harvest.py).", "--", MANIFEST, *ASSETS)
    put(db, "delivered", now)
    push()
    log(f"delivered: {len(f['new_channels'])} new channels, {f['spares']} spare sources")


def push():
    """Pushes this branch as it is; when somebody else pushed to it, puts this work on top of theirs. Never forced."""
    branch = git("branch", "--show-current")
    git("fetch", "-q", "origin", branch)
    if run(["git", "merge-base", "--is-ancestor", "FETCH_HEAD", "HEAD"]).returncode:
        if git("status", "--porcelain", "--untracked-files=no") or run(["git", "rebase", "-q", "FETCH_HEAD"]).returncode:
            run(["git", "rebase", "--abort"])
            raise RuntimeError(f"origin/{branch} has other commits that do not combine with these: a person looks")
    git("push", "-q", "origin", f"HEAD:refs/heads/{branch}")


def prepare(db, base, ctx, now):
    """When main moved: takes it into this branch, completes its catalog, tests, and points the pull request at it. A conflict stops there;
    main is never written."""
    git("fetch", "-q", "origin")
    head = git("rev-parse", "-q", "--verify", f"origin/{NEXT}", check=False)
    if not head or head == get(db, "prepared", "") or git("status", "--porcelain", "--untracked-files=no"):
        return
    put(db, "prepared", head)
    if run(["git", "merge", "--no-edit", "-q", head]).returncode:
        files = git("diff", "--name-only", "--diff-filter=U", check=False).split()
        if not files or set(files) - set(ASSETS):
            run(["git", "merge", "--abort"])
            put(db, "conflict", files or ["?"])
            log(f"{NEXT} does not combine by itself: {files}")
            return
        git("checkout", "--theirs", "--", *files)  # its catalog as it is; complete() adds this branch's streams to it again
        git("add", "--", *files)
        git("commit", "-q", "--no-edit")
    try:
        complete()
    except RuntimeError as e:
        put(db, "conflict", [str(e)[:200]])
        raise
    if git("status", "--porcelain", "--untracked-files=no"):
        git("commit", "-q", "-m", "Validated sources in the catalog of main", "--", *ASSETS)
    push()
    run(["gh", "pr", "edit", "--base", NEXT])
    put(db, "conflict", [])
    log(f"{NEXT} taken into this branch, catalog completed: ready for its owner to merge")
    os.execv(sys.executable, [sys.executable, *sys.argv])  # goes on with the tools it brought; the lock is taken again


# ---------------------------------------------------------------- figures

def report(db, base, ctx, now):
    """state/BILAN.md and bilan.json each round; the pull request and a notification every six hours, when something changed."""
    f = figures(db, base)
    conflict = get(db, "conflict", [])
    n, why = room()
    org = get(db, "whole", None) or {"read": 0, "verdicts": {}, "changes": {}}
    lined = get(db, "lineup", None) or {"read": 0, "channels": 0, "verdicts": {}, "said": {}, "fresh": [], "moved": []}
    (STATE / "bilan.json").write_text(json.dumps(f, ensure_ascii=False, indent=1))
    look_at = db.execute("select key, name, id, url from streams where valid=0 and identity='' and played<>'' and r like '%1' order by prio, name").fetchall()
    (STATE / "BILAN.md").write_text(f"""# Bilan de la recherche de chaînes, {f['at']}

| Mesure | Nombre |
|---|---:|
| Dépôts GitHub examinés (sur {f['repos_known']} repérés) | {f['repos']} |
| Listes lues / entrées lues | {f['lists']} / {f['entries']} |
| Sites officiels lus | {f['sites']} |
| Adresses candidates (pas encore des chaînes) | {f['candidates']} |
| dont origine vérifiée | {f['authorised']} |
| Flux ouverts | {f['opened']} |
| Flux lus 120 s ({f['minutes']} min de lecture) | {f['played']} |
| **Chaînes fonctionnelles apportées** (la LAB en compte {f['catalog']}, dont celles déjà livrées d'ici) | **{len(f['new_channels'])}** |
| **Sources de secours ajoutées** | **{f['spares']}** |
| Lus sans défaut, chaîne à reconnaître | {f['to_look_at']} |
| Livrés dans la PR | {f['delivered']} |

Nouvelles chaînes : {', '.join(f['new_channels']) or 'aucune pour le moment'}.

Échecs (réessayés après 6 h, puis 1, 3 et 7 jours) : {', '.join(f'{k} {v}' for k, v in f['failing'].items()) or 'aucun'}.

Branche de la PR : {'conflit dans ' + ', '.join(conflict) if conflict else 'à jour de ' + NEXT}.

Lecteurs possibles maintenant : {n} ({why}).

## Plateformes gratuites, relues deux fois par jour

{lined['read']} entrées, {lined['channels']} chaînes distinctes. Ce qu'en a fait la recherche : {', '.join(f'{k} {v}' for k, v in lined['verdicts'].items())}.
Ce qui dit leur sujet : {', '.join(f'{k} {v}' for k, v in lined['said'].items())}.
Arrivées depuis la lecture précédente : {', '.join(lined['fresh']) or 'aucune'}.
Adresses changées : {', '.join(lined['moved']) or 'aucune'}.

## Dépôt iptv-org entier, relu toutes les six heures

{org['read']} flux lus. Ce qu'en a fait la recherche : {', '.join(f'{k} {v}' for k, v in org['verdicts'].items())}.
Depuis la lecture précédente : {', '.join(f'{v} {k}' for k, v in org['changes'].items())} (historique : table `changes` de harvest.db).

## Chaînes à reconnaître (`python3 tools/harvest.py seen CLÉ ok|wrong`, images dans `{FRAMES}`)

""" + "\n".join(f"- `{s['key']}` {s['name']} ({s['id']}) {s['url'][:90]}" for s in look_at) + "\n", "utf-8")
    told = get(db, "told", {})
    if now - told.get("at", 0) < 6 * HOUR or {k: v for k, v in f.items() if k != "at"} == {k: v for k, v in told.get("f", {}).items() if k != "at"}:
        return
    section = f"""<!-- harvest:start -->
## Validated from the home line in Portugal ({f['at']}, written by `tools/harvest.py`)

| | |
|---|---:|
| GitHub repositories examined / playlist entries read | {f['repos']} / {f['entries']} |
| Official sites read | {f['sites']} |
| Candidate addresses, of which origin shown | {f['candidates']}, {f['authorised']} |
| Streams played for two minutes | {f['played']} |
| Free platforms' line-ups: entries read, distinct channels | {lined['read']}, {lined['channels']} |
| **Working channels brought** (the lab's catalog has {f['catalog']}, those delivered from here included) | **{len(f['new_channels'])}** |
| **Spare sources added** | **{f['spares']}** |
| Played well, channel still to be recognised (not delivered) | {f['to_look_at']} |

{', '.join(f['new_channels'])}

Only `tools/harvested_sources.json` feeds the catalog; an address found is never counted as a channel. Codecs are checked against the TV's decoders; playback in the app's own Media3 player is not part of this check.
<!-- harvest:end -->"""
    body = run(["gh", "pr", "view", "--json", "body", "-q", ".body"]).stdout.strip()
    if body:
        body = re.sub(r"<!-- harvest:start -->.*?<!-- harvest:end -->\n*", "", body, flags=re.S)
        run(["gh", "pr", "edit", "--body-file", "-"], stdin=section + "\n\n" + body)
    if sys.platform == "darwin":
        text = f"{len(f['new_channels'])} nouvelles chaînes, {f['spares']} secours, {f['played']} flux lus, {f['repos']} dépôts"
        run(["osascript", "-e", f'display notification "{text}" with title "IPTV4FREE, recherche de chaînes"'])
    put(db, "told", {"at": now, "f": f})


def tidy(db, base, ctx, now):
    """Names and kinds filed before clean() and kind() knew better: "700 FIFA+" is FIFA+, looked for and played again; Horror TV is no sport."""
    n = 0
    for s in map(dict, db.execute("select * from streams where id like '%.fast' and identity in ('', 'other')").fetchall()):
        name = clean(s["name"])
        if name == s["name"] or len(squeeze(name)) < 3:
            continue
        cid, _ = whose(name, s["url"], ctx)
        db.execute("update streams set name=?, id=?, identity='', next=0 where key=?", (name, cid, s["key"]))
        n += 1
    for s in db.execute("select key, name, grp from streams where id like '%.fast' and grp='Sports' and identity<>'seen' and how<>'line-up'").fetchall():
        if (g := kind(s["name"], "")) != "Sports":
            db.execute("update streams set grp=? where key=?", (g, s["key"]))
    db.commit()
    if n:
        log(f"{n} names without their number")


def whose(name, url, ctx):
    """(tvg-id, name) of a platform stream by its name: the only channel iptv-org has of that name, else the platform's own."""
    cid = resolve({"name": name, "id": "", "url": url}, ctx)
    meta = ctx["channel_meta"].get(ps.base_id(cid))
    return (cid, meta["name"]) if meta else (ps.plain_name(name) + ".fast", name)


# ---------------------------------------------------------------- the job

def one_round(db):
    base, busy = Base(baseline()), 0
    now = round(time.time())
    refresh = now - get(db, "context") > 6 * HOUR
    ctx = context(refresh, get(db, "events", {}))
    if refresh:
        put(db, "context", now)
    for step in (tidy, guides, platforms, lists, whole, github, sites, play, deliver, prepare, report):
        put(db, "step", [step.__name__, round(time.time())])
        try:
            busy += step(db, base, ctx, round(time.time())) or 0
        except Exception as e:  # logged, and the next step still runs
            db.rollback()
            log(f"{step.__name__} failed: {type(e).__name__}: {str(e)[:300]} ({traceback.extract_tb(e.__traceback__)[-1].lineno})")
    return busy


def work(rounds):
    STATE.mkdir(parents=True, exist_ok=True)
    lock = open(STATE / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # the system releases it whatever happens to the process
    except OSError:
        print("already running")
        return 0
    os.nice(10)
    log(f"started, process {os.getpid()}")
    db, n = database(), 0
    while True:
        busy = one_round(db)
        n += 1
        for f in sorted((STATE / "logs").glob("harvest-*.log"))[:-14]:
            f.unlink()
        if rounds and n >= rounds:
            return 0
        time.sleep(20 if busy else 600)


def job(what):
    plist = Path.home() / f"Library/LaunchAgents/{LABEL}.plist"
    target = f"gui/{os.getuid()}"
    if what == "status":
        r = run(["launchctl", "print", f"{target}/{LABEL}"])
        print("\n".join(l.strip() for l in r.stdout.splitlines() if re.search(r"^\s*(state|pid|runs|last exit code) =", l)) or "not installed")
        print((STATE / "BILAN.md").read_text("utf-8") if (STATE / "BILAN.md").is_file() else "no figures yet")
        return 0
    run(["launchctl", "bootout", f"{target}/{LABEL}"])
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
    r = run(["launchctl", "bootstrap", target, plist])
    print(r.stderr.strip() or f"installed: starts at login, restarts after a crash. Figures: {STATE / 'BILAN.md'}")
    return r.returncode


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="what", required=True)
    for name in ("install", "remove", "status"):
        sub.add_parser(name)
    sub.add_parser("run").add_argument("--rounds", type=int, default=0, help="stop after that many (default: never)")
    p = sub.add_parser("seen")
    p.add_argument("key")
    p.add_argument("verdict", choices=("ok", "wrong"))
    p.add_argument("note", nargs="?", default="", help="ok: the name on the screen when it is another one; wrong: what the pictures show")
    p.add_argument("--group", default="", help="ok: what it shows, in iptv-org's words (Sports, Kids, Movies, Series, Documentary, Music, News, General)")
    p = sub.add_parser("merge")
    p.add_argument("catalog", type=Path)
    p.add_argument("out", type=Path)
    a = ap.parse_args(argv)
    if a.what in ("install", "remove", "status"):
        return job(a.what)
    if a.what == "run":
        return work(a.rounds)
    if a.what == "merge":
        catalog = json.loads(a.catalog.read_text("utf-8"))
        new, spare = merge(catalog, GATE.entries(False))
        a.out.write_text(json.dumps(catalog, ensure_ascii=False, separators=(",", ":")) + "\n", "utf-8")
        print(f"{new} channels and {spare} spare sources added -> {a.out}")
        return 0
    print(seen(database(), Base(baseline()), context(False), a.key, a.verdict == "ok", a.note, a.group))
    return 0


def seen(db, base, ctx, key, ok, note="", group=""):
    """Files what somebody saw on a stream's pictures. A channel the catalog has, maybe in another language, is played again next to
    the catalog's own source: the eye tells the channel, not its version."""
    s = db.execute("select * from streams where key=?", (key,)).fetchone()
    if not s:
        sys.exit("no such stream")
    if not ok:
        db.execute("update streams set identity='wrong', text=?, valid=0, into_id='', first_valid=0 where key=?", (note, key))
        db.commit()
        return f"{s['name']} ({s['id']}): wrong"
    cid, name = whose(note, s["url"], ctx) if note and (platform(s["url"]) or s["how"] == "line-up") else (s["id"], note or s["name"])
    item = base.find(cid, name)[0] or next((i for i in base.near(name) if not ps.is_youtube(i["u"]) and same_sound(s["url"], i["u"])), None)
    again = item is not None
    lang = s["lang"] if ps.base_id(cid) == ps.base_id(s["id"]) else tongue(cid, ps.country(cid), s["url"], ctx)  # Cartoon TV of a platform does not speak as Angola's
    db.execute("update streams set name=?, id=?, grp=?, lang=?, identity=?, valid=?, into_id=?, first_valid=?, next=case when ? then 0 else next end where key=?",
               (name, cid, group or s["grp"], lang, "" if again else "seen", int(not again and s["r"].endswith("1")), "", 0 if again else round(time.time()), again, key))
    db.commit()
    pictures = sorted(FRAMES.glob(f"{key}_*.jpg"))
    if (found := logos.logo(pictures)) is not None:
        logos.save(shelf(cid, name) / f"{key}.npz", found)
    return f"{name} ({cid}): {'played again next to the source the catalog has' if again else 'ok'}"


if __name__ == "__main__":
    sys.exit(main())
