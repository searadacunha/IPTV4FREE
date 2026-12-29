#!/usr/bin/env python3
"""Probes the public IPTV playlists from this network and builds the hub's curated catalog.

Each candidate stream is opened the way the hub's player opens it (plain GET, platform user agent, no
Referer/Origin, no DRM key): playlist, best video variant up to 1080p (then at most the next ones when it fails),
then the first bytes of a media segment, which must be audio/video data, not a page (an AES-128 one: binary, not
text; its key is not fetched). DASH: no DRM, and the video initialization segment must be MP4. Only streams that answer from here end up in the
catalog, so run it from the network the TV uses. Each catalog channel also keeps up to 3 other working streams of the
same channel (same tvg-id, quality feeds such as @SD and @HD merged) as fallbacks, the most reliable first.

    python3 tools/probe_streams.py            # download, probe, write the catalog and the report
    python3 tools/probe_streams.py --reuse    # rebuild the outputs from the last probe (no network)
    python3 tools/probe_streams.py --out DIR  # write catalog.json and SOURCES.md there (tools/maintain.py)

Writes hub/src/main/assets/catalog.json and docs/SOURCES.md. Standard library only.
"""
import argparse, collections, concurrent.futures, datetime, html, http.client, ipaddress, json, math, re, socket, sys, threading, time, unicodedata, urllib.parse, urllib.request, uuid, zlib
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "tools" / ".cache"
# what HttpURLConnection sends on the TV when the app sets no user agent (Media3's default)
UA = "Dalvik/2.1.0 (Linux; U; Android 12; Smart TV Pro Build/STT2.230203.001)"
OFFICIAL = Path(__file__).resolve().parent / "official.m3u"  # broadcasters' own streams outside the lists, kept in the repository
YOUTUBE = ROOT / "hub/src/main/assets/youtube.json"  # broadcasters' own YouTube channels, with the page that proves it
FREETV_GROUPS = {"France": "fra", "Portugal": "por", "Brazil": "por", "Belgium": "fra", "Switzerland": "fra",
                 "Luxembourg": "fra", "Monaco": "fra", "News": "eng", "Documentaries (EN)": "eng"}
THEMES = {"Sports": "sport", "Documentary": "docs", "Science": "docs", "Outdoor": "docs", "Travel": "docs",
          "Movies": "movies", "Classic": "movies", "Series": "series"}  # iptv-org category -> hub category
LIVE_ROWS = {"Kids": "kids", "Animation": "kids", "Family": "kids", "Music": "music", "News": "news"}
TIMEOUT = 8
RESULT_MAX_AGE = 86400  # a working probe result is reused for a day (incremental refresh)
FAILED_MAX_AGE = 5 * 3600  # a failure is tried again by the next run (every six hours)
GRACE = 4 * 86400  # a channel that worked less than four days ago stays listed: a bad evening, or a parliament's weekend, does not remove it
MAIN_CHANNELS = {  # tvg-id without feed, lower case -> name, for the report's "Main channels" table
    "tf1.fr": "TF1", "france2.fr": "France 2", "france3.fr": "France 3", "france4.fr": "France 4", "france5.fr": "France 5",
    "m6.fr": "M6", "arte.fr": "Arte", "tmc.fr": "TMC", "tfx.fr": "TFX", "w9.fr": "W9", "6ter.fr": "6ter", "lci.fr": "LCI", "franceinfo.fr": "franceinfo",
    "bfmtv.fr": "BFMTV", "cnews.fr": "CNews", "rtp1.pt": "RTP 1", "rtp2.pt": "RTP 2", "rtpnoticias.pt": "RTP Notícias",
    "sic.pt": "SIC", "sicnoticias.pt": "SIC Notícias", "tvi.pt": "TVI", "cnnportugal.pt": "CNN Portugal", "portocanal.pt": "Porto Canal",
}
WS = b"\xef\xbb\xbf \r\n\t"
VIDEO = re.compile(r"avc1|avc3|hvc1|hev1|vp09|av01|mp4v")
THROTTLED = {"HTTP403", "VARIANT0", "SEGMENT0", "VARIANT429", "SEGMENT429"}  # timeouts, refusals, rate limits
LIMIT = 262144  # bytes read from a playlist
PLACEHOLDER = re.compile(r"/(black|blank|null|placeholder)\.ts$", re.I)  # files servers loop instead of the channel (list of IPTVChecker, MIT)
DRM_PROP = re.compile(r"license|drm|clearkey|widevine|playready", re.I)  # also drm_legacy=org.w3.clearkey|... and drm={...}


ALLOW_PRIVATE = False  # --allow-private: the lab's own test servers (localhost, LAN); see docs/LAB.md


class PrivateAddress(OSError):
    """A list's URL led to a loopback, LAN, link-local or reserved address: refused unless --allow-private."""


def _connect(address, timeout=socket.getdefaulttimeout(), source_address=None):
    """socket.create_connection that checks every address the host resolves to before any packet leaves, then
    connects to those very addresses (no second DNS answer: no rebinding). Redirects go through it too."""
    host, port = address
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for *_, sa in infos:
        if not (ALLOW_PRIVATE or ipaddress.ip_address(sa[0].split("%")[0]).is_global):
            raise PrivateAddress(f"{host} is not a public address")
    err = OSError(f"no address for {host}")
    for *_, sa in infos:
        try:
            return socket.create_connection(sa[:2], timeout, source_address)
        except OSError as e:
            err = e
    raise err


class _HTTP(http.client.HTTPConnection):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._create_connection = _connect


class _HTTPS(http.client.HTTPSConnection):  # certificate checks unchanged: the default context of urllib
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._create_connection = _connect


class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_HTTP, req)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_HTTPS, req, context=self._context)


class _Redirects(urllib.request.HTTPRedirectHandler):
    max_redirections = 5  # a loop ends here

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme not in ("http", "https"):
            raise urllib.error.HTTPError(newurl, 400, "redirect outside http(s)", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(_HTTPHandler, _HTTPSHandler, _Redirects)


def public_url(url):
    """True when the URL is http(s) and every address its host resolves to is public (or --allow-private): checked
    before handing a URL to FFmpeg, which connects by itself. shortcut: resolved once, FFmpeg resolves again; the
    fetch() path checks the connected address itself."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    if ALLOW_PRIVATE:
        return True
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return True  # unresolvable: FFmpeg will fail on its own, as the stream would on the TV
    return all(ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos)


# The lists give Pluto TV's channels through a third party's redirector, which opens the session from its own country.
# IPTV4FREE opens it itself on Pluto's server, like pluto.tv in a browser, with this line's true location (Pluto.kt on the TV).
PLUTO_LINK = re.compile(r"^https?://jmp2\.uk/plu-([0-9a-f]{24})")


def pluto_url(channel, get=None):
    """The channel on Pluto's own server. One session per channel: the server answers an empty playlist to a shared one."""
    code, _, _, body = (get or fetch)("https://boot.pluto.tv/v4/start?" + urllib.parse.urlencode({
        "appName": "web", "appVersion": "9.1.2", "deviceVersion": "1.0", "deviceModel": "web", "deviceMake": "unknown", "deviceType": "web",
        "clientID": uuid.uuid4(), "clientModelNumber": "1.0.0", "serverSideAds": "false"}))
    if code != 200:
        raise OSError(f"Pluto session: HTTP {code}")
    b = json.loads(body)
    return f'{b["servers"]["stitcher"]}/v2/stitch/hls/channel/{channel}/master.m3u8?{b["stitcherParams"]}&jwt={b["sessionToken"]}&masterJWTPassthrough=true'


# Plex and Rakuten TV offer their free live channels in Portugal. The catalog names a channel by the address its own site
# uses; the playable one comes from the platform's server, asked as its web player does: no account, this line's true country.
PLEX_LINK = re.compile(r"^https://epg\.provider\.plex\.tv/library/parts/[0-9a-f-]+\.m3u8$")
RAKUTEN_LINK = re.compile(r"^https://www\.rakuten\.tv/pt/live_channels/([\w-]+)#(\w{3})$")
RAKUTEN_API = "https://gizmo.rakuten.tv/v3/"
RAKUTEN_VIEW = {"classification_id": 64, "device_identifier": "web", "device_stream_audio_quality": "2.0", "device_stream_hdr_type": "NONE",
                "device_stream_video_quality": "FHD", "disable_dash_legacy_packages": "false", "locale": "pt", "market_code": "pt"}
_plex = {"lock": threading.Lock(), "token": ""}
# seconds between two requests to servers that answer 429 to a burst, never to one viewer. jmp2.uk is one volunteer's redirector, and the
# TVs of the house ask it from the same line: 205 refusals out of 600 openings on 2026-12-29
PACES = {"epg.provider.plex.tv": 0.4, "jmp2.uk": 2.0}
_turns = {"lock": threading.Lock()}


def pace(url):
    """Holds a request to such a server until its turn."""
    host = urllib.parse.urlsplit(url).hostname
    if host not in PACES:
        return
    with _turns["lock"]:
        turn = max(time.monotonic(), _turns.get(host, 0.0))
        _turns[host] = turn + PACES[host]
    time.sleep(max(0.0, turn - time.monotonic()))


def post(url, body=b"", headers=None):
    """JSON answer of a POST to a platform's API (public addresses only)."""
    req = urllib.request.Request(url, data=body, headers={"User-Agent": UA, "Accept": "application/json", "Content-Type": "application/json", **(headers or {})})
    with OPENER.open(req, timeout=TIMEOUT * 2) as r:
        return json.loads(r.read(LIMIT))


def plex_token():
    """The visitor's token Plex's site gives a browser that has no account; one per run."""
    with _plex["lock"]:
        if not _plex["token"]:
            _plex["token"] = post("https://clients.plex.tv/api/v2/users/anonymous", headers={
                "X-Plex-Client-Identifier": str(uuid.uuid4()), "X-Plex-Product": "Plex Web", "X-Plex-Version": "4.145.1"})["authToken"]
        return _plex["token"]


def rakuten_url(channel, lang):
    """The stream Rakuten TV Portugal gives its web player for a free live channel in its own language."""
    d = post(RAKUTEN_API + "avod/streamings?" + urllib.parse.urlencode(RAKUTEN_VIEW), json.dumps({
        "audio_language": lang, "audio_quality": "2.0", "classification_id": 64, "content_id": channel, "content_type": "live_channels",
        "device_serial": "not implemented", "player": "web:HLS-NONE:NONE", "strict_video_quality": False, "subtitle_language": "MIS",
        "video_type": "stream"}).encode())
    return d["data"]["stream_infos"][0]["url"]


# LCI on TF1's site: the page's address names the channel, the site's player API gives the stream (no account, no DRM). A
# refusal (country, account, DRM) is a failure. Not Dailymotion: its CDN refuses most players that are not a browser
# (2026-12-22: 9 requests out of 10), and this one never passes for one.
TF1_LINK = re.compile(r"^https://www\.tf1\.fr/(lci)/direct$")


# franceinfo on its own site: France Télévisions' player gives every country the channel's world feed (no account, no DRM), then a
# pass of six hours. Same calls as FranceTv in Platforms.kt. Its other channels are refused from Portugal (2026-12-24).
FTV_LINK = re.compile(r"^https://www\.franceinfo\.fr/en-direct/tv\.html$")
FTV_LIVE = "https://k7.ftven.fr/videos/35be22fb-1569-43ff-857c-99bf81defa2e?domain=www.franceinfo.fr&browser=media3"


def ftv_url():
    code, _, _, body = fetch(FTV_LIVE)
    v = json.loads(body)["video"] if code == 200 else {}
    if not v or v.get("drm"):
        raise OSError(f"France Télévisions: {'DRM' if v else code}")
    code, _, _, body = fetch(v["token"]["akamai"] + "&url=" + urllib.parse.quote(v["url"], safe=""))
    return json.loads(body)["url"]


# TVI's group: its site gives every visitor a pass of one day, without an account; the address is the one its pages name
IOL_LINK = re.compile(r"^https://video-auth\d\.iol\.pt/live_\w+/\w+/playlist\.m3u8$")
_iol = {"lock": threading.Lock(), "pass": ""}


def iol_pass():
    with _iol["lock"]:
        if not _iol["pass"]:
            code, _, _, body = fetch("https://services.iol.pt/matrix?userId=")
            if code != 200:
                raise OSError(f"TVI: HTTP {code}")
            _iol["pass"] = body.decode("ascii", "replace").strip()
        return _iol["pass"]


def tf1_url(channel):
    code, _, _, body = fetch(f"https://mediainfo.tf1.fr/mediainfocombo/L_{channel.upper()}?context=MYTF1&pver=5010000")
    d = json.loads(body)["delivery"] if code == 200 else {}
    if d.get("code") != 200 or d.get("drms"):
        raise OSError(f"TF1: {d.get('code') or code}")
    return d["url"]


def platform_url(url):
    """The playable address of a channel of Pluto TV, Plex, Rakuten TV, TVI's, TF1's or franceinfo's site; any other address as it is.
    Same calls in Platforms.kt."""
    if IOL_LINK.match(url):
        return url + "?wmsAuthSign=" + iol_pass()
    if m := TF1_LINK.match(url):
        return tf1_url(m.group(1))
    if FTV_LINK.match(url):
        return ftv_url()
    if m := PLUTO_LINK.match(url):
        return pluto_url(m.group(1))
    if PLEX_LINK.match(url):
        return url + "?X-Plex-Token=" + plex_token()
    if m := RAKUTEN_LINK.match(url):
        return rakuten_url(*m.groups())
    return url


def fetch(url, limit=LIMIT):
    """GET like the hub: returns (status, final_url, content_type, first bytes). Only http(s), only public addresses."""
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        return 0, url, "SCHEME", b""  # file:, ftp:, data: in a list are never opened
    try:
        url = platform_url(url)
    except urllib.error.HTTPError as e:
        return e.code, url, "", b""
    except (OSError, ValueError, KeyError, IndexError) as e:
        return 0, url, type(e).__name__, b""
    pace(url)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*", "Accept-Encoding": "gzip"})
    try:
        with OPENER.open(req, timeout=TIMEOUT) as r:
            body = r.read(limit)
            if r.headers.get("Content-Encoding", "").lower() == "gzip":
                try:  # only when declared, like Media3; a truncated read still inflates up to the limit
                    body = zlib.decompressobj(31).decompress(body, limit)
                except zlib.error:
                    pass  # declared gzip but is not: keep the raw bytes for the sniffers
            return r.status, r.geturl(), r.headers.get("Content-Type", ""), body
    except urllib.error.HTTPError as e:
        return e.code, url, "", b""
    except Exception as e:  # DNS, timeout, TLS, refused...: the cause inside URLError (gaierror, SSLError...) names it
        cause = getattr(e, "reason", None)
        return 0, url, type(cause if isinstance(cause, BaseException) else e).__name__, b""


def playlist(body):
    """Playlist text; a body cut at the read limit loses its last line, which may be a partial URI."""
    text = body.decode("utf-8", "replace")
    return text.rsplit("\n", 1)[0] if len(body) >= LIMIT else text


def parse_m3u(text, source):
    out, cur = [], None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#EXTINF"):
            attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', line))
            cur = {"name": line[line.find(",", line.rfind('"') + 1) + 1:].strip(), "source": source,
                   "id": attrs.get("tvg-id", ""), "logo": attrs.get("tvg-logo", ""), "group": attrs.get("group-title", ""),
                   "headers": "http-user-agent" in attrs or "http-referrer" in attrs, "drm": False}
        elif cur and line.startswith("#EXTVLCOPT:http-"):
            cur["headers"] = True
        elif cur and line.startswith("#KODIPROP") and DRM_PROP.search(line):
            cur["drm"] = True
        elif cur and line and not line.startswith("#"):
            cur["url"] = line
            out.append(cur)
            cur = None
    return out


def parse_json(text, source):
    """Entries of a JSON list, the same fields as parse_m3u: TDTChannels (countries > ambits > channels > options), the
    iptv-org API (channel, title, url), or any list of {name, url} objects with the usual names for logo, group and tvg-id."""
    out = []

    def first(o, *keys):
        return next((str(o[k]) for k in keys if o.get(k)), "")

    def add(o, group="", parent=None):
        url, up = first(o, "url", "stream", "stream_url", "link", "src"), parent or {}
        if url.startswith(("http://", "https://")):
            tid = first(o, "tvg_id", "tvg-id", "epg_id", "channel") or first(up, "epg_id", "id")
            feed = f'@{o["feed"]}' if o.get("feed") and o.get("channel") else ""
            out.append({"name": first(o, "name", "title") or first(up, "name", "title"), "source": source, "id": tid + feed, "url": url,
                        "logo": first(o, "logo", "tvg_logo", "icon") or first(up, "logo"), "group": first(o, "group", "category", "genre") or group,
                        "headers": bool(o.get("user_agent") or o.get("referrer")), "drm": bool(o.get("drm") or o.get("license_key"))})

    def walk(o, group=""):
        if isinstance(o, list):
            for x in o:
                walk(x, group)
        elif isinstance(o, dict):
            if isinstance(o.get("options"), list):  # TDTChannels: one channel, several addresses
                for x in o["options"]:
                    if isinstance(x, dict):
                        add(x, group, o)
            elif first(o, "url", "stream", "stream_url", "link", "src"):
                add(o, group)
            else:
                name = first(o, "name", "group", "category") or group
                for x in o.values():
                    if isinstance(x, (list, dict)):
                        walk(x, name)
    walk(json.loads(text))
    return out


def parse_list(text, source):
    """An M3U or a JSON list, told apart by its first character."""
    return parse_json(text, source) if text.lstrip("\ufeff \r\n\t")[:1] in ("{", "[") else parse_m3u(text, source)


def media(ctype, body):
    """'TS', 'MP4', 'PS' or 'AAC' when the first bytes are audio/video; None for a page, JSON, a playlist or anything else."""
    if ctype.lower().startswith(("text/html", "application/json")):
        return None
    if body[:3] == b"ID3" and len(body) >= 10:  # timed metadata ahead of the media (packed audio, some TS)
        body = body[10 + ((body[6] & 127) << 21 | (body[7] & 127) << 14 | (body[8] & 127) << 7 | body[9] & 127):]
    if len(body) >= 188 and body[0] == 0x47 and body[188:189] in (b"G", b""):
        return "TS"
    if body[4:8] in (b"ftyp", b"styp", b"moof", b"sidx", b"moov", b"emsg", b"prft"):
        return "MP4"
    if body[:4] == b"\0\0\1\xba":
        return "PS"
    if len(body) > 1 and body[0] == 0xFF and body[1] & 0xF6 == 0xF0:
        return "AAC"
    return None


def is_youtube(url):
    return bool(re.search(r"(^|\.)(youtube\.com|youtu\.be)$", urllib.parse.urlsplit(url).hostname or ""))


def youtube_live(url):
    """(watch page, title) of the live a YouTube page shows now, or None. Reads only the head of the light page: its
    canonical link is a /watch address while the channel is live, the channel's own address otherwise. No key, no stream."""
    code, _, _, body = fetch(url.replace("://www.youtube.com/", "://m.youtube.com/"), 32768)
    page = body.decode("utf-8", "replace") if code == 200 else ""
    watch = re.search(r'<link rel="canonical" href="(https://www\.youtube\.com/watch\?v=[\w-]{11})"', page)
    title = re.search(r'<meta (?:property="og:title"|name="title") content="([^"]*)"', page) or re.search(r"<title>([^<]*)</title>", page)
    return (watch.group(1), html.unescape(title.group(1)) if title else "") if watch else None


def probe(url):
    """Returns a dict: status ('OK' or a failure class), detail, and quality when the playlist tells it."""
    if is_youtube(url):
        live = youtube_live(url)
        return {"status": "YOUTUBE", "detail": "live now: " + live[1]} if live else {"status": "OFFLINE", "detail": "no live on this YouTube channel now"}
    code, final, ctype, body = fetch(url)
    if code == 204 or code == 200 and not body:  # RTP answers 204 to some user agents
        return {"status": "EMPTY", "detail": f"HTTP {code} without a body"}
    if code != 200:
        return {"status": {403: "HTTP403", 451: "HTTP403", 404: "HTTP404", 0: "UNREACHABLE"}.get(code, "HTTP" + str(code)), "detail": ctype or str(code)}
    head = body[:2048].lstrip(WS)
    if head.startswith(b"#EXTM3U"):
        return probe_hls(final, playlist(body))
    if b"<MPD" in body[:4096]:
        if b"ContentProtection" in body:
            return {"status": "DRM", "detail": "DASH with ContentProtection"}
        return probe_dash(final, body)
    kind = media(ctype, body)
    if kind == "AAC":
        return {"status": "AUDIO", "detail": "direct audio-only stream"}
    if kind == "MP4":  # HTTP 200 and a real video, yet a file: RAI answers "not available in your country" this way
        return {"status": "ENDED", "detail": "a video file, not a live channel"}
    if kind:
        return {"status": "OK", "detail": "direct " + kind}
    return {"status": "WEBPAGE", "detail": ctype[:40] or "not audio or video data"}


ISO_DURATION = re.compile(r"P(?:(\d+(?:\.\d+)?)D)?(?:T(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?)?$")
TEMPLATE = re.compile(r"\$(RepresentationID|Bandwidth|Number|Time|)(%0\d+[dixX])?\$")


def seconds(duration):
    """xs:duration (PT1H2M3.5S, P1DT2H) in seconds; 0 when absent or not understood."""
    m = ISO_DURATION.match(duration or "")
    return sum(float(v or 0) * k for v, k in zip(m.groups(), (86400, 3600, 60, 1))) if m else 0.0


def fill(template, rep, number=None, time_=None):
    """A SegmentTemplate URL with its identifiers replaced; ValueError when one has no value."""
    def sub(m):
        if not m.group(1):
            return "$"
        v = {"RepresentationID": rep.get("id"), "Bandwidth": rep.get("bandwidth"), "Number": number, "Time": time_}[m.group(1)]
        if v is None:
            raise ValueError(f"no value for ${m.group(1)}$")
        return m.group(2) % int(v) if m.group(2) else str(v)
    return TEMPLATE.sub(sub, template)


def dash_segments(base, body, now=None):
    """(initialization URL or None, media segment URL, ContentProtection found) of the best video representation up
    to 1080p (audio when there is no video), in the last period. For a live manifest the media segment is three
    segments behind the live edge, computed from SegmentTimeline or from availabilityStartTime and the duration;
    for a static one, the first. SegmentList and single-file (SegmentBase) representations too. None when there
    is no representation. Raises ET.ParseError on a manifest that is not XML or declares a DTD, ValueError on a
    template that cannot be filled."""
    def tag(e):
        return e.tag.rsplit("}", 1)[-1]

    def kids(e, name):
        return [c for c in e if tag(c) == name]

    def join(b, e):
        u = next((c.text.strip() for c in kids(e, "BaseURL") if c.text and c.text.strip()), None)
        return urllib.parse.urljoin(b, u) if u else b

    if b"<!DOCTYPE" in body[:4096] or b"<!ENTITY" in body:
        raise ET.ParseError("DTD in a DASH manifest")  # a manifest never needs one; entities could expand
    root = ET.fromstring(body)
    live = root.get("type") == "dynamic"
    now = time.time() if now is None else now
    best, base = None, join(base, root)
    for period in kids(root, "Period")[-1:]:
        pbase = join(base, period)
        for aset in kids(period, "AdaptationSet"):
            abase = join(pbase, aset)
            for rep in kids(aset, "Representation"):
                kind = rep.get("mimeType") or aset.get("mimeType") or aset.get("contentType") or ""
                if "video" not in kind and "audio" not in kind:
                    continue
                h = int(rep.get("height") or aset.get("height") or 0)
                key = ("video" in kind, h <= 1080, h)
                if best is None or key > best[0]:
                    best = (key, period, aset, rep, join(abase, rep))
    if best is None:
        return None
    _, period, aset, rep, rbase = best
    drm = bool(kids(aset, "ContentProtection") or kids(rep, "ContentProtection"))
    tpl = (kids(rep, "SegmentTemplate") or kids(aset, "SegmentTemplate") or kids(period, "SegmentTemplate") or [None])[0]
    seglist = (kids(rep, "SegmentList") or kids(aset, "SegmentList") or [None])[0]
    if tpl is not None and tpl.get("media"):
        start, scale = int(tpl.get("startNumber", 1)), int(tpl.get("timescale", 1))
        init = tpl.get("initialization")
        timeline = kids(tpl, "SegmentTimeline")
        if timeline:
            segs, t = [], 0
            for e in kids(timeline[0], "S"):
                t = int(e.get("t", t))
                for _ in range(max(int(e.get("r", 0)), 0) + 1):
                    segs.append(t)
                    t += int(e.get("d"))
            i = max(len(segs) - 3, 0) if live else 0
            if not segs:
                return None
            media = fill(tpl.get("media"), rep, start + i, segs[i])
        else:
            d = int(tpl.get("duration", 0)) / scale
            if live and d > 0:
                ast = datetime.datetime.fromisoformat(root.get("availabilityStartTime", "1970-01-01T00:00:00Z").replace("Z", "+00:00"))
                elapsed = now - ast.timestamp() - seconds(period.get("start"))
                number = max(start, start + math.floor(elapsed / d) - 3)
            else:
                number = start
            media = fill(tpl.get("media"), rep, number, None)
        return (urllib.parse.urljoin(rbase, fill(init, rep)) if init else None), urllib.parse.urljoin(rbase, media), drm
    if seglist is not None:
        urls = [u.get("media") for u in kids(seglist, "SegmentURL") if u.get("media")]
        init = next((i.get("sourceURL") for i in kids(seglist, "Initialization") if i.get("sourceURL")), None)
        if not urls:
            return None
        pick = urls[max(len(urls) - 3, 0)] if live else urls[0]
        return (urllib.parse.urljoin(rbase, init) if init else None), urllib.parse.urljoin(rbase, pick), drm
    return None, rbase, drm  # SegmentBase or plain BaseURL: one file, its first bytes are media


def probe_dash(base, body, now=None):
    """A DASH manifest passes when its initialization segment and a real media segment of the chosen representation
    (near the live edge for a live one) both answer with media data (L4). Decoding is tools/check_streams.py's."""
    try:
        seg = dash_segments(base, body, now)
    except (ET.ParseError, ValueError, KeyError) as e:
        return {"status": "MANIFEST_FORMAT", "detail": f"DASH manifest: {e}"[:120]}
    if seg is None:
        return {"status": "MANIFEST_FORMAT", "detail": "DASH manifest without an audio or video segment"}
    init, segment, drm = seg
    if drm:
        return {"status": "DRM", "detail": "DASH with ContentProtection"}
    for what, url in (("initialization", init), ("media", segment)):
        if not url:
            continue
        code, _, ctype, data = fetch(url, 32768)
        if code == 204 or code == 200 and not data:
            return {"status": "EMPTY", "detail": f"DASH {what} segment without a body"}
        if code != 200:
            return {"status": "HTTP403" if code in (403, 451) else "SEGMENT" + str(code), "detail": f"DASH {what} segment"}
        if media(ctype, data) not in ("MP4", "TS") and data[:4] != b"\x1aE\xdf\xa3":  # fMP4/CMAF, TS or WebM
            return {"status": "SEGMENT_FORMAT", "detail": f"DASH {what} segment is not media"}
    return {"status": "OK", "detail": "DASH segments"}


def probe_hls(base, text, depth=0):
    """Check a real segment, falling back to lower video variants if the best one fails."""
    variants = re.findall(r"#EXT-X-STREAM-INF:([^\n]*)\n(?:#[^\n]*\n)*([^#\n][^\n]*)", text)
    if variants:
        if depth > 1:
            return {"status": "VARIANT_FORMAT", "detail": "master playlist nested twice"}

        def height(v):
            m = re.search(r"RESOLUTION=\d+x(\d+)", v[0])
            return int(m.group(1)) if m else 0

        def rate(v):
            m = re.search(r"[^-]BANDWIDTH=(\d+)", "," + v[0])
            return int(m.group(1)) if m else 0

        def codecs(v):
            m = re.search(r'CODECS="([^"]*)"', v[0])
            return m.group(1) if m else ""

        video = [v for v in variants if not codecs(v) or VIDEO.search(codecs(v))]
        if any(height(v) or codecs(v) for v in video):  # siblings describe their video: one that declares nothing is audio
            video = [v for v in video if height(v) or codecs(v)]
        if not video:
            return {"status": "AUDIO", "detail": "audio-only renditions"}
        fit = [v for v in video if height(v) <= 1080] or video
        failure, wary, retried = None, None, False
        for variant in sorted(fit, key=lambda v: (height(v), rate(v)), reverse=True):
            url = urllib.parse.urljoin(base, variant[1].strip())
            host = urllib.parse.urlsplit(url).hostname
            if host == wary:
                if retried:
                    continue
                retried = True
            code, final, ctype, body = fetch(url)
            if code in (403, 451):
                result = {"status": "HTTP403", "detail": "variant playlist"}
            elif code == 204 or code == 200 and not body:
                result = {"status": "EMPTY", "detail": "variant playlist without a body"}
            elif code != 200:
                result = {"status": "VARIANT" + str(code), "detail": "variant playlist"}
            elif not body.lstrip(WS).startswith(b"#EXTM3U"):
                result = {"status": "VARIANT_FORMAT", "detail": "not an HLS playlist"}
            else:
                result = probe_hls(final, playlist(body), depth + 1)
            result.setdefault("quality", " ".join(filter(None, [f"{height(variant)}p" if height(variant) else "", codecs(variant)])))
            if result["status"] == "OK":
                return result
            if failure is None:
                failure = result
                if result["status"] in THROTTLED:  # do not hammer a host that refuses or rate-limits: one more variant there at most
                    wary = host
        return failure

    keys = re.findall(r"#EXT-X-KEY:[^\n]*?METHOD=([A-Z0-9-]+)", text)
    drm = [k for k in keys if k not in ("NONE", "AES-128")]
    if drm:
        return {"status": "DRM", "detail": "HLS " + drm[0]}
    segments = [l.strip() for l in text.splitlines() if l.strip() and not l.startswith("#")]
    if not segments:
        return {"status": "EMPTY", "detail": "playlist without segments"}
    if PLACEHOLDER.search(urllib.parse.urlsplit(segments[-1]).path):
        return {"status": "SLATE", "detail": "the server plays a placeholder, not the channel"}
    if "#EXT-X-ENDLIST" in text:  # every list entry is a live channel: an ended playlist plays its last minute, then stops
        return {"status": "ENDED", "detail": "playlist ended (#EXT-X-ENDLIST)"}
    code, _, ctype, body = fetch(urllib.parse.urljoin(base, segments[-1]), 32768)
    if code == 204 or code == 200 and not body:
        return {"status": "EMPTY", "detail": "media segment without a body"}
    if code != 200:
        return {"status": "HTTP403" if code in (403, 451) else "SEGMENT" + str(code), "detail": "media segment"}
    if len(body) < 188:
        return {"status": "SEGMENT_FORMAT", "detail": "media segment too short"}
    if keys and keys[-1] == "AES-128":  # ciphertext cannot be sniffed: reject only what is plainly text or audio
        if ctype.lower().startswith(("text/html", "application/json")) or all(b in b"\t\n\r" or 32 <= b < 127 for b in body[:64]):
            return {"status": "SEGMENT_FORMAT", "detail": "server returned a page instead of media"}
        if ctype.lower().startswith("audio/"):
            return {"status": "AUDIO", "detail": "audio-only segments"}
        return {"status": "OK", "detail": "HLS AES-128"}
    kind = media(ctype, body)
    if kind is None:
        return {"status": "SEGMENT_FORMAT", "detail": "server returned a page instead of media"}
    if kind == "AAC":
        return {"status": "AUDIO", "detail": "audio-only segments"}
    return {"status": "OK", "detail": "HLS " + kind}


def interleave(urls):
    """Round robin over hosts, keeping the order within each: threads do not all wait on the same server."""
    by = collections.OrderedDict()
    for u in urls:
        by.setdefault(urllib.parse.urlsplit(u).hostname, []).append(u)
    out = []
    while by:
        for h in list(by):
            out.append(by[h].pop(0))
            if not by[h]:
                del by[h]
    return out


def probe_all(urls, workers=64, per_host=2, second=True):
    """At most 2 requests at a time per host (6 for Pluto's links: each opens its own session): lists point hundreds of
    channels at the same CDN. The failures are probed once more, one request per host, so a refusal caused by the burst
    (TVI's CDN answers 403) does not drop a channel."""
    gates = collections.defaultdict(lambda: threading.Semaphore(per_host), {h: threading.Semaphore(per_host * 3) for h in ("jmp2.uk", "epg.provider.plex.tv", "www.rakuten.tv")})
    done = [0]
    def one(u):
        with gates[urllib.parse.urlsplit(u).hostname]:
            try:
                r = probe(u)
            except Exception as e:
                r = {"status": "ERROR", "detail": type(e).__name__}
        done[0] += 1
        if done[0] % 100 == 0:
            print(f"  {done[0]}/{len(urls)}", file=sys.stderr, flush=True)
        return u, r
    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        results = dict(pool.map(one, interleave(urls)))
    if second:
        again = [u for u, r in results.items() if r["status"] not in ("OK", "YOUTUBE")]
        print(f"  second pass: {len(again)} failures", file=sys.stderr, flush=True)
        for u, r in probe_all(again, 32, 1, False).items():
            if r["status"] == "OK":
                results[u] = r
    return results


def host_of(url):
    return (urllib.parse.urlsplit(url).hostname or "").lower()


def bare_ip(url):
    try:
        ipaddress.ip_address(urllib.parse.urlsplit(url).hostname or "")
        return True
    except ValueError:
        return False


# iptv-org lists any public stream, re-streams of paid channels included: from it, only the free ad-supported (FAST)
# platforms and broadcast CDNs below are kept, or a channel served from a domain carrying its own name, or one whose
# official site shows that very stream (tools/provenance.py).
FAST_HOSTS = re.compile(r"(^|\.)(jmp2\.uk|amagi\.tv|wurl\.com|wurl\.tv|transmit\.live|getpublica\.com|frequency\.stream|"
                        r"otteravision\.com|tubi\.video|amazonaws\.com|zype\.com|klowdtv\.com|sofast\.tv|akamaized\.net|"
                        r"brightcove\.com|cloudfront\.net)$"
                        r"|^ncdn-live-bfm\.pfd\.sfr\.net$")  # BFM's channels on SFR's CDN, as Free-TV lists BFM TV
GENERIC_LABELS = {"live", "stream", "streams", "streaming", "hls", "cdn", "video", "edge", "origin", "media", "www", "play",
                  "player", "channels", "ott", "multimedia", "global", "prod", "linear", "tv", "web", "online", "server"}
SECOND_LEVEL = {"ac", "co", "com", "edu", "go", "gob", "gouv", "gov", "ne", "net", "or", "org"}  # example.com.br: three labels
# dynamic DNS and free hosting: nobody can tell who runs the server, and relays of paid channels live there
ANONYMOUS_HOSTS = re.compile(r"(^|\.)(duckdns\.org|dyndns\.(org|tv|info)|ddns\.net|dynu\.net|no-ip\.(org|com|biz)|servehttp\.com|hopto\.org|"
                             r"zapto\.org|sytes\.net|myftp\.org|alwaysdata\.net|workers\.dev|githubusercontent\.com|github\.com)$")
# channels sold by subscription, or free in France only: on a shared CDN, a stream of theirs is a relay. Their free
# spin-offs (beIN SPORTS XTRA, DAZN Combat, ESPN8 The Ocho...) are other channels and do not match.
PROTECTED = re.compile(r"^(?:sport ?tv ?[\d+]|(?:zona )?dazn(?: ?(?:\d|f1|laliga)|$)|eleven sports|"
                       r"be ?in (?:sports?|movies|series|drama)(?: ?(?:\d+|max|mena|english|premium|news|4k)|$)|canal ?\+|cine ?\+|ocs|eurosport|rmc sport|"
                       r"espn(?: ?\d| ?u| deportes| premium| extra| latin america| brazil)?(?: |$)|sky sports?|tnt sports|fox sports?|"
                       r"tf1|tmc|tfx|lci|m6|w9|6ter|france [2345](?!\d)|paris premi[eè]re|t[eé]va|disney|star (?:channel|crime|life|movies|comedy)|hbo|cmtv|"
                       r"sic(?: not[ií]cias| radical| mulher| k| caras)?$)(?![a-z])", re.I)
# operators' internal CDNs and known re-streamers: whatever list names them, the channel did not publish that address
RELAYS = re.compile(r"(^|\.)(cdn-redge\.media|omxx\.net|antik\.sk|netplus\.ch|ranapkz\.site|aynaott\.com|boldmss\.com|iptvperu\.tv|stmify\.com|rundle\.tv|"
                    r"giatvcdn\.com|sattvgo\.com\.br|tvnow247\.today|freem3u\.xyz|streambox\.fr|smartplaytv\.in|vavoo\.to)$")
# fan-made or unlicensed channels on a domain of their own: the name matches, the rights do not exist
UNLICENSED = {"toonamiaftermath.com", "thatsoretro.com", "x1co.com.br", "x1colegal.com"}
# a subscription service whose streams answer without the subscription (NBA and NHL AntenaPlay): open by mistake
SUBSCRIBERS = {"antenaplay.ro"}


# streaming providers that rent each broadcaster its own space: there, the channel's name in the host or the path is the customer's
HOSTING = re.compile(r"(^|\.)(infomaniak\.com|freecaster\.com|okast\.tv|streamakaci\.tv|live-kd\.com|creacast\.com|easybroadcast\.io|dvmr\.fr|mandarine\.media|"
                     r"hiway\.media|flumotion\.com|iptv-playoutcenter\.de|msvdn\.net|streamguys1\.com|hibridcdn\.net|digiteka\.com|zeop\.tv|plenitas\.pro|vju\.tv)$")


def registrable(host):
    """The domain somebody registered: rtp.pt for streaming-live.rtp.pt, tcm10.com.br for live.tcm10.com.br. shortcut:
    a short list of second-level labels, not the public suffix list; enough to compare a stream's host with a name or a site."""
    p = (host or "").lower().split(".")
    return ".".join(p[-3:] if len(p) > 2 and len(p[-1]) == 2 and p[-2] in SECOND_LEVEL else p[-2:])


# EU Council Regulation 2022/350 and its extensions forbid broadcasting RT and Sputnik in the EU, the internet included
SANCTIONED_NAME = re.compile(r"^(rt|russia today|sputnik)\b", re.I)
# since 2022-06: RTR Planeta, Rossiya 24, TV Centre; since 2022-12: NTV, Rossiya 1, REN TV, Pervy Kanal. By their servers: Turkey has an NTV too
SANCTIONED_HOST = re.compile(r"(^|\.)(rttv\.com|rt\.com|sputniknews\.com|ntv\.ru|smotrim\.ru|vgtrk\.com|ren\.tv|1tv\.(ru|com)|tvc\.ru)$")


def sanctioned(name, url):
    return bool(SANCTIONED_NAME.match(name.strip()) or SANCTIONED_HOST.search(urllib.parse.urlsplit(url).hostname or ""))


def official(name, url):
    """True when the host alone shows the channel's own stream: an official platform, or the channel's name in the domain
    itself. A name in a subdomain proves nothing (anyone can create espn.example.com)."""
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    domain = registrable(host)
    if "premium" in host or ANONYMOUS_HOSTS.search(host) or domain in UNLICENSED | SUBSCRIBERS:  # "premium": a subscriber CDN, open by mistake
        return False
    if FAST_HOSTS.search(host):
        return not PROTECTED.match(name.strip())
    n, label = re.sub(r"[^a-z0-9]", "", name.lower()), domain.split(".")[0]
    return len(label) >= 3 and label not in GENERIC_LABELS and (label in n or (len(n) >= 3 and n in label))


def hosted(name, url):
    """True for a channel at a known provider, under its own name: africa24.vedge.infomaniak.com, .../livecast/ik:canal9/manifest.m3u8."""
    host, n = host_of(url), re.sub(r"[^a-z0-9]", "", label(name)[0].lower())
    if not HOSTING.search(host) or PROTECTED.match(name.strip()):
        return False
    rented = host[: -len(registrable(host))] + urllib.parse.urlsplit(url).path.rsplit("/", 1)[0].lower()
    parts = {p for p in re.split(r"[^a-z0-9]+", rented)} | {re.sub(r"[^a-z0-9]", "", p) for p in rented.split("/")}
    return any(len(p) >= 3 and p not in GENERIC_LABELS and (p in n or (len(n) >= 4 and n in p)) for p in parts)


def base_id(tvg_id):
    return tvg_id.split("@")[0]


NORDIC = {"se", "dk", "no", "fi"}  # Pluto TV's Swedish channels, listed again for each neighbour: same programme and sound, other subtitles


def identity(tvg_id):
    """The channel behind a tvg-id: its quality feeds and the feed of its own country are the same programme, other feeds
    (@Arabic, @Brazil...) are not. Same rule in Reliability.kt (channelIdentity)."""
    base, _, feed = tvg_id.lower().partition("@")
    own = country(tvg_id)
    same = feed in ("", "sd", "hd", "fhd", "uhd", "4k", own) or own == "se" and feed in NORDIC
    return base if same else f"{base}@{feed}"


def reliability(record):
    """0 to 1: the share of a stream's last checks that worked, the recent ones counting more (half-life: 5 checks), less a
    tenth when its last minute of playback stalled. Unknown: 0.5, so a stream proven better passes first."""
    r = (record or {}).get("r", "")
    if not r:
        return 0.5
    weights = [0.5 ** (i / 5) for i in range(len(r))]
    score = sum(w for w, ok in zip(weights, reversed(r)) if ok == "1") / sum(weights)
    return round(max(0.0, score - (0.1 if record.get("status") == "UNSTABLE" else 0)), 2)


def choose(entries, previous, score):
    """The channel's entries, best first: reliability by steps of a quarter, then the input order. The address the last
    catalog gave first stays first while it works, unless another is clearly better (0.3): favourites follow an address."""
    ranked = sorted(entries, key=lambda c: -int(score(c["url"]) * 4))
    kept = next((c for c in ranked if c["url"] == previous), None)
    if kept and score(ranked[0]["url"]) - score(previous) < 0.3 and kept["probe"]["status"] in ("OK", "YOUTUBE"):
        ranked = [kept] + [c for c in ranked if c is not kept]
    return ranked


def group(entries):
    """Yields (best entry, up to 3 other working URLs) per channel. Identity is the tvg-id without a quality feed, never
    the display name: entries without a tvg-id stay on their own. The input order decides which entry is best."""
    groups = {}
    for c in entries:
        groups.setdefault(identity(c["id"]) or c["url"], []).append(c)
    used = set()
    for same in groups.values():
        same = [c for c in same if c["url"] not in used]
        if same:
            # the player cannot open a YouTube link, only the first entry may be one
            alts = [u for u in dict.fromkeys(c["url"] for c in same[1:] if c["probe"]["status"] == "OK") if u != same[0]["url"]][:3]
            used.add(same[0]["url"])  # an alternate may still be another channel's own stream
            yield same[0], alts


def keep_apart(items, address):
    """Takes out of a channel's fallbacks what another channel plays first: after a failure DW in English must not become DW in
    Spanish. address: what tells one stream from another (sources.address). Returns how many were taken out."""
    first, out = {address(i["u"]): identity(i.get("id", "")) or i["n"] for i in items}, 0
    for i in items:
        me = identity(i.get("id", "")) or i["n"]
        alts = [u for u in i.get("a", []) if first.get(address(u), me) == me]
        out += len(i.get("a", [])) - len(alts)
        if alts:
            i["a"] = alts
        else:
            i.pop("a", None)
    return out


def label(name):
    """Display name without list markers, and whether a list flags it geo-blocked (iptv-org "[Geo-blocked]", Free-TV Ⓖ)."""
    clean = re.sub(r"\s*[ⓈⒼⓎⒹ]\s*|\s*\((?:\d{3,4}[pi]|[^)]*Geo-blocked[^)]*)\)|\s*\[(?:Geo-blocked|Not 24/7)\]", "", name).strip()
    return clean, bool(re.search("Geo-blocked|Ⓖ", name))


def plain_name(name):
    """A name to compare: no accents, case, punctuation, quality or list marker."""
    n = unicodedata.normalize("NFKD", label(name)[0]).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9+]", "", re.sub(r"\b(hd|fhd|uhd|sd|4k|tv)\b", "", n)) or re.sub(r"[^a-z0-9+]", "", n)


def geo_flagged(entries):
    """Identities that any list flags geo-blocked, Free-TV included even though its entries never reach the catalog."""
    return {identity(c["id"]) for c in entries if c["id"] and label(c["name"])[1]}


def country(tvg_id):
    m = re.search(r"\.([a-z]{2})$", base_id(tvg_id))
    return m.group(1) if m else ""


ROW_ORDER = [("live", r) for r in ("pt", "fra", "por", "kids", "kids_int", "music", "news", "int", "other")] + \
            [(t, r) for t in ("sport", "docs", "movies", "series") for r in ("por", "fra", "int")]


def categories(lists, cand):
    """Gives each candidate its kinds of programmes: iptv-org's by tvg-id, and its own platform's."""
    cats = collections.defaultdict(set)  # tvg-id without feed -> iptv-org categories
    for c in lists["iptv-org"]:
        cats[base_id(c["id"])].update(c["group"].split(";"))
    for c in cand:
        c["cats"] = sorted(cats.get(base_id(c["id"]), set()) | ({c["group"]} if c["source"] not in ("M3UPT", "Officiel", "Free-TV", "iptv-org") else set())
                           | ({"News"} if c["group"] == "News" else set()) | ({"Documentary"} if c["group"].startswith("Documentaries") else set()))


# cartoons that are not for children, whatever "Animation" says: Pluto TV alone has two dozen South Park channels
GROWN_UP = re.compile(r"(?i)\bsouth park\b|\badult\b|\bdeath note\b|\bbeavis\b|\bfamily guy\b|\bfuturama\b|\brick (?:and|&) morty\b")


def row_of(c):
    """The catalog row of a candidate, by its kinds, its language and its country."""
    theme = next((THEMES[k] for k in c["cats"] if k in THEMES), None)
    if not theme and any(LIVE_ROWS.get(k) == "kids" for k in c["cats"]) and GROWN_UP.search(c.get("name", "")):
        theme = "series"  # the children's row is opened by children
    if theme:
        return theme, c["lang"] if c["lang"] in ("por", "fra") else "int"
    special = next((LIVE_ROWS[k] for k in c["cats"] if k in LIVE_ROWS), None)
    if c["lang"] not in ("por", "fra"):
        return "live", "news" if special == "news" else "kids_int" if special == "kids" else "int"
    if special in ("kids", "music"):
        return "live", special
    if {"Religious", "Shop", "Legislative"} & set(c["cats"]):
        return "live", "other"
    return "live", "pt" if country(c["id"]) == "pt" else "por" if c["lang"] == "por" else "fra"  # @BR feeds of a foreign channel: "por"


def item_of(c, alts=(), geo_ids=()):
    """The catalog's entry for a candidate that works."""
    name, geo = label(c["name"])  # geo: answered from here, but a list says it may not elsewhere
    item = {"n": name, "u": c["url"], "a": list(alts), "l": c["logo"], "s": c["source"], "id": c["id"], "q": c["probe"].get("quality", ""),
            "c": country(c["id"]), "geo": geo or c.get("geo", False) or identity(c["id"]) in geo_ids}
    return {k: v for k, v in item.items() if v or k not in ("a", "geo")}


def self_check():
    assert official("Pluto TV Cine", "https://jmp2.uk/plu-5f1.m3u8")
    assert official("France 24 Français", "https://live.france24.com/hls/live/x/master.m3u8")
    assert official("Real Madrid TV", "https://rmtv.akamaized.net/hls/live/2043153/rmtv-es-web/master.m3u8")
    assert not official("ESPN Latin America", "https://barinaslive1.boldmss.com/espn/index.m3u8")
    assert not official("Canal+ Sport (France)", "https://tv.streambox.fr/canalsport/index.m3u8")
    assert not official("Fox Sports News", "https://skynewsau-live-premium.akamaized.net/x.m3u8")
    assert not official("Live TV", "https://live.example.net/tv.m3u8")  # generic labels never count as the channel's own domain
    assert not official("TF1", "https://r.eu.cdn-redge.media/livehls/oil/freecdn/live/tf1/live.livx/playlist.m3u8")  # unofficial relay
    assert bare_ip("http://151.80.18.177:86/TF1_HD/index.m3u8") and not bare_ip("https://example.com/a.m3u8")
    assert official("BFM Lyon", "https://ncdn-live-bfm.pfd.sfr.net/shls/LIVE$BFM_LYON/index.m3u8")
    assert sanctioned("RT en français", "https://rt-fra.rttv.com/dvr/rtfrance/playlist.m3u8") and sanctioned("RT News", "https://rumble.com/x.m3u8")
    assert not any(sanctioned(n, "https://example.com/x.m3u8") for n in ("RTP 1", "RTL", "RTVE", "RTS Un", "Runtime"))
    assert not official("TMC", "https://viamotionhsi.netplus.ch/live/eds/tmc/browser-HLS8/tmc.m3u8")  # Swiss operator feed
    assert not official("TVCOM Maceio", "https://srv5.zcast.com.br/x.m3u8")  # ".com.br" is no proof for a name that contains "com"
    assert not official("NickOnline Bob Esponja", "https://bob.x1co.com.br/x.m3u8") and not official("ESPN", "https://espn.example.com/x.m3u8")  # anyone names a subdomain
    assert official("TCM 10 HD", "https://live.tcm10.com.br/x.m3u8") and official("RTP 1", "https://streaming-live.rtp.pt/x.m3u8")
    assert official("beIN SPORTS XTRA", "https://bein-xtra-bein.amagi.tv/x.m3u8") and not official("beIN SPORTS 1", "https://d1.cloudfront.net/x.m3u8")
    assert identity("PlutoTVSport.se@NO") == identity("PlutoTVSport.se@SE") == identity("PlutoTVSport.se") != identity("PlutoTVSport.de@IT")
    assert identity("MovieSphere.us@US") == identity("MovieSphere.us@HD") == "moviesphere.us" and identity("France24.fr@Arabic") == "france24.fr@arabic"
    assert not official("NBA AntenaPlay", "https://stream1.antenaplay.ro/nba/index.m3u8")
    assert not official("TV Grande Natal", "https://tvgrandenatal.duckdns.org/x.m3u8")  # dynamic DNS: nobody can tell whose
    assert hosted("Canal 9 (1080p)", "https://livehd.vedge.infomaniak.com/livecast/ik:canal9/manifest.m3u8") and hosted("Africa 24", "https://africa24.vedge.infomaniak.com/a/b.m3u8")
    assert not hosted("Canal 9", "https://cdn.example.com/canal9/x.m3u8") and not hosted("TF1", "https://tf1.vedge.infomaniak.com/a/b.m3u8")
    assert reliability({"r": "1"}) == 1 and reliability({}) == 0.5 and reliability({"r": "0000011111"}) > 0.6 > 0.4 > reliability({"r": "1111100000"})
    assert [e["url"] for e in choose([{"url": u, "probe": {"status": "OK"}} for u in "abc"], "b", {"a": 1, "b": 0.8, "c": 1}.get)] == ["b", "a", "c"]  # a small gap never moves a favourite
    assert choose([{"url": u, "probe": {"status": "OK"}} for u in "ab"], "b", {"a": 1, "b": 0.3}.get)[0]["url"] == "a"
    assert parse_json('{"countries": [{"name": "Spain", "ambits": [{"name": "Sport", "channels": [{"name": "A", "logo": "l", "epg_id": "A.TV", "options": [{"url": "https://a/x.m3u8"}, {"url": "rtmp://b"}]}]}]}]}', "t") \
        == [{"name": "A", "source": "t", "id": "A.TV", "url": "https://a/x.m3u8", "logo": "l", "group": "Sport", "headers": False, "drm": False}]
    assert parse_list('[{"channel": "A.fr", "feed": "HD", "title": "A", "url": "https://a/x.m3u8", "referrer": "r"}]', "t")[0]["id"] == "A.fr@HD"
    assert seconds("PT1H2M3.5S") == 3723.5 and seconds("P1DT1S") == 86401 and seconds(None) == 0
    assert fill("v_$RepresentationID$_$Number%05d$_$$.m4s", {"id": "720"}, 42) == "v_720_00042_$.m4s"
    mpd = b"""<MPD type="dynamic" availabilityStartTime="2026-01-01T00:00:00Z"><Period start="PT0S"><AdaptationSet mimeType="video/mp4">
      <SegmentTemplate timescale="1000" duration="2000" startNumber="1" initialization="i_$RepresentationID$.mp4" media="s_$Number$.m4s"/>
      <Representation id="hd" height="1080"/><Representation id="uhd" height="2160"/></AdaptationSet></Period></MPD>"""
    t0 = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc).timestamp()
    assert dash_segments("https://x/live/m.mpd", mpd, t0 + 100) == ("https://x/live/i_hd.mp4", "https://x/live/s_48.m4s", False)
    tl = mpd.replace(b'duration="2000" ', b"").replace(b'media="s_$Number$.m4s"/>', b'media="t_$Time$.m4s"><SegmentTimeline><S t="10" d="5" r="3"/></SegmentTimeline></SegmentTemplate>')
    assert dash_segments("https://x/m.mpd", tl)[1] == "https://x/t_15.m4s"  # segments at 10, 15, 20, 25: the third from the last
    for bad in (b'<!DOCTYPE x [<!ENTITY a "b">]><MPD/>', b"not xml"):
        try:
            dash_segments("https://x/m.mpd", bad)
            raise AssertionError("parsed")
        except ET.ParseError:
            pass
    assert fetch("file:///etc/passwd")[2] == "SCHEME" and not public_url("http://127.0.0.1:8080/x.m3u8") and not public_url("ftp://x/y")


def main():
    self_check()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--reuse", action="store_true", help="rebuild the outputs from tools/.cache without any request")
    ap.add_argument("--full", action="store_true", help="probe every stream again, not only new ones and those older than a day")
    ap.add_argument("--out", type=Path, help="write catalog.json and SOURCES.md there instead of the repository (tools/maintain.py)")
    ap.add_argument("--previous", type=Path, help="the last good catalog (default: the one being replaced): its addresses stay first while they work")
    ap.add_argument("--history", type=Path, default=CACHE / "health/history-home-pt.json", help="results of tools/check_streams.py, for the ranking")
    ap.add_argument("--proven", action="store_true", help="leave out every stream whose last check in --history failed, those already in the catalog included")
    ap.add_argument("--allow-private", action="store_true", help="lab only: let lists reach localhost and LAN test servers")
    args = ap.parse_args()
    global ALLOW_PRIVATE
    ALLOW_PRIVATE = args.allow_private
    import sources  # the Source Discovery Engine (tools/sources.py): one adapter per list
    CACHE.mkdir(parents=True, exist_ok=True)
    lists, cand = sources.discover_all(refresh=not args.reuse)
    categories(lists, cand)

    results_file = CACHE / "probe.json"
    old = json.loads(results_file.read_text()) if results_file.is_file() else {}
    if args.reuse:
        results = old
    else:  # incremental: only new streams and results older than a day are probed again; unlisted URLs expire
        # a stream no rule authorises is not even opened, except those of the report's main channels
        urls = sorted({c["url"] for c in cand if c["url"].startswith("http") and not c["drm"]
                       and (c["authorised"] or c["source"] == "Free-TV" or base_id(c["id"]).lower() in MAIN_CHANNELS)})
        now = round(time.time())

        def due(r):
            return now - r.get("t", 0) > (RESULT_MAX_AGE if r.get("status") in ("OK", "YOUTUBE") else FAILED_MAX_AGE)
        stale = [u for u in urls if args.full or due(old.get(u, {}))]
        print(f"probing {len(stale)} of {len(urls)} streams ({len(cand)} candidates)...", file=sys.stderr)
        results = {u: old[u] for u in urls if u in old}
        for u, r in probe_all(stale).items():
            ok = r["status"] in ("OK", "YOUTUBE")
            results[u] = {**r, "t": now, "ok": now if ok else old.get(u, {}).get("ok", 0), "r": (old.get(u, {}).get("r", "") + ("1" if ok else "0"))[-30:]}
        results_file.write_text(json.dumps(results, indent=0, sort_keys=True))
    for c in cand:
        c["probe"] = {"status": "DRM", "detail": "DRM key in the playlist"} if c["drm"] else \
            results.get(c["url"]) or {"status": "NOT_AUTHORISED" if c["url"].startswith("http") else "UNSUPPORTED", "detail": "not opened"}

    # catalog: working streams only, official-looking hosts only, one card per channel with its other streams as fallbacks
    out = args.out / "catalog.json" if args.out else ROOT / "hub/src/main/assets/catalog.json"
    before = args.previous or out
    last = {identity(i.get("id", "")) or i["u"]: i["u"] for r in (json.loads(before.read_text("utf-8"))["rows"] if before.is_file() else []) for i in r["items"]}
    listed = set(last.values())
    shipped = datetime.datetime.fromisoformat(json.loads(before.read_text("utf-8"))["checked"]).timestamp() if listed else 0  # they worked that day
    played = json.loads(args.history.read_text("utf-8")) if args.history.is_file() else {}

    def usable(c):  # provenance first (the adapter's authorised(): a gate, not a score), then a working probe, or one less than two days old
        if c["url"] not in listed and played.get(c["url"], {}).get("played", {}).get("status") in ("ENDED", "SLATE", "NO_SOUND", "CODEC"):
            return False  # a newcomer that answers and does not play
        if args.proven and played.get(c["url"], {}).get("r", "1").endswith("0"):
            return False
        return c["authorised"] and (c["probe"]["status"] in ("OK", "YOUTUBE") or
                                    c["url"] in listed and time.time() - (c["probe"].get("ok") or shipped) < GRACE * (3 if c["source"] == "Officiel" else 1))

    def score(url):  # a minute of real playback says more than a probe
        return reliability(played.get(url) or results.get(url))
    order = {n: i for i, n in enumerate(lists)}  # the order of sources.PUBLIC
    rows = collections.defaultdict(list)
    geo_ids = geo_flagged(cand)
    # an HLS stream before a DASH one of the same channel: HLS media segments are checked here, DASH ones are not (an MPD
    # and its init segment only), and M3UPT moved several HLS channels to DASH in December 2026; stable sort otherwise
    dash = lambda c: c["probe"].get("detail", "").startswith("DASH")
    same = collections.defaultdict(list)
    abroad = lambda c: "@" in c["id"] and c["id"].lower().rpartition("@")[2] in NORDIC - {country(c["id"])}  # the channel's own feed gives its name
    for c in sorted((c for c in cand if usable(c)), key=lambda c: (c["probe"]["status"] not in ("OK", "YOUTUBE"), dash(c), order[c["source"]], abroad(c))):
        same[identity(c["id"]) or c["url"]].append(c)
    for c, alts in group([c for k, l in same.items() for c in choose(l, last.get(k), score)]):
        rows[row_of(c)].append(item_of(c, alts, geo_ids))
    keep_apart([i for items in rows.values() for i in items], sources.address)
    today = datetime.date.today().isoformat()
    catalog = {"checked": today, "at": round(time.time()), "rows": [{"cat": t, "row": r, "items": rows[(t, r)]} for t, r in ROW_ORDER if rows[(t, r)]]}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(catalog, ensure_ascii=False, separators=(",", ":")) + "\n")

    # report
    md = [f"# Free sources checked on {today}", "",
          "Generated by `tools/probe_streams.py` from the network the TV uses (Portugal). A stream counts as working when its",
          "playlist, its best video variant up to 1080p (or, when that one fails, a lower one) and a media segment all answer",
          "to a plain request: no Referer, no browser user agent, no DRM key. The segment must be audio/video data (MPEG-TS,",
          "fMP4, MPEG-PS), not a page; a video file instead of a live stream, an ended playlist and an audio-only stream are",
          "refused. A DASH stream must have no DRM and answer with a real media segment. An AES-128 segment cannot be sniffed:",
          "it only has to be binary. This is level L4; pictures, sound and two minutes of playback are checked by",
          "`tools/check_streams.py` (FFmpeg) and by the app's own player (docs/PLAYBACK-RELIABILITY.md).", "",
          "Rights come first: a stream no rule authorises is not opened at all. From M3UPT (MIT) and TDTChannels (Apache-2.0),",
          "which only accept broadcasters' own streams, entries are taken as listed, operators' relays excepted. From iptv-org",
          "(Unlicense), which lists any public stream, only those of an official free platform (Pluto TV, Samsung TV Plus, Amagi,",
          "Wurl...), of the channel's own domain or its official site's, or shown by its official site (`tools/provenance.json`).",
          "The line-ups of LG Channels, Samsung TV Plus, Free Live Sports and the other TV makers' platforms are taken from the hosts",
          "such platforms use, never under a pay channel's name; of the last two, only the sport channels.",
          "Free-TV states no licence: none of its entries is copied, the TV downloads that list itself (public lists). Pluto TV's",
          "channels, TVI's and LCI are opened on their own server with this line's true location, never through a foreign redirector.", "",
          "Each channel keeps up to 3 other working streams of the same channel as fallbacks: same tvg-id, quality feeds (@SD,",
          "@HD...) merged, other feeds such as languages kept apart, never matched by name. The most reliable comes first; a",
          "channel that worked less than four days ago stays listed.", "",
          "| List | Entries | Candidates | Authorised | Opened | Working | DRM | In the catalog |", "|---|---|---|---|---|---|---|---|"]
    in_catalog = collections.Counter(i["s"] for r in catalog["rows"] for i in r["items"])
    for n in lists:
        mine = [c for c in cand if c["source"] == n]
        ok = sum(1 for c in mine if c["probe"]["status"] in ("OK", "YOUTUBE"))
        md.append(f"| {n} | {len(lists[n])} | {len(mine)} | {sum(c['authorised'] for c in mine)} | {sum(c['probe']['status'] not in ('NOT_AUTHORISED', 'UNSUPPORTED', 'DRM') for c in mine)} "
                  f"| {ok} | {sum(1 for c in mine if c['probe']['status'] == 'DRM')} | {in_catalog[n]} |")
    md += ["", "Candidates: every Portuguese and French channel; news, kids, sport, documentary and general channels in English,",
           "Spanish, German, Italian and Arabic; film and series channels in English and Spanish.", "",
           "| Why a candidate may be used | Streams | Working |", "|---|---|---|"]
    why = collections.Counter(c["rights"] or "nothing shows it is the broadcaster's own: left out" for c in cand if c["source"] != "Free-TV")
    plays = collections.Counter(c["rights"] for c in cand if c["authorised"] and c["probe"]["status"] in ("OK", "YOUTUBE"))
    md += [f"| {k} | {n} | {plays[k] or '-'} |" for k, n in why.most_common()]
    md += ["", "## Failure classes", "",
           "EMPTY: HTTP 204 or an empty body or playlist. WEBPAGE: answered 200 with something that is not a stream.",
           "SEGMENT_FORMAT: the segment is a page, JSON or a playlist. AUDIO: audio-only. VARIANT_FORMAT: a variant is not an",
           "HLS playlist. MANIFEST_FORMAT: a DASH manifest that is not XML. UNREACHABLE: DNS, TLS, refused connection or",
           "timeout on the first request. HTTP403: refused",
           "(403 or 451) at any step. HTTPnnn, VARIANTnnn, SEGMENTnnn: that HTTP status (VARIANT0, SEGMENT0 = timeout).",
           "ENDED: a finished playlist or a video file. OFFLINE: a YouTube channel that is not live.", "",
           "| Result | Streams |", "|---|---|"]
    for status, n in collections.Counter(c["probe"]["status"] for c in cand if c["probe"]["status"] != "NOT_AUTHORISED").most_common():
        md.append(f"| {status} | {n} |")
    md += ["", "## Catalog rows", "", "| Category | Row | Channels | Fallback streams |", "|---|---|---|---|"]
    md += [f"| {r['cat']} | {r['row']} | {len(r['items'])} | {sum(len(i.get('a', [])) for i in r['items'])} |" for r in catalog["rows"]]
    md += ["", "## Portuguese and French channels that did not pass", "",
           "| Channel | List | Result | Declares browser headers |", "|---|---|---|---|"]
    for c in cand:
        if c["source"] != "iptv-org" and c["lang"] in ("por", "fra") and c["probe"]["status"] not in ("OK", "YOUTUBE"):
            md.append(f"| {c['name']} | {c['source']} | {c['probe']['status']} ({c['probe']['detail']}) | {'yes' if c['headers'] else 'no'} |")
    md += ["", "## Main channels", "",
           "Every stream of these channels in the three lists, by tvg-id. A stream that answers counts for the catalog only from an",
           "official host; an unofficial relay (operator CDN, bare IP) that answers is listed as such and never used.", "",
           "| Channel | Verdict | Streams (list: result) |", "|---|---|---|"]
    in_hub = {identity(i["id"]) for r in catalog["rows"] for i in r["items"]}

    def official_host(c):  # the host's provenance alone, Free-TV included: the report's wording, not the app's gate
        return not bare_ip(c["url"]) and not RELAYS.search(host_of(c["url"])) and (c["source"] == "Free-TV" or c["authorised"])
    for tid, title in MAIN_CHANNELS.items():
        mine = [c for c in cand if base_id(c["id"]).lower() == tid]
        works = [c for c in mine if c["probe"]["status"] == "OK"]
        statuses = {c["probe"]["status"] for c in mine}
        verdict = ("working (in the catalog)" if any(identity(c["id"]) in in_hub for c in mine) else
                   "working from an official host, IPTV section only (Free-TV is not copied)" if any(map(official_host, works)) else
                   "no authorised stream: only unofficial relays answer" if works else
                   "DRM: official app only" if "DRM" in statuses else
                   "refused from here (403: geo-blocking or access control)" if "HTTP403" in statuses else
                   "unavailable" if mine else "not verified: no stream in the lists")
        streams = "; ".join(f"{c['source']}: {c['probe']['status']}{'' if official_host(c) or c['probe']['status'] != 'OK' else ' (relay)'}" for c in mine)
        md.append(f"| {title} | {verdict} | {streams or '-'} |")
    (args.out or ROOT / "docs").mkdir(parents=True, exist_ok=True)
    ((args.out or ROOT / "docs") / "SOURCES.md").write_text("\n".join(md) + "\n")
    total = sum(len(r["items"]) for r in catalog["rows"])
    assert total > 0, "empty catalog: probe failed or the lists changed format"
    print(f"catalog: {total} channels in {len(catalog['rows'])} rows -> {out}; report -> SOURCES.md")


if __name__ == "__main__":
    main()
