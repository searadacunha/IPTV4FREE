# Free sport in Portugal: how it is found and checked (`tools/sport_watch.py`)

A background job of the home computer, every 15 minutes, with no AI call, no key and no adb. It lists the matches and
fights anybody in Portugal may watch without paying, checks each source from an hour before the event until its end, and
writes `~/.local/state/iptv4free/sport/BILAN.md` (for people) and `sport-live.json` (for the app).

```sh
python3 tools/sport_watch.py install     # or remove, status
python3 tools/sport_watch.py run         # one pass in this terminal
```

## Sources (read from a Portuguese line on 2026-12-22)

| Source | What it gives | Cost | How the app opens it | Read again |
|---|---|---|---|---|
| RTP Play, `rtpdesporto1` and `2` | events outside RTP 1 and 2 (next: handball World Championship, 13 January) | none | its own player (RTP's public HLS) | 30 min |
| RTP, TVI, V+, Porto Canal, Canal 11 | what the Portuguese guide names as live | none | its own player | 12 h |
| TVI and V+ | every home match of Moreirense in Liga Portugal until June 2028 ([TVI](https://tvi.iol.pt/vmais/programa/liga-portugal-betclic/689e05a9d34ef72ee4497457)); on one of the two, which the guide only names the day before | none | its own player | 12 h |
| Official YouTube accounts | every live they scheduled, when YouTube plays it in Portugal | none | YouTube app | 1 h (accounts that show matches), 6 h (others) |
| DAZN Portugal | what its schedule marks free (`IsPlayForFree`), FIFA+'s leagues included | free account | DAZN app | 1 h today, 6 h later days |
| SPORT TV+ | Liga Portugal 2 matches, live | no SPORT TV subscription, but a TV operator | operator or SPORT TV app | 3 h |

YouTube accounts are those of `hub/src/main/assets/youtube.json` and those the official sites of `tools/sport_sites.json`
link to; that link is the proof they are official.

## SPORT TV+

SPORT TV's own FAQ says it is "em canal aberto, e sem subscrição". That is true through MEO, NOS and Vodafone. On the web
its player asks `api/channels/stream/7133`, which answers 403 (`access_denied`) without an operator's login, and the
picture is under Widevine and FairPlay. No official source plays without that login, so IPTV4FREE's player has none: the
app opens the official or the operator's app. The address some public lists give (`znty.dyndns.org`) is an unknown relay and is refused;
the clear-looking HLS address in the site's settings is an internal DRM test (`test_aws_stream_hls`), not the channel.

## Never shown as free

- a pay channel, a video YouTube refuses in Portugal (the AFC's Al Nassr - Al Wasl on 27 December), a source that is down;
- a "watchparty" or reaction with two team names but no pictures (LiveModeTV, Benfica - Sporting, 29 December), a replay;
- a live under the match's own title whose description says that people tell it (A BOLA, the same match: "Relato do jogo");
- SPORT TV+'s studio shows named after a match ("JOGO GRANDE");
- a competition's usual broadcaster nobody confirms, and a match of others (the AFC's) on Canal 11's international feed:
  both are "to be confirmed";
- DAZN's free events and SPORT TV+ are listed with their condition, apart from what needs no account.

## Checks

YouTube: the video's page, as any visitor here gets it, says whether it plays and in which countries. Streams: a probe
before the event, then two minutes decoded (`check_streams.py`: picture, sound, stalls) once it is on, again every hour. When
an address fails, the catalog's spare ones are tried at once, and the broadcasters are read again at the next pass. It
does not look at the picture: that the match shown is the one announced rests on the broadcaster's announcement.

Nothing is read when the line does not come out in Portugal. A site that fails is asked less and less often (15 min up to a
day) and its last answer stays; the report names it. The state is replaced after each step; a restart goes on from there.

## To the app

The app reads RTP Play, SPORT TV, DAZN, the guides and each YouTube account's next live by itself. `sport-live.json` adds the
later YouTube lives, the newly found accounts and the checks. It is read from the branch `health`, where it is only sent when the
job was installed with `IPTV4FREE_PUBLISH=1`, as for `tools/maintain.py`; without it the app does without.

## Not covered

- UEFA.tv: an application behind a sign-in, with no public schedule found; UEFA's YouTube account is read.
- FIFA+: its site answered 503 to a plain request; its channels are in the catalog and its matches in DAZN's schedule.
- Facebook, Twitch, and accounts no official site links to.
