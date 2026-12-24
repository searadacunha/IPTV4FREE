# A line-up as a list of wants (`tools/lineup.py`)

Somebody who pays for a TV line-up wants to know which of its channels are free anyway, and to watch them here. This tool
takes the **names** of a line-up and finds the project's own free sources for them. It never takes a stream from it.

```sh
python3 tools/lineup.py account                # your own account, or: read FILE (an M3U list, or JSON [{group, name}])
python3 tools/lineup.py match                  # report.csv: every channel, and what of it is free
python3 tools/lineup.py sites --minutes 60     # reads the official sites of the channels without a source
python3 tools/lineup.py play --minutes 60      # plays two minutes of every stream found, picture, sound and channel checked
python3 tools/lineup.py check --minutes 60     # plays again, today, what the catalog already has of the line-up
python3 tools/lineup.py deliver                # adds what is validated to the catalog (tools/wanted_sources.json)
```

`account` reads `~/.config/iptv4free/lineup.json` (mode 600 or it refuses): `{"server": "http://…", "username": "…", "password": "…"}`
for an Xtream-compatible provider, `{"m3u": "http://…"}` for a list. It makes the two calls every such player makes, categories then
channels, and keeps names, groups, guide ids, and logos that are on somebody else's server. No stream address, account or
password is written anywhere, errors included; `tools/tests/test_lineup.py` holds it to that. Everything stays in
`~/.local/state/iptv4free/lineup/`, outside the repository.

## What a channel can be

| State | Meaning |
|---|---|
| `free` | the catalog has this very channel |
| `free in another version` | another language, another town's station of the same network, the same an hour later: not counted as the channel |
| `to play` | a stream passes the origin rule and was not played yet |
| `subscription` | a channel sold by subscription. It says how it is sold, not that nothing of it is free: it is looked for like the others ([REVIEW.md](REVIEW.md)) |
| `no free source` | known, but closed, without any stream, only with streams nobody proves (`SOURCE_NOT_AUTHORIZED`), or with one that refuses here (`HTTP403`...) |
| `unknown name` | neither the iptv-org database nor Wikidata has a channel of that name in that country, or several do |

Slots for events ("PPV 03", "NFL GAME 7") are not channels and are counted apart; copies in several qualities count once.

## Which channel a name is

Line-ups write "FR – CANAL SPORT FHD", "|RO| TVR 1", "PK|EU – GEO TV". The quality and the prefix are taken off, the group then
the prefix give the country, and the name must be borne by one channel there. Out of its country a name only counts when a single
channel in the world bears it and it says something: "Sky News" is Britain's, "Channel 24" or "Prime" is anybody's. Wikidata's names
(`tools/wikidata.py`) are asked last, in the group's countries only: its aliases are those of whole networks. `names.json`, next to the line-up, holds what
somebody recognised (`tools/review.py answers`).

## Which stream may be used

The harvest's rule ([HARVEST.md](HARVEST.md)), in any language: the broadcaster's own domain, an official free platform, or
the exact stream shown by the channel's official site. A shared CDN (CloudFront, Akamai) proves nothing: the wider lists carry
relays of pay channels there. A pay brand's stream counts only when its own site plays it to any visitor. No token, no required header, no DRM, no bare
address. Then two minutes of playback from the home line.
