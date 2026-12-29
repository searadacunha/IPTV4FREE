#!/usr/bin/env python3
"""Television channels as Wikidata knows them (CC0): other names, country, official site, official YouTube account, closing date.

    python3 tools/wikidata.py [--refresh]      # downloads what is older than thirty days, says what it adds

The iptv-org database names most channels under one or two names; Wikidata has their former names and spellings, and some
twenty thousand channels, a third of which iptv-org does not have. merged() gives one list, in iptv-org's own form: its
channels, completed (names, site, YouTube account), then those only Wikidata has, under "Q<number>.<country>". Names and
facts only: Wikidata lists no stream, and a site or an account it gives still has to show the stream.
"""
import argparse
import collections
import csv
import io
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import probe_streams as ps  # noqa: E402

CACHE = ps.CACHE / "wikidata"
MAX_AGE = 30 * 86400
# television channel | station | specialty channel, thematic, FTA, pay, local, news... (what "instance of" says)
KINDS = {"channel": "wd:Q2001305", "station": "wd:Q1616075",
         "others": " ".join(f"wd:Q{n}" for n in (561068, 17558136, 10689397, 1254874, 841645, 5009242, 92483361, 2961813, 752106, 115477322, 2961812, 5001853, 1787375, 7309239, 123485443))}
FACTS = "SELECT DISTINCT ?c ?en ?iso ?site ?yt ?end ?next ?call WHERE { VALUES ?t { %s } ?c wdt:P31 ?t . OPTIONAL { ?c rdfs:label ?en FILTER(LANG(?en) = 'en') } OPTIONAL { ?c wdt:P17/wdt:P297 ?iso } OPTIONAL { ?c wdt:P856 ?site } " \
        "OPTIONAL { ?c wdt:P2397 ?yt } OPTIONAL { ?c wdt:P576|wdt:P582 ?end } OPTIONAL { ?c wdt:P1366 ?next } OPTIONAL { ?c wdt:P2317 ?call } }"
NAMES = "SELECT DISTINCT ?c ?n WHERE { VALUES ?t { %s } ?c wdt:P31 ?t . { ?c rdfs:label ?n } UNION { ?c skos:altLabel ?n } }"


def table(name, query, refresh):
    """A query's rows; the copy on the disk when it is young enough, or when the server does not give a whole answer."""
    path = CACHE / f"{name}.csv"
    if not path.is_file() or refresh or time.time() - path.stat().st_mtime > MAX_AGE:
        req = urllib.request.Request("https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": query}), headers={"Accept": "text/csv", "User-Agent": "IPTV4FREE-registry (open source TV catalogue)"})
        try:
            with urllib.request.urlopen(req, timeout=65) as r:
                body = r.read(64 << 20)
            if not body.startswith(b"c,") or b"TimeoutException" in body[-4096:]:  # it writes its error after the rows it had
                raise OSError("cut answer")
            CACHE.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
        except OSError as e:
            if not path.is_file():
                raise
            print(f"Wikidata {name}: {e}, the copy of {time.strftime('%Y-%m-%d', time.localtime(path.stat().st_mtime))} stays", file=sys.stderr)
    return csv.DictReader(io.StringIO(path.read_text("utf-8")))


def channels(refresh=False):
    """One entry per Wikidata channel, in the form of iptv-org's channels.json, plus "youtube" and "next" (what replaced it)."""
    out, names = {}, collections.defaultdict(dict)
    for kind, types in KINDS.items():
        for r in table(f"names-{kind}", NAMES % types, refresh):
            names[r["c"].rpartition("/")[2]][r["n"]] = None
        for r in table(f"facts-{kind}", FACTS % types, refresh):
            q = r["c"].rpartition("/")[2]
            c = out.setdefault(q, {"q": q, "name": r["en"], "country": "", "website": "", "youtube": "", "closed": None, "next": "", "categories": [], "is_nsfw": False})
            c["country"] = c["country"] or ("UK" if r["iso"] == "GB" else r["iso"])
            c["website"], c["youtube"], c["next"] = c["website"] or r["site"], c["youtube"] or r["yt"], c["next"] or r["next"].rpartition("/")[2]
            c["closed"] = c["closed"] or r["end"][:10] or None
            if r["call"]:
                names[q][r["call"]] = None
    for q, c in out.items():
        latin = [n for n in names[q] if re.search("[A-Za-z0-9]", n)] or list(names[q]) or [q]
        c.update(id=f"{q}.{c['country'].lower() or 'int'}", name=c["name"] or min(latin, key=lambda n: (not n.isascii(), len(n))), alt_names=[n for n in names[q]])
    return list(out.values())


def merged(database, same, extra=None):
    """iptv-org's channels completed by Wikidata's, then those only Wikidata has. same(name): the keys two spellings share.
    Two entries are one channel when they are of one country and share a name nobody else bears there, or a name and a site."""
    by, site = collections.defaultdict(set), lambda c: ps.registrable(ps.host_of(c.get("website") or ""))
    base = {c["id"]: dict(c) for c in database}
    for c in database:
        for n in (c["name"], *(c.get("alt_names") or [])):
            for k in same(n):
                by[c["country"], k].add(c["id"])
    out = []
    for w in channels() if extra is None else extra:
        hits = [by.get((w["country"], k), set()) for n in w["alt_names"] for k in same(n)]
        one = {next(iter(h)) for h in hits if len(h) == 1} or {i for h in hits for i in h if site(w) and site(base[i]) == site(w)}
        if len(one) != 1:
            if w["country"]:
                out.append(w)
            continue
        c = base[next(iter(one))]
        c["alt_names"] = list(dict.fromkeys([*(c.get("alt_names") or []), *w["alt_names"]]))
        c["website"], c["youtube"], c["q"] = c.get("website") or w["website"], c.get("youtube") or w["youtube"], w["q"]
    return list(base.values()) + out


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args()
    import lineup
    import registry
    base, found = registry.download("channels", False), channels(a.refresh)
    every = merged(base, lineup.spellings)
    print(f"Wikidata: {len(found)} channels, {sum(bool(c['website']) for c in found)} with a site, {sum(bool(c['youtube']) for c in found)} with a YouTube account; "
          f"{sum('q' in c for c in every[:len(base)])} of iptv-org's {len(base)} completed, {len(every) - len(base)} more")


if __name__ == "__main__":
    main()
