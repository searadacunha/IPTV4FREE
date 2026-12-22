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
| `AuditedPublic` | individually reviewed Portuguese-language and public-sport candidates in `tools/audited_public_sources.json` | first-party domain or fresh exact-stream evidence for the same channel, then playback probe |
| `Free-TV` | no licence stated | never (report only; the TV downloads that list itself) |
| `LabLists` | the owner's personal lists (lab folder) | never in the public catalog; lab build only |

`AuditedPublic` is a local, reviewed manifest, not an automatic import of an upstream playlist. Each entry has an
upstream discovery reference and an official broadcaster page; tokens, headers, DRM and relays are refused, and a
host-only CDN proof is insufficient. New URLs must pass the same catalog probe as all other authorised candidates.

Lists are downloaded conditionally (ETag, Last-Modified) into `tools/.cache/sources/`; the previous copy is kept when
a download fails, is not a list, or loses more than half its entries. Adding a source is one class.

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

Pluto TV, Plex and Rakuten TV give a stream to whoever opens a session on their server, as their sites do in a browser:
no account, no key, the visitor's true country, the platform's own advertising. The catalog keeps a lasting address (the
list's Pluto link, Plex's part, Rakuten's channel page with its language), which is what favourites and checks name; the
tools and the app ask for the playable one when the channel opens, with the same calls.

- **Pluto TV**: the lists link a third party's redirector, which opened the session from its own country: it is not used.
- **Plex**: one visitor's token per run, kept in memory. Its server answers 429, then 400, to a burst: the probe spaces its
  requests by 0.4 s and three readers at most play its channels at once. One viewer never sees that limit.
- **Rakuten TV**: the market is Portugal (`market_code=pt`), the only one this project may ask for from its home line.

A channel both platforms carry is one channel with a fallback; one the lists know under the same name becomes a fallback
of the listed one (`same_channel()`). GitHub's checks leave Plex and Rakuten TV out: their answer depends on the country.

## Broadcasters' YouTube lives (`hub/src/main/assets/youtube.json`)

The channels' own YouTube accounts, each with the official page that links to it or YouTube's verified badge. When it
shows SPORT EN DIRECT, SPORT → Official YouTube lives or STREAMING → YouTube, the app reads each account's light page: it
names the current or next live, says whether it is on air or when it starts, and the countries where it plays. A video
only scheduled is never listed as live, one refused in this country is left out (on 2026-12-21 the AFC announced Al Nassr
– Al Wasl live on YouTube, everywhere but in Portugal). The video opens in the YouTube app; no stream address is extracted.

## Catalog (`tools/probe_streams.py`)

Probes the authorised candidates (HLS: master, variants, segment; DASH: initialization and a real media segment),
again after a day when they worked and after five hours when they failed. Refused: web pages, video files (RAI answers
"not available in your country" with a real video and HTTP 200), ended playlists, placeholders, audio only. A channel's
sources are ranked by `reliability()` (recent checks count more; real playback counts before a probe); the address
already first stays first unless another is clearly better, so favourites stay put. A channel that worked less than
four days ago stays listed.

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

## Maintenance (`tools/maintain.py`, `tools/schedule.sh`)

| Step | What it does | Safety |
|---|---|---|
| `catalog` | lists, proofs (weekly), incremental probe, ranking, registry, into `state/catalog/current` | refused when it lost 40 % of the channels, half of a row, or a fifth of the priority channels: the last good one stays |
| `priority` | 60 s of decoding for the 90 priority streams that are due, a second look on a quiet line at those that stalled, the least reliable and the longest unplayed first; ranks the sources again | when clearly fewer play than before, the catalog before this one comes back by itself |
| `health` | fast check of the lab lists into `lab/assets/tv/health.json` | lab folder only |
| `publish` | `catalog.json` and `health-home.json` to the branch `health`, where the app reads them; a pull request for the repository's copy | **off** unless `IPTV4FREE_PUBLISH=1`; never main, never forced, never merged |
| `build` | unit tests, public and lab APKs, leak check, copies in `state/deployed/<date>-auto/` | once a day, only when something changed, never with uncommitted app sources, through the disk guard |
| `deploy` | `adb install -r` of a new lab APK (data kept) | only with `IPTV4FREE_TV` set and the TV idle: screen off or screensaver, nothing playing, IPTV4FREE not on screen, the HDMI device in standby (CEC) |

`python3 tools/maintain.py all` runs the six; a failing step is logged and the next one still runs. The last 28
catalogs are in `state/catalog/backups` (`maintain.py restore [STAMP]`), figures of every run in
`state/catalog/performance.jsonl`, results and measures per stream in `state/health/history-home-pt.json`.
`bash tools/schedule.sh install [HH:MM]` makes it run every six hours (LaunchAgent with the python.org Python 3.13,
which may read `~/Documents` under launchd), `status`, `remove`.

On the TV, the app downloads the published catalog at most every six hours, takes it only when it is newer and has not
collapsed, keeps the one before, and goes back to it by itself when the new one cannot be loaded.


## Expand Portuguese and sports channels: isolated verification (2026-12-22)

`Doubo` supplements the other sources using the licensed public directory's generated country, Portuguese-language
and sports playlists. It does not import unreviewed source lists. Channel metadata, relevance, exact identity and
origin checks come first. Protected services, required headers, DRM, query/token URLs, anonymous hosts and
explicitly foreign geo-restricted streams cannot pass this adapter. A shared CDN needs fresh exact stream proof for
the same broadcaster/channel; mere host matching is not sufficient. See `docs/UPSTREAM-PROJECTS.md` for the audit.

From the owner's home network in Portugal, with FFmpeg installed, run the following from the checked-out PR branch.
The base catalog stays untouched; preview files must never be published or installed.

```sh
BASE=hub/src/main/assets/catalog.json
AUDIT="$(mktemp -d)"
STATE="${IPTV4FREE_STATE:-$HOME/.local/state/iptv4free}"
mkdir -p "$STATE"
python3 tools/provenance.py --out "$STATE/provenance.json"
python3 tools/probe_streams.py --candidate-preview --out "$AUDIT/preview" --previous "$BASE"
python3 tools/check_streams.py --catalog-only --catalog "$AUDIT/preview/supplemental-preview.json" \
  --vantage home-pt --seconds 120 --readers 2 --out "$AUDIT/health"
python3 tools/probe_streams.py --reuse --out "$AUDIT/verified" --previous "$BASE" \
  --history "$AUDIT/health/history-home-pt.json"
```

The supplemental preview is intentionally unranked: it includes all new origin-eligible URLs that passed the fast
media probe, even if they would not fit within the production catalog's three alternate-stream limit. A new
supplemental URL cannot enter the normal catalog without a `PLAYS` record from `home-pt` showing at least 115 seconds
of media in a 120-second check, recorded in the last seven days. A fast `OK`, `DECODES`, or unstable playback does
not qualify. The history must come from the actual home line; the vantage label is an operator-supplied label, not
an IP-location assertion. The rule applies to candidates contributed by the two supplemental adapters, not to
existing primary or alternate URLs or the other adapters' established policy.

For a general catalog comparison use `check_streams.py --catalog-only --catalog ... --new-since "$BASE" --out ...`.
It selects changed Portuguese/sports channel identities and preserves their primary/fallback groups. The `--only sport`
filter includes Portuguese and French sports rows, not just international ones.

Review the verified catalog against the baseline, check channel identity and real picture/audio in the app's Media3
player, and use the existing maintenance guard before publication. No TV deployment, automatic merge, or account
change is part of this workflow. The directory's announced health checks are not proof of playback in Portugal.
