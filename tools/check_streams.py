#!/usr/bin/env python3
"""Checks the channels IPTV4FREE carries, from the network this runs on: run it at home for the TV's view.

Fast check of every URL (catalog, its alternates, the IPTV4FREE lists when given): playlist, best variant and the first
bytes of a segment, as tools/probe_streams.py does for the catalog. Deep check of the priority channels (Portugal,
France, sport, kids, documentaries) that pass it: FFmpeg reads and decodes the stream for --seconds (120 by default),
which gives the time to the first picture, the stalls a player with Media3's default buffers would show, segment and
decoding errors, picture size, measured bit rate, answer time and delay behind live, the codecs against the TV's
decoders, whether a live playlist keeps moving, and a frozen or black picture (a "not available" card is not the
channel). --frames keeps two pictures of each stream, to see that it is the channel it claims to be. An HTTP 200
alone never counts as working.

    python3 tools/check_streams.py --lists ~/.local/state/iptv4free/lab/assets/tv        # every channel, deep check of the priority ones
    python3 tools/check_streams.py --lists ~/.local/state/iptv4free/lab/assets/tv --only sport --seconds 120
    python3 tools/check_streams.py --catalog-only --no-deep --vantage github-actions   # the scheduled CI job

Writes in --out: <vantage>.json (this run), history-<vantage>.json (last 30 results per URL, outages, reliability
score), health-<vantage>.json (URL hashes and status only, read by the app) and report-<vantage>.md. A run whose
working count falls below 70 % of the previous run on the same URLs is kept apart as suspect-<vantage>.json and the
previous files stay in place: exit code 3. Standard library and ffmpeg only.
"""
import argparse, collections, concurrent.futures, datetime, functools, hashlib, json, re, socket, subprocess, sys, tempfile, threading, time, urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import probe_streams as ps  # noqa: E402  (same folder; reused, not copied)

OUT = ps.CACHE / "health"
SPORT = re.compile(r"(?i)sport|desport|futebol|football|soccer|eleven|dazn|bein|benfica|canal 11|nba|nfl|ufc|wwe|golf|"
                   r"tennis|motor|racing|fight|boxing|olymp")
# decoders of the TCL TV (media_codecs*.xml read over ADB on 2026-12-13) plus Android's software ones
TV_CODECS = {"h264", "hevc", "mpeg2video", "mpeg4", "h263", "av1", "vp8", "vp9", "vvc",
             "aac", "mp3", "mp2", "ac3", "eac3", "ac4", "dts", "opus", "vorbis", "flac", "pcm_s16le"}
NOT_ON_TV = re.compile(r"(?i)high 10|high 4:2:2|high 4:4:4|4:2:2|4:4:4")
WORKING = {"OK", "PLAYS", "UNSTABLE", "DECODES"}  # plays, possibly with stalls (DECODES: DASH, one segment); NO_SOUND, CODEC, ENDED, SLATE and failures do not
HARD = {"HTTP404", "HTTP410", "DNS", "EMPTY", "WEBPAGE", "DRM", "NOT_MEDIA", "CODEC"}  # true from any network
KEEP = 30  # results kept per URL
LOCAL = "LOCAL"  # this computer's network failed during the check: says nothing about the stream, kept out of every count
CANARIES = ("one.one.one.one", "dns.google")
# real failures only: FFmpeg also logs "End of file" / "Will reconnect" when a CDN closes a kept-alive connection and it
# opens a new one at once (BFM's CDN, 15 times a minute on 2026-12-13), which a player never shows
SEG_ERR = re.compile(r"(?i)failed to open segment|failed to reload playlist|server returned [45]\d\d|http error [45]\d\d|"
                     r"timed out|connection reset")
DEC_ERR = re.compile(r"(?i)error while decoding|decode_slice_header error|concealing|non-existing pps|missing picture|"
                     r"invalid nal|corrupt decoded frame|left block unavailable|error splitting the input")


def url_key(url):
    """What the app's health file names a URL by: the URL itself is never published (the TV lists stay out of git)."""
    return hashlib.sha1(url.encode()).hexdigest()[:12]


def inventory(lists=None, catalog_only=False, catalog=ps.ROOT / "hub/src/main/assets/catalog.json"):
    """One entry per list entry and per catalog URL: name, tvg-id, list, row, priority."""
    out = []
    for r in json.loads(Path(catalog).read_text())["rows"]:
        for i in r["items"]:
            prio = r["cat"] in ("sport", "docs") or r["row"] in ("pt", "fra", "por", "kids") or i.get("c") in ("pt", "fr")
            for n, u in enumerate([i["u"]] + i.get("a", [])):
                out.append({"name": i["n"], "url": u, "id": i.get("id", ""), "list": "catalog" if n == 0 else "alternate",
                            "row": f'{r["cat"]}/{r["row"]}', "prio": prio, "geo": i.get("geo", False), "country": i.get("c", "")})
    for f in () if catalog_only or not lists else ("portugal", "france", "monde"):
        p = Path(lists) / f"{f}.m3u"
        if p.is_file():
            for e in ps.parse_m3u(p.read_text("utf-8", "replace"), f):
                out.append({"name": e["name"], "url": e["url"], "id": e["id"], "list": f, "row": e["group"].split(";")[0],
                            "prio": f != "monde" or bool(SPORT.search(e["group"] + " " + e["name"])), "headers": e["headers"]})
    return out


PRIORITY_BRANDS = re.compile(r"(?i)^(?:[a-z]{2,3} *[-:|] *)?(?:sport[ ._-]*tv|dazn|be[ ._-]*in[ ._-]*sports?)(?![a-z])")


def priority_brand(name, cid=""):
    """Prioritise research and playback of eligible entries only. Never confer access by brand."""
    return bool(PRIORITY_BRANDS.search(name) or PRIORITY_BRANDS.search(cid))


def rank(e):
    """Deep-check order: Portugal, then France, then sport."""
    pt = e["list"] == "portugal" or e["row"].endswith(("/pt", "/por")) or ps.country(e["id"]) == "pt" or e.get("country") == "pt"
    fr = e["list"] == "france" or e["row"].endswith("/fra") or ps.country(e["id"]) == "fr" or e.get("country") == "fr"
    return 0 if pt else 1 if fr else 2


def matches_priority(e, only):
    """Priority rows overlap: Portuguese and French sport must also be tested by --only sport."""
    if only is None:
        return True
    if only == "sport":
        return e["row"].startswith("sport/") or (e["list"] not in ("catalog", "alternate") and bool(SPORT.search(e["row"] + " " + e["name"])))
    return rank(e) == (0 if only == "pt" else 1)


def expanded_priority(entries, baseline):
    """Only Portuguese/sports channel identities with a new URL; retain their fallback group."""
    key = lambda e: ps.identity(e["id"]) or e["url"]
    prior = {(key(e), e["url"]) for e in baseline}
    changed = {key(e) for e in entries if (rank(e) == 0 or matches_priority(e, "sport"))
               and (key(e), e["url"]) not in prior}
    return [{**e, "prio": True} for e in entries if key(e) in changed]


def cause(status, detail):
    """Fast-check failure in plain classes: DNS, TLS, REFUSED, TIMEOUT, RESET, CDN, or the probe's own status."""
    if status != "UNREACHABLE":
        return status
    d = detail.lower()
    return ("DNS" if "gaierror" in d else "TLS" if "ssl" in d or "certificate" in d else "REFUSED" if "refused" in d
            else "TIMEOUT" if "timeout" in d else "PRIVATE" if "privateaddress" in d else "RESET" if "reset" in d else "CDN" if "disconnected" in d or "incomplete" in d
            else "UNREACHABLE")


def family(status):
    """What a result says, four things never to be mixed up: it plays, the stream is at fault (technical), access is
    refused (rights or territory), it is protected (drm), or the way to it failed (network: its server; local: this line)."""
    if status in WORKING:
        return "plays"
    if status == "DRM":
        return "drm"
    if status == LOCAL:
        return "local"
    if status in ("HTTP401", "HTTP403", "HTTP451", "PRIVATE", "NOT_AUTHORISED", "SEGMENT401"):
        return "access"
    if status in ("DNS", "TLS", "REFUSED", "TIMEOUT", "RESET", "CDN", "UNREACHABLE", "HTTP429", "VARIANT0", "SEGMENT0") or re.fullmatch(r"(HTTP|VARIANT|SEGMENT)5..", status):
        return "network"
    return "technical"


def _attrs(s):
    return {k: v.strip('"') for k, v in re.findall(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)', s)}


class PlutoUnavailable(OSError):
    """The channel ID is never a fallback URL for FFmpeg."""


def variant(url):
    """(video playlist, separate audio playlist or None, is HLS): the variant Media3 settles on with a good line, up to 1080p."""
    code, final, _, body = ps.fetch(url)
    if code != 200 or not body.lstrip(ps.WS).startswith(b"#EXTM3U"):
        if ps.PLUTO_LINK.match(url):
            raise PlutoUnavailable(f"HTTP{code}" if code >= 400 else "NOT_MEDIA" if code else "UNREACHABLE")
        return url, None, False
    text = ps.playlist(body)
    audio = {}
    for m in re.finditer(r"#EXT-X-MEDIA:([^\n]*)", text):
        a = _attrs(m.group(1))
        if a.get("TYPE") == "AUDIO" and a.get("URI") and (a.get("GROUP-ID") not in audio or a.get("DEFAULT") == "YES"):
            audio[a.get("GROUP-ID")] = urllib.parse.urljoin(final, a["URI"])
    best = None
    for inf, uri in re.findall(r"#EXT-X-STREAM-INF:([^\n]*)\n(?:#[^\n]*\n)*([^#\n][^\n]*)", text):
        a = _attrs(inf)
        h = int(a["RESOLUTION"].split("x")[-1]) if re.fullmatch(r"\d+x\d+", a.get("RESOLUTION", "")) else 0
        bw = int(a["BANDWIDTH"]) if a.get("BANDWIDTH", "").isdigit() else 0
        if h <= 1080 and (best is None or bw > best[0]):
            best = (bw, urllib.parse.urljoin(final, uri.strip()), audio.get(a.get("AUDIO")))
    return (best[1], best[2], True) if best else (final, None, True)


def behind_live(text, now=None):
    """Seconds between the end of a media playlist and now, by its last #EXT-X-PROGRAM-DATE-TIME; None when it gives none
    (or a clock that is hours off: some channels stamp their local time as UTC)."""
    stamp, end = None, 0.0
    for line in text.splitlines():
        if line.startswith("#EXT-X-PROGRAM-DATE-TIME:"):
            try:
                stamp, end = datetime.datetime.fromisoformat(re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", line.split(":", 1)[1].strip().replace("Z", "+00:00"))), 0.0
            except ValueError:
                stamp = None
        elif line.startswith("#EXTINF:") and (m := re.match(r"#EXTINF:([\d.]+)", line)):
            end += float(m.group(1))
    if stamp is None or stamp.tzinfo is None:
        return None
    delay = (now or time.time()) - stamp.timestamp() - end
    return round(delay, 1) if -30 <= delay <= 900 else None


def sequence(url, seen=None):
    """(media sequence, is VOD) of a media playlist, or (None, False); [seen] receives the server's answer time and the
    playlist's delay behind live."""
    t0 = time.monotonic()
    code, _, _, body = ps.fetch(url)
    text = body.decode("utf-8", "replace") if code == 200 else ""
    if seen is not None:
        seen.update(answer_ms=round((time.monotonic() - t0) * 1000), delay=behind_live(text))
    m = re.search(r"#EXT-X-MEDIA-SEQUENCE:\s*(\d+)", text)
    return (int(m.group(1)) if m else None), "#EXT-X-ENDLIST" in text


def spans(err, what, media):
    """Seconds FFmpeg's freezedetect, blackdetect or silencedetect found, one still open at the end included."""
    total, start = 0.0, None
    for line in err:
        for word, value in re.findall(rf"{what}_(start|duration): ?([\d.]+)", line):
            if word == "start":
                start = float(value)
            else:
                total, start = total + float(value), None
    return round(min(total + (max(media - start, 0) if start is not None else 0), media), 1)


def stalls(samples, start=1.0, resume=2.0):
    """Stalls a player would show, from (wall s, media s decoded) samples: playback starts with `start` s buffered (Media3's
    bufferForPlaybackMs), each stall ends with `resume` s buffered (bufferForPlaybackAfterRebufferMs). (count, seconds)."""
    state, pos, last, count, stalled = "wait", 0.0, None, 0, 0.0
    for wall, media in samples:
        dt = 0.0 if last is None else wall - last
        last = wall
        if state == "wait":
            if media >= start:
                state = "play"
        elif state == "play":
            pos += dt
            if pos > media + 0.25:  # finer than the 0.5 s sampling is noise
                stalled += pos - media
                pos, state, count = media, "stall", count + 1
        else:
            stalled += dt
            if media - pos >= resume:
                state = "play"
    return count, round(stalled, 1)


def segments(text):
    """(first sequence number, target duration, [(seconds, address, comes after a discontinuity)]) of a media playlist."""
    seq = re.search(r"#EXT-X-MEDIA-SEQUENCE:\s*(\d+)", text)
    target = re.search(r"#EXT-X-TARGETDURATION:\s*(\d+)", text)
    out, duration, broken = [], 0.0, False
    for line in map(str.strip, text.splitlines()):
        if m := re.match(r"#EXTINF:\s*([\d.]+)", line):
            duration = float(m.group(1))
        elif line == "#EXT-X-DISCONTINUITY":
            broken = True
        elif line and not line.startswith("#"):
            out.append((duration, line, broken))
            duration, broken = 0.0, False
    return int(seq.group(1)) if seq else 0, int(target.group(1)) if target else 6, out


def follow(video, seconds, get=None, clock=time.monotonic, sleep=time.sleep):
    """Continuity without FFmpeg's clock: the playlist and its segments, fetched in order as Media3 does (three target
    durations behind the live edge). Where a channel changes source (#EXT-X-DISCONTINUITY: Pluto TV's breaks) the
    timestamps jump by hours; a player starts a new timeline there, FFmpeg waits or drops the pictures, and the measure
    shows a stall nobody sees. Returns stalls, seconds stalled, seconds of media, breaks crossed, segments that failed."""
    get = get or (lambda u, limit=ps.LIMIT: ps.fetch(u, limit))
    t0, media, last, breaks, failed, samples = clock(), 0.0, None, 0, 0, [(0.0, 0.0)]
    while media < seconds and clock() - t0 < seconds + 15:
        code, final, _, body = get(video)
        first, target, segs = segments(body.decode("utf-8", "replace")) if code == 200 else (0, 6, [])
        if last is None and segs:
            behind = 0.0
            for i in range(len(segs) - 1, -1, -1):
                behind += segs[i][0]
                last = first + i - 1
                if behind >= 3 * target:
                    break
        new = [(first + i, s) for i, s in enumerate(segs) if last is not None and first + i > last]
        for n, (duration, uri, broken) in new:
            code, _, _, body = get(urllib.parse.urljoin(final, uri), 64 << 20)
            now = clock() - t0
            samples.append((now, media))  # what was there just before: the buffer may have run dry while this one came
            if code == 200 and body:
                media += duration
                breaks += broken
            else:
                failed += 1
            samples.append((now, media))
            last = n
            if media >= seconds:
                break
        if not new:
            sleep(target / 2)
    samples.append((clock() - t0, media))
    count, stalled = stalls(samples)
    return {"stalls": count, "stalled": stalled, "media": round(media, 1), "breaks": breaks, "seg_errors": failed}


def ffmpeg_failure(err):
    """Why FFmpeg could not start a stream, from its log."""
    t = re.sub(r"https?://\S+", "", "\n".join(err).lower())  # an address may hold any word ("x-plex-drm=")
    for pattern, kind in ((r"server returned 403|http error 403|server returned 401", "HTTP403"), (r"server returned 404|http error 404", "HTTP404"),
                          (r"server returned 410", "HTTP410"), (r"server returned 400", "HTTP400"), (r"server returned 429", "HTTP429"), (r"server returned 5\d\d|http error 5\d\d", "HTTP5XX"),
                          (r"failed to resolve|nodename nor servname|name or service not known", "DNS"),
                          (r"ssl|tls|certificate", "TLS"), (r"connection refused", "REFUSED"), (r"timed out", "TIMEOUT"),
                          (r"drm|encrypted|cenc", "DRM"), (r"invalid data found|could not find codec parameters", "NOT_MEDIA")):
        if re.search(pattern, t):
            return kind
    return "NO_PICTURE"


def streams(err):
    """Codec, profile and size of the streams FFmpeg decoded (its 'Stream mapping' lines joined to the input ones)."""
    info, used = {}, []
    for line in err:
        m = re.match(r"\s*Stream #(\d+):(\d+)[^:]*: (Video|Audio): (\w+)(?: \(([^)]*)\))?(.*)", line)
        if m and "->" not in line:
            size = re.search(r", (\d{2,5})x(\d{2,5})", m.group(6))
            fps = re.search(r", ([\d.]+) fps", m.group(6))
            info.setdefault((m.group(1), m.group(2)), {"type": m.group(3).lower(), "codec": m.group(4), "profile": m.group(5) or "",
                                                       "size": f"{size.group(1)}x{size.group(2)}" if size else "",
                                                       "fps": float(fps.group(1)) if fps else 0.0})
        m = re.match(r"\s*Stream #(\d+):(\d+) -> #0:\d+", line)
        if m and (m.group(1), m.group(2)) in info:
            used.append(info[(m.group(1), m.group(2))])
    return used


def local_network_ok(resolve=socket.getaddrinfo):
    """True when this computer resolves well-known names: a DNS failure is then the stream's host, not the line."""
    for name in CANARIES:
        try:
            resolve(name, 443)
            return True
        except OSError:
            pass
    return False


def level(fast, deep=None):
    """The validation ladder (docs/PLAYBACK-RELIABILITY.md): L2 connected, L3 manifest read, L4 segments are media,
    L5 decoded, L6 a minute of continuous playback. L0/L1 (listed, provenance) belong to the inventory and L7 to a
    test on the TV: never set here. An HTTP 200 alone is L2 at most."""
    d = (deep or {}).get("status")
    if d == "PLAYS":
        return "L6"
    if d in ("UNSTABLE", "NO_SOUND", "DECODES", "ENDED", "SLATE") or d == "CODEC" and (deep or {}).get("frames"):
        return "L5"
    if fast == "OK":
        return "L4"
    if fast in ("EMPTY", "SEGMENT_FORMAT", "VARIANT_FORMAT", "VARIANT") or fast.startswith(("SEGMENT", "VARIANT")):
        return "L3"
    if fast in ("DNS", "TLS", "REFUSED", "TIMEOUT", "RESET", "CDN", "UNREACHABLE", "PRIVATE", "YOUTUBE"):
        return "L0"
    return "L2"  # answered: an HTTP error, a page, a manifest that cannot be used, DRM


@functools.lru_cache(maxsize=1)
def has_dash_demuxer():
    """Homebrew's FFmpeg is built without the dash demuxer: checked once, never assumed."""
    try:
        out = subprocess.run(["ffmpeg", "-hide_banner", "-demuxers"], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return bool(re.search(r"^\s*D\S*\s+dash\s", out, re.M))


FFMPEG_URL = 4000  # FFmpeg cuts an address at 4 096 characters; some of Plex's are longer, and its server then answers 400


def by_segments(url, video, audio, seconds, pictures=None):
    """deep_once() for an HLS address FFmpeg cannot open: the segments are fetched here as a player does, for the continuity,
    and FFmpeg decodes the first three from a file, for the picture, the sound and the codecs."""
    t0 = time.monotonic()
    _, final, _, body = ps.fetch(video)
    _, _, segs = segments(body.decode("utf-8", "replace"))
    data = b"".join(ps.fetch(urllib.parse.urljoin(final, uri), 64 << 20)[3] for _, uri, _ in segs[-3:])
    first = round(time.monotonic() - t0, 1)
    if not data:
        return {"status": "EMPTY", "detail": "no media segment"}
    with tempfile.NamedTemporaryFile(suffix=".ts") as f:
        f.write(data)
        f.flush()
        p = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", f.name, "-map", "0:v:0?", "-map", "0:a:0?", "-f", "null", "-"],
                           capture_output=True, text=True, errors="replace", timeout=120)
        if pictures:
            subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-i", f.name, "-an", "-vf", "fps=1/4,scale=480:-2", "-frames:v", "2",
                            "-y", f"{pictures}/{url_key(url)}_%d.jpg"], timeout=60)
    err = p.stderr.splitlines()
    used = streams(err)
    frames = int((re.findall(r"frame=\s*(\d+)", p.stderr) or ["0"])[-1])
    if not used or not frames:
        return {"status": ffmpeg_failure(err), "detail": "segments that do not decode"}
    r = {"ttff": first, "frames": frames, "size": next((s["size"] for s in used if s["type"] == "video"), ""),
         "codecs": [f'{s["codec"]} {s["profile"]} {s["size"]}'.strip() for s in used], **follow(video, seconds)}
    bad = [s for s in used if s["codec"] not in TV_CODECS or NOT_ON_TV.search(s["profile"])]
    sound = audio or any(s["type"] == "audio" for s in used)
    moving = r["media"] >= seconds - 3
    return {**r, "status": "CODEC" if bad else "NO_SOUND" if not sound else "PLAYS" if moving and not r["stalls"] and not r["seg_errors"] else "UNSTABLE" if moving else "ENDED"}


def dash_decode(url, run=subprocess.run):
    """DASH when FFmpeg has no dash demuxer: the initialization and one real media segment near the live edge
    (probe_streams.dash_segments) are downloaded and decoded as one fMP4 file. Proves L5, not L6: continuity
    over a minute is not measured this way (status DECODES, never PLAYS)."""
    t0 = time.monotonic()
    code, final, _, body = ps.fetch(url)
    if code != 200:
        return {"status": "HTTP403" if code in (403, 451) else f"HTTP{code}" if code else "UNREACHABLE", "detail": "DASH manifest"}
    try:
        seg = ps.dash_segments(final, body)
    except (ET.ParseError, ValueError, KeyError) as e:
        return {"status": "NOT_MEDIA", "detail": f"DASH manifest: {e}"[:160]}
    if not seg or seg[2]:
        return {"status": "DRM" if seg else "NOT_MEDIA", "detail": "DASH: ContentProtection" if seg else "DASH: no segment"}
    data = b""
    for u in seg[:2]:
        if u:
            c, _, _, part = ps.fetch(u, 16 * 1024 * 1024)
            if c != 200 or not part:
                return {"status": "HTTP403" if c in (403, 451) else f"SEGMENT{c}", "detail": "DASH segment"}
            data += part
    with tempfile.NamedTemporaryFile(suffix=".mp4") as f:
        f.write(data)
        f.flush()
        p = run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "info", "-i", f.name, "-map", "0:v:0?", "-map", "0:a:0?", "-f", "null", "-"],
                capture_output=True, text=True, errors="replace", timeout=120)
    err = p.stderr.splitlines()
    used = streams(err)
    frames = int((re.findall(r"frame=\s*(\d+)", p.stderr) or ["0"])[-1])
    r = {"ttff": round(time.monotonic() - t0, 1), "frames": frames, "codecs": [f'{s["codec"]} {s["profile"]} {s["size"]}'.strip() for s in used],
         "detail": "DASH: initialization + 1 media segment decoded, continuity not measured"}
    if p.returncode != 0 or not used:
        return {**r, "status": ffmpeg_failure(err)}
    bad = [s for s in used if s["codec"] not in TV_CODECS or NOT_ON_TV.search(s["profile"])]
    return {**r, "status": "CODEC" if bad else "DECODES"}


def deep(url, seconds=60, run=subprocess.Popen, wait=10, frames=None):
    """deep_once, again after a pause when this computer's own network failed; LOCAL when it still does."""
    for attempt in range(3):
        r = deep_once(url, seconds, run, frames)
        if r["status"] not in ("DNS", "TIMEOUT", "REFUSED", "NO_PICTURE") or local_network_ok():
            return r
        time.sleep(wait * (attempt + 1))
    return {**r, "status": LOCAL}


def deep_once(url, seconds=60, run=subprocess.Popen, pictures=None):
    """Reads and decodes `seconds` of the stream like a player would; returns the measures and a status. [pictures]: a
    folder that gets two frames, <url_key>_1.jpg and _2.jpg."""
    if not ps.public_url(url):  # FFmpeg connects by itself: no LAN or loopback address unless --allow-private
        return {"status": "PRIVATE", "detail": "non-public address (lab only: --allow-private)"}
    try:
        video, audio, hls = variant(url)
    except PlutoUnavailable as error:
        return {"status": str(error)}
    if hls and len(video) > FFMPEG_URL:
        return by_segments(url, video, audio, seconds, pictures)
    seen = {}
    seq0, vod = sequence(video, seen)
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-progress", "pipe:1", "-stats_period", "0.5", "-loglevel", "verbose"]  # verbose: bytes read
    # FFmpeg 7.1+ refuses HLS segments whose extension it does not list (.fmp4, none...); Media3 does not look at it
    picky = ["-extension_picky", "0"] if hls else []
    for u in [video] + ([audio] if audio else []):
        cmd += picky + ["-user_agent", ps.UA, "-rw_timeout", "15000000", "-i", u]
    cmd += ["-t", str(seconds), "-map", "0:v:0?", "-map", "1:a:0?" if audio else "0:a:0?",
            "-vf", "scale=320:-2,freezedetect=n=-50dB:d=5,blackdetect=d=5:pix_th=0.05", "-af", "silencedetect=n=-70dB:d=5", "-f", "null", "-"]
    t0 = time.monotonic()
    p = run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
    err = []
    # the start names the streams, the end their size: the HLS chatter in between is dropped
    reader = threading.Thread(target=lambda: [err.append(l.rstrip()) for l in p.stderr if not re.search(r"Opening '|HLS request|Skip \(", l) and len(err) < 20000], daemon=True)
    reader.start()
    late = threading.Event()  # a stream that stops sending must not hold the check: FFmpeg is asked to stop, and still
    timer = threading.Timer(seconds + 60, lambda: (late.set(), p.terminate()))  # writes its summary (killed, every slow stream looked mute)
    last_resort = threading.Timer(seconds + 75, p.kill)
    timer.start()
    last_resort.start()
    samples, frames, block = [], [], {}
    for line in p.stdout:
        k, _, v = line.strip().partition("=")
        block[k] = v
        if k == "progress":
            us = block.get("out_time_us", "")
            samples.append((time.monotonic() - t0, int(us) / 1e6 if us.lstrip("-").isdigit() and int(us) > 0 else 0.0))
            frames.append(int(block.get("frame", "0")) if block.get("frame", "0").isdigit() else 0)
            block = {}
    cut = p.wait() < 0 or late.is_set()
    timer.cancel()
    last_resort.cancel()
    reader.join(5)
    used = streams(err)
    has_video = any(s["type"] == "video" for s in used)
    first = next((w for (w, m), f in zip(samples, frames) if (f > 0 if has_video else m > 0)), None)
    media = samples[-1][1] if samples else 0.0
    sizes = re.search(r"video:\s*([\d.]+)\s*KiB\s+audio:\s*([\d.]+)\s*KiB", "\n".join(err[-40:]))
    sound = bool(sizes and float(sizes.group(2)) > 0)
    picture = bool(sizes and float(sizes.group(1)) > 0) or (has_video and bool(frames) and frames[-1] > 0)
    count, stalled = stalls(samples)
    fps = next((s["fps"] for s in used if s["type"] == "video" and s["fps"]), 0.0)
    after = err[next((i for i, l in enumerate(err) if l.lstrip().startswith("Stream mapping")), 0):]
    r = {"ttff": round(first, 1) if first is not None else None, "media": round(media, 1), "stalls": count, "stalled": stalled,
         "seg_errors": sum(bool(SEG_ERR.search(l)) for l in after), "dec_errors": sum(bool(DEC_ERR.search(l)) for l in after),
         "frames": frames[-1] if frames else 0, "fps": fps, "codecs": [f'{s["codec"]} {s["profile"]} {s["size"]}'.strip() for s in used],
         "size": next((s["size"] for s in used if s["type"] == "video"), ""), "audio_rendition": bool(audio), "variant": video != url, **seen}
    read = sum(int(b) for b in re.findall(r"Input stream #\d+:\d+ \((?:video|audio)\): \d+ packets read \((\d+) bytes\)", "\n".join(err[-40:])))
    if read and media:
        r["kbps"] = round(read * 8 / 1000 / media)
    r.update(frozen=spans(err, "freeze", media), black=spans(err, "black", media), silent=spans(err, "silence", media))
    if first is None:
        r["status"] = "TIMEOUT" if cut and not err else ffmpeg_failure(err)
        r["detail"] = " | ".join(l.strip() for l in err if re.search(r"(?i)error|failed|refused|denied|returned", l))[-300:]
        return r
    seq1, _ = sequence(video)
    wall = samples[-1][0] if samples else 0.0
    # a live playlist must have moved by the end; a run shorter than a few segments proves nothing either way
    r["renewed"] = None if seq0 is None or vod or wall < 20 else seq1 is not None and seq1 > seq0
    bad = [s for s in used if s["codec"] not in TV_CODECS or NOT_ON_TV.search(s["profile"])]
    expected = fps * media
    r["missing"] = round(1 - r["frames"] / expected, 3) if expected > 0 else None
    if bad:
        r["status"] = "CODEC"
    elif vod or media < seconds - 3 and not (cut and r["renewed"]):
        # an ended playlist (#EXT-X-ENDLIST) on a live channel, or one that stopped moving; killed by the timer while its
        # playlist still moved, it came slower than real time (Pluto TV, 20/12: 51 channels): it stalls, it has not ended
        r["status"] = "ENDED"
    elif not sound:
        r["status"] = "NO_SOUND"
    elif not picture and has_video:
        r["status"] = "NO_PICTURE"
    elif has_video and media >= 20 and max(r["frozen"], r["black"]) > 0.9 * media and r["silent"] > 0.9 * media:
        r["status"] = "SLATE"  # a still or black picture without sound all along: a card, not the channel
    # "missing" stays informative only: an interlaced stream is announced at 50 fps and decoded at 25 frames a second
    elif count or r["seg_errors"] or r["renewed"] is False or media < seconds - 3:
        r["status"] = "UNSTABLE"
    else:
        r["status"] = "PLAYS"
    # a run of its own: as a second output of the measure, FFmpeg reports the slower output's time and every stream "stalls"
    if pictures and has_video and r["status"] in WORKING | {"NO_SOUND", "SLATE"}:
        grab = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error"] + picky + ["-user_agent", ps.UA, "-rw_timeout", "15000000", "-i", video,
                "-an", "-vf", "fps=1/4,scale=480:-2", "-frames:v", "2", "-y", f"{pictures}/{url_key(url)}_%d.jpg"]
        q = run(grab, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            q.wait(40)
        except subprocess.TimeoutExpired:
            q.kill()
    return r


def recheck(url, r, seconds):
    """A stream that stalled or stopped, judged again once the others are done: a stall counts when it comes back on a quiet
    line (36 readers at once filled the Mac's Wi-Fi on 2026-12-20: 59 of 68 "unstable" streams were Pluto TV's, none of the
    first ones stalled on the TV) and without FFmpeg's clock, which jumps where a channel changes source (follow())."""
    video, audio, hls = variant(url)
    if not hls:
        return deep(url, seconds)
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        runs = list(pool.map(lambda u: follow(u, seconds), [u for u in (video, audio) if u]))
    f = max(runs, key=lambda x: (x["stalled"], -x["media"]))
    first = {k: r.get(k) for k in ("status", "stalls", "stalled", "media")}
    if f["media"] < 10:  # nothing came this time: what the first pass saw stands
        return {**r, "again": f}
    moving = f["media"] >= seconds - 3
    status = "PLAYS" if moving and not f["stalls"] and not f["seg_errors"] else "UNSTABLE" if moving or f["media"] > seconds / 2 else "ENDED"
    return {**r, **f, "status": status, "first": first}


def per_host(host):
    """Streams read at once from one host: a bare-IP relay shares its capacity per address (one, or the measure is
    wrong), the FAST platforms' redirectors (Pluto TV's jmp2.uk...) front large CDNs, anything else gets two."""
    if ps.bare_ip(f"http://{host}/"):
        return 1
    if host in ("jmp2.uk", "www.rakuten.tv"):  # a session per channel, on many CDNs
        return 4
    if host == "epg.provider.plex.tv":  # it serves every playlist itself and answers 429, then 400, to a burst
        return 3
    return 4 if ps.FAST_HOSTS.search(host or "") else 2


interleave = ps.interleave


def run_deep(urls, seconds, workers=8, dash=frozenset(), frames=None):
    """At most per_host() readers per host, hosts interleaved."""
    gates = {}
    lock = threading.Lock()
    done = [0]
    turn = [0.0]

    def stagger(host):
        """Plex's readers start five seconds apart: each opens four playlists at once."""
        if host != "epg.provider.plex.tv":
            return
        with lock:
            turn[0] = max(time.monotonic(), turn[0]) + 5
            wait = turn[0] - 5 - time.monotonic()
        time.sleep(max(0.0, wait))

    def gate(host):
        with lock:
            return gates.setdefault(host, threading.Semaphore(per_host(host)))

    def one(u):
        with gate(urllib.parse.urlsplit(u).hostname):
            stagger(urllib.parse.urlsplit(u).hostname)
            try:
                r = dash_decode(u) if u in dash and not has_dash_demuxer() else deep(u, seconds, frames=frames)
            except Exception as e:  # one broken stream must not stop the others
                r = {"status": "ERROR", "detail": f"{type(e).__name__}: {e}"[:200]}
        done[0] += 1
        print(f"  deep {done[0]}/{len(urls)} {r['status']:<10} {u[:90]}", file=sys.stderr, flush=True)
        return u, r
    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        results = dict(pool.map(one, interleave(urls)))
    again = [u for u in urls if results[u]["status"] in ("UNSTABLE", "ENDED") and results[u].get("ttff") is not None and u not in dash]

    def second(u):
        with gate(urllib.parse.urlsplit(u).hostname):
            try:
                r = recheck(u, results[u], seconds)
            except Exception as e:
                return u, {**results[u], "again": f"{type(e).__name__}: {e}"[:200]}
        print(f"  again {results[u]['status']:<9} -> {r['status']:<9} {u[:80]}", file=sys.stderr, flush=True)
        return u, r
    with concurrent.futures.ThreadPoolExecutor(min(workers, 4)) as pool:
        results.update(pool.map(second, interleave(again)))
    return results


def channel_status(entries, fast, deep_results, stop_at=frozenset()):
    """A channel works when one of the URLs the app would try plays: its own, then the catalog's alternates with the
    same channel identity (bare IPs excluded), as candidates() in Reliability.kt does. A status in `stop_at` ends the tries
    (IPTV4FREE 2.0 stopped on an ended playlist instead of trying the next source)."""
    alts = collections.defaultdict(list)
    for e in entries:
        if e["list"] in ("catalog", "alternate") and e["id"]:
            alts[ps.identity(e["id"])].append(e["url"])
    out = {}
    for e in entries:
        if e["list"] == "alternate":
            continue
        tried = [e["url"]] + [u for u in alts.get(ps.identity(e["id"]), []) if u != e["url"] and not ps.bare_ip(u)]
        states = [deep_results.get(u, {}).get("status") or fast.get(u, {}).get("status") for u in tried]
        cut = next((i for i, s in enumerate(states) if s in stop_at), len(states))
        out[(e["list"], e["url"])] = next((s for s in states[:cut] if s in WORKING), states[0])
    return out


def update_history(old, results, now, vantage=None):
    """Per URL: the last KEEP results (1 works, 0 not), current status and since when, the last 10 outages, a score."""
    h = dict(old)
    for url, r in results.items():
        e = dict(h.get(url) or {"r": "", "outages": []})
        if r["status"] == LOCAL:
            continue  # this computer's network, not the stream
        ok = r["status"] in WORKING
        e["r"] = (e["r"] + ("1" if ok else "0"))[-KEEP:]
        outages = [list(o) for o in e["outages"]]
        if ok and outages and outages[-1][1] is None:
            outages[-1][1] = now
        elif not ok and (not outages or outages[-1][1] is not None):
            outages.append([now, None, r["status"]])
        e.update(outages=outages[-10:], status=r["status"], checked=now, score=round(e["r"].count("1") / len(e["r"]), 2))
        if r.get("ttff") is not None:  # the last measures of a real playback, kept when a later run only probes
            e["played"] = {k: r[k] for k in ("ttff", "stalls", "stalled", "size", "kbps", "delay", "answer_ms") if r.get(k) is not None} | {"at": now, "seconds": r.get("media"), "status": r["status"]} | ({"vantage": vantage} if vantage else {})
        h[url] = e
    return h


def suspect(prev, cur, floor=0.7):
    """True when far fewer URLs work than in the previous run, counted on the URLs both runs checked: the network of the
    run (CI runner, blocked line) is more likely broken than hundreds of channels at once."""
    common = prev.keys() & cur.keys()
    before = sum(prev[u]["status"] in WORKING for u in common)
    return before >= 20 and sum(cur[u]["status"] in WORKING for u in common) < floor * before


def health_file(results, vantage, now_ms, history=None):
    """What the app reads. From another country (CI), only what holds from anywhere: works, or a hard failure. A stream
    that only answered in this run (OK) keeps the status of its last real playback of the week: a maintenance pass plays
    90 streams, and the app calls a stream stable only when a file it reads says PLAYS."""
    keep = (lambda s: s != LOCAL) if vantage.startswith("home") else (lambda s: s in WORKING or s in HARD)
    week = now_ms // 1000 - 7 * 86400

    def status(u, r):
        p = (history or {}).get(u, {}).get("played") or {}
        return p["status"] if r["status"] == "OK" and p.get("status") in WORKING and p.get("at", 0) >= week else r["status"]
    return {"v": 1, "vantage": vantage, "checked": now_ms,
            "s": {url_key(u): status(u, r) for u, r in sorted(results.items()) if keep(r["status"])}}


def report(entries, results, chans, vantage, started, seconds, prev=None):
    n_ok = sum(r["status"] in WORKING for r in results.values())
    deep_r = {u: r for u, r in results.items() if "ttff" in r}
    lines = [f"# Stream check, {vantage}, {started:%Y-%m-%d %H:%M} UTC", "",
             f"{len(results)} URLs, {n_ok} working. Channels: {len(chans)}, "
             f"{sum(s in WORKING for s in chans.values())} working once the app's fallbacks are counted.", ""]
    by_list = collections.defaultdict(collections.Counter)
    for (lst, _), s in chans.items():
        by_list[lst]["working" if s in WORKING else "local" if s == LOCAL else "not"] += 1
    lines += ["| List | Channels | Working | Not checked (this computer's network) |", "|---|---:|---:|---:|"] + [
        f"| {l} | {sum(c.values())} | {c['working']} | {c['local']} |" for l, c in sorted(by_list.items())] + [""]
    causes = collections.defaultdict(collections.Counter)
    for r in results.values():
        causes[family(r["status"])][r["status"]] += 1
    lines += ["| What failed (URLs) | Number | Detail |", "|---|---:|---|"] + [
        f"| {title} | {sum(causes[k].values())} | {', '.join(f'{s} {v}' for s, v in causes[k].most_common())} |" for k, title in
        (("technical", "The stream itself"), ("access", "Access refused: rights or territory"), ("drm", "Protected (DRM)"),
         ("network", "Its server or the way to it"), ("local", "This computer's own network: says nothing")) if causes[k]] + [""]
    if deep_r:
        st = collections.Counter(r["status"] for r in deep_r.values())
        t = sorted(r["ttff"] for r in deep_r.values() if r.get("ttff") is not None)
        lines += [f"Deep check, {seconds} s of decoding each: {len(deep_r)} streams: " + ", ".join(f"{k} {v}" for k, v in st.most_common()),
                  f"Time to first picture (FFmpeg, from the request): median {t[len(t) // 2] if t else '-'} s, "
                  f"90th percentile {t[int(len(t) * 0.9)] if t else '-'} s, over {len(t)} streams.",
                  f"Stalls: {sum(r.get('stalls', 0) for r in deep_r.values())} in {sum(1 for r in deep_r.values() if r.get('stalls'))} streams.", ""]
        for title, key, unit in (("Bit rate", "kbps", "kb/s"), ("Answer time of the playlist", "answer_ms", "ms"), ("Delay behind live, when the stream tells it", "delay", "s")):
            v = sorted(r[key] for r in deep_r.values() if r.get(key) is not None)
            if v:
                lines.append(f"{title}: median {v[len(v) // 2]} {unit}, 90th percentile {v[int(len(v) * 0.9)]} {unit}, over {len(v)} streams.")
        sizes = collections.Counter(int(r["size"].split("x")[1]) for r in deep_r.values() if r.get("size"))
        lines += ["Picture height: " + ", ".join(f"{h} lines {n}" for h, n in sorted(sizes.items(), reverse=True)) + ".", ""]
    if prev:  # what changed since the last run: the anomalies worth a look
        names = {e["url"]: e["name"] for e in entries}
        down = sorted(names.get(u, u) for u, r in results.items() if r["status"] not in WORKING and r["status"] != LOCAL and prev.get(u, {}).get("status") in WORKING)
        up = sorted(names.get(u, u) for u, r in results.items() if r["status"] in WORKING and prev.get(u, {}).get("status") not in WORKING | {None})
        lines += [f"Since the last run: {len(down)} stopped working" + (": " + ", ".join(down[:30]) if down else ""),
                  f"{len(up)} work again" + (": " + ", ".join(up[:30]) if up else ""), ""]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--lists", help="folder with portugal.m3u, france.m3u, monde.m3u (the TV lists, kept out of git)")
    ap.add_argument("--catalog", type=Path, default=ps.ROOT / "hub/src/main/assets/catalog.json", help="another catalog than the repository's")
    ap.add_argument("--catalog-only", action="store_true")
    ap.add_argument("--new-since", type=Path, help="check only changed Portuguese/sports channel groups relative to this catalog; requires --catalog-only and separate --out")
    ap.add_argument("--prio-only", action="store_true", help="only the priority channels (Portugal, France, sport)")
    ap.add_argument("--no-deep", action="store_true", help="fast check only")
    ap.add_argument("--only", choices=("pt", "fr", "sport"), help="deep-check only this priority group")
    ap.add_argument("--seconds", type=int, default=120, help="decoding time per deep check")
    ap.add_argument("--readers", type=int, default=8, help="streams decoded at once: stay well under the line (a 1080p channel takes 3 to 8 Mb/s)")
    ap.add_argument("--frames", type=Path, help="keep two pictures of each stream there (never published: they belong to the channels)")
    ap.add_argument("--max-deep", type=int, default=0, help="deep-check at most this many streams (0 = all)")
    ap.add_argument("--workers", type=int, default=32, help="fast-check threads (2 per host at most)")
    ap.add_argument("--vantage", default="home-pt", help="where this runs: home-pt (the TV's line) or github-actions")
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--fast-from", help="reuse the results of an earlier --no-deep run (<vantage>.json) or of tools/probe_streams.py (probe.json) instead of probing again")
    ap.add_argument("--due", type=float, default=0, help="deep-check only what was not played for that many hours, the least reliable and the longest unplayed first")
    ap.add_argument("--allow-private", action="store_true", help="lab only: let lists reach localhost and LAN test servers")
    a = ap.parse_args(argv)
    if a.new_since and (not a.catalog_only or Path(a.out).resolve() == OUT.resolve()):
        ap.error("--new-since requires --catalog-only and a separate --out")
    ps.ALLOW_PRIVATE = a.allow_private
    started = datetime.datetime.now(datetime.timezone.utc)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    entries = [e for e in inventory(a.lists, a.catalog_only, a.catalog) if e["prio"] or not a.prio_only]
    if a.new_since:
        entries = expanded_priority(entries, inventory(catalog_only=True, catalog=a.new_since))
    if not a.vantage.startswith("home"):  # Plex and Rakuten TV answer for the visitor's country: from abroad, theirs says nothing here
        entries = [e for e in entries if not ps.PLEX_LINK.match(e["url"]) and not ps.RAKUTEN_LINK.match(e["url"])]
    urls = list(dict.fromkeys(e["url"] for e in entries))
    print(f"{len(entries)} entries, {len(urls)} URLs: fast check", file=sys.stderr, flush=True)
    old = json.loads(Path(a.fast_from).read_text()) if a.fast_from else {}
    old = {u: {**r, "status": cause(r["status"], r.get("detail", ""))} for u, r in old.get("results", old).items()}
    missing = [u for u in urls if u not in old]  # an older, larger run may still lack this catalog's new addresses
    fresh = ps.probe_all(missing, a.workers) if missing else {}
    results = {u: {k: v for k, v in r.items() if k in ("status", "detail", "quality")} for u, r in old.items() if u in urls}
    results.update({u: {**r, "status": cause(r["status"], r.get("detail", ""))} for u, r in fresh.items()})
    for r in results.values():
        r["level"] = level(r["status"])
    if not a.no_deep:
        pick = sorted((e for e in entries if e["prio"] and results[e["url"]]["status"] == "OK"
                       and matches_priority(e, a.only)), key=lambda e: (not priority_brand(e["name"], e["id"]), rank(e)))
        pick = list(dict.fromkeys(e["url"] for e in pick))
        if a.due:
            seen = json.loads((out / f"history-{a.vantage}.json").read_text()) if (out / f"history-{a.vantage}.json").is_file() else {}
            last = {u: seen.get(u, {}).get("played", {}).get("at", 0) for u in pick}
            first = {e["url"] for e in entries if priority_brand(e["name"], e["id"])}
            pick = sorted((u for u in pick if started.timestamp() - last[u] > a.due * 3600), key=lambda u: (u not in first, ps.reliability(seen.get(u)), last[u]))
        pick = pick[: a.max_deep or None]
        print(f"deep check of {len(pick)} streams, {a.seconds} s each", file=sys.stderr, flush=True)
        dash = {u for u in pick if results[u].get("detail", "").startswith("DASH")}
        if a.frames:
            a.frames.mkdir(parents=True, exist_ok=True)
        for u, r in run_deep(pick, a.seconds, a.readers, dash, a.frames).items():
            results[u] = {**results[u], **r, "level": level(results[u]["status"], r)}
    now = int(started.timestamp())
    chans = channel_status(entries, results, results)
    cur_path, hist_path = out / f"{a.vantage}.json", out / f"history-{a.vantage}.json"
    prev = json.loads(cur_path.read_text())["results"] if cur_path.is_file() else {}
    payload = {"vantage": a.vantage, "started": started.isoformat(timespec="seconds"), "seconds": a.seconds,
               "entries": [{**e, "status": chans.get((e["list"], e["url"]))} for e in entries if e["list"] != "alternate"],
               "results": results}
    text = report(entries, results, chans, a.vantage, started, a.seconds, prev)
    print(text)
    if suspect(prev, results):
        (out / f"suspect-{a.vantage}.json").write_text(json.dumps(payload, ensure_ascii=False))
        print("SUSPECT: far fewer streams work than last time; previous results kept", file=sys.stderr)
        return 3
    cur_path.write_text(json.dumps(payload, ensure_ascii=False))
    old = json.loads(hist_path.read_text()) if hist_path.is_file() else {}
    hist = update_history(old, results, now, a.vantage)
    hist_path.write_text(json.dumps(hist, ensure_ascii=False))
    (out / f"health-{a.vantage}.json").write_text(json.dumps(health_file(results, a.vantage, now * 1000, hist), separators=(",", ":")))
    (out / f"report-{a.vantage}.md").write_text(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
