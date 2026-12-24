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

For a read-only comparison with the bundled health snapshot, use `python3 tools/review_lineup.py --label reference`
for a local reference profile, or omit `--label` to inspect just the catalog. See the [audit and evidence levels](AUDIT-IPTV.md).
The lineup ranks SPORT TV, DAZN and beIN SPORTS first. A brand match never changes access rights.

## Private imports

Only use lists that the provider permits you to open in another player. With an authorised local export, run
`python3 tools/lineup.py read /path/to/private.m3u`. Reading a file makes no network requests and discards the stream
addresses. Keep the original file outside the repository.

For a remote import, store the provider's direct HTTPS address in `~/.config/iptv4free/lineup.json` with mode 600.
Use one of these formats.

```json
{"server": "https://tv.example.net", "username": "…", "password": "…"}
```

```json
{"m3u": "https://tv.example.net/playlist.m3u"}
```

`account` requests categories and live channel metadata from an Xtream-compatible provider or downloads one M3U.
It checks public addresses at connection time using the probe's HTTPS transport. It refuses redirects, HTTP,
credentials in the URL authority and the lab's private network mode. Errors omit request addresses and response text.
If the provider only offers HTTP, use an authorised local export.

The tool keeps names, groups, guide IDs and selected logos in `~/.local/state/iptv4free/lineup/` by default.
Treat these files as private because provider-supplied metadata can identify an account. Each `match` replaces
`report.csv` with an owner-only file (mode 600 on POSIX). It prefixes formula-like cells with an apostrophe in the CSV
and preserves the unescaped values in `matches.json`. Run `python3 -m unittest tools.tests.test_lineup` for offline checks.

## What a channel can be

| State | Meaning |
|---|---|
| `free` | the catalog has this very channel |
| `free in another version` | another language, another town's station of the same network, the same an hour later: not counted as the channel |
| `to play` | a stream passes the origin rule and was not played yet |
| `subscription` | a channel sold by subscription. It says how it is sold, not that nothing of it is free: it is looked for like the others ([REVIEW.md](REVIEW.md)). Its free events and FAST editions keep their own identities |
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
