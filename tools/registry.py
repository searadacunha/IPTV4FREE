#!/usr/bin/env python3
"""Priority channel registry: which channels exist, where, in which language, and what IPTV4FREE may play.

    python3 tools/registry.py [--refresh] [--out hub/src/main/assets/registry.json]

Deterministic, no LLM. Channels and their regional variants come from the iptv-org database (channels.json and
feeds.json, cached in tools/.cache/iptv-org, downloaded again after 7 days or with --refresh, conditionally on the
ETag); a channel iptv-org marks closed is left out. The seed tools/priority_channels.json only says which channels
matter and what their provider allows. Sources are the checked public catalog's (hub/src/main/assets/catalog.json),
matched on the same channel and the same country: a stream found anywhere else counts as SOURCE_NOT_AUTHORIZED,
never as a source. Codes: ISO 3166-1 alpha-2 countries (iptv-org's UK becomes GB), ISO 639-3 languages.
"""
import argparse
import datetime
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "tools/.cache/iptv-org"
API = "https://iptv-org.github.io/api/"
MAX_AGE = 7 * 86400
TVG_ID = re.compile(r'tvg-id="([^"@]+)')


def iso(code):
    code = code.upper()
    return "GB" if code == "UK" else code


def download(name, refresh):
    path, tag = CACHE / f"{name}.json", CACHE / f"{name}.etag"
    if path.is_file() and not refresh and time.time() - path.stat().st_mtime < MAX_AGE:
        return json.loads(path.read_text(encoding="utf-8"))
    req = urllib.request.Request(API + f"{name}.json", headers={"User-Agent": "IPTV4FREE-registry"})
    if path.is_file() and tag.is_file():
        req.add_header("If-None-Match", tag.read_text().strip())
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            body = r.read(64 * 1024 * 1024 + 1)
            if len(body) > 64 * 1024 * 1024:
                raise ValueError(f"{name}.json over 64 MiB")
            data = json.loads(body)  # parsed before it replaces the cache
            CACHE.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
            tag.write_text(r.headers.get("ETag", ""))
            return data
    except urllib.error.HTTPError as e:
        if e.code != 304:
            raise
        path.touch()
        return json.loads(path.read_text(encoding="utf-8"))


def rank(feed):
    m = re.match(r"(\d+)", (feed or {}).get("format") or "")
    return (int(m.group(1)) if m else 0, bool((feed or {}).get("is_main")))


def feed_countries(feed, fallback):
    out = set()
    for area in feed.get("broadcast_area", []):
        kind, _, code = area.partition("/")
        if kind in ("c", "s", "ct"):
            out.add(iso(code[:2]))
    return out or {fallback}


def variants(ch, feeds, countries):
    """{country: best feed or None} of one channel, limited to [countries] when given."""
    home = iso(ch["country"])
    best = {}
    for f in feeds:
        for cc in feed_countries(f, home):
            if (not countries or cc in countries) and (cc not in best or rank(f) > rank(best[cc])):
                best[cc] = f
    if not feeds and (not countries or home in countries):
        best[home] = None
    return best


def build(seed, channels, feeds, catalog, listed, today):
    by_channel = {}
    for f in feeds:
        by_channel.setdefault(f["channel"], []).append(f)
    sources = {}
    for row in catalog["rows"]:
        for i in row["items"]:
            sources.setdefault(i.get("id", "").split("@")[0], []).append(i)
    out, seen = [], set()
    for g in seed["groups"]:
        rx_id = re.compile(g["ids"]) if "ids" in g else None
        rx_name = re.compile(g["names"], re.I) if "names" in g else None
        provider = seed["providers"].get(g.get("provider"), {})
        for ch in channels:
            if ch.get("closed") and ch["closed"] <= today or ch["id"] in seen:
                continue
            if rx_id and not rx_id.search(ch["id"]) or rx_name and not any(rx_name.search(n) for n in [ch["name"], *ch.get("alt_names", [])]):
                continue
            seen.add(ch["id"])
            over = seed.get("overrides", {}).get(ch["id"], {})
            vs = variants(ch, by_channel.get(ch["id"], []), set(g.get("countries", [])))
            for country in over.get("discontinued", {}):
                vs.pop(country, None)
            by_feed = {}  # one entry per variant: a feed broadcast in several countries stays one channel
            for cc, f in sorted(vs.items()):
                by_feed.setdefault(f["id"] if f else "", (f, []))[1].append(cc)
            for fid, (f, ccs) in by_feed.items():
                cc = iso(ch["country"]) if iso(ch["country"]) in ccs else ccs[0]
                # the only variant of a channel takes any source of that channel; among several, the country decides
                mine = [i for i in sources.get(ch["id"], []) if len(by_feed) == 1 or not i.get("c") or iso(i["c"]) in ccs]
                access = [] if mine else list(over.get("access", provider.get("access", [])))
                if not mine and ch["id"] in listed:
                    access.append("SOURCE_NOT_AUTHORIZED")
                if not mine and not access:
                    access = ["NO_SOURCE"]
                out.append({k: v for k, v in {  # no JSON null: Android's optString() reads it as "null"
                    "id": ch["id"] + (f"@{fid}" if fid and len(by_feed) > 1 else ""),
                    "name": over.get("name", ch["name"]),
                    "alt": ch.get("alt_names", []),
                    "country": cc,
                    "countries": ccs,
                    "langs": f["languages"] if f else [],
                    "quality": (f or {}).get("format"),
                    "cats": ch.get("categories", []),
                    "epg": over.get("epg", ch["id"]),
                    "group": g["key"],
                    "priority": g["priority"],
                    "provider": g.get("provider"),
                    "app": provider.get("app"),
                    "operators": provider.get("operators") if not mine and "PT" in ccs else None,
                    "page": over.get("page"),
                    "sources": [{"name": i["n"], "from": i.get("s", "")} for i in mine],
                    "access": access,
                    "status": "AVAILABLE" if mine else access[0],
                    "checked": catalog.get("checked") if mine else provider.get("checked", today),
                }.items() if v is not None})
    return out


def self_check():
    ch = {"id": "X.uk", "country": "UK", "name": "X"}
    feeds = [{"channel": "X.uk", "id": "SD", "is_main": True, "format": "576i", "languages": ["eng"], "broadcast_area": ["c/UK", "c/PT"]},
             {"channel": "X.uk", "id": "HD", "is_main": False, "format": "1080i", "languages": ["eng"], "broadcast_area": ["c/UK"]}]
    v = variants(ch, feeds, set())
    assert v["GB"]["id"] == "HD" and v["PT"]["id"] == "SD", v
    assert variants(ch, feeds, {"FR"}) == {}
    seed = {"providers": {"p": {"access": ["SUBSCRIPTION_REQUIRED"]}}, "groups": [{"key": "k", "priority": "P0", "provider": "p", "ids": "^X"}]}
    cat = {"checked": "d", "rows": [{"items": [{"n": "X", "id": "X.uk@SD", "c": "pt"}]}]}
    r = {e["country"]: e for e in build(seed, [ch], feeds, cat, {"X.uk"}, "2026-01-01")}
    assert r["PT"]["status"] == "AVAILABLE" and r["PT"]["access"] == [], r  # a PT source never serves the GB variant
    assert r["GB"]["access"] == ["SUBSCRIPTION_REQUIRED", "SOURCE_NOT_AUTHORIZED"], r
    assert build(seed, [dict(ch, closed="2025-01-01")], feeds, cat, set(), "2026-01-01") == []
    home = {"checked": "d", "rows": [{"items": [{"n": "X", "id": "X.uk", "c": "uk"}]}]}  # a channel made in the UK for Portugal only (Euronews Portuguese is .fr)
    assert build(seed, [ch], [dict(feeds[0], broadcast_area=["c/PT"])], home, set(), "2026-01-01")[0]["status"] == "AVAILABLE"
    one = build(seed, [ch], feeds[:1], cat, set(), "2026-01-01")  # one feed for GB and PT: one channel, two countries
    assert [(e["id"], e["country"], e["countries"], e["status"]) for e in one] == [("X.uk", "GB", ["GB", "PT"], "AVAILABLE")], one


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--refresh", action="store_true")
    p.add_argument("--out", type=Path, default=ROOT / "hub/src/main/assets/registry.json")
    p.add_argument("--catalog", type=Path, default=ROOT / "hub/src/main/assets/catalog.json")
    a = p.parse_args(argv)
    self_check()
    seed = json.loads((ROOT / "tools/priority_channels.json").read_text(encoding="utf-8"))
    catalog = json.loads(a.catalog.read_text(encoding="utf-8"))
    playlist = ROOT / "tools/.cache/sources/iptv-org.m3u"  # every stream iptv-org lists (tools/sources.py's copy)
    listed = set(TVG_ID.findall(playlist.read_text(encoding="utf-8", errors="replace"))) if playlist.is_file() else set()
    today = datetime.date.today().isoformat()
    entries = build(seed, download("channels", a.refresh), download("feeds", a.refresh), catalog, listed, today)
    a.out.write_text(json.dumps({"built": today, "source": "iptv-org database + tools/priority_channels.json", "channels": entries},
                                ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    summary = {}
    for e in entries:
        s = summary.setdefault(f"{e['priority']} {e['group']}", {})
        s[e["status"]] = s.get(e["status"], 0) + 1
    print(json.dumps({"channels": len(entries), "countries": len({e["country"] for e in entries}), "by_group": summary}, indent=1))


if __name__ == "__main__":
    sys.exit(main())
