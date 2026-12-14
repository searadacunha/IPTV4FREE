#!/usr/bin/env python3
"""Source Discovery Engine: every list IPTV4FREE takes candidate streams from, behind one interface (SourceAdapter).

    python3 tools/sources.py [--refresh] [--lab DIR]     # what each source offers and how much of it is authorised

An adapter states where its list is, why its streams may be used (scope), which entries become candidates (select)
and which candidates may enter the app (authorised). Lists are downloaded conditionally (ETag, Last-Modified) into
tools/.cache/sources/; the previous copy is kept when a download fails or loses more than half its entries, so a
broken mirror never empties the catalog. tools/probe_streams.py probes the candidates (HLS, DASH with media
segments), re-probing only what is new or older than a day, and builds the catalog; tools/registry.py maps the
priority channels onto it. Adding a source is one class below; the app needs no change. No LLM anywhere.
"""
import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import probe_streams as ps  # noqa: E402

CACHE = ps.CACHE / "sources"
LANG_LISTS = ("fra", "por", "eng", "spa", "deu", "ita", "ara")  # iptv-org per-language lists, to know each stream's language
EVERY_LANGUAGE = {"Kids", "Animation", "Family", "Sports"}  # priority themes (kids, sport): kept whatever the language
LUSO = ("pt", "br", "ao", "mz", "mo", "cv", "st", "gw", "tl")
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


def fetch_list(name, url, refresh=True, get=_get, now=time.time):
    """Text of a list: downloaded only when it changed (304 otherwise); the cached copy when the download fails, is
    not a playlist, is truncated or has lost more than half its entries. Raises only when there is no copy at all."""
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
    elif code == 200 and len(body) <= MAX_LIST and new.lstrip("﻿").startswith("#EXTM3U") and new.count("#EXTINF") * 2 >= old.count("#EXTINF"):
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(new, "utf-8")
        tmp.replace(path)  # atomic: a reader never sees half a list
        meta.update(etag=headers.get("ETag"), modified=headers.get("Last-Modified"), changed=meta["checked"], entries=new.count("#EXTINF"), error=None)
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

    def select(self, c, ctx):
        return True

    def lang(self, c, ctx):
        return ctx["lang_of"].get(c["url"]) or "eng"

    def authorised(self, c):
        """Provenance gate, applied before any ranking: a stream that fails it never reaches the app."""
        return not self.report_only and not ps.bare_ip(c["url"]) and not ps.sanctioned(c["name"], c["url"])

    def discover(self, ctx, refresh=False):
        entries = ps.parse_m3u(self.text(refresh), self.name)
        out = []
        for c in entries:
            if self.select(c, ctx):
                c = {**c, "lang": self.lang(c, ctx), "scope": self.scope}
                c["authorised"] = self.authorised(c)
                out.append(c)
        return entries, out


class M3UPT(SourceAdapter):
    name, url = "M3UPT", "https://m3upt.com/iptv"
    scope = "Portuguese and lusophone broadcasters' own streams, listed by M3UPT"

    def select(self, c, ctx):
        return c["group"] == "TV"

    def lang(self, c, ctx):
        if ps.country(c["id"]) in LUSO:
            return "por"
        return ctx["lang_of"].get(c["url"]) or ("fra" if re.search(r"Fran[cç]ais|French|\bFR$", c["name"]) else "eng")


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


class IptvOrg(SourceAdapter):
    name, url = "iptv-org", "https://iptv-org.github.io/iptv/index.m3u"
    scope = "iptv-org index: only streams on the channel's own domain or an official FAST platform (official())"

    def select(self, c, ctx):
        lang, groups = ctx["lang_of"].get(c["url"]), set(c["group"].split(";"))
        return lang in ("fra", "por") or (lang is not None and bool(groups & EVERY_LANGUAGE)) \
            or (lang in ("eng", "spa") and any(k in ps.THEMES for k in groups))

    def authorised(self, c):
        return super().authorised(c) and ps.official(c["name"], c["url"])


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


PUBLIC = [M3UPT(), Official(), FreeTV(), IptvOrg()]  # order = preference when a channel has several streams


def language_index(refresh=False):
    """Stream URL -> language, from iptv-org's per-language lists."""
    lang_of = {}
    for lang in LANG_LISTS:
        for c in ps.parse_m3u(fetch_list(lang, f"https://iptv-org.github.io/iptv/languages/{lang}.m3u", refresh), lang):
            lang_of.setdefault(c["url"], lang)
    return lang_of


def discover_all(refresh=False, adapters=PUBLIC):
    """(entries per source, candidates) of every adapter; candidates carry lang, scope and authorised."""
    ctx = {"lang_of": language_index(refresh)}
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
    assert not org.select({**kid, "url": "https://a.example/x.m3u8", "group": "General"}, ctx)  # German generalist: not ours
    relay = {**kid, "name": "Cartoon Network", "url": "http://151.80.18.177:86/cn/index.m3u8"}
    assert not org.authorised(relay)  # a bare IP relay never passes, whatever the channel
    assert not FreeTV().authorised({"name": "x", "url": "https://x.example/a.m3u8"})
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
        print(f"{ad.name:9} entries {len(lists[ad.name]):6}  candidates {len(mine):6}  authorised {sum(c['authorised'] for c in mine):6}  {ad.scope}")


if __name__ == "__main__":
    main()
