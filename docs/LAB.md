# Public build and local lab

IPTV4FREE has two builds of the same app (`hub/`, Gradle flavor dimension `dist`):

| | public | lab |
|---|---|---|
| Who builds it | anyone, from a clean clone; CI | the owner of a TV, on their own computer |
| Channels | the checked catalog (`hub/src/main/assets/catalog.json`), official streams, personal lists imported in the app | the same, plus `catalog/lab.json` ([synchronised](CATALOG-SYNC.md)) and the private lists of the lab folder (never published) |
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
  listes-sources/                                 the owner's lists as they are: only read
  assets/tv/france.m3u, portugal.m3u, monde.m3u   lists packed into the lab APK, made from them by tools/clean_lists.py
  assets/tv/health.json                           stream checks of those lists (tools/check_streams.py)
  assets/catalog.json, registry.json, health-home.json   the maintained catalog and its checks, put there by
                                                  tools/maintain.py: the lab APK takes them instead of the repository's
```

`python3 tools/clean_lists.py lab/listes-sources lab/assets/tv --results CHECKS.json...` keeps the entries seen playing in those checks (the
TV's last, they decide), once each, without YouTube pages, streams that need request headers, nor relays of pay channels. The world list is
not packed: what is proven in it is in the catalog, and the app shows iptv-org's whole list as unchecked.

Only the lab flavor reads `lab/assets` (`sourceSets["lab"]`); the public flavor has no path to it.

## What stops a leak

- `checkPublicAssets` (Gradle, before every build): no `.m3u`/`.m3u8` and no `assets/tv/` in the repository's
  source sets, and the lab folder outside the repository.
- `tools/check_apk.py APK` (in `tools/tv.sh build` and in CI, on the public APK): fails when the APK holds a list, a key
  file, a private-network address, or any host used only by the lab lists (classes.dex included). It prints entry
  names and counts, never a URL. Run on the lab APK it lists the lab lists: that is the expected difference.
- `.gitignore` still ignores `hub/src/main/assets/tv/` (the pre-3.0 location), as a last guard only.

## Lab tools

Measurements, probe results and reports of the lab stay in `~/.local/state/iptv4free/` (`logs/`, `reports/`),
never in the repository. `python3 tools/stats.py --lab ~/.local/state/iptv4free/lab` gives counts only.
Stream checks of local test servers (localhost, LAN) need `--allow-private` on the validation tools: without it,
they refuse private addresses (see `docs/PLAYBACK-RELIABILITY.md`).
