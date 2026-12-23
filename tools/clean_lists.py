#!/usr/bin/env python3
"""The owner's lists as the lab build shows them: only what plays, nothing twice, no pay channel passed off as free.

    python3 tools/clean_lists.py SOURCES_DIR OUT_DIR --results RESULTS.json [...] [--watched ADDRESSES.txt]

SOURCES_DIR holds france.m3u, portugal.m3u and monde.m3u as the owner has them: never written. OUT_DIR gets the same names
(the lab folder's assets/tv, docs/LAB.md). RESULTS are {address: {"status": ...}} files of tools/check_streams.py or of
tools/media3_check.py, the last one that knows an address decides: an address nobody saw play is left out. So are YouTube
pages (another app's), entries that do not play without request headers (this player sends none) and relays of pay channels. The world
list is not copied: what is proven in it is in the catalog, the rest stays in the app's public lists, named as unchecked; only the
channels of --watched (one address per line: the TV's favourites and history) stay from it. An
entry named like one channel of that country in the catalog takes its tvg-id: the app then shows one channel, not two.
"""
import argparse
import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import probe_streams as ps  # noqa: E402

PLAYED = {"PLAYS", "UNSTABLE", "DECODES"}
# sold by subscription wherever they are seen; the French channels free in France (TF1, M6...) are not in it
PAY = re.compile(r"(?i)^(sport ?tv ?[\d+]|dazn ?\d|eleven sports|bein sports?(?! xtra)|canal ?\+|cine ?\+|ocs|eurosport|rmc sport|espn(?!8)|sky sports?|tnt sports|fox sports|"
                 r"axn|mcm\b|hbo|tvcine|cinemundo|btv$|benfica tv|sporting tv|cmtv|disney|paris premi|t[eé]va)")


def names(catalog, country):
    """{plain name: tvg-id} of the catalog's channels of a country; a name two of them share names neither."""
    out = {}
    for r in catalog["rows"]:
        for i in r["items"]:
            if i.get("c") == country and i.get("id"):
                k = ps.plain_name(i["n"])
                out[k] = i["id"] if out.get(k, i["id"]) == i["id"] else ""
    return out


def named(line, known):
    """An #EXTINF line with the tvg-id of the catalog's channel of that name."""
    c = ps.parse_m3u(line + "\nhttps://x/", "")[0]
    i = known.get(ps.plain_name(c["name"]), "")
    if not i or ps.identity(c["id"]) == ps.identity(i):
        return line
    return re.sub(r'tvg-id="[^"]*"', f'tvg-id="{i}"', line) if "tvg-id=" in line else line.replace("#EXTINF:-1", f'#EXTINF:-1 tvg-id="{i}"', 1)


def clean(text, played, known=None, only=None):
    """(the list's text without what does not belong, {reason: names}). [known]: see names(); [only]: the addresses to look at, all by default."""
    out, seen, left, block = ["#EXTM3U"], set(), collections.defaultdict(list), []
    for line in text.splitlines()[1:]:
        block.append(line)
        if not line.strip() or line.startswith("#"):
            continue
        entry, block = block, []
        found = ps.parse_m3u("#EXTM3U\n" + "\n".join(entry), "list")
        if not found:
            left["not a stream"].append(entry[-1][:60])
            continue
        c = found[0]
        if only is not None and c["url"] not in only:
            continue
        plays = played.get(c["url"]) in PLAYED  # seen without the headers its list asks for: it does not need them
        headers = c["headers"] or any(x.startswith("#EXTVLCOPT:http-") for x in entry)
        why = "YouTube page" if re.match(r"https?://([a-z]+\.)?youtu", c["url"]) else "twice" if c["url"] in seen else "pay channel" if PAY.match(c["name"].strip()) else \
            "" if plays else "wants headers" if headers else played.get(c["url"], "never seen playing")
        if why:
            left[why].append(c["name"])
            continue
        seen.add(c["url"])
        entry = [re.sub(r'\s*http-(?:user-agent|referrer)="[^"]*"', "", x) for x in entry if not x.startswith("#EXTVLCOPT:http-")]
        out += [named(x, known or {}) if x.startswith("#EXTINF") else x for x in entry]
    return "\n".join(out) + "\n", left


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("sources", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--results", type=Path, nargs="+", required=True)
    ap.add_argument("--catalog", type=Path, default=ps.ROOT / "hub/src/main/assets/catalog.json")
    ap.add_argument("--watched", type=Path)
    a = ap.parse_args(argv)
    if a.sources.resolve() == a.out.resolve():
        sys.exit("the owner's lists are never overwritten: give another output folder")
    played = {}
    for f in a.results:
        d = json.loads(f.read_text("utf-8"))
        played.update({u: r["status"] for u, r in d.get("results", d).items()})
    a.out.mkdir(parents=True, exist_ok=True)
    catalog = json.loads(a.catalog.read_text("utf-8"))
    watched = set(a.watched.read_text("utf-8").split()) if a.watched else set()
    for name, country in (("france", "fr"), ("portugal", "pt"), ("monde", None)):
        text, left = clean((a.sources / f"{name}.m3u").read_text("utf-8"), played, names(catalog, country), None if country else watched)
        (a.out / f"{name}.m3u").write_text(text, "utf-8")
        print(f"{name}: {text.count('#EXTINF')} kept; left out: " + "; ".join(f"{why} {len(n)} ({', '.join(n[:6])}{'...' if len(n) > 6 else ''})" for why, n in left.items()))


if __name__ == "__main__":
    main()
