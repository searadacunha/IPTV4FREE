# Looking for channels all the time (`tools/harvest.py`)

A background job of the home computer, with no AI call. It looks for Portuguese channels first, then football, boxing and
other sport, Brazilian and other Portuguese-language channels, French and children's channels; then, since 2026-12-29, everything
iptv-org's repository holds, whatever its kind, country or language.
What it validates is one source of the catalog among the others of `docs/SOURCE-ENGINE.md`: the adapter `Harvested`. The
two audited lists (`AuditedPublic`, reviewed by hand, and `Doubo`, a CC BY 4.0 directory) are not: they only give it
addresses to check, like the GitHub repositories it finds (`docs/UPSTREAM-PROJECTS.md`).

| Step | What it does | What it refuses |
|---|---|---|
| Platforms | twice a day, the line-ups of the free platforms, country by country, read whole: Samsung TV Plus, Pluto TV, Plex, The Roku Channel (with descriptions and guide, from `i.mjh.nz`), LG Channels, Rakuten TV, Samsung elsewhere, Xiaomi, TCL, VIDAA, Vizio, Whale TV+, Fire TV, HP, Xumo, Free Live Sports, Kogan, 9Now (from `apsattv.com`); some 24 000 entries. A channel that appears there or moves to another address is told apart | small aggregators whose rights nothing shows; DRM; servers that want a key |
| Guides | once a week, the guides of these platforms and of sixty countries: a channel that announces three competitions or matches shows sport, whatever it calls itself | a word alone ("Fight to Survive") |
| iptv-org | every six hours, the whole repository, the streams its index leaves out included (18 270 against 11 148 on 2026-12-29). Films, series, shopping and faith are candidates here, last in the queue (`rest()`). `lineups` keeps when each line was first and last there and `changes` what appeared, moved, was edited, left or came back; a stream that failed is played again at once when its line changes | closed channels; adults' ones, as children use this app; the same origin rule as everything else |
| Lists | the two audited lists, then GitHub: some fifty questions asked in turn, every repository found read once, and again when it changes; a file two repositories share is read once | an address with a token, a required header or a key; bare IPs, relays, free hosting; pay channels |
| Channel | the iptv-org database names it: by the address, or by an id or a name only one channel has, without its number on a platform ("700 FIFA+" is FIFA+). A channel of a free platform that no database names, or names without a category, is judged by its name, its heading, its description and its programmes, in a dozen languages and spellings ("Scooore", "Fußball", "축구"): sport and children everywhere, any kind in Portuguese and French. It keeps its own name, which must then be on the picture | a name several channels share, a name nobody knows; films, series, shopping, religion |
| Origin | the broadcaster's own domain, a free platform's own servers (Amagi, Wurl, Frequency, Samsung TV Plus...), a CDN that a platform's own line-up, read less than a month ago, names for that channel, or the channel's official site showing that very stream. The sites are read for this, and give streams no list has. From iptv-org alone, as for the public catalog: a domain that carries the channel's name, or its own space at a streaming provider. Films and series: on a free platform only | a shared server or a general CDN without that page |
| Playback | 120 s decoded from the home line: no stall, a picture that moves, a sound that is heard, codecs of the TV. Only while the line comes out in Portugal: a stream some list marks as closed to other countries is opened as any visitor here opens it, or not at all | anything less, a DASH stream included: its continuity is not measured |
| Channel, again | its name read twice on the picture (macOS's text recognition, on the computer; a name of three or four letters: at the same place of three pictures), or the logo of a stream already recognised under that name (`tools/logos.py`), or the same sound at the same minute as the catalog's own source, or the official page, or the broadcaster's own domain when it has one channel or the address names this one | a notice ("not available in your country"), a waiting screen on every picture; a stream nobody recognised, or whose name is near that of a channel the catalog has (CBS Sports Golazo Network, Golazo Network) without playing the same thing, waits for a look (`harvest.py seen`) |
| Delivery | `tools/harvested_sources.json`, the Python tests, one commit, a push of this branch, the figures in the pull request | never another branch, never a forced push, never a merge |

A new channel gets up to three spare sources, and a channel of the catalog what it lacks of three. The channels and first
sources the catalog has are never touched (`merge()`). A delivered stream is played again every four days and leaves after
two failures in a row; any failure is tried again after 6 hours, then 1, 3 and 7 days.

A platform's address is kept without what its TV adds for the advertisers, as it plays the same without (`sources.bare()`); only the
channel's number stays where the path names nobody. "New" means absent from the lab's catalog as the TVs read it (branch `health`).
When what `offer()` accepts changes, `RULES` goes up by one and every list already read is read again.

Why this exists: on 2026-12-28 the only free channel that announced Benfica - Sporting live, Scooore, was not among 13 million entries
read. Its Samsung TV Plus address has no extension, its name holds no word of sport as it is usually spelled, and the database gives it
no category. `test_scooore_is_not_missed_again` keeps the three causes from coming back.

What was measured on 2026-12-23, on 301 streams that played well and nobody had recognised, looked at one by one: 230 show
their channel or another one that can be named, 7 are not what their list says and are left out, 64 show nothing that tells. The text
alone now recognises 35 of them, all rightly. The logo never took a brand for another one (23 000 pairs). The name in the address of a
stream is **not** a proof: 12 of the 98 that could be checked show something else (a channel renamed since, a slot given to another).

A look is kept with `harvest.py seen KEY ok "Name on the picture" --group Movies`: it corrects the name, the tvg-id and the kind, and
its logo serves to recognise the next streams of that channel. When the catalog has the channel already, the stream is played again next
to the catalog's own source: only the same programme makes it a spare one. What a platform channel shows (sport, films, news) comes from
its own name, never from the heading of a list alone.

Other work comes first: eight streams at once on a quiet computer, five while something else uses FFmpeg or Gradle, none between the two
times (seconds) of `state/quiet`, one when memory or processors are short, none under 2 GB of free disk or, unplugged, under three quarters of a battery (playing writes next to nothing). It never uses adb, so never the TV. The state is a SQLite
file written after each stream (`~/.local/state/iptv4free/harvest`); one process at a time; it starts again after a crash
or at login. The app's own player (Media3) is not part of it: only the codecs are compared with the TV's decoders.

```sh
python3 tools/harvest.py install     # or remove, status
python3 tools/harvest.py run --rounds 1
```

When `main` moves, the job takes it into this branch, adds the validated streams to its catalog, runs the tests and points the pull
request at it. A conflict stops there and is reported. The lab's catalog receives them through `catalog/lab.json` (`docs/CATALOG-SYNC.md`).

## Sources left out

`scara78/Vavoo-m3u` (read whole on 2026-12-29, its three forks too): its 121 playlists hold 18 044 lines, all of them `https://vavoo.to/play/…`, to be
opened under the VAVOO app's own user agent and referrer. It is that app's relay of other people's channels, pay ones above all: no line
names a broadcaster or shows a right, so none was opened, and `vavoo.to` is among the relays (`ps.RELAYS`). The channel names it lists were
compared with the catalog and looked for at their broadcasters'.

Forks of iptv-org: 2 109 were pushed to since July 2026; nearly all are plain copies. What the others added goes through the GitHub step like any list.
