# One catalog on every TV

Every installation of an edition uses the same catalog: same channels, addresses, logos, rows, tvg-ids for the guide,
priority entries (`registry.json`) and YouTube accounts. A channel added, corrected or replaced reaches the TVs without a new APK.

```
repository, newest revision its CI passed                    branch `health`                      each TV
  hub/src/main/assets/catalog.json + registry + youtube  ->  catalog.json      (public)   \
  the same + catalog/lab.json                            ->  catalog-lab.json  (lab)      -->  manifest.json, then the file it names
```

- **Reference**: the repository. `tools/catalog_sync.py` reads it at the head of `main` or of a `release/X.Y-YYYYMMDD` pull request
  once the build workflow passed, never a checkout or the lab folder. It is the only writer of the catalogs on `health`.
- **Manifest**: for each edition its version (`at`, always higher), number of channels, digest of their unique
  identifiers, SHA-256, and the commit that holds the file. The TV downloads the file at that commit, so a branch that moves in
  between or a stale cache changes nothing, and refuses anything that does not match all four.
- **When**: at the start of the app, and every two hours in the background with a network, also after the TV restarted
  or the app was updated, even before it is opened (`SyncJob`, Android's JobScheduler). The manifest is 1 KB; the catalog is downloaded only when it changed. It shows when the app is opened again, never while something plays.
  *Settings → Data → Refresh* does it at once. The publisher runs every fifteen minutes on the home computer.
- **Kept**: favourites, history, positions and settings stay on the TV and are never sent. A favourite follows its channel to a new address by its tvg-id.
- **Offline**: the last good catalog, else the one before it, else the one inside the APK.

## Rollback

1. *By itself.* A catalog that did not let the app finish loading is set aside at the next start and the one before it comes back.
   That version is refused for a day; another one is taken at once.
2. *Everywhere.* `python3 tools/catalog_sync.py --rollback COMMIT --publish`, with a commit of `health` that holds the good catalogs
   (`git log origin/health -- manifest.json`): they are published again under a higher version and held there, whatever the repository receives, until
   `python3 tools/catalog_sync.py --resume --publish`.

## Public and lab

`catalog/lab.json` holds channels the lab has and the public catalog does not have yet; its `youtube` gives an account another
group in the lab only (a newspaper is `news`: the app shows its lives, and never offers one as a match). This repository is public, so that file
is too: each entry carries the proof of its origin (`p`: `host` when the address itself is the broadcaster's or a free platform's,
else the page of the official site that shows the stream), and `why_not()` refuses relays, bare IPs, anonymous hosts, pay,
unlicensed and sanctioned channels, and addresses with a credential.
The owner's own lists ([lab](LAB.md)) stay inside the lab APK: never published, never synchronised, outside the parity below.

## The same on two TVs

```sh
python3 tools/catalog_parity.py            # every TV connected over adb; nothing on their screens
```

It starts the background check of each TV, reads the line the app logs (edition, version, number of channels, digest of the ids,
SHA-256) and compares it with the manifest. *Settings → About* shows the first eight digits of the SHA-256.

An app older than 4.2.5 reads `catalog.json` only, whatever its edition, every six hours and without the digest.
