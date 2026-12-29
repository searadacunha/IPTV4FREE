# Looking for channels all the time (`tools/harvest.py`)

A background job of the home computer, with no AI call. It looks for Portuguese channels first, then football, boxing and
other sport, Brazilian and other Portuguese-language channels, French and children's channels.
What it validates is one source of the catalog among the others of `docs/SOURCE-ENGINE.md`: the adapter `Harvested`. The
two audited lists (`AuditedPublic`, reviewed by hand, and `Doubo`, a CC BY 4.0 directory) are not: they only give it
addresses to check, like the GitHub repositories it finds (`docs/UPSTREAM-PROJECTS.md`).

| Step | What it does | What it refuses |
|---|---|---|
| Lists | the two audited lists, then GitHub: some fifty questions asked in turn, every repository found read once, and again when it changes; a file two repositories share is read once | an address with a token, a required header or a key; bare IPs, relays, free hosting; pay channels |
| Channel | the iptv-org database names it: by the address, or by an id or a name only one channel has, without its number on a platform ("700 FIFA+" is FIFA+). A sport or children's channel of a free platform that no database names keeps its own name, which must then be on the picture | a name several channels share, a name nobody knows; films, series, shopping, religion |
| Origin | the broadcaster's own domain, a free platform (Amagi, Wurl, Frequency...), or the channel's official site showing that very stream. The sites are read for this, and give streams no list has | a shared server or a general CDN without that page |
| Playback | 120 s decoded from the home line: no stall, a picture that moves, a sound that is heard, codecs of the TV. Only while the line comes out in Portugal: a stream some list marks as closed to other countries is opened as any visitor here opens it, or not at all | anything less, a DASH stream included: its continuity is not measured |
| Channel, again | its name read twice on the picture (macOS's text recognition, on the computer; a name of three or four letters: at the same place of three pictures), or the logo of a stream already recognised under that name (`tools/logos.py`), or the same sound at the same minute as the catalog's own source, or the official page | a notice ("not available in your country"); a stream nobody recognised waits for a look (`harvest.py seen`) |
| Delivery | `tools/harvested_sources.json`, the Python tests, one commit, a push of this branch, the figures in the pull request | never another branch, never a forced push, never a merge |

A new channel gets up to three spare sources, and a channel of the catalog what it lacks of three. The channels and first
sources the catalog has are never touched (`merge()`). A delivered stream is played again every four days and leaves after
two failures in a row; any failure is tried again after 6 hours, then 1, 3 and 7 days.

What was measured on 2026-12-23, on 301 streams that played well and nobody had recognised, looked at one by one: 230 show
their channel or another one that can be named, 7 are not what their list says and are left out, 64 show nothing that tells. The text
alone now recognises 35 of them, all rightly. The logo never took a brand for another one (23 000 pairs). The name in the address of a
stream is **not** a proof: 12 of the 98 that could be checked show something else (a channel renamed since, a slot given to another).

A look is kept with `harvest.py seen KEY ok "Name on the picture" --group Movies`: it corrects the name, the tvg-id and the kind, and
its logo serves to recognise the next streams of that channel. When the catalog has the channel already, the stream is played again next
to the catalog's own source: only the same programme makes it a spare one. What a platform channel shows (sport, films, news) comes from
its own name, never from the heading of a list alone.

Other work comes first: six streams at once on a quiet computer, three while something else uses FFmpeg or Gradle, one when
memory or processors are short, none under 2 GB of free disk or, unplugged, under half a battery (playing writes next to nothing). It never uses adb, so never the TV. The state is a SQLite
file written after each stream (`~/.local/state/iptv4free/harvest`); one process at a time; it starts again after a crash
or at login. The app's own player (Media3) is not part of it: only the codecs are compared with the TV's decoders.

```sh
python3 tools/harvest.py install     # or remove, status
python3 tools/harvest.py run --rounds 1
```

Once version 4.0 is committed, pushed and its working copy clean, the job takes it into this branch, adds the validated
streams to its catalog, runs the tests and points the pull request at it. A conflict stops there and is reported.
