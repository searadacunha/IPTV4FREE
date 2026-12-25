#!/usr/bin/env python3
"""The same catalog on every TV? Asks each one connected over adb to check now, in the background, and compares what the app
says it holds with the manifest: version, number of channels, digest of their ids, SHA-256. Nothing shows on the TV.

    python3 tools/catalog_parity.py [SERIAL...]      # code 1 when a TV differs or does not answer
"""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import catalog_sync  # noqa: E402

APP = "com.local.streaming4free"
LINE = re.compile(r"catalog-sync (\w+) at=(\d+) channels=(\d+) ids=([0-9a-f]{64}) sha256=([0-9a-f]{64})")
FAILED = re.compile(r"catalog-sync \w+ failed: .*")


def compare(log, manifest):
    """(the same, what to say) from the app's log lines."""
    found = [m for m in map(LINE.search, log.splitlines()) if m]
    if not found:
        failed = FAILED.findall(log)
        return False, failed[-1] if failed else "no answer"
    edition, at, channels, ids, sha = found[-1].groups()
    m = manifest["editions"].get(edition, {})
    wrong = [k for k, v in dict(at=int(at), channels=int(channels), ids=ids, sha256=sha).items() if m.get(k) != v]
    return not wrong, f"{edition} {channels} channels, version {at}, ids {ids[:12]}, sha256 {sha[:12]}" + (f": DIFFERENT {', '.join(wrong)}" if wrong else ": same as the manifest")


def adb(serial, *command):
    return subprocess.run(["adb", "-s", serial, "shell", *command], capture_output=True, text=True, timeout=30).stdout


def look(serial, manifest):
    version = re.search(r"versionName=(\S+)", adb(serial, "dumpsys", "package", APP))
    if not version:
        return False, "IPTV4FREE is not installed"
    if tuple(map(int, re.findall(r"\d+", version[1])[:3])) < (4, 2, 5):
        return False, f"{version[1]}: older than 4.2.5, cannot tell"
    since = adb(serial, "date", "'+%m-%d %H:%M:%S.000'").strip()
    adb(serial, "cmd", "jobscheduler", "run", "-f", APP, "1")
    for _ in range(20):
        time.sleep(3)
        log = adb(serial, "logcat", "-d", "-s", "S4F:I", "-T", f"'{since}'")
        if "catalog-sync" in log:
            break
    same, text = compare(log, manifest)
    return same, f"{version[1]}: {text}"


def main(serials):
    # the branch itself: the address the TVs read may serve the manifest of five minutes ago, so may a TV right after a publication
    manifest = json.loads(catalog_sync.gh("contents/manifest.json?ref=health", raw=True))
    devices = re.findall(r"^(\S+)\s+device\b", subprocess.run(["adb", "devices"], capture_output=True, text=True).stdout, re.M)
    results = {s: look(s, manifest) for s in serials or devices}
    for s, (same, text) in results.items():
        print("OK  " if same else "NO  ", s, text)
    return 0 if results and all(same for same, _ in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
