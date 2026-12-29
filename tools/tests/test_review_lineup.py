"""Public snapshots and optional, private reference data stay separate."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import review_lineup as review  # noqa: E402

lu, cs = review.lu, review.cs


class TestReview(unittest.TestCase):
    def test_public_data_complete_and_offline(self):
        with patch("socket.getaddrinfo", side_effect=AssertionError("network")):
            data = review.review()
        source = json.loads((review.ASSETS / "catalog.json").read_text(encoding="utf-8"))
        self.assertEqual(len(data["catalog"]), sum(len(r["items"]) for r in source["rows"]))
        self.assertEqual(sum(data["summary"]["evidence"].values()), len(data["catalog"]))
        self.assertNotIn("://", json.dumps(data))
        self.assertNotIn("reference", data)

    def test_duplicate_titles_do_not_select_another_feed(self):
        items = [dict(n="News", id="News.fr@French", u="fr", a=["fr2"]),
                 dict(n="News", id="News.fr@English", u="en"), dict(n="DAZN Combat", id="D.uk", u="combat")]
        m = dict(name="News", id="News.fr", catalog="News", state=lu.FREE)
        sport = dict(name="DAZN Combat", id="D.uk", catalog="DAZN Combat", state=lu.FREE)
        self.assertEqual(list(lu.check_urls(items, [m])), [])
        self.assertEqual(list(lu.check_urls(items, [dict(m, catalog_id="News.fr@French"), sport])), ["combat", "fr", "fr2"])
        self.assertEqual(list(lu.check_urls(items, [dict(m, catalog_id="obsolete")])), [])

    def test_quality_fallback_and_missing_data(self):
        catalog = {"rows": [{"cat": "sport", "row": "pt", "items": [
            {"n": "X", "u": "one", "a": ["other"]}, {"n": "Y", "u": "unknown"}, {"n": "Z", "u": "partial"}]}]}
        status = {"one": "HTTP404", "other": "PLAYS", "partial": "DECODES"}
        r = review.review_catalog(catalog, {"s": {cs.url_key(k): v for k, v in status.items()}})
        self.assertEqual({i["name"]: i["evidence"] for i in r}, {"X": "PLAYS", "Y": "MISSING", "Z": "DECODES"})

    def test_brands_first_in_all_territories(self):
        for name in ("SPORT.TV+", "DAZN 1", "beIN Sports XTRA", "FR - beIN SPORTS 3", "SPORT TV1"):
            self.assertLess(lu.rank({"name": name}), lu.rank({"country": "pt"}), name)
        self.assertFalse(cs.priority_brand("AS3 Sport TV"))
        self.assertFalse(cs.priority_brand("Eurosport TV"))

    def test_private_data_never_echoed_or_promoted(self):
        catalog = [dict(id="Test.pt@HD", name="Test", country="PT", evidence="PLAYS")]
        rows = [dict(name="personal", id="Test.pt", state=lu.PAY, country="pt", logo="private"),
                dict(name="beIN Sports", id="personal", state=lu.NONE),
                dict(name="personal", id="Test.pt@Brazil", state=lu.VERSION),
                dict(name="personal", id="", state=lu.UNKNOWN),
                dict(name="personal", id="Test.pt", state=lu.NONE, country="fr"),
                dict(name="personal", id="", state="")]
        result = review.review_matches(rows, catalog)
        self.assertEqual([r["row"] for r in result], [2, 1, 3, 4, 5, 6])
        self.assertEqual([r["match"] for r in result], ["ABSENT", "ID_MATCH", "OTHER_FEED", "NO_ID", "OTHER_FEED", "SLOT"])
        self.assertEqual(result[1]["original"], lu.PAY)
        self.assertNotRegex(json.dumps(result), "personal|private|beIN")
        self.assertEqual(review.review_matches(rows[:1], catalog * 2)[0]["match"], "AMBIGUOUS")

    def test_international_canal11_is_a_distinct_version(self):
        cat = [dict(id="Canal11.pt", name="Canal 11 Internacional", country="PT", evidence="PLAYS")]
        m = dict(id="Canal11.pt", name="Canal 11", state=lu.FREE)
        self.assertEqual(review.review_matches([m], cat)[0]["match"], "OTHER_FEED")

    def test_both_report_formats_preserve_the_input_count(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            data = [dict(name="private", id="", group="private", state=lu.UNKNOWN, copies=1)] * 5559
            lu.write_report(folder / "report.csv", data)
            (folder / "matches.json").write_text(json.dumps(data))
            for path in folder.iterdir():
                result = review.review_matches(review.read_matches(path), [])
                self.assertEqual(len(result), 5559)
                self.assertEqual(len({r["row"] for r in result}), 5559)
                self.assertNotIn("private", json.dumps(result))

    def test_reject_unrecognised_format(self):
        with self.assertRaises(ValueError):
            review.review_matches([{"id": "", "state": "unknown", "name": "X"}], [])

    def test_official_account_ids_unique_and_provenance_recorded(self):
        channels = json.loads((review.ASSETS / "youtube.json").read_text(encoding="utf-8"))["channels"]
        self.assertEqual(len({c["c"] for c in channels}), len(channels))
        for c in channels:
            self.assertRegex(c["c"], r"^UC[\w-]{22}$")
            if c.get("checked") == "2026-12-24":
                self.assertTrue(c["proof"] == "verified badge" or c["proof"].startswith("https://"))
                self.assertEqual(c["g"], "sport")
        self.assertTrue({"SPORT TV", "DAZN Portugal", "beIN SPORTS USA", "LiveModeTV"} <= {c["n"] for c in channels})
