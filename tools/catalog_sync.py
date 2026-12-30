#!/usr/bin/env python3
"""One catalog for every TV: publishes what the repository holds to the branch `health`, where the app looks for it.

    python3 tools/catalog_sync.py                     # what would be published, nothing written
    python3 tools/catalog_sync.py --publish           # the home computer's job, every fifteen minutes (docs/CATALOG-SYNC.md)
    python3 tools/catalog_sync.py --rollback COMMIT --publish   # back to the catalogs of that commit of `health`, on every TV, and held there
    python3 tools/catalog_sync.py --resume --publish            # the repository's catalog again, once it is mended

The reference is the repository at the newest revision its CI passed (main, or a release pull request), never a checkout or
the lab folder: hub/src/main/assets/{catalog,registry,youtube}.json for both editions, catalog/lab.json for the lab's
additions, each with the proof of its origin. Published: catalog.json (public), catalog-lab.json, then manifest.json, which
gives for each edition the version, the number of channels, the digest of their ids, the file's SHA-256 and the commit
that holds it. The app takes that file or nothing (Catalog in Data.kt). The guide of these channels (guide.py) follows
twice a day. Standard library and `gh`.
"""
import argparse
import base64
import datetime
import gzip
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import probe_streams as ps  # noqa: E402

REPO = "searadacunha/IPTV4FREE"
BASE = "42be4f4377c2fb0ef487c75ffc0e1de33b02fc78"  # the first catalog published this way: no later one may lose a third of it
ASSETS = "hub/src/main/assets/"
LAB = "catalog/lab.json"
FILES = {"public": "catalog.json", "lab": "catalog-lab.json"}
GUIDE = "guide.txt.gz"
STATE = Path(os.environ.get("IPTV4FREE_SYNC", Path.home() / ".local/state/iptv4free/updates")) / "catalog-state.json"
CREDENTIAL = re.compile(r"token|pass(word)?|username|secret|auth|api.?key|signature|^sig$|hdnts", re.I)
# free platforms' own servers, where an address names one channel of theirs (sources.Harvested, whose origin rule let it in)
PLATFORM = re.compile(r"^https://(?:(?:[\w-]+\.)+(?:samsungtv\.plus|fast\.rakuten\.tv|ottera\.tv)/|epg\.provider\.plex\.tv/library/parts/[0-9a-f-]+\.m3u8$)")
# hosts never to publish whatever the repository says, one per line: kept outside it, since naming them is already telling
BLOCKED = STATE.parent / "blocked-hosts"
TNT = set("cnews.fr bfmtv.fr rmcdecouverte.fr rmclife.fr rmcstory.fr lci.fr gulli.fr lequipe.fr tf1.fr m6.fr france2.fr france3.fr france4.fr france5.fr "
          "arte.fr w9.fr tmc.fr tfx.fr 6ter.fr tf1seriesfilms.fr nt1.fr cstar.fr franceinfo.fr lcp.fr novo19.fr t18.fr publicsenat.fr "
          "lachaineparlementaire.fr lequipe21.fr".split())


def gh(path, data=None, raw=False):
    cmd = ["gh", "api", f"repos/{REPO}" + (f"/{path}" if path else "")]
    if raw:
        cmd += ["-H", "Accept: application/vnd.github.raw+json"]
    if data:
        cmd += ["-X", "PUT", "--input", "-"]
    body = subprocess.check_output(cmd, input=json.dumps(data).encode() if data else None, timeout=60)
    check(len(body) < 8 << 20, "over what the app reads")
    return body if raw else json.loads(body)


def check(ok, why):
    if not ok:
        raise ValueError(why)


def choose(runs, heads, floor):
    """The newest revision that passed the CI and is still the head of main or of a release branch of this repository."""
    for r in sorted(runs, key=lambda x: x["run_number"], reverse=True):
        release = re.fullmatch(r"release/(\d+)[.](\d+)(?:[.]\d+)?-\d{8}", r["head_branch"] or "")
        eligible = (r["event"] == "push" and r["head_branch"] == "main" or
                    r["event"] == "pull_request" and release and tuple(map(int, release.groups())) >= (4, 2))
        if (eligible and r["run_number"] >= floor and r["conclusion"] == "success"
                and (r["head_repository"] or {}).get("full_name") == REPO and heads.get(r["head_branch"]) == r["head_sha"]):
            return r


def items(c):
    return [i for r in c["rows"] for i in r["items"]]


def urls(c):
    return [u for i in items(c) for u in [i["u"], *i.get("a", [])]]


def ids(c):
    """Digest of the channels' unique identifiers, whatever their order: same rule as Catalog.ids() in Data.kt."""
    return hashlib.sha256("\n".join(sorted({i.get("id") or i["u"] for i in items(c)})).encode()).hexdigest()


def counts(c):
    return {(r["cat"], r["row"]): len(r["items"]) for r in c["rows"]}


def why_not(item, row):
    """Why the lab's catalog may not have this channel, or None. "p" is the proof: "host" when the address itself is the
    broadcaster's or a free platform's (rules of probe_streams.py), else the page of the channel's official site that shows it."""
    name, url = item["n"], item["u"]
    host = urlsplit(url).hostname or ""
    if ps.sanctioned(name, url):
        return "broadcaster under EU sanctions"
    if ps.bare_ip(url) or ps.RELAYS.search(host) or ps.ANONYMOUS_HOSTS.search(host):
        return "relay or anonymous server"
    if ps.registrable(host) in ps.UNLICENSED | ps.SUBSCRIBERS or ps.PROTECTED.match(name.strip()):
        return "pay or unlicensed channel"
    if "kids" in row and ps.GROWN_UP.search(name):
        return "not for children"
    if not (ps.official(name, url) or ps.hosted(name, url) or PLATFORM.match(url) if item.get("p") == "host" else re.match(r"https?://[\w.-]+\.\w{2,}(/|$)", item.get("p", ""))):
        return "origin not established"


def with_lab(public, lab):
    """The lab's catalog: the public one, then the additions of catalog/lab.json, in the same rows."""
    rows = [dict(r, items=list(r["items"])) for r in public["rows"]]
    by = {(r["cat"], r["row"]): r for r in rows}
    have, taken = {i["id"].lower() for i in items(public)}, set(urls(public))
    for r in lab["rows"]:
        check((r["cat"], r["row"]) in by, "lab row the app has no title for")
        for i in r["items"]:
            why = why_not(i, r["row"])
            check(not why, f'{i["n"]}: {why}')
            if i["id"].lower() in have or i["u"] in taken:  # it reached the public catalog since
                continue
            have.add(i["id"].lower())
            by[r["cat"], r["row"]]["items"].append({k: v for k, v in i.items() if k != "p"})
    out, other = dict(public, rows=rows), lab.get("youtube") or {}  # {account: its other group}: a newspaper that tells matches without their pictures is "news", and never offered as the match
    if other and "youtube" in out:
        check(set(other.values()) <= {c["g"] for c in public["youtube"]["channels"]}, "YouTube group the app has no title for")
        out["youtube"] = dict(public["youtube"], channels=[dict(c, g=other.get(c["c"], c["g"])) for c in public["youtube"]["channels"]])
    return out


def prepare(c, baseline, old, now):
    """[c] as it may be published after [old], with a version above it; [old] itself when nothing changed. Anything odd raises."""
    check({"checked", "at", "rows"} <= set(c) <= {"checked", "at", "rows", "registry", "youtube"} and type(c["at"]) is int and 0 < c["at"] < now + 86400, "bad source version")
    datetime.date.fromisoformat(c["checked"])
    check(all(isinstance(c[k].get("channels"), list) and c[k]["channels"] for k in ("registry", "youtube") if k in c), "empty registry or YouTube list")
    blocked = BLOCKED.read_text().split() if BLOCKED.is_file() else []
    known = {u for u in urls(baseline) if urlsplit(u).hostname == "ads.its-newid.net"}
    for row in c["rows"]:
        check(set(row) == {"cat", "row", "items"} and row["cat"] and row["row"] and row["items"], "invalid row")
        for item in row["items"]:
            check(set(item) <= {"n", "u", "l", "s", "a", "q", "c", "id", "geo"} and item["n"].strip() and item.get("id") and isinstance(item.get("a", []), list), "invalid item")
            for u in [item["u"], *item.get("a", []), *([item["l"]] if item.get("l") else [])]:
                x = urlsplit(u)
                host = x.hostname or ""
                check(x.scheme in ("https", "http") and re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", host) and x.username is None
                      and not host.endswith((".local", ".internal", ".lan", ".home")) and not any(ch in u for ch in "\r\n\\") and not any(b in host for b in blocked), "non-public address")
                check(u in known or not any(CREDENTIAL.search(k) for k, _ in parse_qsl(x.query, keep_blank_values=True)), "credential-like URL")
    check(len(urls(c)) == len(set(urls(c))), "duplicate primary or backup")
    check(len(items(c)) == len({i["id"].lower() for i in items(c)}), "duplicate identifier")
    sizes = counts(c)
    check(len(sizes) == len(c["rows"]), "duplicate row")
    check(set(sizes) <= set(counts(baseline)), "new section needs client compatibility check")

    def tnt(o):
        return {i["id"].lower().split("@")[0] for i in items(o) if i.get("id")} & TNT
    for prior in (baseline, old or baseline):
        before = counts(prior)
        check(sum(sizes.values()) >= 0.9 * sum(before.values()), "catalog shrank too far")
        check(all(sizes.get(k, 0) >= 0.5 * n for k, n in before.items() if n >= 10), "section shrank too far")
        check(tnt(prior) <= tnt(c), "missing TNT channel")
    if old and {k: v for k, v in old.items() if k != "at"} == {k: v for k, v in c.items() if k != "at"} and old["at"] > max(c["at"], baseline["at"]):
        return old
    return dict(c, at=max(now, baseline["at"] + 1, c["at"] + 1, (old or {}).get("at", 0) + 1))


def encode(c):
    return (json.dumps(c, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def put(name, payload, prior, message):
    """One file on `health`; returns (blob, commit)."""
    body = dict(branch="health", message=message, content=base64.b64encode(payload).decode(),
                committer=dict(name="IPTV4FREE", email="224324153+searadacunha@users.noreply.github.com"))
    if prior:
        body["sha"] = prior
    r = gh("contents/" + name, body)
    return r["content"]["sha"], r["commit"]["sha"]


def publish(docs, blobs, commit, origin):
    """The changed catalogs, then the manifest that names the commit holding them all. Returns the blobs of `health`."""
    blobs = dict(blobs)
    for edition, c in docs.items():
        payload = encode(c)
        check(len(payload) < 8 << 20, "over what the app reads")
        if hashlib.sha1(b"blob %d\0" % len(payload) + payload).hexdigest() != blobs.get(FILES[edition]):
            blobs[FILES[edition]], commit = put(FILES[edition], payload, blobs.get(FILES[edition]), f"{edition.upper()} catalog from {origin}")
    manifest = dict(v=1, editions={e: dict(file=FILES[e], commit=commit, at=c["at"], channels=len(items(c)), ids=ids(c),
                                          sha256=hashlib.sha256(encode(c)).hexdigest(), source=origin) for e, c in docs.items()})
    blobs["manifest.json"], _ = put("manifest.json", (json.dumps(manifest, indent=1) + "\n").encode(), blobs.get("manifest.json"), f"Catalog manifest from {origin}")
    for e, m in manifest["editions"].items():  # what a TV will read
        check(hashlib.sha256(gh(f'contents/{m["file"]}?ref={m["commit"]}', raw=True)).hexdigest() == m["sha256"], f"published {e} catalog mismatch")
        print(f'{e}: {m["channels"]} channels, version {m["at"]}, ids {m["ids"][:12]}, sha256 {m["sha256"][:12]}, commit {m["commit"][:12]}', flush=True)
    return {k: blobs[k] for k in (*FILES.values(), "manifest.json")}


def save(state):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2) + "\n")
    tmp.replace(STATE)


def sync(write, rollback=None, now=None, resume=False):
    now = now or int(time.time())
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    if state.get("hold") and not rollback and not resume:
        return print(f'Held on the catalogs of health {state["hold"][:12]} since a rollback: --resume to follow the repository again')
    heads = {b["name"]: b["commit"]["sha"] for b in gh("branches?per_page=100")}
    blobs = {x["path"]: x["sha"] for x in gh("git/trees/" + heads["health"])["tree"]}
    check(gh("")["private"] is False, "repository not public")

    def read(path, ref):
        return gh(f"contents/{path}?ref={ref}", raw=True)
    if rollback:
        docs = {e: dict(json.loads(read(f, rollback)), at=now) for e, f in FILES.items()}
        source = {"hold": rollback}
    else:
        # not "?status=success": GitHub's own filter was minutes behind the list on 2026-12-25
        run = choose(gh("actions/workflows/android-tv-release-build.yml/runs?per_page=100")["workflow_runs"], heads, state.get("run", 54))
        if not run:
            return print("No newer validated release or main head")
        sha, mine = run["head_sha"], state.get("blobs", {})
        if state.get("source") == sha and mine and not resume:
            check(all(blobs.get(k) == v for k, v in mine.items()), "another publisher changed health, keeping its catalog")
            return print("Up to date", sha[:12], state["channels"])
        source = read(ASSETS + "catalog.json", sha)
        public = json.loads(source)
        public.update({k: json.loads(read(f"{ASSETS}{k}.json", sha)) for k in ("registry", "youtube")})
        base = json.loads(read(ASSETS + "catalog.json", BASE))
        wanted = {"public": public, "lab": with_lab(public, json.loads(read(LAB, sha)))}
        docs = {e: prepare(c, base, json.loads(read(FILES[e], heads["health"])) if FILES[e] in blobs else None, now) for e, c in wanted.items()}
        source = dict(hold=None, source=sha, branch=run["head_branch"], run=run["run_number"], source_sha256=hashlib.sha256(source).hexdigest())
    origin = f"health {rollback[:12]}" if rollback else source["source"][:12]
    print(origin, {e: len(items(c)) for e, c in docs.items()}, flush=True)
    if not write:
        return print("Dry run")
    blobs = publish(docs, blobs, heads["health"], origin)
    save({**state, **source, "channels": {e: len(items(c)) for e, c in docs.items()}, "at": {e: c["at"] for e, c in docs.items()}, "blobs": blobs})


def guide(now=None):
    """The guide of the lab catalog's channels, which holds the public one's, twice a day: the app keeps its own copy twelve hours."""
    now = now or int(time.time())
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    if now - state.get("guide", 0) < 12 * 3600:
        return
    save({**state, "guide": now - 11 * 3600})  # a failure is tried again in an hour, not every quarter of an hour
    with tempfile.TemporaryDirectory() as d:
        catalog, out = Path(d) / "catalog.json", Path(d) / GUIDE
        catalog.write_bytes(gh(f'contents/{FILES["lab"]}?ref=health', raw=True))
        print(subprocess.check_output([sys.executable, "-B", str(Path(__file__).with_name("guide.py")), "--catalog", str(catalog), "--out", str(out)],
                                      text=True, timeout=1200).splitlines()[0], flush=True)
        lines = gzip.decompress(out.read_bytes()).count(b"\nP\t")
        check(lines > 5000, f"only {lines} programmes: the last guide stays")
        put(GUIDE, out.read_bytes(), {x["path"]: x["sha"] for x in gh("git/trees/health")["tree"]}.get(GUIDE), "Guide of the catalog's channels")
    save({**state, "guide": now})


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--publish", action="store_true")
    p.add_argument("--rollback", metavar="COMMIT", type=lambda s: s if re.fullmatch(r"[0-9a-f]{40}", s) else p.error("a full commit id of the branch health"))
    p.add_argument("--resume", action="store_true")
    a = p.parse_args()
    print(datetime.datetime.now(datetime.timezone.utc).isoformat(), flush=True)
    sync(a.publish, a.rollback, resume=a.resume)
    if a.publish:
        guide()
