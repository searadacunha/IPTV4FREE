# Source Discovery Engine, priority registry and maintenance

No LLM runs in any of this: every step is a script, and a scheduled job can run them all.

## Sources (`tools/sources.py`)

One `SourceAdapter` per list: where it is, why its streams may be used (`scope`), which entries become candidates
(`select`) and which may enter the app (`authorised`, a gate applied before any ranking, never a score).

| Adapter | Scope | Enters the app |
|---|---|---|
| `M3UPT` | Portuguese and lusophone broadcasters' own streams | yes, unless a bare IP or a sanctioned channel |
| `Officiel` | `tools/official.m3u`, broadcasters' own streams checked by hand | same |
| `iptv-org` | French and Portuguese channels; kids and sport channels in every language; themed channels in English and Spanish | only streams on the channel's own domain or an official FAST platform (`official()`) |
| `Free-TV` | no licence stated | never (report only; the TV downloads that list itself) |
| `LabLists` | the owner's personal lists (lab folder) | never in the public catalog; lab build only |

Lists are downloaded conditionally (ETag, Last-Modified) into `tools/.cache/sources/`; the previous copy is kept when
a download fails, is not a playlist, or loses more than half its entries. `tools/probe_streams.py` probes the
candidates (HLS: master, variants, segments, ENDLIST; DASH: initialization and a real media segment) and re-probes
only new streams and results older than a day (`--full` for all); a URL no source lists any more expires. Adding a
source is one class in `tools/sources.py`; the app reads the resulting catalog and needs no change.

## Priority channels, and adding a provider or a country (`tools/registry.py`)

`tools/priority_channels.json` names the channels that matter (P0: SPORT TV 1-7 and +, Canal 11, DAZN per country;
P1: kids and sport brands) and what each provider allows. `python3 tools/registry.py` expands it with the iptv-org
database (variants per country from its feeds, languages, quality; closed channels left out) into
`hub/src/main/assets/registry.json`. A registry channel plays only through a checked catalog source of the same
channel and the same country; otherwise it carries its statuses:

| Status | Meaning |
|---|---|
| `SUBSCRIPTION_REQUIRED` | a pay channel (provider seed) |
| `PROVIDER_INTEGRATION_UNAVAILABLE` | the provider offers no API or licence to third-party players |
| `SOURCE_NOT_AUTHORIZED` | streams circulate (iptv-org lists one) but none passes the authorisation rules |
| `DRM_UNSUPPORTED` | protected stream this player cannot use |
| `NO_SOURCE` | nothing known |

To add a provider or a country: add a group (`ids` or `names` regex, `countries`, `provider`) or a provider (its
`access` and official `app`) to the seed, run the script, commit the seed and the JSON. No Kotlin change: the app
reads the registry. A new playlist source for the catalog goes into `tools/probe_streams.py` with its licence and
still has to pass `official()`; sources are never added for their reachability alone.

2026-12-14 registry: 284 entries; SPORT TV 1-7 and + `SUBSCRIPTION_REQUIRED` + `PROVIDER_INTEGRATION_UNAVAILABLE`
(SPORT TV Africa 1: `NO_SOURCE`); Canal 11 available (M3UPT, Canal 11 Internacional); DAZN: DAZN Combat available
(FAST), the linear channels subscription only; P1: 10 channels available as FAST (beIN SPORTS XTRA, CBS
Sports HQ, NBC Sports NOW...), the others not.

## Maintenance (`tools/maintain.py`, `tools/schedule.sh`)

| Step | What it does | Safety |
|---|---|---|
| `catalog` | sources, incremental probe, registry, tests, in the worktree `~/.local/state/iptv4free/maint-repo` (branch `auto/catalog-refresh`) | keeps the previous catalog when the new one lost more than 40 % of its channels; commits, pushes the bot branch (fast-forward), opens a pull request; never merges |
| `health` | fast check of the lab lists into `lab/assets/tv/health.json` | lab folder only, nothing published |
| `build` | unit tests, public and lab APKs, leak check, copies in `state/deployed/<date>-auto/` | through the disk guard without `--accord`: skipped under the floor |
| `deploy` | `adb install -r` of the lab APK (data kept) | only with `IPTV4FREE_TV` set and the TV idle: screen off or screensaver, nothing playing, IPTV4FREE not on screen, the HDMI device in standby (CEC) |

`python3 tools/maintain.py all` runs the four; a failing step is logged and the next one still runs
(`state/logs/maintain-<date>.log`, `state/maintain.json`). `bash tools/schedule.sh install [HH:MM]` makes it daily
(LaunchAgent running the python.org Python 3.13, which may read `~/Documents` under launchd), `status`, `remove`.

