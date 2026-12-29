# Changelog

## 4.2.5 (versionCode 15), 2026-12-25 · candidate

- **One catalog on every TV** ([docs/CATALOG-SYNC.md](docs/CATALOG-SYNC.md)). The app follows a manifest: version, number of channels, digest of their ids,
  SHA-256 and the commit that holds the file. Channels, addresses, logos, rows, tvg-ids, priority entries and YouTube accounts change without a new APK.
- Checked at the start and every two hours in the background, also after the TV restarted. A new catalog shows when the app is opened again, never while something plays.
- A catalog the app could not load is set aside for a day and the one before it comes back; `catalog_sync.py --rollback` does the same on every TV.
- The lab edition has its own catalog: the public one and `catalog/lab.json`, 231 channels each with the proof of its origin. The owner's private lists are neither published nor synchronised.
- The guide of the catalog's channels (`guide.txt.gz`) is published twice a day.
- `tools/catalog_parity.py` compares every connected TV with the manifest without showing anything on it.
- From 4.2.1 to 4.2.4: franceinfo from its own site, official access of the TNT channels without a free stream here, a stuck Fire TV decoder told apart from a dead stream.

## 4.2 (versionCode 10), 2026-12-24 · candidate

- 2,595 catalog channels including 287 sports channels. The 57 additions and one extra TV9 Telugu fallback each passed a two-minute home playback check in Portugal and a visual review. The previous 2,538 entries retain their primary addresses.
- The sports additions include DAZN TV on Pluto TV Canada, After Foot TV, So Foot+ and TNA Wrestling. The DAZN feed has its own schedule. DAZN 6 is [discontinued in Portugal](https://forum.nos.pt/televisao-nos-5/canais-de-desporto-premium-bilhete-anual-dazn-45466?postid=387099).
- A separate YouTube row opens 44 broadcaster live pages and identifies 14 children's episode loops. The checks cover the official accounts and live pages from Portugal. Playback depends on the YouTube app.
- The sport watcher revisits pay-only events 24 hours, three hours and 30 minutes before kickoff and at kickoff. Its watchlist includes the sports accounts from PR #24.
- [Private line-up review](docs/REVIEW.md) keeps research and playback evidence across restarts. A brand name alone no longer ends a search. Local news streams are labelled separately from full US stations. National versions remain separate even when their names match.
- Candidate validation on Android TV and Fire TV is pending.

## 4.1 (versionCode 9), 2026-12-24

- **Channels asked for by name** (`tools/lineup.py`, [docs/LINEUP.md](docs/LINEUP.md)). Give it the names of a TV line-up: it says which of its
  channels are already here, which are pay channels, and looks for the official free stream of the others on their own sites, in any
  language. 69 channels came in that way, each played two minutes from the home line and looked at. No address, account or password of the line-up is kept.
- **One address, several channels.** On four free platforms (Ottera, Publica, NEW ID, Xumo) every channel has the same path and a number says which. The
  number was not read: 114 streams had another channel's identity, most of them had vanished, and the few left served as each other's
  fallback. 43 channels are back with 35 fallbacks, all played a minute: Sky News International Americas, K-Star Golf, World Billiards TV, Robocar POLI, a dozen
  Stingray channels... Fifteen others do not play today (DFB Play, Motorvision, EASL TV...) and stay out until they do.
- **A fallback is the same channel.** DW no longer turns into a children's channel nor into DW in Spanish, KidsFlix into local stations, France 24 in
  Arabic into English and French, Tabii Spor into TRT 1. `keep_apart()` holds the builder to it, and a test holds the catalog.
- **The children's row is for children.** South Park (22 channels), Adult Animation and Death Note were filed there under "Animation": they are in SÉRIES. Two
  adult channels and two run by fans without rights (Toonami Aftermath, NickOnline) are gone, and no list can bring them back. The Russian channels the EU suspended are refused by their servers.
- **LCI**, live and without an account on TF1's site, in Portugal too: the player knew how to open it, the catalog did not have it.
- **Fire TV** (Fire OS 6 to 8): the same APK, YouTube's Amazon build, and Amazon's store when there is no Play Store. Not tried on a Fire TV yet.
- What was waiting apart is in this version: the channels found and repaired since 4.0, free sport in Portugal every 15 minutes (`tools/sport_watch.py`), the
  catalog played on the real TV when nobody uses it (`tools/tv_watch.py`).
- Catalog: 2 538 channels, 372 with a fallback, 266 of sport.

## 4.0 (versionCode 8), 2026-12-22

An IPTV app first: it opens on channels that play, not on a directory of services.

- **Free channels and the others, apart.** SPORT opens on every free sport channel, Portuguese ones first; the same for
  FILMS, SÉRIES and DOCUMENTAIRES. What needs an account or a subscription (SPORT TV, DAZN, beIN SPORTS, CANAL+...), or is not
  given to this country (TF1, M6, SIC...), is in a section of its own, **ABONNEMENT**, each row saying why before anything else.
  Sites, YouTube and other apps are in **AUTRES APPLIS**, at the end: no list of channels opens another app any more.
- **Instant zapping.** The channel of the next press is opened ahead, silent, stopped on its first picture; so is the one the
  remote rests on in a list. On the TCL TV, across Portugal's national channels, the picture is there about 0.1 s after the key; with a
  press every second and a half across sport channels, half of them within 0.44 s. A cold opening takes 1.58 s there (median of
  344 channels). Three minutes after the last press, the player opened ahead gives its decoder back.
- **2 300 channels** (3.2: 2 078), 287 with a fallback (201), 212 sport channels (147), 17 of them in Portuguese (3). Every one was played,
  not only probed: 2 267 played for 30 to 120 s without a stall from the home line, 25 with one, and 8 DASH ones had their segments decoded; the new ones were not yet played on the TV.
- **New sources**: the free line-ups LG Channels gives Portugal, France and Brazil, Samsung TV Plus Brazil and Free Live Sports, and the
  sport channels of Xiaomi TV+ and TCL TV+ (`Lineup` in `tools/sources.py`). TVI, CNN Portugal, V+ TVI, TVI Reality, TVI Ficção
  and TVI Internacional come from TVI's own site, which gives any visitor a pass for a day, no more from passes republished by a
  third party; LCI from TF1's site, without an account.
- **A guide of its own** (`tools/guide.py`): one file of 0.4 MB with the hours and titles of 1 082 channels, Pluto TV's and Plex's by
  their own ids, where the public guides weigh 80 MB. France's and Portugal's guides are still read at their source, with their summaries.
- **Updates that need nobody's computer**: every six hours GitHub drops the addresses gone for good, takes the lists' new ones, lets in
  the new Portuguese, French and sport channels that really play, rebuilds the guide, and the app downloads the result
  (`tools/refresh_catalog.py`, `.github/workflows/stream-health.yml`). A failure seen abroad never hides a channel that plays at home:
  RTP gives an empty playlist outside Portugal.
- **One channel, one entry**: the owner's lists and the catalog are merged by tvg-id, the other addresses become fallbacks; channels known
  to be down are hidden (Settings → Display). National channels come first, in the order of their country's TV.
- **The owner's lists** go through `tools/clean_lists.py` before the lab build: only what was seen playing, no relay of a pay channel. The
  lists themselves are never written.
- A stopped channel logs how it played: time to the first picture, interruptions, frames dropped.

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
