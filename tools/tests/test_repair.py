import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import repair as r  # noqa: E402


def catalog():
    return {"rows": [
        {"cat": "live", "row": "int", "items": [{"n": "Other", "u": "o1", "id": "Other.us", "l": "https://l/o"}, {"n": "Sky 🔴 News", "u": "s1", "id": "SkyNews.uk", "l": ""}]},
        {"cat": "live", "row": "pt", "items": [{"n": "Um", "u": "u1", "a": ["u2", "u3"], "id": "Um.pt", "l": "https://l/dead"}, {"n": "Dois", "u": "d1", "id": "Dois.pt", "l": "https://l/d"}]},
        {"cat": "sport", "row": "int", "items": [{"n": "Golf", "u": "g1", "id": "golf.fast", "l": "https://l/g"}, {"n": "Fight TV", "u": "f1", "id": "fight.fast", "l": "https://l/f"}, {"n": "Reuters", "u": "x1", "id": "reuters.br", "l": "https://l/x"}]}]}


META = {k: {"id": k, "name": n, "country": k.rsplit(".")[-1].upper(), "categories": c} for k, n, c in (
    ("SkyNews.uk", "Sky News", ["news"]), ("Um.pt", "Um", ["general"]), ("Golf.jp", "Golf", ["sports"]), ("FightTV.us", "Fight TV", ["sports"]), ("Reuters.us", "Reuters", ["news"]), ("Other.us", "Other", ["general"]))}
CTX = {"channel_meta": META, "logos": {"SkyNews.uk": "https://l/sky", "Um.pt": "https://l/um"}, "id_of": {"x.wurl.com/fight": "FightTV.us@SD", "golf.jp/live": "Golf.jp"},
       "bearers": {"golf": {"Golf.jp"}, "fighttv": {"FightTV.us"}, "reuters": {"Reuters.us"}}}


class RepairTest(unittest.TestCase):
    def setUp(self):
        self.db = r.database(":memory:")
        self.addCleanup(self.db.close)

    def mend(self, seen, tv=None, found=None):
        return r.mend(catalog(), seen, tv or {}, found or {})

    def test_a_channel_moves_to_a_source_that_plays_only_after_two_failures_and_keeps_the_old_one(self):
        self.assertEqual(self.mend({"u1": "10", "u2": "1", "u3": "1"}), ({}, []))
        self.assertEqual(self.mend({"u1": "100", "u2": "u", "u3": "1"}), ({"u1": {"u": "u3", "a": ["u2", "u1"]}}, []))
        self.assertEqual(self.mend({"u1": "100", "u2": "00", "u3": "1"}), ({"u1": {"u": "u3", "a": ["u1"]}}, []))
        self.assertEqual(self.mend({"u1": "100", "u2": "00", "u3": "00"}), ({}, ["u1"]))
        self.assertEqual(self.mend({"d1": "00"}), ({}, ["d1"]))

    def test_a_replacement_counts_once_played_and_a_dead_spare_one_gives_its_place(self):
        found = {"dois.pt": ["n1", "n2"], "um.pt": ["n3"]}
        self.assertEqual(self.mend({"d1": "00"}, found=found), ({}, ["d1"]))  # found, not played yet
        self.assertEqual(self.mend({"d1": "00", "n1": "0", "n2": "1"}, found=found), ({"d1": {"u": "n2", "a": ["d1"]}}, []))
        self.assertEqual(self.mend({"u1": "1", "u2": "00", "u3": "1", "n3": "1"}, found=found), ({"u1": {"u": "u1", "a": ["u3", "n3"]}}, []))

    def test_what_the_tv_itself_refused_twice_is_no_source_but_a_network_failure_there_is_nothing(self):
        seen = {"u1": "1", "u2": "1", "u3": "1"}
        self.assertEqual(self.mend(seen, {"u1": {"r": "00", "status": "CODEC"}, "u2": {"r": "00", "status": "NO_SOUND"}}), ({"u1": {"u": "u3", "a": ["u1"]}}, []))
        self.assertEqual(self.mend(seen, {"u1": {"r": "00", "status": "TIMEOUT"}, "u2": {"r": "0", "status": "CODEC"}}), ({}, []))

    def test_what_is_wrong_with_a_stream(self):
        fine = {"status": "PLAYS", "media": 120, "black": 5, "silent": 0, "frozen": 120}
        for want, more in {"": {}, "BLACK": {"black": 115}, "SILENT": {"silent": 120}, "UNSTABLE": {"status": "UNSTABLE"}, "HTTP404": {"status": "HTTP404"}}.items():
            self.assertEqual(r.fault({**fine, **more}), want)

    def test_a_paused_job_asks_nothing_to_anybody(self):
        with patch.object(r.h, "room", return_value=(0, "disk")), patch.object(r, "log"), patch.object(r.h, "here", side_effect=AssertionError("asked")), patch.object(r.ps, "probe_all", side_effect=AssertionError("probed")):
            self.assertEqual(r.play(self.db, catalog(), 1000), 0)

    def test_failures_are_played_again_first_and_soon(self):
        for u, status in {"o1": "HTTP404", "u1": "", "d1": "UNSTABLE"}.items():
            r.record(self.db, u, status, 1000, {"media": 120} if status != "HTTP404" else None)
        self.assertEqual({s["url"]: (s["r"], s["next"] - 1000) for s in self.db.execute("select * from streams")}, {"o1": ("0", 1200), "u1": ("1", 7 * r.DAY), "d1": ("u", r.DAY)})
        self.assertEqual(r.due(self.db, catalog(), 1000 + 1200)[0], "o1")
        self.assertEqual(r.due(self.db, catalog(), 1000 + 2 * r.DAY)[:2], ["o1", "g1"])  # then never played, by rank: sport before the rest
        self.assertEqual(r.later("1000", 0), r.DAY)

    def test_an_entry_is_corrected_from_the_database_and_never_takes_another_channels_id(self):
        self.assertEqual(r.labels(catalog(), CTX, {"https://l/dead": 0}), {"s1": {"n": "Sky News", "l": "https://l/sky", "row": "live/news"}, "u1": {"l": "https://l/um"}, "f1": {"id": "FightTV.us"}})

    def test_repairs_change_or_move_a_channel_and_remove_none(self):
        c = catalog()
        self.assertEqual(r.apply(c, {"s1": {"row": "live/news", "n": "Sky News"}, "u1": {"u": "u3", "a": ["u1"]}, "gone": {"u": "x"}}), 2)
        rows = {f'{x["cat"]}/{x["row"]}': [(i["n"], i["u"], i.get("a")) for i in x["items"]] for x in c["rows"]}
        self.assertEqual((rows["live/news"], rows["live/pt"][0], sum(map(len, rows.values()))), ([("Sky News", "s1", None)], ("Um", "u3", ["u1"]), 7))

    def test_the_health_file_hides_what_failed_twice_and_nothing_after_one_failure(self):
        for u, results in {"u1": ["", "HTTP404"], "d1": ["", "HTTP404", "HTTP404"], "g1": [""], "f1": [""]}.items():
            for status in results:
                r.record(self.db, u, status, 1000)
        s = r.health(self.db, catalog(), {"f1": {"r": "00", "status": "CODEC"}}, 1001)["s"]
        self.assertEqual([s.get(r.cs.url_key(u)) for u in ("u1", "d1", "g1", "f1", "o1")], ["UNSTABLE", "HTTP404", "PLAYS", "CODEC", None])

    def deliver(self, seen, fail=False):
        """A delivery with git and the tests left out: what is written in the working copy."""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for f in (r.CATALOG, r.REGISTRY):
                (root / f).parent.mkdir(parents=True, exist_ok=True)
                (root / f).write_text(json.dumps(catalog()))
            (root / "tools").mkdir()
            (root / "repair").mkdir()
            for u, h in seen.items():
                self.db.execute("insert into streams(url, r, at) values(?,?,?)", (u, h, 10 ** 9))
            with patch.object(r, "ROOT", root), patch.object(r, "HOME", root), patch.object(r, "MANIFEST", root / "tools/repairs.json"), patch.object(r, "take_in"), patch.object(r, "below", catalog), patch.object(r, "log"), \
                    patch.object(r, "look_for", return_value={}), patch.object(r.h, "git", return_value="abc"), patch.object(r.h, "push"), patch.object(r, "tests", side_effect=RuntimeError("red") if fail else None):
                try:
                    r.deliver(self.db, copy.deepcopy(CTX), 10 ** 9)
                except RuntimeError:
                    self.assertTrue(fail)
                return json.loads((root / r.CATALOG).read_text()), (root / "tools/repairs.json").is_file()

    def test_a_delivery_writes_the_repairs_and_a_red_test_takes_them_back(self):
        new, manifest = self.deliver({"u1": "00", "u3": "1"})
        self.assertEqual((next(i["u"] for _, i in r.channels(new) if i["n"] == "Um"), manifest), ("u3", True))
        self.assertEqual([tuple(e) for e in self.db.execute("select channel, what from events")], [("Um", "mended")])
        self.db.executescript("delete from streams; delete from kv")
        self.assertEqual(self.deliver({"u1": "00", "u3": "1"}, fail=True), (catalog(), False))

    def test_a_conflict_in_the_files_made_again_does_not_stop_the_merge(self):
        files, asked = (r.CATALOG, r.REGISTRY, r.HEALTH), []
        with patch.object(r.h, "run", return_value=Mock(returncode=1)), patch.object(r, "log"), \
                patch.object(r.h, "git", side_effect=lambda *a, **k: asked.append(a) or ("\n".join(files) if a[0] == "diff" else "")):
            self.assertTrue(r.take_in())
        self.assertIn(("checkout", "--theirs", "--", *files), asked)

    def test_half_the_catalog_down_is_this_line_not_the_channels(self):
        self.assertEqual(self.deliver({u: "00" for u in ("o1", "s1", "d1")}, fail=True), (catalog(), False))


if __name__ == "__main__":
    unittest.main()
