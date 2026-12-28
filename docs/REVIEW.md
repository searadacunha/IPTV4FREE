# Every missing channel, one by one (`tools/review.py`)

[`tools/lineup.py`](LINEUP.md) says which channels of a TV line-up are free here. This tool takes those that are not, all of them, and looks for each:
a channel sold by subscription is searched like the others, since its brand may give something for free (an open day, a free version, a live on
YouTube). What was searched, when, and what came of it is kept per channel, outside the repository.

```sh
python3 tools/lineup.py match                 # the line-up compared with the catalog
python3 tools/review.py start                 # one row per channel without a free source; run again, it adds nothing
python3 tools/review.py names                 # who it is
python3 tools/review.py platforms             # the platforms' free line-ups, country by country
python3 tools/review.py lists                 # the public lists, under the origin rule
python3 tools/review.py extra                 # the platforms' channels the catalog lacks
python3 tools/review.py run --minutes 600     # the long steps, side by side
python3 tools/review.py answers FILE          # what a person found: names or offers, as JSON
python3 tools/review.py report                # report-4.2.csv and the figures
```

| Step | What it looks for | What it keeps |
|---|---|---|
| `names` | the channel in the iptv-org database, then in Wikidata (`tools/wikidata.py`: some 20 000 channels, their former names, official sites and YouTube accounts) | its tvg-id, present name, site, account; closed; not a broadcaster's channel (a reseller's loop of films); unknown |
| `platforms` | this very name in the saved line-ups (Samsung TV Plus, Pluto TV, LG Channels, Plex, Roku, Xumo, Vizio, TCL...) | the stream, or the brand's free versions, which are **other channels** and said to be so |
| `lists` | its streams in the project's sources | those whose origin is proven; how many are not |
| `sites` | the streams its official site plays, twenty pages at most, and the YouTube accounts it links to | the stream with the page as its proof |
| `youtube` | a live on its official account (linked by its site, or with YouTube's badge), playable in Portugal, and since when | the live; `same` only when its title says it is the channel's antenna, not a marathon of episodes |
| `browser` | the streams its live page asks for in a browser with an empty profile, as any visitor's | the stream with the page as its proof |
| `repos` | the lists of the repositories GitHub gives for some hundred questions in a dozen languages, and of those `tools/harvest.py` knows | a stream only when its origin is proven, whoever lists it |
| `play` | two minutes of playback of all that, eight to fourteen at once when the computer is free | picture, sound, stalls, recognition, as in [HARVEST.md](HARVEST.md) |

**A pay brand's stream** counts when the brand's own site plays that very stream to any visitor, without account, token or DRM. A list, a relay or a shared CDN never proves it.

**A platform's line-up** names the channels it serves: such a stream counts on the platform's own servers only (`SERVED` in `tools/sources.py`). The lists of
Samsung TV Plus and Pluto TV come from a third party that publishes them by country; its redirector is asked once where a Samsung channel is, and the
catalog keeps the platform's address, not the redirector's. Pluto TV's channels open through a session of our own, from this country (`Platforms.kt`). Nothing
made for adults is taken.

**Starting again.** Each answer is written as it comes, in `review.db` (WAL, no long transaction). A step done for a channel is not done twice; a passing failure
(time-out, HTTP 429) comes back after 1, 6, then 24 hours, five times at most. `run` starts again a step that fell, and starts none under 12 GB of free disk or
when memory is short. Two channels of one name stay two rows.

## Playback and delivery

For the local reference profile, `python3 tools/review_priority.py` measures another ten minutes from Portugal on priority channels.
Each completed check is saved in `priority.json` under the profile, keyed by the address hash. Repeat the command periodically.
After a successful long test the next two-minute test becomes due 30 minutes later. A failed test backs off before retrying.
The lock prevents overlapping passes. These measurements describe the Mac connection only.

Review the frames before delivery. Use `python3 tools/lineup.py seen KEY --label reference` to confirm the exact feed,
or add `--wrong` to exclude it. Leave an inconclusive stream pending. A platform listing, a logo shared across languages
and a short simulcast cannot establish fallback equivalence. Run `python3 tools/lineup.py deliver --label reference`,
then `python3 tools/registry.py`. Delivery keeps earlier manifest entries and requires a successful two-minute check and visual approval.
Recheck the private health snapshot separately if it overrides the bundled one in a lab build.
