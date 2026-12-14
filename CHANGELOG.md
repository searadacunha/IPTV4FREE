# Changelog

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
