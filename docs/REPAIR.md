# Mending the catalog all the time (`tools/repair.py`)

A background job of the home computer, with no AI call. `tools/harvest.py` looks for channels the catalog lacks; this one plays the channels it
has, all of them, and mends them. `tools/tv_watch.py` tells it what the TV itself refuses.

| Step | What it does |
|---|---|
| Take in | the branch below this one (version 4.0 and the validated sources): the repairs are always made again on its catalog |
| Play | two minutes from the home line, through the same tools and rules as the harvest: dead, stalling, black (nine tenths of the time), silent, still and silent, or a notice instead of the channel (read on three pictures) |
| Order | what failed at its last check, then first addresses never played two minutes, Portugal, France and sport first, then the spare ones; what plays comes back every week |
| Mend | after **two failures in a row, twenty minutes apart at least**, the best spare address becomes the first one; without any, an address the harvest validated or an adapter of `docs/SOURCE-ENGINE.md` authorises for the same tvg-id, once played two minutes. The old address stays as the last spare one |
| TV | an address the TV refused twice, alone, for a reason of its own (codec, no sound, black picture) counts as failed; a time-out there does not |
| Hide | nothing left that plays: the channel stays in the catalog, `health-home.json` tells the app to hide it (Settings → Display), and it is played again after 20 minutes, 6 hours, 1, 3 and 7 days. The favourites are not touched |
| Correct | names (flags, list marks), tvg-ids, dead or missing logos, rows, from iptv-org's database. An id is only given to a channel of the same country, or of a free platform when iptv-org knows it there; never together with a new address, since a favourite follows its channel by one of them |
| Deliver | `tools/repairs.json`, the catalog, the registry and the health file, after the Python tests; one commit, a push of this branch, the figures in the pull request. Two hours apart at least |

It delivers nothing when more than a tenth of the channels would be hidden at once: that is the line or the computer, not the channels. It shares
the harvest's rules for the computer: six readers when it is quiet, three when something else plays or builds, one when it is loaded, none
under 12 GB of free disk. Never adb, never another branch, never a forced push, never a merge into `main`.

```sh
python3 tools/repair.py install     # or remove, status
python3 tools/repair.py run --rounds 1
```

State and figures: `~/.local/state/iptv4free/repair`; the three jobs together: `~/.local/state/iptv4free/BILAN.md`.
