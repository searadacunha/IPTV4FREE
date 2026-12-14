#!/usr/bin/env python3
"""Endurance check of IPTV4FREE on an Android TV, runs alone (no Claude): it only observes, never presses a key.

    python3 tools/tv_endurance.py --tv TV_IP:5555 [--minutes 120] [--every 30] [--out DIR]

Start a channel in full screen on the TV first; the script stops at once if IPTV4FREE is not on screen. Every
--every seconds it records the app's memory (PSS), CPU, the video decoder in use and whether a player is active;
it reads the app's log (tag S4F) the whole time: first pictures ("plays"), failures, retries, load errors.
Output: DIR/endurance-<time>.jsonl (samples) and a summary on stdout: memory trend (leak check), CPU, errors per
hour. Default DIR: ~/.local/state/iptv4free/logs (never the repository: the log names channels and hosts).
"""
import argparse
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

PKG = "com.local.streaming4free"


def adb(tv, *cmd, timeout=30):
    return subprocess.run(["adb", "-s", tv, "shell", *cmd], capture_output=True, text=True, timeout=timeout).stdout


def foreground(tv):
    return PKG in (re.search(r"mCurrentFocus=.*", adb(tv, "dumpsys", "window")) or [""])[0]


def sample(tv):
    pss = re.search(r"TOTAL PSS:\s*(\d+)|TOTAL\s+(\d+)", adb(tv, "dumpsys", "meminfo", PKG))
    pid = adb(tv, "pidof", PKG).strip()
    cpu = re.search(rf"^\s*{pid}\s.*?\s([\d.]+)\s+[\d.]+\s+\S+\s+\S*{PKG[:15]}", adb(tv, "top", "-b", "-n", "1"), re.M) if pid else None
    codecs = re.findall(r"(OMX\.\S+|c2\.\S+)", adb(tv, "dumpsys", "media.resource_manager"))
    return {"t": round(time.time()), "pss_kb": int(next(g for g in pss.groups() if g)) if pss else None,
            "cpu": float(cpu.group(1)) if cpu else None, "pid": pid, "decoders": sorted(set(codecs)), "foreground": foreground(tv)}


def trend(xs):
    """Least-squares slope per hour of (t, value) pairs."""
    if len(xs) < 3:
        return None
    n = len(xs)
    mt, mv = sum(t for t, _ in xs) / n, sum(v for _, v in xs) / n
    den = sum((t - mt) ** 2 for t, _ in xs)
    return round(sum((t - mt) * (v - mv) for t, v in xs) / den * 3600, 1) if den else None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tv", required=True)
    ap.add_argument("--minutes", type=float, default=120)
    ap.add_argument("--every", type=int, default=30)
    ap.add_argument("--out", type=Path, default=Path.home() / ".local/state/iptv4free/logs")
    a = ap.parse_args(argv)
    if not foreground(a.tv):
        sys.exit("IPTV4FREE is not on the TV screen: start a channel first (the script never presses keys).")
    a.out.mkdir(parents=True, exist_ok=True)
    path = a.out / f"endurance-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    events = {"plays": 0, "failed": 0, "load_error": 0, "retry": 0}
    log = subprocess.Popen(["adb", "-s", a.tv, "logcat", "-v", "time", "-T", "1", "-s", "S4F:*"], stdout=subprocess.PIPE, text=True, errors="replace")

    def read():
        with path.with_suffix(".log").open("w") as f:
            for line in log.stdout:
                f.write(line)
                for k, pat in (("plays", r": source \d+ plays"), ("failed", r" failed: "), ("load_error", r": load error "), ("retry", r"nouvel essai|retry|reconnect")):
                    if re.search(pat, line, re.I):
                        events[k] += 1
    threading.Thread(target=read, daemon=True).start()
    samples, end = [], time.time() + a.minutes * 60
    with path.open("w") as f:
        while time.time() < end:
            s = sample(a.tv)
            samples.append(s)
            f.write(json.dumps(s) + "\n")
            f.flush()
            if not s["foreground"]:
                print("IPTV4FREE left the screen: stopping (someone is using the TV).", file=sys.stderr)
                break
            time.sleep(a.every)
    log.terminate()
    mem = [(s["t"], s["pss_kb"]) for s in samples if s["pss_kb"]]
    cpu = [s["cpu"] for s in samples if s["cpu"] is not None]
    hours = max((samples[-1]["t"] - samples[0]["t"]) / 3600, 1e-9) if samples else 0
    print(json.dumps({"samples": len(samples), "minutes": round(hours * 60, 1), "pss_kb_first_last": [mem[0][1], mem[-1][1]] if mem else None,
                      "pss_kb_per_hour": trend(mem), "cpu_median": sorted(cpu)[len(cpu) // 2] if cpu else None,
                      "decoders": sorted({d for s in samples for d in s["decoders"]}), "events": events, "file": str(path)}, indent=1))


if __name__ == "__main__":
    main()
