#!/usr/bin/env python3
"""Catalog statistics as JSON, counts only: no URL, host or list content is ever printed (safe for public reports).

    python3 tools/stats.py [--catalog hub/src/main/assets/catalog.json] [--lab DIR] [--health tools/.cache/health/summary.json]

--lab: the local lab folder (lists in DIR/assets/tv/*.m3u, see docs/LAB.md); its lists are counted, never shown.
"""
import argparse
import json
import re
import statistics
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ATTR = re.compile(r'([a-z-]+)="([^"]*)"')


def country(tvg_id):
    """ISO 3166 code from an iptv-org style id (TF1.fr, SportTV1.pt@HD), '' when there is none."""
    m = re.search(r"\.([a-z]{2})(?:@|$)", tvg_id or "")
    return m.group(1) if m else ""


def per_channel(sources):
    n = list(sources.values())
    return {"mean": round(statistics.mean(n), 2) if n else 0, "max": max(n, default=0), "with_2_or_more": sum(x >= 2 for x in n)}


def catalog_stats(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    items = [i for r in data["rows"] for i in r["items"]]
    sources = Counter()
    for i in items:
        sources[i.get("id") or i["n"].casefold()] += 1 + len(i.get("a", []))
    langs = {lang for i in items for lang in i.get("lang", [])}
    return {
        "checked": data.get("checked"),
        "entries": len(items),
        "unique_channels": len(sources),
        "countries": len({i.get("c") or country(i.get("id")) for i in items} - {""}),
        "languages": len(langs) or None,  # None: the catalog does not record languages
        "providers": len({i.get("s", "") for i in items}),
        "sources_per_channel": per_channel(sources),
        "rows": len(data["rows"]),
    }


def m3u_stats(files):
    sources, countries, entries = Counter(), set(), 0
    for f in files:
        name = None
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("#EXTINF"):
                attrs = dict(ATTR.findall(line))
                name = attrs.get("tvg-id") or line.rsplit(",", 1)[-1].strip().casefold()
                countries.add(country(attrs.get("tvg-id")))
            elif line and not line.startswith("#") and name:
                entries += 1
                sources[name] += 1
                name = None
    return {"lists": len(files), "entries": entries, "unique_channels": len(sources),
            "countries": len(countries - {""}), "sources_per_channel": per_channel(sources)}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--catalog", default=ROOT / "hub/src/main/assets/catalog.json")
    p.add_argument("--lab", type=Path)
    p.add_argument("--health", type=Path)
    a = p.parse_args(argv)
    out = {"catalog": catalog_stats(a.catalog)}
    if a.lab:
        out["lab_lists"] = m3u_stats(sorted((a.lab / "assets/tv").glob("*.m3u")))
    if a.health and a.health.is_file():
        h = json.loads(a.health.read_text(encoding="utf-8"))
        out["health"] = {k: h[k] for k in ("before", "after", "ttff") if k in h}
    print(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
