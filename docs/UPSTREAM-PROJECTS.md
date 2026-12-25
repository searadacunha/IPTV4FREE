# Projects studied for the source engine (2026-12-20)

What each project does, what its licence allows, and what IPTV4FREE takes from it. "Taken" names code or data in this
repository; an idea seen elsewhere and written again here is listed as such. Nothing is copied from a project without a
licence.

| Project | Licence | What it is, and how it keeps itself up to date | Taken here | Not taken, and why |
|---|---|---|---|---|
| [iptv-org/iptv](https://github.com/iptv-org/iptv) | Unlicense | 11 525 streams in per-country M3U files. Changes come as issue forms, a daily job applies the approved ones, validates, and generates the index and the per-language, per-country and per-category lists. `playlist:test` opens the first segment; a link is marked geo-blocked, not removed | Index and language lists as candidates (`IptvOrg`) | Three streams out of five among our candidates: re-streams of pay channels and relays. The project lists any public stream, so each one needs a proof of origin here |
| [iptv-org/database](https://github.com/iptv-org/database) | Unlicense | 32 296 channels: ids, feeds, countries, languages, categories, official website, closing date; CSV files edited through issue forms | Channel ids and variants (`registry.py`); the **website** of each channel, which `provenance.py` reads to prove a stream; names, to give TDTChannels' entries their tvg-id | Logos: the lists already carry them |
| [iptv-org/api](https://github.com/iptv-org/api) | Unlicense | The same data as JSON (`streams.json`, `channels.json`, `feeds.json`, `guides.json`, `blocklist.json`) | `channels.json`, `feeds.json`; its stream format is one of the JSON lists the app and the tools read | `blocklist.json`: already applied upstream, its channels have no stream in the index |
| [iptv-org/epg](https://github.com/iptv-org/epg) | Unlicense | Grabbers for hundreds of guide sites (Node.js), run by whoever needs a guide; no hosted guide of its own | Nothing yet: the app reads two ready XMLTV files for France and Portugal and seven others on demand | Running it needs Node.js and hits the operators' sites for each user; M3UPT's guide, made with it, is only published as `.xz`, which Android does not read |
| [iptv-org/awesome-iptv](https://github.com/iptv-org/awesome-iptv) | none | Directory of players, providers and tools, kept in GitHub discussions | Used to look for other projects | A list of links, no data |
| [LITUATUI/M3UPT](https://github.com/LITUATUI/M3UPT) | MIT | Portuguese channels, official streams only; an hourly job renews the anonymous token TVI's site gives everybody | All its TV entries (`M3UPT`), TVI's family through its renewed playlists | Entries that need a DRM key written in the list (RTP 1, RTP 2, SIC, RTP Açores): a key is never used here. DocuBox, served by a Slovak operator's CDN |
| [Free-TV/IPTV](https://github.com/Free-TV/IPTV) | none stated | One official stream per channel, in Markdown tables; a fast check every six hours and a deep one every two days (several attempts, then a segment, then ffprobe), published as a dashboard | Nothing copied; the TV downloads the list itself. Seen there and written again: an HTTP 200 can be a decoy (RAI's "not available" video), so a video file is never a live channel | No licence |
| [LaQuay/TDTChannels](https://github.com/LaQuay/TDTChannels) | Apache-2.0 | 476 Spanish and international streams with each broadcaster's site; only official, public, free sources are accepted, pull requests are validated by a script | The table `TELEVISION.md` (`TDTChannels`), with attribution | Links with a personal or shared token; the files hosted on tdtchannels.com, which have their own terms |
| [edumserrano/pt-iptv](https://github.com/edumserrano/pt-iptv) | none | A copy of M3UPT whose TVI tokens are renewed every five hours, with a health comparison between the copy and its source | Nothing copied. Same idea, written here: compare a run with the one before and never publish a suspect one | No licence; nothing M3UPT does not have |
| [kristofferR/IPTVChecker](https://github.com/kristofferR/IPTVChecker) | MIT | Desktop checker (Rust, Tauri): alive, dead, geo-blocked, DRM, audio-only; screenshots, bit rate, frozen picture, label mismatches | The list of placeholder files and the frozen-picture filter (`scale=320:-2,freezedetect=n=-50dB`), credited in THIRD_PARTY_NOTICES | The application itself: our checks already run without a screen |
| [THEROCKSSS/sorted-iptv](https://github.com/THEROCKSSS/sorted-iptv) | none | iptv-org's data sorted by language and category, with a web page; three scripts run by hand, last in July 2026 | Nothing: same data as iptv-org, older | No licence, no check of the streams |

## Found on the way

| Project | Licence | Why it matters | Use |
|---|---|---|---|
| [Paradise-91/ParaTV](https://github.com/Paradise-91/ParaTV) | none | French channels, tokens renewed by GitHub Actions | None: its CDN links for TF1 refuse players, its Swiss operator links are relays |
| [matthuisman/i.mjh.nz](https://github.com/matthuisman/i.mjh.nz) | none | Channel tables of Pluto TV, Samsung TV Plus, Plex, Roku, and the redirector `jmp2.uk` the lists use | None of its data. Its redirector opened Pluto TV's sessions from another country: the app and the tools now open them on Pluto's own server (`Pluto.kt`, `pluto_url`) |
| [pandvan/rakuten-m3u-generator](https://github.com/pandvan/rakuten-m3u-generator) | none | Rakuten TV's live channels, several countries | Nothing copied: read to know that the site's API needs no account; the adapter is written from the API's own answers, for Portugal only |
| [BuddyChewChew/app-m3u-generator](https://github.com/BuddyChewChew/app-m3u-generator), [kineticman/FastChannels](https://github.com/kineticman/FastChannels), [dearbulut/iptv](https://github.com/dearbulut/iptv) | none, none, Unlicense | Aggregators of the sources above | None: second-hand copies add no channel and hide where a stream comes from |

## Follow-up audit (2026-12-22): Portuguese and sports candidates

The baseline is PR #17 at `7b532e2819e3fe831b33d01c4d822a8fc3bf4cd6`: 2,078 catalog entries, of which
23 are in the Portugal live row and 147 in the sports rows (3 Portuguese-language, 4 French, 140 international).
The main licensed upstreams (M3UPT, iptv-org and TDTChannels) are already used; importing copies of those lists does
not prove any additional channel works. No changes were made to the shipped catalog.

| Repository reviewed | Licence / assessment | Decision |
|---|---|---|
| [freecasthub/public-iptv](https://github.com/freecasthub/public-iptv) | README declares Unlicense; repository API does not identify a licence file. 108 entries in the main playlist, 24 sports entries; five exact sports URLs already in the catalog. At least one bare IP in sports, so the upstream's claim of official sources is insufficient. | Independently review individual public-broadcaster endpoints only. No raw playlist or logos copied. |
| [bitinfinitus/public-domain-catalog](https://github.com/bitinfinitus/public-domain-catalog) | No licence detected by GitHub API. The Portugal/Europe and Brazil live lists contain 16 entries; several already exist; do not assume live broadcasts are public-domain works. | Inspect individual public-source addresses, not copy its files, artwork or descriptions. |
| [cesarsferreira/m3u](https://github.com/cesarsferreira/m3u) | Describes the same M3UPT project. | No parallel adapter: redundant source. |

Seven individually checked candidate identities are now recorded in `tools/audited_public_sources.json`.
None of the seven exact URLs was in the baseline catalog (primary or alternate); several are nevertheless already
listed by iptv-org. That is a candidate count, not a count of added channels.

| Candidate | Why considered | Gate before probe |
|---|---|---|
| Canal Gov; Canal Educação (Brazil, Portuguese) | EBC public broadcasts with own-domain endpoints and official live pages | eligible |
| TDM Sports (Macau); TVRI Sport (Indonesia) | Public broadcasters with own-domain endpoints | eligible, actual territorial availability untested |
| ARTV (Portugal) | Parliament's official Web TV exists; new candidate hosted by a CDN | exact current origin proof required |
| Canal Saúde (Brazil, Portuguese) | Fiocruz has an official live page; candidate hosted by a CDN | exact current origin proof required |
| Esport3 (Catalonia) | 3Cat has an official sports channel and live page; candidate uses another registered domain | exact current origin proof required |

All candidates are rechecked through the existing pipeline. The manifest contains the discovery repo and official
broadcaster page for each candidate. The new `AuditedPublic` source refuses tokens, DRM, required headers, bare IPs,
protected brands and known re-streamers. For a different registered domain it requires a fresh exact stream proof
for the same channel ID; a host-only proof is insufficient. Neither origin eligibility nor presence in a playlist is
a successful playback test. The next home-network run must pass the ordinary probe and a separate two-minute playback check before publishing an item to
the catalog. No regional bypass, modified headers or credentials. SPORT TV's subscription remains unchanged.

Live media requests from this workspace are not reachable; validation of these candidates in Portugal is pending.

## Expanded audit: dynamic Portuguese/sports discovery (2026-12-22)

Further review used parsed M3U entries and exact URL comparisons, not the number of repositories, stars or `#EXTINF` markers.
No raw playlists were copied into the repository.

| Additional repository | Review / outcome |
|---|---|
| [streamline-iptv/iptv-playlists](https://github.com/streamline-iptv/iptv-playlists) (Doubo Public Channel Directory) | Generated `dist` playlists under CC BY 4.0, code MIT. Distinct directory with daily health checks according to its README. Use only its licensed generated lists as discovery, not its unreviewed sources. Independently filter origin and channel identity; do not copy code. |
| [iptv-com/iptv](https://github.com/iptv-com/iptv) | 21 parsed Brazil entries; all exact URLs already present in the relevant iptv-org snapshot. No adapter. |
| [SamuelSantos-R/cattv-playlist](https://github.com/SamuelSantos-R/cattv-playlist) | 172 parsed Brazil entries, 171 exact URLs already present in iptv-org; remaining entry not relevant video. No adapter. |
| [josemtocco/iptv-br-updater](https://github.com/josemtocco/iptv-br-updater) | 150 parsed Brazil entries, all exact URLs already present in iptv-org. No adapter. |
| amr-pt/tdt-iptv | 66 parsed entries; includes M3UPT copies and other entries with required headers/protection. No licence detected, no import. |
| cesarsferreira/m3u; danielfreire-dev/IPTV | 139 and 63 parsed entries respectively; predominantly older M3UPT copies. No parallel adapter. |
| Naghiyev1/open-sports-tv; irshadpc/openTV | Players/directories relying on iptv-org or official pages; no independently verified additional linear streams. |
| IMAN-Py/open-tv-atlas | Rebuilds from iptv-org; no separate adapter. |
| freeview/iptv | Unavailable during inspection; no import. |
| Two additional mixed FTA/sports lists | Rejected bulk import: protected/mixed entries or required request headers. |

### Doubo snapshot, compared with the PR #17 catalog

| Stage | Count |
|---|---:|
| Distinct (channel ID, URL) pairs after deduplicating six available lists | 453 |
| Candidates after channel metadata, relevance, HTTPS/manifest, access and content filters | 136 |
| Origin-eligible among the 136 (own registered domain or fresh exact proof) | 14 |
| Exact candidate URLs absent from baseline, including alternate URLs | 77 |
| Of those 77, origin-eligible now / awaiting exact broadcaster proof | 3 / 74 |
| Distinct channel identities among the 77 not in baseline | 26 |
| Sports candidates among the 77 | 57 |
| Portuguese-language candidates among the 77 (may overlap sports) | 23 |
| New channels with confirmed local playback in this workspace | 0 |

Six available lists: Portugal, Brazil, Angola, Mozambique, Portuguese-language and sports. Macau and Cape Verde list URLs were missing in this snapshot; optional missing lists do not stop the source. Counts are an offline evaluation of the downloaded snapshot against the baseline (not guaranteed to stay constant). The 77 candidates are not 77 added channels. Most require exact broadcaster evidence, and some may never become eligible or play in Portugal. One of the three origin-eligible new URLs overlaps the initial seven-candidate manifest. The new adapter refreshes instead of freezing these findings in a static list.

These addresses are now checked one by one by `tools/harvest.py` (`docs/HARVEST.md`), with those of the GitHub
repositories it finds. Lists without a licence only tell it that an address exists: names, ids and logos come from the
iptv-org database, and the right to use a stream from its broadcaster's own site.

## Players and gateways for a subscription's formats (2026-12-24)

Looked at for `tools/lineup.py` and for running on a Fire TV: how they read an account (Xtream-compatible API, M3U, Stalker portal). The two calls
the tool needs, `get_live_categories` and `get_live_streams`, are written here from the servers' answers; no code was copied.

| Project | Licence | What it is | Use |
|---|---|---|---|
| [Amitk2108/tiviate](https://github.com/Amitk2108/tiviate) | GPL-3.0 | Android TV and Fire TV player (Fire OS 7 and 8): M3U, Xtream, Stalker, guide | None in the code (this repository is MIT); shows that one APK serves Fire TV and Google TV |
| [oxyroid/M3UAndroid](https://github.com/oxyroid/M3UAndroid) | GPL-3.0 | Android and Android TV player, M3U and Xtream | None, same reason |
| [euzu/tuliprox](https://github.com/euzu/tuliprox) | MIT | Self-hosted gateway: M3U, Xtream, HDHomeRun, with fallbacks | None: IPTV4FREE needs no server at home |
| [ozankaraali/QiTV](https://github.com/ozankaraali/QiTV) | MIT | Desktop client for Stalker portals and Xtream | None yet; the one to read if a line-up only comes from a portal |
| [TNT-Likely/xplayer](https://github.com/TNT-Likely/xplayer) | MIT | M3U player for Android TV, iOS and desktops, with iptv-org built in | None: same lists |
