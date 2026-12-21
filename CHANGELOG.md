# Changelog

## 3.2 (versionCode 7), 2026-12-21

- **SPORT EN DIRECT**, a rubric of its own (second in the menu), in five lists: *Live and starting soon*, *Ronaldo ·
  Al-Nassr · Portugal*, *Boxing, MMA, UFC*, *Free in Portugal*, *Next 7 days*. The events come from ESPN's public site
  API (no key) and from what the broadcasters announce themselves: SPORT TV's guide page, DAZN Portugal's schedule and the
  official YouTube accounts of 94 leagues, federations, clubs and broadcasters. They know what no fixture list has, such as
  the Saudi Super Cup final of 23 December or a night of boxing (`Sport.kt`, `Grids.kt`, `YouTube.kt`).
- **A source is confirmed or it says it is not**: "announced" when one of those schedules, or a programme of the guide on
  air 15 minutes after kick-off, names the event; otherwise the competition's usual broadcaster, "to be confirmed". Each one
  gives its terms: free, free with an account, subscription, pay-per-view, no source in Portugal. A YouTube live refused in
  Portugal is left out, and a relay of a personal list is never offered as a free source. OK opens the only source of an
  event that is on, or a list to choose from: the stream, the YouTube app, SPORT TV's or DAZN's app, or an operator's.
- **Rakuten TV Portugal and Plex**: their free live channels (47 and 112 in the catalog), opened through a session on
  their own server as their sites do, without an account (`Platforms.kt`). **Pluto TV** the same way: no third-party
  redirector any more.
- **The state of a channel at a glance**: a dot in the lists, green (plays), orange (stalled in the last check), red
  (unavailable) or blue (subscription), and the same words in its details. "Answered" is no longer "playback checked".
- **Catalog proven, larger and refreshed** (`docs/SOURCES.md`): 2 078 channels, 201 with a fallback. Every stream from
  iptv-org needs a proof of origin (`tools/provenance.py`: official platform, own domain, own space at a provider, or shown
  by the channel's official site). New source: TDTChannels (Apache-2.0). Sport in any language; news, kids, documentary and
  general channels in seven.
- **One programme, one entry**: the same channel under several ids is one channel with its fallbacks (Euronews in five
  languages, Sky News, FashionTV, Pluto TV's Nordic copies...). A fallback never changes the language any more ("France 24
  Arabic" for "France 24"), and the Portuguese version of FIFA+ is filed as Portuguese.
- **False positives fixed**: ".com.br" no longer vouches for a name that contains "com", a name in a subdomain proves
  nothing, dynamic DNS, operators' CDNs and a subscription service left open by mistake are refused, a video file, a
  placeholder or a card between two events is not a live channel, and a newcomer that answers but does not play stays out.
- **RTP 2** plays again, from RTP's public server; **BX1** gets its own server.
- **Pay channels**: beIN SPORTS, CANAL+ Sport, Eurosport, RMC Sport, ESPN, Sky Sports and TNT Sports join SPORT TV and
  DAZN, with the reason they do not play here, their official app, and the Android TV apps of the Portuguese operators
  (NOS TV, MEO, Vodafone TV). National channels of Portugal and France without a source are listed the same way.
- **Catalog and checks downloaded by the TV** every six hours from the branch `health`, with the last good copy kept
  and restored by itself; favourites and history follow a channel whose source changed.
- **Personal list**: M3U or JSON; the guide it names in its header (`url-tvg`) is used for its channels.
- **Validation**: 120 s of decoding with bit rate, size, answer time, delay behind live, frozen or black picture and
  silence, pictures to check the channel's identity, and a second look on a quiet line at what stalled, without FFmpeg's
  clock, which jumps where a channel changes source: 58 of the 80 streams called unstable, stopped or mute on 2026-12-20 play. The app's own player runs
  on an Android 12 emulator or on the TV itself (`tools/media3_check.py`), only when nobody uses it.
- **Backup, restore, rollback** of the TV's favourites, history and settings (`tools/tv.sh backup | restore | rollback`,
  `docs/SIGNING.md`); `tools/check_apk.py` refuses a readable build.
- **Maintenance every six hours**: ranking by reliability, dead sources replaced, history, 28 catalogs kept, automatic
  restoration. Nothing is published without `IPTV4FREE_PUBLISH=1`.

## 3.1 (versionCode 6), 2026-12-14

- **Source Discovery Engine** (`tools/sources.py`, `docs/SOURCE-ENGINE.md`): one `SourceAdapter` per list (M3UPT,
  official, iptv-org, Free-TV report-only, lab lists never public); conditional downloads (ETag) that keep the last
  good copy; kids and sport channels discovered in every language (official FAST platforms only); incremental
  probing (new streams and results older than a day) with expiry of unlisted URLs.
- **Maintenance without AI** (`tools/maintain.py`, `tools/schedule.sh`): catalog refresh from the home line in its own
  worktree with an anomaly guard and a pull request (never merged automatically), lab health, signed builds through
  the disk guard, install on the TV only when it is idle (screen off or screensaver, nothing playing, HDMI device in
  standby).
- **TV guide**: France and Portugal always, Spain, Germany, Italy, UK, Brazil, Belgium and Netherlands on demand (the
  countries of the favourites and the history); conditional downloads (304), streamed inflation capped at 400 MiB.
- **Filters and diagnostics**: TELEVISION → by quality (1080p, 720p, SD, unknown); Settings → display: hide unavailable
  channels, technical overlay in full screen (protocol, picture, codec, bitrate, decoder hardware/software, first
  picture, interruptions and their length, buffer, dropped frames, last error, source; never a URL).
- **Source ranking**: with no history on the TV, a source that played a full minute without a stall in the last check
  comes first; `DECODES` (DASH checked from its segments) now counts as working in the app.
- Kids in other languages get their own catalog row.

## 3.0 (versionCode 5), 2026-12-14

- **Public and lab builds** (`docs/LAB.md`): the public APK is built from a clean clone and holds nothing private;
  the lab APK adds the owner's lists from a folder outside the repository. `checkPublicAssets` (Gradle) and
  `tools/check_apk.py` (CI) stop a public build that carries a list, a key, a LAN address or a lab-only host.
- **Seven interface languages**: English (fallback), French, Portuguese, Spanish, German, Italian, Arabic
  (right-to-left). Settings: interface language, and separately the preferred audio languages.
- **Priority channel registry** (`tools/registry.py`, `tools/priority_channels.json`): SPORT TV 1-7 and +,
  Canal 11, DAZN per country, kids and sport brands, built from the iptv-org database (closed channels left out,
  ISO 3166 countries, ISO 639-3 languages). A channel without an authorised source shows why
  (`SUBSCRIPTION_REQUIRED`, `PROVIDER_INTEGRATION_UNAVAILABLE`, `SOURCE_NOT_AUTHORIZED`, `DRM_UNSUPPORTED`,
  `NO_SOURCE`); its official app is a second choice, never counted as playback. New SPORT → DAZN section.
- **Stream validation**: DASH passes only with a real media segment; levels L0-L7 in `tools/check_streams.py`;
  DASH decoded from its segments when FFmpeg has no dash demuxer; the tools refuse loopback and LAN addresses
  (redirects and DNS rebinding included) unless `--allow-private`, and open http(s) only.
- **Reliability**: retry delays get up to 25 % jitter.
- **Fixes**: `HashMap.merge`/`putIfAbsent` (API 24) on a minSdk 23 app; Media3 opt-ins (lint: 0 errors).
- **Tests**: Kotlin 67, Python 78 (fixtures: H.264 without IDR, a real DASH stream on a local server).

## 2.1 (versionCode 4), 2026-12-13

Playback reliability, stream checks (`tools/check_streams.py`), SPORT TV category, personal M3U list, start on
I frames without IDR. See `docs/PLAYBACK-RELIABILITY.md`.

## 2.0 (versionCode 3), 2026-11-23

One Android TV app for live TV and streaming (`docs/IPTV4FREE-APP.md`).
