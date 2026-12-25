"""Recheck priority streams from Portugal, including the free editions already in the catalog."""
import concurrent.futures
import fcntl
import json
import re
import shutil
import sqlite3
import time
from urllib.parse import urlsplit

import lineup as lu

FIRST = re.compile(r"^(DAZN|beIN SPORTS|SPORT TV|Canal 11 Internacional|Benfica TV|Sporting TV)", re.I)
COMBAT = re.compile(r"\b(ufc|mma|boxe|boxing|combat|fight|pfl|kickboxing)\b", re.I)


def due(results, now):
    if not results:
        return 600
    last = results[-1]
    if last["status"] != "PLAYS":
        return last["seconds"] if len(results) < 5 and now >= last["at"] + 3600 * 2 ** (len(results)-1) else 0
    return 120 if last["seconds"] == 600 and now >= last["at"] + 1800 else 0


def candidates(folder):
    for row in json.loads(lu.CATALOG.read_text())["rows"]:
        for item in row["items"]:
            if FIRST.search(item["n"]):
                yield 0, item["n"], item["u"]
    with sqlite3.connect(f"file:{folder}/harvest.db?mode=ro", uri=True) as db:
        for name, url, priority in db.execute("select name,url,prio from streams where valid and rights<>'' and status='PLAYS' and prio<5"):
            yield 0 if FIRST.search(name) else 1 if COMBAT.search(name) else 2 + priority, name, url


def run():
    folder = lu.folder("reference")
    lock = (folder / "priority.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return
    path = folder / "priority.json"
    results = json.loads(path.read_text()) if path.exists() else {}
    if shutil.disk_usage(folder).free < 12e9 or not lu.hv.room()[0] or lu.hv.here() != "PT":
        return
    todo, hosts = {}, {}
    limit = 6 if lu.idle() > 3 else 3
    for _, name, url in sorted(candidates(folder)):
        key = lu.cs.url_key(url)
        seconds = due(results.get(key, []), time.time())
        host = urlsplit(url).hostname
        if seconds and key not in todo and hosts.get(host, 0) < lu.cs.per_host(host):
            todo[key] = (name, url, seconds)
            hosts[host] = hosts.get(host, 0) + 1
        if len(todo) >= limit:
            break
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        tasks = {pool.submit(lu.cs.deep, url, seconds): key for key, (_, url, seconds) in todo.items()}
        for task in concurrent.futures.as_completed(tasks):
            key = tasks[task]
            name, _, seconds = todo[key]
            try:
                r = task.result()
                r.pop("detail", None)
                if r["status"] == "PLAYS" and (not lu.hv.passes(r) or r["media"] < seconds - 1 or not r.get("size")):
                    r["status"] = "INCOMPLETE"
            except Exception as exc:
                r = {"status": type(exc).__name__}
            if r["status"] == lu.cs.LOCAL:
                continue
            results.setdefault(key, []).append(dict(r, name=name, seconds=seconds, at=round(time.time())))
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(results, ensure_ascii=False))
            tmp.replace(path)
            print(name, seconds, r["status"], r.get("media"), flush=True)


if __name__ == "__main__":
    run()
