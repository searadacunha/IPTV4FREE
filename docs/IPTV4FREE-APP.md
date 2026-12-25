# IPTV4FREE: one Android TV app

IPTV4FREE is now a single native Android TV app. It keeps the look of the IPTV4FREE Kodi interface
(official logo, electric blue on black, Noto Sans, rail → groups → channels → now/next with a live preview)
and holds everything the STREAMING4FREE hub had, plus the channels, groups and TV guide the Kodi
interface showed. Kodi is no longer needed to watch IPTV4FREE.

| | |
|---|---|
| Project | [`hub/`](../hub/) (Gradle, Kotlin, Media3) — one APK, one entry point (`MainActivity`) |
| Package | `com.local.streaming4free`, kept on purpose: the update installs over the hub and keeps its favorites, history, resume positions and settings |
| Version | 4.1 (versionCode 9); one app since 2.0 (2026-11-23); every version is signed by the release key of [`signing/release-cert.sha256`](../signing/release-cert.sha256) |
| Label and tile | `IPTV4FREE`, official logo (built by [`hub/make_art.py`](../hub/make_art.py) from `iptv-tv-preview/assets/branding/IPTV4FREE-original.png`) |

## What 4.1 adds (2026-12-24)

- **Channels asked for by name**: `tools/lineup.py` reads the names of a TV line-up and looks for the official free stream of each, in any
  language ([LINEUP.md](LINEUP.md)). They are in TÉLÉVISION → Internationale, by country and by language, and in SPORT.
- **Fire TV**: the same APK. YouTube is Amazon's build of the app there, and an app that is not installed opens in Amazon's store when the TV has no Play Store.
- Everything that was waiting in its own pull request: the channels found and repaired since 4.0, free sport in Portugal every 15 minutes, the tests on the TV.

## What 4.0 changes (2026-12-22)

- The menu starts with what plays here: TÉLÉVISION, SPORT, SPORT EN DIRECT, FILMS, SÉRIES, DOCUMENTAIRES, FAVORIS, REPRENDRE,
  RECHERCHE, GUIDE TV, CHAÎNES. Then **ABONNEMENT**: the channels that need an account or a subscription, or are not given to this
  country, by provider, each row starting with the reason; the user's own list is there too. Then **AUTRES APPLIS**: built-in sites,
  YouTube, other apps. Then PARAMÈTRES.
- SPORT, FILMS, SÉRIES and DOCUMENTAIRES open on all their channels, Portuguese first, then French.
- **Zapping**: `Playback.prepare()` opens the next channel ahead, in the direction of the last press, in a second player that keeps three
  seconds of media and stops on its first picture; `open()` takes that player over. The same for the channel the remote rests on for
  0.7 s in a list. One channel ahead, never two: the TV decodes two 1080p pictures at once, not three. It is given back after three
  minutes, when the menu comes back, and is never opened on the bare-address server of the channel on screen.
- Channels known to be down are hidden (Settings → Display shows them again). A check made abroad never hides what played at home
  within the week.
- A channel that only the owner's lists have says so in its details: "from your lists, origin not verified".

## What 3.2 adds (2026-12-21)

- **SPORT EN DIRECT** (second in the menu): *Live and starting soon*, *Ronaldo · Al-Nassr · Portugal* (whatever the
  month), *Boxing, MMA, UFC*, *Free in Portugal*, *Next 7 days*. A row shows the hour in the TV's time zone, the event and
  its best source; the details list the sources with their terms and the broadcasters of other countries. **Announced**: a
  schedule names the event (SPORT TV's guide page, DAZN Portugal's schedule, a broadcaster's YouTube account, a TV guide on
  air 15 minutes after kick-off). **Usual broadcaster, to be confirmed**: nobody announces it yet, only the rights are
  known; the row shows its name with a question mark ("SPORT TV ?"). SPORT TV gives the start of its programme, a few minutes before kick-off. An event without an hour shows its day.
- OK on an event that is on, or starts within half an hour, opens its only source; with several, or days before, a list
  asks which: a channel of the app, the YouTube app, SPORT TV's or DAZN's app (the operators' apps when it is not
  installed), else why it does not play. The usual broadcasters are in `assets/sport.json` (`tools/sport_grids.py`,
  `docs/SPORT-GRIDS.md`).
- **The dot next to a channel**: green, it plays; orange, it stalled in the last check; red, unavailable; blue,
  subscription. None: nobody played it yet. The details say the same in words.
- **Rakuten TV Portugal and Plex**: their free live channels, in their theme's rows, or as fallbacks.
- **SPORT → Other pay channels**: beIN SPORTS, CANAL+ Sport, Eurosport, RMC Sport, ESPN, Sky Sports, TNT Sports, next to
  SPORT TV and DAZN. OK says why a channel does not play here and offers its official app; for a channel of the
  Portuguese operators, also their Android TV apps (NOS TV, MEO, Vodafone TV), where a subscriber watches it live.
- **AUTRES APPLIS → YouTube → Official channels live now**: the accounts of
  broadcasters, leagues and clubs (Canal 11, SPORT TV, L'Équipe, FIFA...) that are live at that moment, opened in the
  YouTube app.
- **TÉLÉVISION → Portugal → National** and **France → TNT** also list the national channels without a source here (SIC,
  CMTV, TF1, France 2...) with the reason, so a missing channel is never a silent one.
- The checks are downloaded at most every six hours, the catalog as soon as its manifest changes, also in the background
  ([one catalog on every TV](CATALOG-SYNC.md)); it shows when the app is opened again. Favourites and
  history keep their place when a channel's source changes.
- **Settings → Data → My personal list** takes M3U or JSON, and uses the guide the list names.
- A channel's details say "playback checked" only when its picture was decoded, "answered" otherwise.
- Backup, restore and rollback of the TV's data from a computer: `docs/SIGNING.md`.

## What 3.0 adds (2026-12-14)

- Two builds of the same app (`docs/LAB.md`): **public** (nothing private, built from a clean clone) and **lab**
  (the owner's lists from a folder outside the repository, French by default). Same package and key.
- Interface in English, French, Portuguese, Spanish, German, Italian and Arabic (right-to-left); Settings choose the
  interface language and, apart from it, the preferred audio languages.
- SPORT → **SPORT TV** and **DAZN** come from the priority registry (`tools/registry.py`): OK on a channel without
  an authorised stream says why (subscription required, no integration for third-party players...) and offers its
  official app as a second choice. Zapping skips such channels.

## Navigation

Home → category → sub-category → content → playback, with the remote only:

| Rail | Sub-categories (column 2) and what they hold (column 3) |
|---|---|
| **TÉLÉVISION** | **France**: TNT (channel-number order), list favorites, information, regional, themes (films, series, kids, sport, docs, music, religion, other), free FAST channels, francophone channels, full France list · **Portugal**: list favorites, national, information, regional and themed, themes, full Portugal list · **En portugais**: Brazil, lusophone Africa, Macao, other · **Gratuite et FAST**: one row per platform (Pluto TV, Samsung TV Plus, Rakuten TV, Plex…, other FAST), each by genre · **Internationale**: international news, English-language, European, by country, by language, music, kids, culture, religion and institutions, general, films and series, sport, full World list · **Autres chaînes**: what nothing classifies |
| **SPORT** | All free sport channels, in Portuguese, in French, international, by discipline (football, combat sports, basketball, motor sports, tennis, golf, cycling, rugby, horse racing, extreme), sport programmes of the guide |
| **SPORT EN DIRECT** | Live and starting soon · Ronaldo, Al-Nassr, Portugal · Boxing, MMA, UFC · Free in Portugal · Next 7 days: each event with its sources, free first |
| **FILMS / SÉRIES** | All channels, in Portuguese, in French, other languages, by genre |
| **DOCUMENTAIRES** | All channels, in Portuguese, in French, international, by theme (history, science and technology, nature, travel and food, economy, society) |
| **FAVORIS** | All, channels, apps and sites (one list, shared by every section) |
| **REPRENDRE** | Recently watched, channels, apps and sites. The app opens on the last thing watched: OK plays it |
| **RECHERCHE** | One search: channels, TV programmes, apps and sites, public lists already downloaded, YouTube (SmartTube) |
| **GUIDE TV** | Now (TNT order), France (TNT), Portugal, tonight (20:30–22:30), sport |
| **CHAÎNES** | All channels, the owner's lists, the groups of the former Kodi interface, the checked catalog by row, the public lists (M3UPT, Free-TV, iptv-org), shown as unchecked |
| **ABONNEMENT** | The user's own list when there is one · SPORT TV · DAZN · beIN SPORTS · CANAL+ · Eurosport · RMC Sport · ESPN · Sky Sports · TNT Sports · Portugal · France: why each does not play here, then its official app |
| **AUTRES APPLIS** | Built-in sites (CINEFUSE, WATCHED) · YouTube (official channels live now, YouTube lives of Free-TV, YouTube apps) · Applications |
| **PARAMÈTRES** | Language, maximum quality, data (refresh lists, refresh guide, clear history), help, where to watch live, about |

Remote: arrows move, OK plays or opens, → on a channel shows its programme, MENU or a long press on OK
toggles a favorite, Back goes one step back (programme → content → level up → groups → menu; from the menu it
stops the preview, then leaves). Full screen: up/down or CH+/CH− change channel within the list it was started
from, OK shows the player's controls (tracks, quality), Back returns to the menu with the channel still playing
in the preview box; OK on that channel (or PLAY) goes back to full screen. CH+/CH− in a list jump ten rows.

## Where the channels come from

| Source | In the app | Notes |
|---|---|---|
| Checked catalog | `hub/src/main/assets/catalog.json`, 2 538 channels, refreshed from the branch `health` | Its other addresses are used when a stream fails ([source engine](SOURCE-ENGINE.md)) |
| The owner's lists (France, Portugal) | the lab folder `~/.local/state/iptv4free/lab/`, outside the repository ([lab](LAB.md)) | **Lab build only**: some are relays the public catalog excludes. `tools/clean_lists.py` keeps what was seen playing; the public build never reads them, and `tools/check_apk.py` fails a public APK that holds any |
| M3UPT, Free-TV, iptv-org | CHAÎNES → Public lists, not checked. Downloaded by the TV, kept 12 h | As their authors publish them, relays included |

The catalog comes first, then the owner's lists: an entry with the tvg-id of a channel already there only gives it a
fallback and its groups. YouTube pages and streams that want request headers are not channels here.

Classification ([`Classify.kt`](../hub/src/main/kotlin/com/local/streaming4free/Classify.kt), unit-tested):
country from the tvg-id (`Name.cc@feed`, a country feed such as `@FR` or `@BR` wins), language from the list,
the feed or the catalog row, else the country; kind of programmes from the list groups (Kodi lists, hub
rubrics, catalog rows), else from the name; FAST platform from the stream and logo addresses; TNT from the TNT
guide's ids; finer cuts (regional, discipline, theme, genre) from names. Name rules are heuristics.

## TV guide

Since 4.0 the guide has three parts. France's (TNT) and Portugal's are read at their source, as below, with their summaries. All other
channels take the catalog's own file, `guide.txt.gz` on the branch `health`: 1 082 channels, hours, titles and kinds only, made by
`tools/guide.py` from the platforms' guides (Pluto TV, Samsung TV Plus, Plex, Rakuten TV: by the platform's own id) and twenty countries' guides (by
tvg-id, or a name only one channel has). The TV reads it in about a second; the public guides behind it weigh 80 MB.

[`Guide.kt`](../hub/src/main/kotlin/com/local/streaming4free/Guide.kt): the two XMLTV files the Kodi instances
used (`xmltvfr.fr` TNT, `epgshare01` Portugal), downloaded by the TV every 12 hours (one retry), read as a
stream, the last 4 and next 30 hours kept, cached on the TV. A channel gets a guide by its tvg-id (and the TNT
guide's old ids, as the list builder did), then a display name equal to its name, then a loose name only one
guide channel has, in its own country only. Measured on the TV on 23 Nov 2026: France 30 channels / 1 188
programmes, Portugal 174 / 8 180.

## Migration matrix

| Function | Source app | Former module | In IPTV4FREE 2.0 | How | State (23 Nov 2026) |
|---|---|---|---|---|---|
| Live channels of the Kodi interface (8 041 entries, 33 groups) | IPTV4FREE (Kodi) | `script.iptv4free` + IPTV Simple, `/sdcard/Download/iptv/*.m3u` | TÉLÉVISION, CHAÎNES (incl. former groups) | Lists shipped in the APK | Merged; played on the TV: TF1, France 2 |
| Now/next, channel programme, TV guide | IPTV4FREE (Kodi) | IPTV Simple EPG | Rows, details panel, → programme, GUIDE TV | Native XMLTV reader | Merged; seen on the TV |
| Live preview while browsing | IPTV4FREE (Kodi) | Kodi video window | Preview box, "EN LECTURE" | One Media3 player moved between full screen and the box | Merged; seen on the TV |
| Favorites of the Kodi interface | IPTV4FREE (Kodi) | `addon_data/script.iptv4free/favorites.json` | FAVORIS | Nothing to move: the file was empty (`[]`, read on the TV) | — |
| Kodi search, groups, quit | IPTV4FREE (Kodi) | add-on buttons | RECHERCHE, CHAÎNES → groups, Back | Native | Merged |
| Checked catalog, rubrics, apps, YouTube lives, public lists | STREAMING4FREE hub | Leanback rows | Every section | Same code and data | Merged |
| Player with source fallback, diagnosis, network wait | STREAMING4FREE hub | `PlayerActivity` | `Playback` | Moved unchanged | Merged; same unit tests |
| Favorites, history, resume positions, settings | STREAMING4FREE hub | SharedPreferences | Same | In-place update (same package and key) | History kept, checked on the TV |
| Search (apps, catalog, lists, YouTube) | STREAMING4FREE hub | `SearchActivity` | RECHERCHE (+ every channel, + TV programmes) | Native panel, TV keyboard and its microphone | Merged; seen on the TV |
| watched.cx full screen | WATCHED (`com.local.watchedtv`) | `src/` | STREAMING → Sites intégrés, FILMS, SÉRIES | Same Java source compiled into IPTV4FREE (not exported) | Opens; the site answered HTTP 451 to the TV (see limits) |
| cinefuse full screen, cursor, site lock | CINEFUSE TV (`com.local.cinefusetv`) | `cinefuse/src/` | Same | Same source; address moved to `cinefuse.xyz` | Opens; the site shows Cloudflare's "verify you are human" check |
| Kodi tile | IPTV4FREE launcher (`com.iptv4free.launcher`) | Android TV launcher | The IPTV4FREE tile itself | — | Replaced |
| Official apps (RTP Play, ARTE, Plex, TVI Player, Molotov…) | hub | app cards | Applications, Sites et applis | Still the providers' own apps | Third-party (by design) |
| YouTube | hub | SmartTube or YouTube | Same | Google allows no other player | Third-party (by design) |

## Choices made without a decision from the owner

- **Package kept** (`com.local.streaming4free`): another package would have started empty and left the hub installed.
- **Kodi lists out of git**, bundled at build time: the repository's catalog policy excludes relays.
- **No browser headers**: 578 list entries ask for a Referer or browser user agent (Kodi sent them); IPTV4FREE
  does not, as the hub never did. They stay listed, marked "en-têtes requis", and may refuse to play.
- **Noto Sans from Google** (2.015, SIL OFL 1.1): the copy shipped with Kodi's Estuary skin rendered wrong glyphs on the TV.
- **Old tiles disabled, not uninstalled** (see below): WebView logins and the test build's data stay on the TV.

## Rollback

- Android refuses a downgrade of a release app. `tools/tv.sh rollback TV_IP OLD.apk` copies the data, then goes back to an
  older version with the data kept (`docs/SIGNING.md`; tried on an emulator, 3.2 to 3.1 and back).
  The 1.1 APK and the other former APKs are kept on the build Mac in
  `~/.local/state/iptv4free-tcl-legacy/backups/20261123-avant-iptv4free-2.0/`.
- Former tiles: `adb shell pm enable <package>` brings each back with its data.

## Tests

- `hub`: JVM unit tests (`./gradlew testPublicDebugUnitTest`, 95 in 3.2): M3U and JSON lists, reliability, refresh policy,
  classification, XMLTV reading and guide matching, sessions of the platforms, sport events and their sources.
- On the TCL TV (Android 12) on 23 Nov 2026, sound off: start and data kept, rail → TV → France → TNT, now/next,
  → programme, TF1 (1.1 s to the first picture, hardware decoder) and France 2 full screen, up/down zapping,
  Back to the preview, favorite (MENU), search, guide sections, CINEFUSE and WATCHED opening. Someone switched
  the TV off with the remote at 20:15: the rest (settings, apps, YouTube hand-off, restart) was not run on the TV.
