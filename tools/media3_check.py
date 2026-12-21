#!/usr/bin/env python3
"""Plays streams with the app's own player (Media3, class Playback) on a headless Android 12 emulator, or on the TV.

    python3 tools/media3_check.py setup                       # once: emulator and system image, 1 GB each, checked by SHA-1
    python3 tools/media3_check.py run --from CHECK.json [--only-working] [--seconds 30] [--parallel 4] [--out DIR]
    python3 tools/media3_check.py run --urls LIST.txt         # "address<TAB>name" per line
    python3 tools/media3_check.py run --urls LIST.txt --tv TV_IP:5555 --parallel 1   # on the TV, its own decoders
    python3 tools/media3_check.py remove                      # gives the space back

FFmpeg proves that a stream decodes; this proves that IPTV4FREE opens it: same data source, Pluto session, HLS and DASH
code, start-up limits and retries as on the TV, with Android's software decoders instead of the TV's chip. One address at
a time per player, never a fallback. Output: media3.json ({url: {status, ttff, stalls, size, frames...}}) and a picture of
each stream; status PLAYS, UNSTABLE (stalled), SLATE (the picture never moved) or the app's own failure class. Needs the
debug APK (./gradlew assemblePublicDebug) and adb. Everything lives in ~/.local/state/iptv4free/emulator; the emulator
started here is the only one it stops.

--tv only starts while the TV shows its screen saver and no HDMI device is on, stops at the first key pressed on a real
remote, and removes the probe and brings the screen saver back at the end. The probe is an app of its own: the favourites and history of IPTV4FREE are not
touched.
"""
import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOME = Path(os.environ.get("IPTV4FREE_STATE", Path.home() / ".local/state/iptv4free")) / "emulator"
SDK = Path(os.environ.get("ANDROID_HOME", "/opt/homebrew/share/android-commandlinetools"))
APK = ROOT / "hub/build/outputs/apk/public/debug/streaming4free-hub-public-debug.apk"
REPO = "https://dl.google.com/android/repository/"
IMAGE = "system-images/android-31/aosp_atd/arm64-v8a"  # Android 12, as the TV; the headless image Google makes for tests
PARTS = [(REPO + "emulator-darwin_aarch64-16970787.zip", "3ec739595d44092e835f006d806dd380bc8d6dd7", "."),
         (REPO + "sys-img/aosp_atd/arm64-v8a-31_r01.zip", "4c8749b6af2f0250c16e6ed1e169cb17fd015b16", "system-images/android-31/aosp_atd")]
PORT = 5584
TV = f"emulator-{PORT}"
PKG = "com.local.streaming4free.probe"
CONFIG = f"""abi.type=arm64-v8a
hw.cpu.arch=arm64
hw.cpu.ncore=4
hw.ramSize=3072
hw.lcd.width=1280
hw.lcd.height=720
hw.lcd.density=160
hw.gpu.enabled=yes
hw.gpu.mode=swiftshader_indirect
hw.keyboard=yes
image.sysdir.1={IMAGE}/
tag.id=aosp_atd
disk.dataPartition.size=1500M
fastboot.forceColdBoot=yes
"""


def punch(path, block=1 << 16):
    """Makes a file sparse in place (macOS F_PUNCHHOLE): the 4 GB system image is three quarters zeros."""
    zeros, off, run = bytes(block), 0, 0
    with open(path, "r+b", buffering=0) as f:
        while data := f.read(block):
            if data == zeros:
                run += block
            elif run:
                fcntl.fcntl(f.fileno(), 99, struct.pack("=IIqq", 0, 0, off - run, run))
                run = 0
            off += len(data)


def setup():
    HOME.mkdir(parents=True, exist_ok=True)
    for url, sha1, dest in PARTS:
        if (HOME / ("emulator" if dest == "." else IMAGE)).is_dir():
            continue
        z = HOME / "download.zip"
        urllib.request.urlretrieve(url, z)
        if hashlib.sha1(z.read_bytes()).hexdigest() != sha1:
            z.unlink()
            sys.exit(f"{url}: unexpected content, not installed")
        (HOME / dest).mkdir(parents=True, exist_ok=True)
        subprocess.run(["unzip", "-q", "-o", z, "-d", HOME / dest], check=True)
        z.unlink()
    if sys.platform == "darwin":
        punch(HOME / IMAGE / "system.img")
    for name in ("platforms", "platform-tools"):  # the emulator only wants to see them
        if not (HOME / name).exists():
            (HOME / name).symlink_to(SDK / name)
    avd = HOME / "avd/iptv4free.avd"
    avd.mkdir(parents=True, exist_ok=True)
    (avd / "config.ini").write_text(CONFIG)
    (HOME / "avd/iptv4free.ini").write_text(f"avd.ini.encoding=UTF-8\npath={avd}\ntarget=android-31\n")
    print(f"ready in {HOME}")


def adb(*cmd, timeout=60, check=False, tv=None):
    return subprocess.run(["adb", "-s", tv or TV, *map(str, cmd)], capture_output=True, text=True, errors="replace", timeout=timeout, check=check).stdout


def busy(power, hdmi):
    """Why the TV is not free, from dumpsys power and dumpsys hdmi_control, or None. Only the screen saver counts as free:
    a home screen nobody touched for six minutes was in use sixteen seconds later (2026-11-08)."""
    state = (re.findall(r"mWakefulness=(\w+)", power) or ["?"])[0]
    if state != "Dreaming":
        return f"the TV is {state.lower()}, not on its screen saver"
    status = re.findall(r"\[R\][^\n]*<Report Power Status> \w\w:90:(\w\w)", hdmi)
    return "an HDMI device is on" if status and status[-1] in ("00", "02") else None


class Remote(threading.Thread):
    """Real keys only: `input keyevent` does not go through /dev/input, a remote control does."""

    def __init__(self, tv):
        super().__init__(daemon=True)
        self.used = False
        self.p = subprocess.Popen(["adb", "-s", tv, "shell", "getevent", "-lq"], stdout=subprocess.PIPE, text=True, errors="replace")
        self.start()

    def run(self):
        for line in self.p.stdout:
            if "EV_KEY" in line:
                self.used = True

    def close(self):
        self.p.terminate()


def boot():
    """Starts the emulator and waits for Android: at most three minutes."""
    env = {**os.environ, "ANDROID_SDK_ROOT": str(HOME), "ANDROID_HOME": str(HOME), "ANDROID_AVD_HOME": str(HOME / "avd")}
    log = open(HOME / "emulator.log", "w")
    p = subprocess.Popen([HOME / "emulator/emulator", "-avd", "iptv4free", "-port", str(PORT), "-no-window", "-no-audio", "-no-boot-anim", "-no-snapshot",
                          "-gpu", "swiftshader_indirect", "-no-metrics"], env=env, stdout=log, stderr=log)
    end = time.time() + 180
    while time.time() < end and p.poll() is None:
        try:
            if adb("shell", "getprop", "sys.boot_completed", timeout=10).strip() == "1":
                return p
        except subprocess.TimeoutExpired:
            pass
        time.sleep(2)
    p.kill()
    sys.exit(f"the emulator did not start: see {HOME / 'emulator.log'}")


def status(r):
    """PLAYS, UNSTABLE, or why the app gave up."""
    if r.get("failed") or r.get("ttff_ms", -1) < 0:
        return r.get("error") or "TIMEOUT"
    if r.get("shots", 0) >= 4 and r["same"] >= r["shots"] - 1:
        return "SLATE"
    return "UNSTABLE" if r.get("stalls") else "PLAYS"


def run(streams, seconds, parallel, out, tv=None):
    global TV
    if not APK.is_file():
        sys.exit(f"missing {APK}: cd hub && S4F_TEST_BUILD=1 ./gradlew assemblePublicDebug")
    if tv:
        TV = tv
        if why := busy(adb("shell", "dumpsys", "power"), adb("shell", "dumpsys", "hdmi_control")):
            sys.exit(f"not started: {why}")
    p = None if tv else boot()
    remote = Remote(tv) if tv else None
    try:
        adb("install", "-r", "-g", APK, timeout=180, check=True)
        folder = f"/sdcard/Android/data/{PKG}/files"
        adb("shell", "mkdir", "-p", folder)
        with tempfile.NamedTemporaryFile("w", suffix=".txt") as f:
            f.write("".join(f"{u}\t{n}\n" for u, n in streams))
            f.flush()
            adb("push", f.name, f"{folder}/urls.txt", check=True)
        log = open(out / "media3.log", "w")  # read all along: the TV's log buffer holds less than a minute
        logcat = subprocess.Popen(["adb", "-s", TV, "logcat", "-v", "time", "-T", "1", "-s", "S4F:*"], stdout=log)
        if tv:
            adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")  # leaves the screen saver
        adb("shell", "am", "start", "-n", f"{PKG}/com.local.streaming4free.ProbeActivity", "--ei", "seconds", seconds, "--ei", "parallel", parallel)
        end, done = time.time() + 120 + len(streams) * (seconds + 35) / parallel, 0
        while time.time() < end:
            time.sleep(1 if tv else 5)
            if remote and remote.used:
                print("someone took the remote: stopped", file=sys.stderr, flush=True)
                break
            lines = adb("shell", "cat", f"{folder}/probe.jsonl").splitlines()
            if len(lines) // 25 > done // 25:
                print(f"  {len(lines)}/{len(streams)}", file=sys.stderr, flush=True)
            done = len(lines)
            if done >= len(streams) or p and p.poll() is not None:
                break
        results = {}
        for line in adb("shell", "cat", f"{folder}/probe.jsonl").splitlines():
            r = json.loads(line)
            results[r.pop("url")] = {**r, "status": status(r)}
        logcat.terminate()
        (out / "images").mkdir(exist_ok=True)
        for f in adb("shell", "ls", folder).split():
            if f.endswith(".jpg"):
                adb("pull", f"{folder}/{f}", out / "images" / f)
    finally:
        if tv:
            adb("shell", "am", "force-stop", PKG)
            if not remote.used:
                adb("shell", "input", "keyevent", "KEYCODE_HOME")
                adb("shell", "am", "start", "-n", "com.android.systemui/.Somnambulator")  # the screen saver, as it was found
            adb("uninstall", PKG)
            remote.close()
        else:
            adb("emu", "kill")
            try:
                p.wait(30)
            except subprocess.TimeoutExpired:
                p.kill()
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("what", choices=("setup", "run", "remove"))
    ap.add_argument("--urls", type=Path, help='file of "address<TAB>name" lines')
    ap.add_argument("--from", dest="check", type=Path, help="a <vantage>.json of tools/check_streams.py: its priority entries")
    ap.add_argument("--only-working", action="store_true", help="with --from: only what FFmpeg played")
    ap.add_argument("--seconds", type=int, default=30, help="of playback after the first picture")
    ap.add_argument("--parallel", type=int, default=4)
    ap.add_argument("--tv", help="TV_IP:PORT, authorised in adb: play on that TV instead of the emulator")
    ap.add_argument("--out", type=Path, default=ROOT / "tools/.cache/health")
    a = ap.parse_args(argv)
    if a.what == "setup":
        return setup()
    if a.what == "remove":
        return shutil.rmtree(HOME)
    if not a.tv and not (HOME / "emulator/emulator").is_file():
        sys.exit("run `python3 tools/media3_check.py setup` first")
    if a.urls:
        streams = [tuple((line + "\t").split("\t")[:2]) for line in a.urls.read_text("utf-8").splitlines() if line.strip()]
    else:
        d = json.loads(a.check.read_text("utf-8"))
        streams = [(e["url"], e["name"]) for e in d["entries"] if e["prio"] and (not a.only_working or d["results"][e["url"]].get("level") in ("L5", "L6"))]
    streams = list(dict(streams).items())
    a.out.mkdir(parents=True, exist_ok=True)
    results = run(streams, a.seconds, a.parallel, a.out, a.tv)
    (a.out / "media3.json").write_text(json.dumps({"seconds": a.seconds, "asked": len(streams), "results": results}, ensure_ascii=False, indent=0))
    n = {}
    for r in results.values():
        n[r["status"]] = n.get(r["status"], 0) + 1
    print(f"Media3: {len(results)} of {len(streams)} streams tried: {dict(sorted(n.items(), key=lambda x: -x[1]))} -> {a.out / 'media3.json'}")


if __name__ == "__main__":
    main()
