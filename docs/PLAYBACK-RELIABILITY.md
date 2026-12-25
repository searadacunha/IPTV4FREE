# IPTV playback reliability audit, 2026-11-17

## Scope and evidence

This is a **code and report audit**, not an end-to-end playback test on the owner's TV. The last checked-in network probe in `docs/SOURCES.md` is dated **2026-11-11** (Portugal network): 781 entries shipped in the hub catalog. A successful single-segment probe is not a guarantee of long-lived playback, rights, or availability from another country.

The app has two distinct playback paths:

- `hub/`: Android TV app, bundled checked catalog + playlists fetched at runtime, playback with Media3.
- `iptv/` and `iptv-tv-preview/`: playlist management and Kodi/PVR UI. Kodi and PVR IPTV Simple Client actually play these channels. Their troubleshooting and updates are separate from the Android hub.

## Diagnosing a failed channel

| TV symptom / status | Interpretation | First action |
|---|---|---|
| HTTP 403 / 451 | Access refused; possibly territory, token, entitlement, or CDN policy | Compare with broadcaster's authorised service and access conditions, **not** a random replacement URL |
| HTTP 404 | Playlist/variant/segment not found, potentially temporary | Refresh source list and retry later |
| Timeout, no connection | DNS, network, CDN, server outage or connectivity issue | Check the same source using the same TV network |
| HTTP 200 but HTML page | Not video even if the HTTP request succeeded | Reject the candidate at probe time |
| Highest HLS rendition unavailable | Other qualities may still work | Probe next rendition; let Media3 choose playback quality |
| Unsupported codec/container | Media3 or device decoder incompatibility | Record codec/device details; evaluate an opt-in alternative engine |
| HLS/DASH DRM | Protected playback may need authorised service/player | Open authorised official app; never bypass licensing/DRM |

**TF1, TMC, M6, France 2 to 5 (checked 2026-11-17):** none has a free legal live stream from Portugal. TF1+ lists France, Belgium, Luxembourg, Switzerland and some African countries ([TF1 help](https://help.tf1.fr/hc/fr/articles/19337708703634-La-plateforme-TF1-est-elle-disponible-%C3%A0-l-International)); M6+ is for France, Monaco and Andorra only ([M6 terms](https://www.m6.fr/conditions-generales-d-utilisation)); france.tv excludes rights-restricted programmes abroad ([france.tv terms](https://www.france.tv/confidentialite/cgu/)). TF1+, M6+ and france.tv cannot be installed from the Portuguese Play Store. The streams that still answer from the house line are unofficial relays (an operator CDN that also carries pay channels, and bare-IP relays of a satellite feed): they are **not** added to the catalog and never used as fallbacks. Legal options: France 24, TV5MONDE and ARTE (free), and MEO's paid "Pack France TV" (France 2, 3, 5). The hub says this when one of these channels fails.

## What this pull request changes

**Hub (Media3 player)**

1. **Several sources per channel.** A channel is identified by its tvg-id (without the `@feed` part), never by its name. Its sources are: the URL chosen, the alternates checked by `tools/probe_streams.py` (catalog field `"a"`), and the M3UPT entries with the same tvg-id. Free-TV and iptv-org entries are never used as fallbacks for another URL, and bare-IP hosts never are.
2. **Automatic fallback.** A source that is refused, missing, geo-blocked, not video, DRM-protected or not decodable is left at once for the next one ("Source 1 ne répond pas (HTTP 403), essai de la source 2/3").
3. **Health per URL.** Last success, last failure, its kind and the failure count are kept on the TV. Sources are tried in that order. A card is greyed for 24 h only for a failure of the stream itself; a failure while the TV is offline never counts. A clock in the future is ignored.
4. **Geo-blocking told apart.** HTTP 451, an `x-errortype: geo` header, an explicit geo message in the body or a list's geo flag mean "blocked in this country"; a plain 403 is "access refused".
5. **Bounded reconnection.** Network errors, timeouts and 5xx are retried after 1, 2, 4 and 8 s (one retry only before the first picture when another source is left), live streams restart at the live edge, a stream that plays 15 s gets its retries back, "behind live window" is handled 3 times a minute, a 20 s start-up watchdog and a 30 s stuck-buffering limit end silent hangs. Offline, the player waits for Android's network callback or the OK key: it never loops.
6. **Lower quality before giving up.** On a live stream, the 3rd retry is capped at 720p and the 4th at SD.
7. **Codecs.** An audio or video track the TV cannot decode is named on screen (for example E-AC-3). On a final codec failure, OK opens the stream in VLC or mpv when one is installed (no mpv inside the app: GPL and about 30 MB per ABI).
8. **Diagnostics.** The final message says why (blocked in this country, access refused, dead link, not a video, DRM, format not read by this TV, server down, no connection), the HTTP status, the host and whether other sources exist. Each attempt is logged under the `S4F` tag without query strings.
9. **Playlists.** One download at a time per list, no new attempt for 10 minutes after a failure (unless refreshed by hand), and a download that parses to no channel or to less than half of the previous list keeps the last good copy (a list that really shrank is accepted on manual refresh or once the copy is 3 days old).
10. **Other fixes.** Search no longer crashes when left within 300 ms of typing; background tasks catch every exception; a name containing a double quote is parsed; `#KODIPROP` licence lines before `#EXTINF` mark DRM; France 24 and TV5MONDE+ apps added; Settings text about where to watch live updated.

**Catalog builder (`tools/probe_streams.py`)**

- Gzip playlists declared by the server are inflated (RTP 1 used to be classed as a web page).
- HTTP 204 or an empty body is `EMPTY`. Segments and direct streams must really be TS, MP4/CMAF, MPEG-PS or ADTS (HTML, JSON or text is rejected; AES-128 segments are checked for text only).
- Nested master playlists, every `#EXT-X-KEY`, audio-only renditions and playlists cut at the read limit are handled.
- Up to 3 working alternates per tvg-id are written as `"a"`. The `official()` filter is unchanged: unofficial relays stay out.
- Failures are probed a second time, one request per host, so a refusal caused by the burst does not drop a channel.

**Kodi side (`iptv/`, `iptv-tv-preview/`)**

- The scanner inflates gzip, sniffs real media, tries lower video variants and reports `204` as "server refuses this player".
- Browser user agents declared by lists are no longer forwarded to Kodi.
- EPG aliases only count when the guide has that id; matching follows tvg-id, then tvg-name, then channel name.
- CI runs both full test suites, also on demand.
- RTP answers HTTP 204 to Kodi and ffmpeg user agents: RTP 1, 2 and 3 play in the hub or the free RTP Play app, not in Kodi. PVR IPTV Simple has one URL per channel, so automatic fallback lives in the hub.

## Still not done

1. **Not tested on the TV.** Every result above comes from unit tests and from HTTP probes on the house line; nothing has been played on the TCL yet.
2. **No EPG in the hub.** The programme guide exists only on the Kodi side.
3. **DASH segments** are still not downloaded by the probe (a non-DRM MPD is taken as OK).
4. **Relays in the runtime lists.** The iptv-org and Free-TV folders are shown as published by those lists, unofficial relays included, as before this change. They are only excluded from the catalog and from automatic fallback.

Useful upstream patterns, **not copied into this repository**: [iptv-org/iptv](https://github.com/iptv-org/iptv) (playlist validation), [dearbulut/iptv](https://github.com/dearbulut/iptv) (geo-aware health scoring), [streamline-iptv/iptv-playlists](https://github.com/streamline-iptv/iptv-playlists) (daily segment checks), [Thedurancode/owntv](https://github.com/Thedurancode/owntv) (multiple engines), [Hunter-Clipper/OpenIPTV](https://github.com/Hunter-Clipper/OpenIPTV) (Media3 on Android TV). Check their individual licences before adopting code.

## How to verify on the user's TV

- Build: `cd hub && S4F_TEST_BUILD=1 ./gradlew testPublicDebugUnitTest assemblePublicRelease` (test build; an APK for the TV needs the release key, see `docs/SIGNING.md`).
- Run the Python regression suite: `python3 -m unittest discover -s tools/tests -p 'test_*.py' -v`.
- On the actual television, launch the affected channels from both IPTV4FREE (Kodi) and the STREAMING4FREE hub; record whether each fails immediately or after playback begins.
- While reproducing errors on authorised ADB connection: `adb logcat -d -s S4F:V ExoPlayerImplInternal:E`. Avoid sharing full URLs containing signed credentials or tokens.
- For a refreshed **catalog snapshot**, run `python3 tools/probe_streams.py` from the network used by the television, review the generated changes, and rebuild the hub. Do not claim that a fresh catalog is already on the installed TV.

## Follow-up, 2026-11-23

Probed again from the house line (Portugal, the network the TV uses). Per-channel verdicts are generated into
`docs/SOURCES.md` ("Main channels"); every stream of TF1 in the three lists was checked by hand as well.

**TF1: no authorised source from Portugal.** Free-TV's TF1 (bare IP `151.80.18.177`) times out. The only TF1 that
answers is iptv-org's `r.eu.cdn-redge.media/.../oeu/mt/live/tf1/...`: plain HLS, H.264 + AAC up to 1080p, playable by
Media3, but an operator's distribution feed (the same host carries France 2 to 5, M6, TMC, TFX, W9, 6ter, LCI, BFM TV
under one operator path), not TF1's. It stays out of the catalog and out of the fallbacks, as decided on
2026-11-11; the iptv-org folder still shows what iptv-org publishes. TF1's own live is TF1+, limited to France,
Belgium, Luxembourg, Switzerland and some African countries; its CDN refuses Kodi and ffmpeg user agents, and
disguising the player is not done. Same situation for TMC, TFX, LCI, M6, W9, 6ter and France 2 to 5.

**RTP 1 and RTP 2 moved.** Their HLS URLs (catalog, Free-TV, iptv-org) now answer 404; M3UPT lists them as DASH with
a ClearKey written in the playlist (`drm_legacy`). Decrypting with a key published by a third party is not done: both
leave the catalog, and their failure message now names the free RTP Play app. RTP Notícias, RTP Memória, TVI, CNN
Portugal, Porto Canal and BFM TV play from official hosts and are in the catalog.

**Changes**

1. Hub: every `#KODIPROP` DRM syntax (`license_*`, `drm_legacy`, `drm`, ClearKey, Widevine, PlayReady) marks an entry
   as DRM. Before, M3UPT's new RTP 1 and RTP 2 entries were listed and offered as fallbacks.
2. Kodi lineups: among copies of one channel, the one that passed the last scan wins over a sharper one that failed it
   (a failing copy stays "alive" for 2 more scans and used to hide a working one).
3. DASH, in the probe and the Kodi scanner: a manifest declaring `ContentProtection` is DRM (the Kodi scanner used to
   pass it), and the video initialization segment must be MP4 data. Media segments are not computed yet.
4. Catalog: 885 channels (was 946): 63 streams left the lists, 12 are dead (404, RTP 1 and RTP 2 among them),
   1 changed its tvg-id; 14 new.

**Required tests, where they are**

| Case | Test |
|---|---|
| Working HLS stream | `tools/tests` `test_falls_back_to_working_lower_quality`, `iptv/tests/test_scanner.py` |
| Valid manifest, segments unavailable | `test_empty_segment_is_empty` (HLS), `test_valid_manifest_but_segments_unavailable` (DASH), `test_dash_needs_a_video_initialization_segment` (Kodi) |
| Expired URL or HTTP error | `ReliabilityTest.httpStatuses`, `deadLinkSwitchesToTheNextSource` |
| Drop during playback | `interruptedLiveStreamRetriesWithBackoffAtTheLiveEdgeThenLowersQuality`, `liveStreamDroppingEveryThirtySecondsKeepsPlaying` |
| Reconnection and source switch | `deadHostBeforeTheFirstPictureGetsOneRetryWhenAnotherSourceIsLeft`, `offlineTvWaitsWithoutUsingTriesThenRecovers` |
| No replacement source | `everySourceFailingEndsWithGiveUpAndNoLoop` |
| Geo-blocking | `geoOnlyWhenTheBodySaysSo`, `geoSwitchesAtOnce` |
| No endless reconnection | `streamThatDropsEverySecondsDoesNotRetryForever`, `behindLiveWindowRejoinsThreeTimesAMinuteThenCountsAsTimeout` |

**Still not verified:** playback on the TCL itself (nothing installed on the TV for this change), DASH media segments,
and whether the catalog's 885 streams keep working after the probe.


## France TV access from Portugal — verified options (2026-11-23)

- **Molotov Extra** lists TF1, TMC, TFX, France 2 and M6, and offers cross-border access from Portugal **only for eligible subscribers who reside in France and are travelling temporarily in the EU**. An actual French-residence check and a portability-eligible paid subscription are required. The app's Play Store package is `tv.molotov.app`. Official policies: https://aide.molotov.tv/hc/fr/articles/6042369113105-Acc%C3%A9der-%C3%A0-Molotov-hors-du-territoire-fran%C3%A7ais and https://www.extra.molotov.tv/ .
- **MEO Pack France TV** is offered in Portugal for 4.99 EUR/month; it carries France Télévisions channels including France 2, France 3, France 5, but **does not claim TF1**. https://www.meo.pt/tv/canais-premium
- **iptv-org** lists a TF1 1080p operator-CDN feed. The earlier diagnostic reported its HLS as playable on the Portugal home line, but redistribution permissions and availability on the TV remain **unverified**. The public iptv-org folder already exposes it. It is **not** inserted into the bundled trusted catalog or a background fallback.
- **Free-TV** still has a bare-IP TF1 playlist location which the previous diagnostics found unreachable.

The hub now exposes the official Molotov app as an optional install/open card. If installed, it is offered on failed French provider channels as a one-click transition to Molotov's app interface. This is **not** a direct TF1 channel deep link: Molotov independently checks subscription and territory. The code does not download, decrypt, replay or proxy DRM segments. Existing IPTV sources, favourites and playback settings are preserved. Android TV end-to-end playback and account entitlement are not validated in CI.

## Second follow-up, 2026-11-23: every French source found on GitHub

**Sweep.** GitHub code search for files declaring `tvg-id="TF1.fr"` returned 102 playlists (forks of iptv-org and
Free-TV, French IPTV repositories, paid-IPTV advertising repositories). Their 555 distinct URLs for TF1, TMC, TFX, LCI,
M6, W9, 6ter, France 2 to 5, franceinfo, Arte, CNews and BFM TV were probed from the house line like the catalog
(playlist, variant, segment). 533 could be probed, 65 answered. Answered / tested, by kind of host:

| Channel | Broadcaster CDN | Official video platform | Operator feed | GitHub wrapper | Restream / unknown | Bare IP |
|---|---|---|---|---|---|---|
| TF1 | 0/4 | 0/0 | 1/5 | 2/4 | 4/37 | 0/6 |
| TMC | 0/7 | 0/0 | 2/6 | 2/3 | 1/20 | 0/2 |
| TFX | 0/3 | 0/0 | 1/4 | 2/3 | 1/12 | 0/2 |
| LCI | 0/2 | 0/0 | 1/4 | 2/5 | 0/12 | 0/4 |
| M6 | 0/1 | 0/0 | 2/9 | 0/1 | 2/33 | 2/5 |
| W9 | 0/1 | 0/0 | 1/6 | 0/1 | 1/20 | 0/3 |
| 6ter | 0/0 | 0/0 | 1/7 | 0/1 | 1/17 | 0/4 |
| France 2 | 0/0 | 0/0 | 1/7 | 0/6 | 3/27 | 0/5 |
| France 3 | 0/0 | 0/0 | 2/8 | 0/6 | 1/25 | 2/5 |
| France 4 | 0/0 | 0/0 | 1/7 | 0/4 | 1/20 | 0/6 |
| France 5 | 0/0 | 0/0 | 1/7 | 0/6 | 1/21 | 0/6 |
| franceinfo | 0/0 | 1/1 | 1/5 | 5/6 | 0/9 | 0/2 |
| Arte | 0/5 | 0/0 | 1/6 | 2/8 | 1/12 | 1/7 |
| CNews | 1/2 | 0/2 | 1/4 | 2/7 | 0/14 | 0/1 |
| BFM TV | 4/5 | 0/0 | 2/5 | 0/0 | 1/12 | 0/0 |

- *Broadcaster CDN*: hosts of TF1, France Télévisions, M6, Canal+, Arte, BFM. TF1's (`tf1-hls-live-ssl.tf1.fr`,
  `*.diff.tf1.fr`), M6's and Arte's refuse or do not answer from Portugal.
- *Operator feed*: an operator's distribution reachable without login (`cdn-redge.media` under `oeu/mt`, the Swiss
  `netplus.ch`, `wilmaa`, `zappr`, `shahid.net`). *GitHub wrapper*: playlists rewritten by a third party, mostly
  ParaTV, whose TF1+ and france.tv links carry tokens it obtains from those services (TF1+ requires an account and a
  location in its territories). *Restream*: sites and paid-IPTV panels (`81637.org`, `vipcamel4k.com`,
  `offshorerev.cc`, `easy747.com`, `tntendirect.com`...).
- No TF1 stream from TF1 or from a distributor authorised to show it freely in Portugal answers. Using a third party's
  TF1+ token, an operator feed or a paid-IPTV panel is not done; the hub never adds them to its catalog or fallbacks.

**iptv-org's TF1 (`r.eu.cdn-redge.media/.../oeu/mt/live/tf1/`), measured.** H.264 High 1920x1080 50 fps, AAC-LC
stereo 48 kHz, variants 1080p/720p/540p/360p; 180 s decoded by FFmpeg 8.1 in 176 s with the hub's user agent, 4
connections closed by the server (reconnected), 2 corrupt packets at start-up. It is technically playable by Media3,
and the iptv-org folder of the hub opens it as before; its rights stay unverified, so it is neither in the catalog nor
used as a fallback.

**Added to the catalog (all measured from Portugal).**

- `tools/official.m3u`, streams the broadcaster serves itself outside the three lists: **CNews** (Canal+ group CDN,
  free-to-air feed, 1080p; 180 s decoded cleanly) and **franceinfo** (its own YouTube live, playable from Portugal,
  opened by the YouTube app).
- BFM's CDN (`ncdn-live-bfm.pfd.sfr.net`, where Free-TV lists BFM TV): **BFM Business, BFM Tech & Co and 10 regional
  BFM channels**. BFM Business decoded for 180 s; that CDN closes its connections often (82 reconnections in 3 min,
  picture kept), to watch on the TV.
- Removed: **RT en français, RT News, RT en español** (from M3UPT): EU Council Regulation 2022/350 and its extensions
  forbid broadcasting RT in the EU, the internet included. The runtime IPTV folders still show the lists as published.
- Catalog: 896 channels.

**Legal ways to watch TF1, M6 and France 2 from Portugal.** Molotov Extra or TF1+ / M6+ only for subscribers resident
in France travelling temporarily in the EU (portability); MEO's paid "Pack France TV" for France 2, 3 and 5. The hub
offers Molotov after a French channel fails when it is installed (PR #9).

**Installing this version on the TV without losing data.** Android updates an app in place only when the new APK is
signed by the same key. HUB 1.0 (`com.local.streaming4free`) was signed by `27cf445d…`, a key kept only in the archive
of `~/.android` on the quarantined external disk; no build on this Mac can update it today. The only key on the Mac
(`aef9b8cd…`) matches the test app `com.local.streaming4free.test`, which `docs/SIGNING.md` says was installed while the
project memory says nothing was installed on 2026-11-18: not verified on the TV. CI and test builds use a debug key and
cannot update either app.

**CI.** The push build of 55af4da failed on HTTP 429 from Maven Central (dependencies of the Android Gradle plugin,
empty runner cache); the workflow now caches Gradle's downloads.

**Not verified:** playback on the TCL TV (nothing installed, no ADB connection: the Mac's ADB key changed on
2026-11-17 and connecting would show a prompt on the TV), BFM regional channels other than BFM Business beyond the
probe, franceinfo in the YouTube app of the TV.

## Follow-up, 2026-12-13: IPTV4FREE 2.1

**Measured from the home line (Portugal), not on the TV.** [`tools/check_streams.py`](../tools/check_streams.py) (new)
checked every URL of the app: the 7,995 URLs of the catalog and of the three IPTV4FREE lists got the fast check
(playlist, variant, first bytes of a segment); the priority channels (Portugal, France, sport: 755 URLs, then the 30
new ones of the rebuilt catalog) were decoded for 60 s each by FFmpeg: time to the first picture, stalls a player with Media3's buffers would show,
segment errors, codecs against the TV's decoders (read over ADB), live playlist renewal. A second pass rechecked what
the first version of the checker got wrong: FFmpeg 8 refusing `.fmp4` segments, kept-alive connections closed by a CDN
counted as errors, interlaced streams counted as missing frames, a local DNS failure blamed on 553 streams.

**What failed**

- Ended live playlists: 44 URLs (all lists) answer `#EXT-X-ENDLIST` with a frozen media sequence, TVI's CloudFront
  stream among them. Media3 reads such a playlist as a one-minute film: 2.0 played that minute, went back to the menu
  without trying another source, and the probe counted it as working.
- Dead sources: after the fixes, 158 of the 974 priority channels have no working source: HTTP 403 (53), 404 (34),
  time-outs (20), ended playlists (15), HTTP 400 (12), refused (8), others (16). By 2.0's time-outs, a dead channel
  could keep "Reconnexion…" on screen for about 115 s (5 tries of 20 s plus back-off) before saying so.
- Black screen: 2.0 counted a source as playing once the player was ready, before any picture.
- Where it plays: first picture in 1.7 s (median), 3.2 s (90 %), 6.5 s (99 %), FFmpeg from the Mac on 609 streams;
  60 stalls in 22 of the 645 decoded streams; no stream uses a codec the TV cannot decode.
- M3UPT moved 11 channels (RTP Mundo, Porto Canal, ARTV, Canção Nova, 4 Kuriakos, 3 TV Maná) from HLS to DASH
  manifests of the same servers.

**Changes**

- Player: before the first picture a playlist error fails at once and a source gets one more try, the last one too
  (2.0: six internal retries, then up to four tries); start-up time-out 15 s (was 20 s). By these time-outs a dead
  channel now says so within about 31 s, within a second or two for a refusal, a 404 or an unknown host (then counted
  as gone, not as a network hiccup). Not timed on the TV.
- An ended playlist (`ENDED`) moves on to the next source or to a clear message, and the source is greyed; a direct
  stream whose server closes the connection reconnects; a retry after an end seeks, so it really reopens.
- A source counts as playing on its first picture (on its sound when it has no video): ready and black is retried.
- A source that drops 6 times in 10 minutes leaves for the next one; stuck buffering is retried after 15 s (was 30 s).
- Sources are ordered by what the TV saw, then by the last check made outside it: the home-line check built into the
  APK (`tv/health.json`, out of git like the lists) and the daily GitHub check of the catalog (branch `health`, read
  every 12 h, last good copy kept). URLs appear in these files as 12-digit SHA-1 keys only. Logs name the host only.
- Catalog builder: ended playlists are refused; a channel's HLS stream comes before its DASH one (HLS media segments
  are checked, DASH only the manifest and init segment); [`official.m3u`](../tools/official.m3u) gets the 11 HLS
  streams above. Rebuilt from the home line: 907 channels (was 896). Priority channels: 816 of 974 play (2.0: 800 of
  967); TVI, SIC Alta Definição and SIC Replay work again, RTP 1 is back, 12 working channels added, 6 dead ones left,
  none that played was lost. ACTV and BX1, refused by a burst of 404s during the rebuild, were probed again and kept;
  Rakuten TV - Top Movies left the catalog (iptv-org no longer gives it a category; still in the M3UPT list).
- SPORT TV: a SPORT TV category first in SPORT, with the 8 live channels sporttv.pt lists (SPORT TV1 to TV7, SPORT TV+),
  their guide (Portuguese guide ids) and the official app's banner. They are pay channels with DRM: OK opens the
  official SPORT TV app at the channel's sporttv.pt page (a link the app declares it handles), or its Play Store page.
  No stream of them is played or stored.
- Personal list: Settings, "Ma liste personnelle (M3U)" takes the address of a list the user is entitled to (operator,
  subscription); it stays on the TV and shows in ABONNEMENT. Removing it deletes its copy.
- Maintenance: [`stream-health.yml`](../.github/workflows/stream-health.yml) checks the catalog every day from GitHub
  (16 threads, 2 requests per host), publishes only what holds from abroad (works, or 404, DNS, DRM...) and does not
  publish a run where far fewer streams work than the day before (the last good file stays). History, reliability
  score per URL (last 30 runs) and outages are kept in `history.json`; the job summary lists what changed.

**On the TV, 2026-12-14** (TCL, Android 12, 2.1 installed in place, data kept; times from the app's log, from the
source opened to its first picture):

- **Black screens found and fixed.** M6, TMC, Gulli, France 3 Côte d'Azur and France 5 (bare-IP relays of broadcast
  feeds) downloaded their segments at 5 to 20 Mb/s but never showed a picture: the time-out ended them. Their H.264 has
  no IDR frame at all (a 5 s segment of M6: 288 field pictures, NAL types 1, 6, 7, 8, 9, key pictures = I slices with a
  recovery point SEI), and Media3 starts video only on an IDR unless `FLAG_ALLOW_NON_IDR_KEYFRAMES` is set (Media3 1.11's
  HLS extractor sets only 16 and 32). FFmpeg starts on the recovery point, which is why the Mac saw them play. 2.1 sets
  the flag for HLS and direct MPEG-TS: all five now open in 1.1 to 2.5 s.
- **TNT list (26)**: 17 channels open in 0.8 to 2.5 s (1.3 s on average); TFX, NOVO19, TF1 Séries Films, 6ter and LCI
  point to the relay 149.62.177.107, which refuses connections since November: they fail in about 1 s with the message
  (no free legal source from Portugal); France 3's relay (85.14.32.26) does not answer.
- **Portugal, national (36 entries)**: every channel that plays opens in 0.3 to 0.9 s (TVI, CNN Portugal, Porto Canal,
  ARTV, RTP 1, RTP Notícias, Memória, Açores, Madeira, África, Mundo, TVI Ficção, Reality, V+, TVI Internacional,
  Canal 11, SIC Alta Definição); RTP 2 (404), SIC and SIC Notícias (403) and SIC Replay have no free open stream.
- **SPORT TV**: the category shows the 8 channels with their programmes; OK opens the official app on its home screen
  ("Destaques"; the live channels are under "Emissão em Direto"), not on the channel itself.
- **Diagnostics**: the player logs Media3's load errors and the speed of the first three segments of each source at
  W level. The TV's log buffer is 64 KiB and its picture service floods it: read it live (`adb logcat -s S4F`).

**Not verified**: memory use over hours; the personal-list dialog on the TV; DASH decoding on the Mac (its FFmpeg has
no DASH demuxer).

Checks from home, before a release build:

```bash
python3 tools/check_streams.py --lists ~/.local/state/iptv4free/lab/assets/tv    # fast check of all, 60 s decoding of the priority channels
cp tools/.cache/health/health-home-pt.json ~/.local/state/iptv4free/lab/assets/tv/health.json
```

## Follow-up, 2026-12-14: IPTV4FREE 3.0

### Validation levels

`tools/check_streams.py` gives every URL a level: L2 connected (an HTTP answer, even 200, is no more), L3 manifest
read, L4 segments are media, L5 decoded, L6 a minute of continuous playback. L0/L1 (listed, provenance) belong to the
inventory and the registry; L7 is a test on the TV and is never set by a tool.

- **DASH**: a manifest passes the probe only when its initialization and a real media segment (SegmentTemplate with
  `$Number$` or SegmentTimeline, three segments behind the live edge for a live stream; SegmentList; single file)
  are media. Re-probe of the catalog's 18 DASH URLs on 2026-12-14: 16 pass, 1 timeout, 1 HTTP 204.
- FFmpeg from Homebrew has no dash demuxer: `check_streams.py` detects it (`ffmpeg -demuxers`) and decodes the
  initialization plus one segment instead (`DECODES`, L5, never L6: continuity is not measured that way).
- The tools open http(s) only and check every address they connect to (redirects and DNS rebinding included):
  loopback, LAN and link-local are refused unless `--allow-private` (the lab's local test servers).
- Fixtures: `tools/tests/fixtures/h264_no_idr_open_gop.ts` (keyframes without IDR, the M6/TMC case) and a real DASH
  stream served locally (`tools/tests/test_fixtures.py`).

### On the TV (TCL, Android 12), 2026-12-14 afternoon, lab build 3.0

Installed over 2.1 with `adb install -r` (same certificate, data kept). Cold start 0.78 s; interface in French by
default; history kept (40 channels); a SPORT TV entry saved by 2.1 opens the status dialog, not the app; DAZN
section listed (44 entries). First picture while zapping the TNT row: TF1 1.37 s, France 2 1.48 s, France 3 Côte
d'Azur 2.08 s; France 3 (one relay) no picture within 8 s. **Three measures only: nothing concluded.** The test
stopped when someone took the TV back (home, then HDMI 1). Not tested on the TV: Portugal zapping, 30 minutes of
playback, language switch, DASH, personal list. For the 2-hour run: start a channel, then
`python3 tools/tv_endurance.py --tv TV_IP:5555 --minutes 120` (memory trend, CPU, decoder, errors; it never presses
a key).

## Follow-up, 2026-12-21: what "unstable" was worth, and the TV's own answer

The validation of 2026-12-20 (621 streams, 120 s each, 36 at once) called 68 streams unstable, 59 of them Pluto TV's, and 10
ended. Three causes were in the check itself, none in the streams:

1. **The line was full.** 36 readers took the Mac's Wi-Fi to its limit (about 125 Mb/s): with 4 Pluto sessions a segment
   comes in 0.4 s, with 12 in 1.2 s, with 32 slower than it plays. Every stream then "stalls".
2. **FFmpeg's clock jumps** where a channel changes source (`#EXT-X-DISCONTINUITY`, Pluto TV's breaks): it saw a jump of
   95 226 s on one channel, then waited. A player starts a new timeline there and shows nothing.
3. **Killed at the time-out, FFmpeg wrote no summary**, and a slow stream was called mute (`NO_SOUND`: Geekdot has sound).

`tools/check_streams.py` now looks again, once the others are done and four at a time, at what stalled or stopped, from the
playlist and its segments alone (`follow()`, `recheck()`): a stall counts when it comes back. FFmpeg is asked to stop
rather than killed. An address over 4 000 characters (some of Plex's), which FFmpeg cuts, is followed the same way.

| Looked at again on 2026-12-21, from the home line | Streams | Play 60 to 120 s without a stall | Stall | Stopped, still, 404 or mute |
|---|---:|---:|---:|---:|
| Unstable, stopped, mute or 404 the day before | 80 | 58 | 16 | 6 |
| New sport channels (Plex, Rakuten TV, iptv-org) | 74 | 69 | 4 | 1 |
| Other new channels of Plex and Rakuten TV | 151 | 151 | 0 | 0 |

Two of the last line were refused at first (Plex's HTTP 429, a limit on this check's pace) and one looked mute: each played
120 s on the next try. What still fails is mostly far away or local: BX1 and Télésambre on RTBF's server, TVM (Mozambique), TVE RS, Antenne
Réunion, Le Nouveau Manager TV. BX1 now comes from its own server and Le Figaro TV from its own site, which play; the
sites of Télésambre, ACTV and Boukè open another server too, but with a token of the page: not used.

**On the TV** (TCL, Android 12, hardware decoder `OMX.realtek.video.decoder`), with the app's own player and the picture
read back from the video layer (`tools/media3_check.py run --tv`, 60 to 120 s each):

| Streams | Result |
|---|---|
| Pluto TV called unstable, first three (MLB, Bellator, CBS Sports HQ), 120 s | 3 of 3 without a stall, 1 frame dropped in 3 600 |
| Other unstable, ended, still or mute streams, and the 17 DASH ones | see the table below |

| On the TV | Streams |
|---|---|
| Play without a stall | Cavi TV, CNN Brasil, Antenne Réunion and Bouke (first picture after 21 and 30 s), MTV Rocks, Geekdot (with sound), Ecovision, TVE RS, Canal FDR, BAM-TV, 13 of the 17 DASH streams (RTP África and Madeira, Porto Canal, ORF Sport+, Kuriakos, TV Maná...) |
| Stall for good | BX1, Télésambre, Le Nouveau Manager TV, TVM and TVM Internacional, Africanews' DASH fallback |
| Dead or still | ACTV and Reino Infantil (404), STZ TV (a picture that never moves) |

This TV decodes three 720p streams at once and two in 1080p, never four: with more, `ERROR_CODE_DECODING_FAILED` says
nothing about the stream. Four software decoders at once also drown the emulator (over 100 short stalls a channel): it
proves that a channel opens and moves, not that it is smooth.

The check starts only on the TV's screen saver with the HDMI device in standby, stops at the first key of a real remote
(it did, on 2026-12-21 at 15:05), then removes its app and brings the screen saver back.

## Follow-up, 2026-12-22: IPTV4FREE 4.0, before and after, on the TV

The TCL TV played both versions' channels with the app's own player and its own decoder, two at a time, six seconds after the first
picture (`tools/media3_check.py run --tv`; sound off, stopped at the first key of the real remote).

| On the TV, 2026-12-22 | Before (3.2 installed) | 4.0 |
|---|---:|---:|
| Portugal | 71 of 86 play | not played yet |
| France | 233 of 281 play | not played yet |
| Sport | 40 of 64 play (358 to play, stopped) | not played yet |

The TV was taken back at 19:08 (remote, then the console) before the second half: the 4.0 column stays empty until
`tools/tv_watch.py` has played it. Of the 2 357 channels of 4.0 and the owner's lists, 266 were already among those played with 3.2: 263 play.

From the home line, every address of the new catalog was also decoded for 30 to 120 s with FFmpeg: 2 267 played without a stall, 25 stalled at least once, and of 8 DASH channels only segments were decoded, not their continuity.

**Zapping**, in the app itself, the time between the key and the first picture of the next channel:

| On the TV | Before (3.2: each channel opened cold) | 4.0 |
|---|---|---|
| Median of a cold opening, 344 channels | 1.58 s | the same for the first channel |
| Portugal's national channels, a press every 2.5 s | | about 0.1 s |
| Sport channels, a press every 1.5 s | | 0.44 s median; the slowest server 3.2 s |
| Playing with the next one open behind (34 s, 1 016 frames) | | no interruption, 3 frames dropped, 99 MB of memory |

What was found on the way:

- **An address that depends on the country looks dead abroad.** GitHub sees an empty playlist where RTP Memória plays in Portugal. With the
  channels known to be down now hidden, that check would have hidden it: a failure seen abroad no longer undoes what played at home within
  the week, and an address that never worked abroad is never judged there.
- **Passes republished by a third party go stale.** TVI, TVI Internacional and TVI Reality answered 403 that evening through M3UPT's files;
  the pass TVI's own site gives any visitor works.
- **A list's name is not an identity**: "GPTV" of Brazil matched a local station of Texas, "TV Flow" a British channel.
- **Start**: the menu is ready 1.9 s after the app's process starts (channels 1.0 s, guide 0.2 s, menu 0.7 s), the state of its 2 400 channels
  worked out: an address is hashed once, no longer at every look.
