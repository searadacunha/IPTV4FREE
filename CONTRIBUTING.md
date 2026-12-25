# Contributing

Before a pull request:

```bash
python3 -m unittest discover -s tools/tests -p 'test_*.py'      # tools: probe, checks, registry, translations, fixtures
(cd hub && ./gradlew testPublicDebugUnitTest assemblePublicRelease lintPublicRelease)
python3 tools/check_apk.py hub/build/outputs/apk/public/release/streaming4free-hub-public-release.apk
```

Rules the tests enforce:

- **Nothing private in the repository or the public APK**: no playlist (`.m3u`), credential, token, private URL,
  LAN address or log. Personal lists belong in the lab folder (`docs/LAB.md`).
- **Sources**: only official or licensed streams enter the catalog (`tools/probe_streams.py`, `official()`); a URL
  that answers is not a right to use it. No relay of a pay channel, no DRM or geo-blocking workaround.
- **A listed channel is not a playable one**: the registry (`tools/registry.py`) records what exists; only a
  checked catalog source of the same channel and the same country plays.
- **Translations**: every string in `hub/src/main/res/values/strings.xml` (English) exists in `values-fr`, `-pt`,
  `-es`, `-de`, `-it`, `-ar` with the same placeholders (`tools/tests/test_translations.py`).
- **Adding a country or a provider**: edit `tools/priority_channels.json`, run `python3 tools/registry.py`; no Kotlin
  change is needed (`docs/SOURCE-ENGINE.md`).
