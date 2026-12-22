#!/usr/bin/env python3
"""Is a stream the broadcaster's own? Reads the channel's official website and keeps the page that shows the stream.

    python3 tools/provenance.py [--browser 40]      # candidates the host rules refuse, on the sites of the iptv-org database

probe_streams.official() judges a stream by its host, so it refuses a broadcaster whose player is hosted by a provider
(Infomaniak, Freecaster, StreamLock...). Here the proof is the official site itself: its pages, the players they embed and
their scripts name the stream's address (or, failing that, its host, when few channels share it). --browser also opens up to N sites that name nothing
in a headless Chrome with an empty profile and reads which streams the page requests. A proof is {stream: {page, date,
how}} in tools/provenance.json, in the repository: anyone can open the page. It says who publishes the stream, not that
it plays (tools/check_streams.py does), and never applies to PROTECTED channels, nor to film and series channels, whose
sites are often the relay's own. Proofs are checked again after 30 days. No key, no login, no token is ever collected.
"""
import argparse
import collections
import concurrent.futures
import datetime
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import probe_streams as ps  # noqa: E402

FILE = Path(__file__).resolve().parent / "provenance.json"
MAX_AGE = 30  # days a proof stands before its page is read again
PAGES = 20  # pages read per site at most
LIVE = re.compile(r"live|direct|directo|ao-?vivo|en-?vivo|emiss|player|stream|watch|regarder|webtv|web-tv|/tv|assist|diretta|on-?air", re.I)
SHARED = re.compile(r"facebook|youtube|instagram|twitter|wikipedia|plex\.tv|pluto\.tv|blogspot|roku\.com|samsung\.com|t\.me")  # not a site of the channel
CHROMES = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "google-chrome", "chromium")


def key(url):
    """A stream without its query: tokens and ad parameters change, the address does not."""
    p = urllib.parse.urlsplit(url)
    return f"{(p.hostname or '').lower()}{p.path}"


def load(*paths):
    """The repository's proofs, plus those the maintenance found on this computer (tools/maintain.py)."""
    out = {}
    for path in paths or (FILE, Path(os.environ.get("IPTV4FREE_STATE", Path.home() / ".local/state/iptv4free")) / "provenance.json"):
        out.update(json.loads(path.read_text("utf-8")) if path.is_file() else {})
    return out


def allowed(c):
    """Channels a site proof may speak for: not the protected ones, not film and series channels."""
    cats = set(c.get("group", "").split(";"))
    return not ps.PROTECTED.match(c["name"]) and not ps.sanctioned(c["name"], c["url"]) and not any(ps.THEMES.get(k) in ("movies", "series") for k in cats)


def plain(text):
    """Page text with addresses readable: JSON escapes, HTML entities and percent-encoded slashes undone."""
    return html.unescape(text).replace("\\/", "/").replace("\\u002F", "/").replace("%2F", "/").replace("%3A", ":")


def links(base, text):
    """(iframes, live pages of the same site, player scripts) of a page."""
    def found(tag, attr):
        return list(dict.fromkeys(urllib.parse.urljoin(base, m) for m in re.findall(rf"<{tag}\b[^>]+?{attr}=[\"']([^\"'#]+)", text, re.I)))
    site = ps.registrable(urllib.parse.urlsplit(base).hostname)
    pages = [u for u in found("a", "href") if ps.registrable(urllib.parse.urlsplit(u).hostname) == site and LIVE.search(urllib.parse.urlsplit(u).path)]
    scripts = [u for u in found("script", "src") if re.search(r"player|live|stream|app|main|config|video", u, re.I)]
    return found("iframe", "src")[:6], pages[:6], scripts[:5]


def search(site, streams, fetch=ps.fetch):
    """{stream: (page, 'stream' or 'host')} for the streams the site names, breadth first from its home page."""
    todo, seen, out = [(site, 0)], set(), {}
    while todo and len(seen) < PAGES and sum(how == "stream" for _, how in out.values()) < len(streams):
        url, depth = todo.pop(0)
        if url in seen or not url.startswith(("http://", "https://")):
            continue
        seen.add(url)
        code, final, _, body = fetch(url, 1_500_000)
        if code != 200:
            continue
        text = plain(body.decode("utf-8", "replace"))
        for s in streams:
            k = key(s)
            if k in text:
                out[s] = (url, "stream")
            elif s not in out and k.split("/")[0] in text:
                out[s] = (url, "host")
        if depth < 3:
            frames, pages, scripts = links(final, text)
            todo = [(u, depth + 1) for u in frames] + todo + [(u, depth + 1) for u in pages] + [(u, 3) for u in scripts]
    return out


def requested(site, chrome, seconds=20):
    """The stream addresses (.m3u8, .mpd) a page requests by itself in a headless browser with an empty profile. The page
    stays open the whole time: with --dump-dom Chrome left as soon as it was loaded, before any player had started."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        try:
            p = subprocess.Popen([chrome, "--headless=new", "--disable-gpu", "--mute-audio", "--no-first-run", f"--user-data-dir={d}/p", f"--log-net-log={d}/n.json",
                                  "--autoplay-policy=no-user-gesture-required", "--remote-debugging-port=0", site],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**os.environ, "TMPDIR": d})  # what it leaves goes with the folder
        except OSError:
            return set()
        try:
            p.wait(seconds)
        except subprocess.TimeoutExpired:
            p.terminate()  # writes the end of its network log
            try:
                p.wait(8)
            except subprocess.TimeoutExpired:
                p.kill()
        log = Path(d, "n.json")
        text = log.read_text("utf-8", "replace") if log.is_file() else ""
    return {key(u) for u in re.findall(r'"url":"(https?://[^"]+?\.(?:m3u8|mpd)[^"]*)"', text)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--browser", type=int, default=0, metavar="N", help="also open up to N silent sites in a headless Chrome")
    ap.add_argument("--workers", type=int, default=32)
    ap.add_argument("--out", type=Path, default=FILE)
    a = ap.parse_args(argv)
    import sources
    today = datetime.date.today()
    proofs = {k: v for k, v in load(a.out).items() if v.get("how") == "manual" or (today - datetime.date.fromisoformat(v["date"])).days < MAX_AGE}
    sites = collections.defaultdict(dict)
    lists, cand = sources.discover_all(refresh=False)
    tenants = collections.defaultdict(set)  # host -> its channels: a host many channels share proves nothing about one of them
    for c in lists["iptv-org"]:
        tenants[ps.host_of(c["url"])].add(ps.base_id(c["id"]) or c["name"])
    for c in cand:
        site = c.get("site") or ""
        wanted = c["lang"] in ("fra", "por") or bool(set(c["group"].split(";")) & sources.EVERY_LANGUAGE)  # not every local station on Earth
        if wanted and not c["authorised"] and not ps.bare_ip(c["url"]) and not ps.RELAYS.search(ps.host_of(c["url"])) and c["source"] != "Free-TV" and allowed(c) and site and not SHARED.search(site) \
                and (key(c["url"]) not in proofs or c["source"] in ("AuditedPublic", "Doubo")):
            sites[site][c["url"]] = c
    print(f"{sum(map(len, sites.values()))} streams to look for on {len(sites)} official sites", file=sys.stderr)

    def one(site):
        try:
            return site, search(site, list(sites[site]))
        except Exception as e:  # one broken site must not stop the others
            print(f"  {site}: {type(e).__name__}", file=sys.stderr)
            return site, {}
    with concurrent.futures.ThreadPoolExecutor(a.workers) as pool:
        found = dict(pool.map(one, sites))
    chrome = next((c for c in CHROMES if shutil.which(c)), None)
    sport = lambda s: any("Sports" in c["group"].split(";") for c in sites[s].values())
    silent = sorted((s for s in sites if not any(how == "stream" for _, how in found[s].values())), key=lambda s: not sport(s))[: a.browser if chrome else 0]
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        for site, seen in zip(silent, pool.map(lambda s: requested(s, chrome), silent)):
            found[site].update({u: (site, "browser") for u in sites[site] if key(u) in seen})
            hosts = {k.split("/")[0] for k in seen}  # the page plays another channel of the same server: the broadcaster's own
            found[site].update({u: (site, "host") for u in sites[site] if u not in found[site] and ps.host_of(u) in hosts})
    n = collections.Counter()
    for site, hits in found.items():
        for url, (page, how) in hits.items():
            c = sites[site][url]
            if how == "host" and (c["source"] in ("AuditedPublic", "Doubo") or len(tenants[ps.host_of(url)]) > 3):
                continue
            proofs[key(url)] = {"id": c["id"], "name": ps.label(c["name"])[0], "page": page, "how": how, "date": today.isoformat()}
            n[how] += 1
    a.out.write_text(json.dumps(dict(sorted(proofs.items())), ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"proofs: {len(proofs)} ({dict(n)} new) -> {a.out}")


if __name__ == "__main__":
    main()
