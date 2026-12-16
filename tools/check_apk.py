#!/usr/bin/env python3
"""Fails (exit 1) when a public APK carries something private. Prints entry names and counts, never a URL or host.

    python3 tools/check_apk.py APK [--lab DIR]

Leaks: an entry under assets/tv/ or any .m3u/.m3u8 file; a key or signing file; a private-network address (10.x,
192.168.x, 172.16-31.x) in any entry; a host that only the lab lists use (lab lists in DIR/assets/tv, default the
lab folder of docs/LAB.md when it exists) found anywhere in the APK, classes.dex included. Hosts of the public
source catalog and tools/official.m3u are public by design and not counted.
"""
import argparse
import json
import os
import re
import sys
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
HOST = re.compile(rb"(?<![a-z0-9.-])(?:(?:[a-z0-9-]+\.)+[a-z]{2,}|(?:\d{1,3}\.){3}\d{1,3})(?![a-z0-9-])")
URL = re.compile(r"""https?://[^\s"'<>|]+""", re.I)
LAN = re.compile(rb"(?<![0-9.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}(?![0-9])")
SECRET_FILES = re.compile(r"(\.p12|\.jks|\.keystore|signing\.properties|\.env)$", re.I)


def hosts_in_text(text):
    hosts = set()
    for url in URL.findall(text):
        try:
            host = urlsplit(url).hostname
        except ValueError:
            continue
        if host:
            hosts.add(host.rstrip("."))
    return hosts


def lab_only_hosts(lab):
    lab_hosts = set()
    for f in (lab / "assets/tv").glob("*.m3u*"):
        lab_hosts |= hosts_in_text(f.read_text(encoding="utf-8", errors="replace"))
    # Never let the artifact being checked authorize its own additions.
    catalog = ROOT / "hub/src/main/assets/catalog.json"
    public = hosts_in_text(catalog.read_text(encoding="utf-8"))
    official = ROOT / "tools/official.m3u"
    if official.is_file():
        public |= hosts_in_text(official.read_text(encoding="utf-8"))
    return lab_hosts - public


def scan(apk, lab_hosts):
    """Returns the list of findings, each (entry, reason)."""
    found = []
    with zipfile.ZipFile(apk) as z:
        for entry in z.infolist():
            name = entry.filename
            if name.startswith("assets/tv/") or name.lower().endswith((".m3u", ".m3u8")):
                found.append((name, "private list"))
            if SECRET_FILES.search(name):
                found.append((name, "key or secret file"))
            data = z.read(entry)  # Reading by name repeats the last entry for duplicate names.
            if LAN.search(data):
                found.append((name, "private network address"))
            if lab_hosts:
                n = len({h.decode() for h in HOST.findall(data.lower())} & lab_hosts)
                if n:
                    found.append((name, f"{n} host(s) used only by the lab lists"))
    return found


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("apk", type=Path)
    p.add_argument("--lab", type=Path, default=Path(os.environ.get("IPTV4FREE_LAB", Path.home() / ".local/state/iptv4free/lab")))
    a = p.parse_args(argv)
    lab_hosts = lab_only_hosts(a.lab) if (a.lab / "assets/tv").is_dir() else set()
    found = scan(a.apk, lab_hosts)
    print(json.dumps({"apk": a.apk.name, "lab_hosts_checked": len(lab_hosts), "leaks": [f"{n}: {r}" for n, r in found]}))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
