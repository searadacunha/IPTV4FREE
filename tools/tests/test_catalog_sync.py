"""The catalog every TV receives: what may be published, for which edition, and the way back. No network."""
import base64
import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import catalog_parity  # noqa: E402
import catalog_sync as s  # noqa: E402

ASSETS = ROOT / "hub/src/main/assets"
BASE = json.loads((ASSETS / "catalog.json").read_text("utf-8"))
NOW = BASE["at"] + 1000
NEW = dict(n="Test", u="https://example.org/station.m3u8", id="new.pt")


def lab(**item):
    return {"rows": [{"cat": "live", "row": "int", "items": [dict(dict(n="Pluto TV Test", u="https://jmp2.uk/plu-0123456789abcdef01234567.m3u8", id="test.pluto", p="host"), **item)]}]}


class Rules(unittest.TestCase):
    def test_the_repository_can_be_published_as_it_is(self):
        public = dict(BASE, **{k: json.loads((ASSETS / f"{k}.json").read_text("utf-8")) for k in ("registry", "youtube")})
        extra = json.loads((ROOT / s.LAB).read_text("utf-8"))
        both = {"public": public, "lab": s.with_lab(public, extra)}
        for c in both.values():
            self.assertLess(len(s.encode(s.prepare(c, BASE, None, NOW))), 8 << 20)
        self.assertLessEqual({i["id"] for i in s.items(public)}, {i["id"] for i in s.items(both["lab"])})
        self.assertNotIn('"p":', s.encode(both["lab"]).decode()[:2_000_000].split('"registry"')[0])

    def test_nothing_changed_keeps_the_version(self):
        first = s.prepare(BASE, BASE, None, NOW)
        self.assertGreater(first["at"], BASE["at"])
        self.assertIs(s.prepare(BASE, BASE, first, NOW + 1), first)
        added = copy.deepcopy(BASE)
        added["rows"][0]["items"].append(NEW)
        self.assertGreater(s.prepare(added, BASE, first, NOW)["at"], first["at"])

    def test_refused(self):
        first = s.prepare(BASE, BASE, None, NOW)
        fra = next(r for r in BASE["rows"] if r["row"] == "fra")["items"]
        no_tnt = copy.deepcopy(BASE)
        row = next(r for r in no_tnt["rows"] if r["row"] == "fra")
        row["items"] = [i for i in fra if i["id"] != "CNews.fr"]
        bad = [no_tnt, dict(BASE, rows=BASE["rows"][:5]), dict(BASE, extra=1), dict(BASE, registry={"channels": []})]
        for change in (dict(u="https://example.org/?token=test"), dict(u="http://192.168.1.1/a"), dict(u="https://user:pass@example.org/channel"),
                       dict(u=fra[0]["u"]), dict(id=fra[0]["id"]), dict(id=""), dict(p="host")):
            c = copy.deepcopy(BASE)
            c["rows"][0]["items"].append(dict(NEW, **change))
            bad.append(c)
        for c in bad:
            with self.assertRaises(ValueError):
                s.prepare(c, BASE, first, NOW)

    def test_the_lab_adds_only_channels_of_proven_origin(self):
        got = s.with_lab(BASE, lab())
        self.assertEqual(len(s.items(got)), len(s.items(BASE)) + 1)
        self.assertEqual(len(s.items(s.with_lab(BASE, lab(id=s.items(BASE)[0]["id"])))), len(s.items(BASE)))  # it became public: once only
        s.with_lab(BASE, lab(n="Canal Test", u="https://cdn.example.com/x.m3u8", p="https://canal-test.example/direct"))
        for change in (dict(n="TF1", u="http://149.0.0.1:9999/tf1.m3u8", p="https://www.tf1.fr/"), dict(n="TF1", p="https://www.tf1.fr/"), dict(p=""),
                       dict(n="Canal Test", u="https://cdn.example.com/x.m3u8"), dict(n="RT News", p="https://rt.com/"),
                       dict(n="Toonami", u="https://api.toonamiaftermath.com/x.m3u8", p="https://toonamiaftermath.com/")):
            with self.assertRaises(ValueError, msg=str(change)):
                s.with_lab(BASE, lab(**change))

    def test_a_platforms_own_server_shows_the_origin_and_a_shared_one_does_not(self):
        why = lambda u, n="Some Channel": s.why_not({"n": n, "u": u, "p": "host"}, "int")  # noqa: E731
        for u in ("https://a.samsungtv.plus/x.m3u8", "https://b.fast.rakuten.tv/x.m3u8", "https://live-c.ottera.tv/x.m3u8", "https://epg.provider.plex.tv/library/parts/6a1610be-66635fc0.m3u8"):
            self.assertIsNone(why(u), u)
        for u in ("https://samsungtv.plus.example/x.m3u8", "https://epg.provider.plex.tv/library/parts/6a.m3u8?X-Plex-Token=1", "https://cdn.example/x.m3u8"):
            self.assertEqual(why(u), "origin not established", u)
        self.assertEqual(why("https://a.samsungtv.plus/x.m3u8", "DAZN 1"), "pay or unlicensed channel")

    def test_a_newspaper_is_no_broadcaster_in_the_lab_only(self):  # A BOLA, 2026-12-29: "Benfica x Sporting" told without its pictures
        public = dict(BASE, youtube={"channels": [{"n": "A BOLA", "c": "UCa", "g": "sport"}, {"n": "VoleiTV", "c": "UCv", "g": "sport"}, {"n": "RTP", "c": "UCr", "g": "news"}]})
        got = s.with_lab(public, dict(lab(), youtube={"UCa": "news"}))
        self.assertEqual({"UCa": "news", "UCv": "sport", "UCr": "news"}, {c["c"]: c["g"] for c in got["youtube"]["channels"]})
        self.assertEqual("sport", public["youtube"]["channels"][0]["g"])  # the public edition keeps its own
        with self.assertRaises(ValueError):
            s.with_lab(public, dict(lab(), youtube={"UCa": "press"}))

    def test_digest_of_the_ids(self):  # same vector in CatalogSyncTest.kt
        c = {"rows": [{"items": [{"id": "b", "u": "x"}, {"id": "\u00e9", "u": "y"}]}, {"items": [{"id": "a", "u": "z"}]}]}
        self.assertEqual(s.ids(c), "304e68ef0e0ff11cfc1cfc839baaf0d761d926dc8053b655a54aeb3d5940f463")

    def test_only_a_validated_head_of_this_repository(self):
        r = dict(head_branch="release/4.2-20261224", head_sha="a", event="pull_request", conclusion="success", head_repository=dict(full_name=s.REPO), run_number=54)
        heads = {r["head_branch"]: "a", "main": "a", "release/4.1-20261224": "a", "feature": "a"}
        self.assertEqual(s.choose([r], heads, 54), r)
        self.assertTrue(s.choose([dict(r, event="push", head_branch="main")], heads, 54))
        for change in (dict(head_repository=dict(full_name="other/repo")), dict(conclusion="failure"), dict(head_sha="older"), dict(head_branch="feature"),
                       dict(head_branch="release/4.1-20261224"), dict(run_number=53)):
            self.assertIsNone(s.choose([dict(r, **change)], heads, 54))


class Parity(unittest.TestCase):
    def test_what_a_tv_says_against_the_manifest(self):
        m = {"editions": {"lab": dict(at=7, channels=3, ids="a" * 64, sha256="b" * 64)}}
        line = "12-25 12:00:00.000 I/S4F ( 123): catalog-sync lab at=%d channels=3 ids=" + "a" * 64 + " sha256=" + "b" * 64
        self.assertTrue(catalog_parity.compare(line % 7, m)[0])
        self.assertTrue(catalog_parity.compare(line % 6 + "\n" + line % 7, m)[0])  # the last word counts
        self.assertIn("DIFFERENT at", catalog_parity.compare(line % 6, m)[1])
        self.assertFalse(catalog_parity.compare((line % 7).replace(" lab ", " public "), m)[0])
        self.assertIn("UnknownHost", catalog_parity.compare("I/S4F: catalog-sync lab failed: java.net.UnknownHostException", m)[1])
        self.assertFalse(catalog_parity.compare("", m)[0])


class Health:
    """The branch `health` and the repository, in memory."""
    def __init__(self, catalog, extra):
        self.source, self.lab, self.head, self.run = catalog, extra, "b" * 40, 55
        self.commits, self.puts = [{}], []

    def deliver(self, catalog):
        self.source, self.head, self.run = catalog, "%040x" % (self.run + 1), self.run + 1

    def blob(self, b):
        return hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest()

    def files(self, ref):
        return self.commits[-1 if ref in ("health", self.sha(-1)) else int(ref, 16)]

    def sha(self, n):
        return "%040x" % (len(self.commits) - 1 if n == -1 else n)

    def __call__(self, path, data=None, raw=False):
        if path.startswith("actions/"):
            return {"workflow_runs": [dict(run_number=self.run, head_branch="main", event="push", conclusion="success", head_repository={"full_name": s.REPO}, head_sha=self.head)]}
        if path.startswith("branches?"):
            return [{"name": "main", "commit": {"sha": self.head}}, {"name": "health", "commit": {"sha": self.sha(-1)}}]
        if path.startswith("git/trees/"):
            return {"tree": [{"path": k, "sha": self.blob(v)} for k, v in self.files(path[10:]).items()]}
        if path == "":
            return {"private": False}
        name, _, ref = path.removeprefix("contents/").partition("?ref=")
        if data:
            assert data["branch"] == "health" and data.get("sha") == (self.blob(self.commits[-1][name]) if name in self.commits[-1] else None)
            content = base64.b64decode(data["content"])
            self.commits.append({**self.commits[-1], name: content})
            self.puts.append(name)
            return {"content": {"sha": self.blob(content)}, "commit": {"sha": self.sha(-1)}}
        if name == s.LAB:
            return json.dumps(self.lab).encode()
        if name.startswith(s.ASSETS):
            f = name.removeprefix(s.ASSETS)
            return json.dumps(BASE if ref == s.BASE else self.source).encode() if f == "catalog.json" else json.dumps({"channels": [{"n": f}]}).encode()
        return self.files(ref)[name]


class Publishing(unittest.TestCase):
    def test_addition_then_rollback_on_every_tv(self):
        added = copy.deepcopy(BASE)
        added["rows"][0]["items"].append(NEW)
        h = Health(BASE, lab())
        with tempfile.TemporaryDirectory() as d, patch.object(s, "STATE", Path(d) / "state.json"), patch.object(s, "gh", h):
            def manifest():
                return json.loads(h.commits[-1]["manifest.json"])["editions"]
            s.sync(False, now=NOW)
            self.assertEqual(h.puts, [])
            s.sync(True, now=NOW)
            self.assertEqual(h.puts, ["catalog.json", "catalog-lab.json", "manifest.json"])
            first, n = manifest(), len(s.items(BASE))
            self.assertEqual((first["public"]["channels"], first["lab"]["channels"]), (n, n + 1))
            for m in first.values():  # the TV reads the file at that commit, whatever the branch became since
                self.assertEqual(hashlib.sha256(h.files(m["commit"])[m["file"]]).hexdigest(), m["sha256"])
            s.sync(True, now=NOW + 900)
            self.assertEqual(len(h.puts), 3)

            h.deliver(added)
            s.sync(True, now=NOW + 1800)
            second = manifest()
            self.assertEqual((second["public"]["channels"], second["lab"]["channels"]), (n + 1, n + 2))
            self.assertGreater(second["lab"]["at"], first["lab"]["at"])

            s.sync(True, rollback=first["lab"]["commit"], now=NOW + 2700)
            back = manifest()
            self.assertEqual([back[e]["ids"] for e in back], [first[e]["ids"] for e in back])
            self.assertGreater(back["lab"]["at"], second["lab"]["at"])  # a TV only ever goes to a higher version
            s.sync(True, now=NOW + 3600)
            h.deliver(dict(added, checked="2026-12-31"))
            s.sync(True, now=NOW + 3700)
            self.assertEqual(manifest(), back)  # held, even when the repository moves on
            s.sync(True, now=NOW + 3800, resume=True)
            again = manifest()
            self.assertEqual(again["public"]["ids"], second["public"]["ids"])
            self.assertGreater(again["public"]["at"], back["public"]["at"])
            s.sync(True, now=NOW + 3900)
            self.assertEqual(manifest(), again)
            h.commits.append({**h.commits[-1], "catalog.json": b"{}"})
            with self.assertRaises(ValueError):
                s.sync(True, now=NOW + 4500)


if __name__ == "__main__":
    unittest.main()
