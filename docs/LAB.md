# Public build and local lab

IPTV4FREE has two builds of the same app (`hub/`, Gradle flavor dimension `dist`):

| | public | lab |
|---|---|---|
| Who builds it | anyone, from a clean clone; CI | the owner of a TV, on their own computer |
| Channels | the checked catalog (`hub/src/main/assets/catalog.json`), official streams, personal lists imported in the app | the same, plus the private lists of the lab folder |
| Interface language | the TV's language (English when it has no translation) | French by default, changeable in Settings |
| Gradle | `./gradlew assemblePublicRelease` | `./gradlew assembleLabRelease` |
| APK | `hub/build/outputs/apk/public/release/streaming4free-hub-public-release.apk` | `hub/build/outputs/apk/lab/release/streaming4free-hub-lab-release.apk` |

Both keep the package `com.local.streaming4free` and are signed by the release key (`docs/SIGNING.md`), so either
one updates the installed app with its favourites and settings (`adb install -r`). Never publish a lab APK.

## The lab folder

Everything private lives outside the repository, by default in `~/.local/state/iptv4free/lab/` (another folder:
`IPTV4FREE_LAB=/path`). The build refuses a lab folder inside the repository.

```
lab/
  assets/tv/france.m3u, portugal.m3u, monde.m3u   lists packed into the lab APK (hub/import_tv_lists.sh copies them)
  assets/tv/health.json                           stream checks of those lists (tools/check_streams.py)
```

Only the lab flavor reads `lab/assets` (`sourceSets["lab"]`); the public flavor has no path to it.

## What stops a leak

- `checkPublicAssets` (Gradle, before every build): no `.m3u`/`.m3u8` and no `assets/tv/` in the repository's
  source sets, and the lab folder outside the repository.
- `tools/check_apk.py APK` (in `tools/tv.sh build` and CI) checks every ZIP entry for list or key files and private IPv4
  addresses. When local lab lists are available it also checks for their plain-text DNS names and IPv4 addresses,
  including in `classes.dex`. Public hosts come from the source checkout's `hub/src/main/assets/catalog.json` and
  `tools/official.m3u`. Review changes to both files before building. Run the check locally with `--lab DIR` before
  publishing, since CI without those private lists cannot compare hosts. The report gives entry names and counts.
- `.gitignore` still ignores `hub/src/main/assets/tv/` (the pre-3.0 location), as a last guard only.

## Lab tools

Measurements, probe results and reports of the lab stay in `~/.local/state/iptv4free/` (`logs/`, `reports/`),
never in the repository. `python3 tools/stats.py --lab ~/.local/state/iptv4free/lab` gives counts only.
Stream checks of local test servers (localhost, LAN) need `--allow-private` on the validation tools: without it,
they refuse private addresses (see `docs/PLAYBACK-RELIABILITY.md`).
