#!/usr/bin/env python3
"""Offline inventory of the shipped catalog, registry and optionally a private lineup.py report.

Only the catalog's own addresses are joined to its health snapshot. No URL is returned or opened.
The snapshot records previous measurements, never a new playback test or a redistribution licence.
"""
import argparse
import collections
import csv
import datetime
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_streams as cs  # noqa: E402
import lineup as lu  # noqa: E402
import probe_streams as ps  # noqa: E402

ASSETS = ps.ROOT / "hub/src/main/assets"
STATES = {lu.FREE, lu.VERSION, lu.PAY, lu.PLAYABLE, lu.NONE, lu.UNKNOWN}
GROUPS = {"sporttv", "dazn", "bein"}


def review_catalog(catalog, health):
    """Retain the primary and every explicit alternative separately. No inferred fallbacks."""
    records = []
    for row in catalog["rows"]:
        for item in row["items"]:
            addresses = [item["u"], *item.get("a", [])]
            values = [health["s"].get(cs.url_key(u), "MISSING") for u in addresses]
            best = next((v for v in ("PLAYS", "UNSTABLE", "DECODES", "OK") if v in values), values[0])
            records.append(dict(name=item["n"], id=item.get("id", ""), country=item.get("c", "").upper(),
                                category=row["cat"], section=row["row"], primary=values[0], alternatives=values[1:],
                                evidence=best, http=sum(u.startswith("http:") for u in addresses)))
    return sorted(records, key=lambda x: (not cs.priority_brand(x["name"], x["id"]), x["category"] != "sport",
                                          x["evidence"] == "PLAYS", x["name"].casefold()))


def review_registry(entries):
    """Keep the original feed identifiers including country-specific suffixes."""
    return sorted([dict(id=e["id"], name=e["name"], group=e["group"], country=e["country"],
                        countries=e["countries"], status=e["status"], access=e["access"],
                        sources=[s["name"] for s in e["sources"]], checked=e.get("checked", ""))
                   for e in entries], key=lambda x: (x["group"] not in GROUPS, x["group"], x["name"], x["id"]))


def read_matches(path):
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = csv.DictReader(stream, delimiter=";")
            if not {"channel", "state", "tvg-id", "country"} <= set(rows.fieldnames or ()):
                raise ValueError("unrecognised report")
            return [dict(name=m["channel"], state=m["state"], id=m["tvg-id"], country=m["country"]) for m in rows]
    return json.loads(path.read_text(encoding="utf-8-sig"))


def review_matches(matches, catalog):
    """One result per input record. Join by ID, never by a similar name. Only output public identifiers."""
    if not isinstance(matches, list):
        raise ValueError("expected matches.json array")
    index = collections.defaultdict(list)
    for record in catalog:
        if record["id"]:
            index[ps.base_id(record["id"]).lower()].append(record)
    result = []
    for number, m in enumerate(matches, 1):
        if not isinstance(m, dict) or not all(isinstance(m.get(k), str) for k in ("name", "id", "state")):
            raise ValueError("invalid row")
        cid, state = m["id"], m["state"]
        if state in ("", "not a channel"):
            state = "slot"
        elif state not in STATES:
            raise ValueError("unknown input state")
        priority = cs.priority_brand(m["name"], cid)
        options = index.get(ps.base_id(cid).lower(), []) if state != "slot" else []
        land = (m.get("country") or "").upper()
        land = "GB" if land == "UK" else land
        exact = [e for e in options if ps.identity(e["id"]) == ps.identity(cid)
                 and (not land or not e["country"] or land == ("GB" if e["country"] == "UK" else e["country"]))]
        if cid.lower() == "canal11.pt" and "internacional" not in m["name"].lower():
            exact = [e for e in exact if "internacional" not in e["name"].lower()]
        if state == lu.VERSION:
            exact = []
        # An imported ID can be wrong. Even a unique match is evidence to review, never a promotion.
        status = ("SLOT" if state == "slot" else "NO_ID" if not cid else "ID_MATCH" if len(exact) == 1
                  else "AMBIGUOUS" if exact else "OTHER_FEED" if options else "ABSENT")
        item = exact[0] if status == "ID_MATCH" else {}
        result.append(dict(row=number, priority=priority, original=state, match=status,
                           public_id=item.get("id", ""), snapshot=item.get("evidence", "")))
    return sorted(result, key=lambda r: (not r["priority"], r["row"]))


def review(assets=ASSETS, reference=None):
    def load(name):
        return json.loads((assets / name).read_text(encoding="utf-8"))

    catalog, health = load("catalog.json"), load("health-home.json")
    stamp = datetime.datetime.fromtimestamp(health["checked"] / 1000, datetime.timezone.utc)
    items = review_catalog(catalog, health)
    registry = review_registry(load("registry.json")["channels"])
    out = {"snapshot_utc": stamp.isoformat(), "vantage": health["vantage"], "catalog_date": catalog["checked"],
           "catalog": items, "registry": registry, "summary": {
               "entries": len(items), "addresses": sum(1 + len(i["alternatives"]) for i in items),
               "evidence": dict(collections.Counter(i["evidence"] for i in items)),
               "priority_registry": dict(collections.Counter(i["status"] for i in registry if i["group"] in GROUPS))}}
    if reference is not None:
        rows = review_matches(read_matches(reference), items)
        out["reference"] = rows
        out["summary"]["reference"] = dict(collections.Counter(m["original"] for m in rows))
        out["summary"]["matches"] = dict(collections.Counter(m["match"] for m in rows))
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--label", help="read matches.json in this local lineup.py state folder")
    source.add_argument("--file", type=Path, help="a lineup.py matches.json or report.csv")
    args = parser.parse_args(argv)
    path = lu.folder(args.label) / "matches.json" if args.label else args.file
    try:
        data = review(reference=path)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, csv.Error):
        parser.error("could not read assets or local report. Expected lineup.py matches.json or report.csv")
    dest = lu.STATE / "reviews"
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=dest, prefix="review-", suffix=".json", delete=False) as out:
        json.dump(data, out, ensure_ascii=False, indent=1)
        out.write("\n")
    print(json.dumps(data["summary"], indent=1))
    print("Private report:", os.path.basename(out.name), "in the lineup/reviews state folder")


if __name__ == "__main__":
    main()
