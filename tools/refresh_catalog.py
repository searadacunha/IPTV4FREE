#!/usr/bin/env python3
"""Keeps the published catalog alive without the home computer: GitHub runs it every six hours (stream-health.yml).

    python3 tools/refresh_catalog.py --catalog hub/src/main/assets/catalog.json --history out/history-github-actions.json --out out/catalog.json

It runs abroad, where a failure may only say that the channel is for Portugal (RTP gives an empty playlist there): an address is
judged here only once it has worked here. Then, found gone twice in a row (404, 410, no such host, an empty playlist, a page), it
leaves its channel and the next one takes its place; an address the lists now give for that channel (same tvg-id, same gate as
tools/sources.py) joins it once it answers. A Portuguese, French or sport channel the catalog does not have enters once
thirty seconds of it were decoded here. A channel with no address left goes. Nothing is written (exit 3) when more than a tenth
of the channels would go: that is a broken run, not a refresh. The full rebuild from the home line is tools/maintain.py.
"""
import argparse
import datetime
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_streams as cs  # noqa: E402
import probe_streams as ps  # noqa: E402

GONE = {"HTTP404", "HTTP410", "DNS", "EMPTY", "WEBPAGE", "VARIANT404"}
ABROAD = (ps.PLEX_LINK, ps.RAKUTEN_LINK, ps.IOL_LINK, ps.TF1_LINK, ps.FTV_LINK)  # their answer depends on the country: never judged here
NEWCOMERS = 40  # played per run at most: the rest waits for the next one


def gone(url, history):
    h = history.get(url, {})
    r = h.get("r", "")
    return h.get("status") in GONE and r.endswith("00") and "1" in r and not any(link.match(url) for link in ABROAD)


def near(c):
    theme, row = ps.row_of(c)
    return theme == "sport" or row in ("pt", "por", "fra")


def refresh(catalog, cand, history, probe, play, now):
    """(the new catalog, what changed). [probe] and [play] give {address: {"status": ...}} for a list of addresses."""
    allowed = {}
    for c in cand:
        if c["authorised"] and not c["drm"] and c["url"].startswith("http") and not any(link.match(c["url"]) for link in ABROAD):
            allowed.setdefault(ps.identity(c["id"]) or c["url"], []).append(c)
    items = [i for r in catalog["rows"] for i in r["items"]]
    have = {u for i in items for u in [i["u"], *i.get("a", [])]}
    ids = {ps.identity(i.get("id", "")) for i in items}
    hurt = {ps.identity(i["id"]) for i in items if i.get("id") and any(gone(u, history) for u in [i["u"], *i.get("a", [])])}
    spare = [c["url"] for k in hurt for c in allowed.get(k, []) if c["url"] not in have]
    answers = probe(spare) if spare else {}
    # one that did not play stays in the history: not tried again before the home rebuild
    new = [l[0] for k, l in allowed.items() if k not in ids and l[0]["url"] not in have and l[0]["url"] not in history and near(l[0])][:NEWCOMERS]
    played = play([c["url"] for c in new]) if new else {}
    moved, dropped, rows = [], [], {(r["cat"], r["row"]): [] for r in catalog["rows"]}
    for r in catalog["rows"]:
        for i in r["items"]:
            old = [i["u"], *i.get("a", [])]
            k = ps.identity(i.get("id", ""))
            left = [u for u in old if not gone(u, history)] + [c["url"] for c in allowed.get(k, []) if k in hurt and answers.get(c["url"], {}).get("status") == "OK"]
            if not left:
                dropped.append(i["n"])
                continue
            if left != old:
                moved.append(i["n"])
                i = {**{x: v for x, v in i.items() if x != "a"}, "u": left[0], **({"a": left[1:4]} if left[1:] else {})}
            rows[(r["cat"], r["row"])].append(i)
    added = [c for c in new if played.get(c["url"], {}).get("status") == "PLAYS"]
    for c in added:
        rows.setdefault(ps.row_of(c), []).append(ps.item_of({**c, "probe": {}}))
    out = {"checked": datetime.date.fromtimestamp(now).isoformat(), "at": now, "rows": [{"cat": t, "row": r, "items": rows[(t, r)]} for t, r in ps.ROW_ORDER if rows.get((t, r))]}
    return out, {"moved": moved, "dropped": dropped, "added": [c["name"] for c in added], "tried": {u: r["status"] for u, r in played.items()}}


def main(argv=None):
    import sources
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--catalog", type=Path, required=True)
    ap.add_argument("--history", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    catalog = json.loads(a.catalog.read_text("utf-8"))
    history = json.loads(a.history.read_text("utf-8")) if a.history.is_file() else {}
    lists, cand = sources.discover_all(refresh=True)
    ps.categories(lists, cand)
    now = round(time.time())
    new, changed = refresh(catalog, cand, history, ps.probe_all, lambda urls: cs.run_deep(urls, 30, 6), now)
    size = lambda c: sum(len(r["items"]) for r in c["rows"])  # noqa: E731
    print(f"catalog: {size(catalog)} -> {size(new)} channels; new address {len(changed['moved'])}, gone {len(changed['dropped'])}, added {len(changed['added'])}")
    for k in ("moved", "dropped", "added"):
        print(f"  {k}: " + ", ".join(changed[k][:40]))
    if size(new) * 10 < size(catalog) * 9:
        print("more than a tenth lost: not written, the last catalog stays")
        return 3
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(new, ensure_ascii=False, separators=(",", ":")) + "\n", "utf-8")
    if changed["tried"]:  # remembered, so that a newcomer that does not play is not played at every run
        a.history.write_text(json.dumps(cs.update_history(history, {u: {"status": s} for u, s in changed["tried"].items()}, now)), "utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
