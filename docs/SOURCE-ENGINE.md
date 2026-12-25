# Source Discovery Engine, priority registry and maintenance

No LLM runs in any of this: every step is a script, and a scheduled job runs them all every six hours.

Three questions are kept apart, everywhere: **may** IPTV4FREE use this stream (rights), **does it play** (technique),
and **why not** when it does not (DRM, territory, subscription, server, this computer's own network).

## Sources (`tools/sources.py`)

One `SourceAdapter` per list: where it is, why its streams may be used (`scope`), which entries become candidates
(`select`) and which may enter the app (`rights`, then `authorised`: a gate applied before any ranking, never a score).
A list may be M3U or M3U8, JSON (`probe_streams.parse_list`: TDTChannels' format, the iptv-org API, or any list of
objects with a name and an address) or TDTChannels' Markdown table. Names, tvg-ids, logos and categories are kept.

| Adapter | Scope | Enters the app |
|---|---|---|
| `M3UPT` | Portuguese and lusophone broadcasters' own streams | yes, unless a bare IP, an operator's relay, a DRM key or a sanctioned channel |
| `Officiel` | `tools/official.m3u`, broadcasters' own streams checked by hand | same |
| `TDTChannels` | Spanish and international broadcasters' own streams (Apache-2.0) | same; links with a token are left out |
| `iptv-org` | French and Portuguese channels; sport in any language; news, kids, documentary and general channels in English, Spanish, German, Italian, Arabic; films and series in English and Spanish | only with a proof of origin, below |
| `Rakuten` | Rakuten TV's free live channels of Portugal, from the API of its site | yes |
| `Plex` | Plex's free live channels, in the line-up its server gives a visitor from Portugal | yes, unless its line-up says DRM |
| `Lineup` | the free line-ups of LG Channels (Portugal, France, Brazil), Samsung TV Plus (Brazil) and Free Live Sports; the sport channels of Xiaomi TV+ and TCL TV+; as apsattv.com lists them | only from the hosts such platforms use, never under a pay channel's name; advertisers' blanks (`[DEVICE_ID]`...) are taken out of the address |
| `Free-TV` | no licence stated | never (report only; the TV downloads that list itself) |
| `Harvested`, `Wanted` | what `tools/harvest.py` and `tools/lineup.py` found and played two minutes ([HARVEST.md](HARVEST.md), [LINEUP.md](LINEUP.md)) | yes, when the origin still holds |
| `LabLists` | the owner's personal lists (lab folder) | never in the public catalog; lab build only |

Lists are downloaded conditionally (ETag, Last-Modified) into `tools/.cache/sources/`; the previous copy is kept when
a download fails, is not a list, or loses more than half its entries. Adding a source is one class.

A national line-up names its channels, without ids. One whose address or name the lists know takes that identity, but in the line-up's
own language only: "TV Flow" of Brazil is not Britain's FlowTV, and a series dubbed in Portuguese is not a fallback for the original.
Sport channels are the exception: the same international feed everywhere.

## Proof of origin (`official()`, `hosted()`, `tools/provenance.py`)

iptv-org lists any public stream, re-streams of pay channels included. One of its entries enters the catalog only when
one of these holds:

1. **Official platform**: Pluto TV, Samsung TV Plus, Amagi, Wurl, Rakuten... (`FAST_HOSTS`).
2. **Own domain**: the registered domain carries the channel's name, or is its official site's (iptv-org database).
   A name in a subdomain proves nothing: anyone can create `espn.example.com`.
3. **Its own space at a streaming provider** (`HOSTING`: Infomaniak, Freecaster, Okast...) under the channel's name.
4. **Shown by its official site**: `tools/provenance.py` reads the channel's site, its live pages, the players they
   embed and their scripts, or opens the page in a headless Chrome, and looks for the stream. Each proof is in
   `tools/provenance.json` with the page and the date; a few are written by hand, with the reason.

Never, whatever the rest says: pay channels and channels free in one country only on a shared CDN (`PROTECTED`),
operators' CDNs and known re-streamers (`RELAYS`), dynamic DNS and free hosting (`ANONYMOUS_HOSTS`), fan-made channels
(`UNLICENSED`), bare IP addresses, RT and Sputnik (EU regulation 2022/350). A stream nothing authorises is not even opened.

## Platforms opened through a session (`platform_url()`, `Platforms.kt`)

Pluto TV, Plex, Rakuten TV, TVI and TF1 (for LCI) give a stream to whoever opens a session on their server, as their sites do in a browser:
no account, no key, the visitor's true country, the platform's own advertising. The catalog keeps a lasting address (the
list's Pluto link, Plex's part, Rakuten's channel page with its language), which is what favourites and checks name; the
tools and the app ask for the playable one when the channel opens, with the same calls.

- **Pluto TV**: the lists link a third party's redirector, which opened the session from its own country: it is not used.
- **Plex**: one visitor's token per run, kept in memory. Its server answers 429, then 400, to a burst: the probe spaces its
  requests by 0.4 s and three readers at most play its channels at once. One viewer never sees that limit.
- **TVI's group** (TVI, CNN Portugal, V+ TVI, TVI Reality, TVI Ficção, TVI Internacional): the addresses are those its pages name; its site
  gives any visitor a pass for a day, asked for at most every six hours and kept in memory.
- **LCI**: TF1's site gives its stream (DASH, no DRM) without an account, in Portugal too. The session lasts four hours: a channel that
  was playing opens another one by itself. The group's other channels answer 403 here.
- **Not Dailymotion**, which several French broadcasters embed (CNews, franceinfo, Sport en France): its CDN refused nine requests out of ten
  from a player that says what it is (2026-12-22), and this one never passes for a browser.
- **Rakuten TV**: the market is Portugal (`market_code=pt`), the only one this project may ask for from its home line.

A channel both platforms carry is one channel with a fallback; one the lists know under the same name becomes a fallback
of the listed one (`same_channel()`). GitHub's checks leave them out, Pluto TV excepted: their answer depends on the country.

## Broadcasters' YouTube lives (`hub/src/main/assets/youtube.json`)

The channels' own YouTube accounts, each with the official page that links to it or YouTube's verified badge. When it
shows SPORT EN DIRECT or AUTRES APPLIS → YouTube, the app reads each account's light page: it
names the current or next live, says whether it is on air or when it starts, and the countries where it plays. A video
only scheduled is never listed as live, one refused in this country is left out (on 2026-12-21 the AFC announced Al Nassr
– Al Wasl live on YouTube, everywhere but in Portugal). The video opens in the YouTube app; no stream address is extracted.

## Catalog (`tools/probe_streams.py`)

Probes the authorised candidates (HLS: master, variants, segment; DASH: initialization and a real media segment),
again after a day when they worked and after five hours when they failed. Refused: web pages, video files (RAI answers
"not available in your country" with a real video and HTTP 200), ended playlists, placeholders, audio only. A channel's
sources are ranked by `reliability()` (recent checks count more; real playback counts before a probe); the address
already first stays first unless another is clearly better, so favourites stay put. A channel that worked less than
four days ago stays listed. With `--proven`, a stream whose last check in `--history` failed is left out whatever it was before.

## Priority channels, and adding a provider or a country (`tools/registry.py`)

`tools/priority_channels.json` names the channels that matter (P0: SPORT TV, Canal 11, DAZN, beIN, CANAL+ Sport,
Eurosport, RMC Sport, ESPN, Sky Sports, TNT Sports, the national channels of Portugal and France; P1: kids and other
sport brands) and what each provider allows, with the evidence and its date. `python3 tools/registry.py` expands it
with the iptv-org database into `hub/src/main/assets/registry.json`. A registry channel plays only through a checked
catalog source of the same channel and country; otherwise it carries its statuses:

| Status | Meaning |
|---|---|
| `SUBSCRIPTION_REQUIRED` | a pay channel (provider seed) |
| `PROVIDER_INTEGRATION_UNAVAILABLE` | the provider offers no API or licence to third-party players |
| `GEO_RESTRICTED` | the official live is limited to another country |
| `DRM_UNSUPPORTED` | protected stream this player cannot use |
| `SOURCE_NOT_AUTHORIZED` | streams circulate (iptv-org lists one) but none passes the rules above |
| `NO_SOURCE` | nothing known |

`app` names the provider's official Android TV app; `operators` marks channels also carried live by the Android TV apps
of the Portuguese operators (NOS TV, MEO, Vodafone TV) for their subscribers. To add a provider or a country: add a
group or a provider to the seed, run the script, commit the seed and the JSON. No Kotlin change.

## Updates without a computer at home (`.github/workflows/stream-health.yml`)

Every six hours GitHub checks every address, then `tools/refresh_catalog.py` works out a catalog without what is gone, in the job's report and for its guide. It runs abroad, so it only
acts on what holds from anywhere: an address that has worked there and is gone twice in a row (404, no such host...) leaves; the new
address the lists give for that channel comes in once it answers; a Portuguese, French or sport channel nobody had comes in once
thirty seconds of it were decoded; more than a tenth of the channels lost means a broken run, and the last catalog stays. `tools/guide.py`
then writes the guide. `health.json`, `guide.txt.gz` and the report go to the branch `health`; the catalog there has one writer, `tools/catalog_sync.py` ([one catalog on every TV](CATALOG-SYNC.md)).

## Maintenance from the home line (`tools/maintain.py`, `tools/schedule.sh`)

The full rebuild, from the line the TV uses: the only place where a channel for Portugal alone can be judged.

| Step | What it does | Safety |
|---|---|---|
| `catalog` | lists, proofs (weekly), incremental probe, ranking, registry, into `state/catalog/current` | refused when it lost 40 % of the channels, half of a row, or a fifth of the priority channels: the last good one stays |
| `priority` | 60 s of decoding for the 90 priority streams that are due, a second look on a quiet line at those that stalled, the least reliable and the longest unplayed first; ranks the sources again | when clearly fewer play than before, the catalog before this one comes back by itself |
| `health` | fast check of the lab lists into `lab/assets/tv/health.json` | lab folder only |
| `guide` | the TV guide of the catalog's channels (`tools/guide.py`) | a guide that does not answer is left out; none at all: the last file stays |
| `publish` | `health-home.json` and `guide.txt.gz` to the branch `health`, where the app reads them; the catalog as a pull request, published once validated | **off** unless `IPTV4FREE_PUBLISH=1`; never main, never forced, never merged |
| `build` | unit tests, public and lab APKs, leak check, copies in `state/deployed/<date>-auto/` | once a day, only when something changed, never with uncommitted app sources, through the disk guard |
| `deploy` | `adb install -r` of a new lab APK (data kept) | only with `IPTV4FREE_TV` set and the TV idle: screen off or screensaver, nothing playing, IPTV4FREE not on screen, the HDMI device in standby (CEC) |

`python3 tools/maintain.py all` runs the seven; a failing step is logged and the next one still runs. The last 28
catalogs are in `state/catalog/backups` (`maintain.py restore [STAMP]`), figures of every run in
`state/catalog/performance.jsonl`, results and measures per stream in `state/health/history-home-pt.json`.
`bash tools/schedule.sh install [HH:MM]` makes it run every six hours (LaunchAgent with the python.org Python 3.13,
which may read `~/Documents` under launchd), `status`, `remove`.

On the TV, the app takes a published catalog only when it is the very one of the manifest, newer and not collapsed, keeps the
one before, and goes back to it by itself when the new one cannot be loaded ([details](CATALOG-SYNC.md)).
