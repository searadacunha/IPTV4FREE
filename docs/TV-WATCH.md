# The channels on the real TV, when nobody uses it (`tools/tv_watch.py`)

A background job of the home computer, with no AI call. FFmpeg proves that a stream decodes; only the TV proves that the app shows it.

| When | What it needs |
|---|---|
| It starts | the TV answers on the network, its screen saver has been on for five minutes on end, no HDMI device (the console) is on, no app plays anything. A TV that is off stays off |
| It stops, within a second or two | a key of the real remote, another app or an HDMI input in front, the console waking up, the TV leaving the network |
| It ends by itself | nothing left to play, or two hours; then an hour of rest |

**What it does.** The sound of the TV goes down first, its level written on the computer. The probe (an app of its own, `ProbeActivity`, with
the app's player and Media3) plays the channels two at a time for 20 s, the most the TV decodes at 1080p; whatever does not play well is played
again alone for 40 s, and only that counts. It measures the first picture, stalls, frames, black or still pictures, whether sound is decoded, the
decoder and the app's own reason for a failure; the TV's logs of the session are kept (`sessions/*/logcat.txt`, twenty sessions). Then the
zapping: twenty Portuguese and sport channels in a row, the next one opened ahead as in the app.

**What it leaves.** The same command closes the probe and gives the sound back, then the probe is removed. The screen saver is shown again only when nobody
came. IPTV4FREE itself is never opened, stopped or written to: its favourites, settings and history stay as they are. If the network cuts in the middle,
the sound is given back first thing when the TV answers again, unless somebody set it since.

**Order.** What `tools/repair.py` asks for, what failed here before, then what the TV never played: Portugal, Portuguese sport, France, sport, the other
Portuguese-language channels, children, the rest, the spare sources last. A failure is played again after 1, 3 and 7 days, a stream that stalled after a week,
one that plays after a month. Two failures in a row, alone, make a confirmed one.

While somebody watches, the job only reads what the app logs about its failures: the server and the reason, never the channel.

```sh
cd hub && S4F_TEST_BUILD=1 ./gradlew assemblePublicDebug      # the probe
python3 tools/tv_watch.py install --tv TV_IP:PORT              # or status, remove
```

State, logs and figures (`BILAN.md`): `~/.local/state/iptv4free/tv`. The address of the TV stays there, never in the repository.
