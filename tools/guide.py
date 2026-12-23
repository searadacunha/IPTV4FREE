#!/usr/bin/env python3
"""The TV guide of the catalog's channels in one small file, which the TV downloads (hub/.../Guide.kt).

    python3 tools/guide.py [--catalog hub/src/main/assets/catalog.json] [--out tools/.cache/guide.txt.gz]

The public guides that cover them weigh 80 MB: too much for a TV. Here each channel takes its programmes from the guide of
its own platform by the platform's own id (Pluto TV, Samsung TV Plus, Plex, Rakuten TV), else from its country's guide the way the app
does it: its tvg-id, a display name equal to its name, a loose name only one guide channel has. A channel nothing names for
sure stays without a guide: a wrong programme is worse than none. The next 30 hours are kept: hours, titles and kinds only,
since this file is published and the summaries are their authors' texts (the app reads those of France and Portugal at
their source). Format: the app's own copy of a guide (Guide.writeCache): "C<tab>id<tab>names" and
"P<tab>id<tab>start<tab>stop<tab>title<tab>category<tab>", times in ms. A channel is named by its tvg-id, or by
"k:" and its address's key (check_streams.url_key). Standard library only; a guide that does not answer is left out.
"""
import argparse
import collections
import concurrent.futures
import datetime
import gzip
import json
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_streams as cs  # noqa: E402
import probe_streams as ps  # noqa: E402

SHARE = "https://epgshare01.online/epgshare01/epg_ripper_"
PLATFORMS = {"pluto": "https://i.mjh.nz/PlutoTV/all.xml.gz", "samsung": "https://i.mjh.nz/SamsungTVPlus/all.xml.gz", "plex": "https://i.mjh.nz/Plex/all.xml.gz"}
COUNTRIES = {"pt": ["PT1"], "br": ["BR1", "BR2"], "es": ["ES1"], "de": ["DE1"], "it": ["IT1"], "uk": ["UK1"], "us": ["US2", "US_SPORTS1"], "be": ["BE2"], "nl": ["NL1"],
             "ca": ["CA2"], "ch": ["CH1"], "mx": ["MX1"], "ar": ["AR1"], "cl": ["CL1"], "co": ["CO1"], "pe": ["PE1"], "tr": ["TR1"], "at": ["AT1"], "se": ["SE1"], "ro": ["RO1"]}
RAKUTEN = ps.RAKUTEN_API + "live_channels"  # its site's own API: JSON, not XMLTV
GUIDES = {**PLATFORMS, "rakuten": RAKUTEN, "fr": "https://xmltvfr.fr/xmltv/xmltv.xml.gz", **{f"{cc}-{n}": f"{SHARE}{f}.xml.gz" for cc, l in COUNTRIES.items() for n, f in enumerate(l)}}
LINKS = (("pluto", re.compile(r"/plu-([0-9a-f]{24})")), ("samsung", re.compile(r"/(?:stvp|sam)-(\w+)")), ("plex", re.compile(r"plex\.tv/library/parts/([0-9a-f-]+)\.m3u8")),
         ("rakuten", re.compile(r"rakuten\.tv/pt/live_channels/([\w-]+)#")))
ALIASES = {"tfx.fr": "nt1.fr", "rmcstory.fr": "numero23.fr", "lequipe.fr": "lequipe21.fr", "lcp.fr": "lachaineparlementaire.fr"}  # the TNT guide's old ids (Guide.ALIASES)
PAST, AHEAD = 2 * 3600, 30 * 3600
MAX_XML = 1 << 30


def fold(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if not unicodedata.combining(c))


def loose(name):
    """Same as matchKey() in Guide.kt."""
    return "".join(c for c in re.sub(r"\b(hd|sd|fhd|uhd|4k)\b", "", re.sub(r"\(.*?\)|\[.*?\]", "", fold(name))) if c.isalnum() or c == "+")


def key(tvg_id):
    """Same as channelKey() in Reliability.kt: "RTP.2.HD.pt" is "rtp2.pt"."""
    i = fold(tvg_id.partition("@")[0].strip())
    cc = i.rpartition(".")[2]
    return re.sub(r"\.(u?hd|fhd|sd|4k)$", "", i[:-3]).replace(".", "") + "." + cc if len(cc) == 2 and len(i) > 3 else i


def when(s):
    """XMLTV time to epoch seconds; 0 when unreadable."""
    try:
        s = s.strip()
        return int(datetime.datetime.strptime(s if len(s) > 14 else s + " +0000", "%Y%m%d%H%M%S %z").timestamp())
    except ValueError:
        return 0


def read(stream, now):
    """(names by channel id, programmes by channel id) of an XMLTV file, the next hours only."""
    names, progs, size = {}, collections.defaultdict(list), 0
    parser = ET.XMLPullParser(("end",))
    while data := stream.read(1 << 20):
        size += len(data)
        if size > MAX_XML:
            raise ValueError("guide too large")
        parser.feed(data)
        for _, e in parser.read_events():
            if e.tag == "channel":
                names[e.get("id", "")] = [d.text.strip() for d in e.findall("display-name") if d.text]
            elif e.tag == "programme":
                a, b = when(e.get("start", "")), when(e.get("stop", ""))
                title = (e.findtext("title") or "").strip()
                if title and a < now + AHEAD and b > now - PAST and b > a > 0:
                    progs[e.get("channel", "")].append((a, b, title, (e.findtext("category") or "").strip()))
            else:
                continue
            e.clear()
    return names, progs


def rakuten(pages):
    """Same as read(), from the pages of Rakuten TV's API."""
    at = lambda s: int(datetime.datetime.fromisoformat(s).timestamp())  # noqa: E731
    return {}, {c["id"]: [(at(p["starts_at"]), at(p["ends_at"]), p["title"].strip(), "") for p in c.get("live_programs") or [] if (p.get("title") or "").strip()]
                for page in pages for c in page["data"]}


def rakuten_pages(now):
    iso = lambda t: datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:00:00.000Z")  # noqa: E731  (whole hours only, or HTTP 400)
    page, total = 1, 1
    while page <= total <= 20:
        q = {**ps.RAKUTEN_VIEW, "page": page, "per_page": 50, "epg_duration_minutes": AHEAD // 60, "epg_starts_at": iso(now - PAST), "epg_ends_at": iso(now + AHEAD)}
        with ps.OPENER.open(urllib.request.Request(RAKUTEN + "?" + urllib.parse.urlencode(q), headers={"User-Agent": ps.UA, "Accept": "application/json"}), timeout=60) as r:
            d = json.loads(r.read())
        yield d
        page, total = page + 1, d["meta"]["pagination"]["total_pages"]


def download(item):
    name, url, now = item
    try:
        if url == RAKUTEN:
            return name, rakuten(rakuten_pages(now))
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "IPTV4FREE guide"}), timeout=60) as r, gzip.open(r) as g:
            return name, read(g, now)
    except Exception as e:  # one guide that does not answer never empties the others
        print(f"  guide {name}: {type(e).__name__} {str(e)[:80]}", file=sys.stderr)
        return name, ({}, {})


class Index:
    """The channels of a country's guides that have programmes, by normalised id, display name and loose name; a name two channels share names none."""

    def __init__(self, guides):
        self.progs, self.ids, self.names, self.loose = {}, {}, {}, {}
        for names, progs in guides:
            for i, l in progs.items():
                if i in self.progs:
                    continue
                self.progs[i] = l
                self.ids.setdefault(key(i), i)
                for n in names.get(i, []):
                    self._put(self.names, n.strip().lower(), i)
                    self._put(self.loose, loose(n), i)

    @staticmethod
    def _put(d, k, i):
        if k:
            d[k] = i if d.get(k, i) == i else ""

    def find(self, tvg_id, name):
        k = key(tvg_id)
        i = self.ids.get(ALIASES.get(k, k)) or self.names.get(name.strip().lower()) or self.loose.get(loose(name))
        return self.progs.get(i, []) if i else []


def programmes(c, guides, countries):
    """The programmes of a catalog channel, [] when no guide names it for sure."""
    for url in [c["u"], *c.get("a", [])]:
        for platform, link in LINKS:
            if (m := link.search(url)) and guides[platform][1].get(m.group(1)):
                return guides[platform][1][m.group(1)]
    cc = c.get("c", "")
    return countries[cc].find(c.get("id", ""), c["n"]) if cc in countries else []


def clean(s, n):
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def build(catalog, guides):
    """The file's lines, and how many channels of each row have a guide."""
    countries = {cc: Index([guides[f"{cc}-{n}"] for n in range(len(l))]) for cc, l in COUNTRIES.items()}
    countries["fr"] = Index([guides["fr"]])  # France's guide also has the Belgian and Swiss channels in French
    for cc in ("be", "ch"):
        countries[cc] = Index([guides["fr"], *(guides[f"{cc}-{n}"] for n in range(len(COUNTRIES[cc])))])
    lines, seen, count = [], set(), {}
    for row in catalog["rows"]:
        for c in row["items"]:
            got = programmes(c, guides, countries)
            total, n = count.get((row["cat"], row["row"]), (0, 0))
            count[(row["cat"], row["row"])] = (total + 1, n + bool(got))
            i = c.get("id") or "k:" + cs.url_key(c["u"])
            if not got or i.lower() in seen:
                continue
            seen.add(i.lower())
            lines.append(f"C\t{i}\t{clean(c['n'], 80)}")
            for a, b, title, cat in sorted(set(got)):
                lines.append(f"P\t{i}\t{a * 1000}\t{b * 1000}\t{clean(title, 100)}\t{clean(cat, 40)}\t")
    return lines, count


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--catalog", type=Path, default=ps.ROOT / "hub/src/main/assets/catalog.json")
    ap.add_argument("--out", type=Path, default=ps.CACHE / "guide.txt.gz")
    a = ap.parse_args(argv)
    now = int(time.time())
    with concurrent.futures.ProcessPoolExecutor(4) as pool:
        guides = dict(pool.map(download, [(n, u, now) for n, u in GUIDES.items()]))
    lines, count = build(json.loads(a.catalog.read_text("utf-8")), guides)
    channels = sum(line.startswith("C") for line in lines)
    if not channels:
        sys.exit("no programme found: nothing written, the last guide stays")
    a.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = a.out.with_suffix(".tmp")
    with open(tmp, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0) as g:
        g.write(("\n".join(lines) + "\n").encode())
    tmp.replace(a.out)
    print(f"guide: {channels} of {sum(t for t, _ in count.values())} channels, {len(lines) - channels} programmes, {a.out.stat().st_size // 1024} KiB -> {a.out}")
    print("  " + ", ".join(f"{c}/{r} {n}/{t}" for (c, r), (t, n) in count.items()))


if __name__ == "__main__":
    main()
