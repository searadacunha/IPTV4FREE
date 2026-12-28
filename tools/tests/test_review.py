"""Every channel is searched once per step, none is lost or counted twice, and a neighbour is never the channel."""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import lineup as lu  # noqa: E402
import review as rv  # noqa: E402


class Kept(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.real, lu.STATE = lu.STATE, Path(self.dir.name)
        rows = [("Nova TV", "NovaTV.ba", lu.NONE), ("Nova TV", "NovaTV.rs", lu.NONE), ("DAZN 1", "DAZN1.pt", lu.PAY), ("RIEN", "", lu.UNKNOWN), ("RTP 2", "RTP2.pt", lu.FREE), ("PPV 1", "", "")]
        lu.save("t", "matches-4.1.json", [{"name": n, "group": "EU | X", "copies": 1, "state": s, "reason": "", "id": i} for n, i, s in rows])

    def tearDown(self):
        lu.STATE = self.real
        self.dir.cleanup()

    def test_a_row_per_channel_left_and_never_twice(self):
        self.assertEqual((rv.start("t"), rv.start("t")), (4, 4))  # two channels of one name are two; what is free or no channel is not there

    def test_a_search_is_done_once_and_a_passing_failure_comes_back(self):
        rv.start("t")
        db = rv.database("t")
        self.assertEqual(len(rv.due(db, "site")), 4)
        rv.filed(db, 1, "site", "nothing")
        rv.filed(db, 2, "site", "error", failed=True)
        self.assertEqual([c["n"] for c in rv.due(db, "site")], [3, 4])
        self.assertAlmostEqual(db.execute("select next from searches where n=2").fetchone()[0], time.time() + rv.HOUR, delta=5)
        db.execute("update searches set next=1 where n=2")
        self.assertEqual([c["n"] for c in rv.due(db, "site")], [2, 3, 4])
        for hours in (6, 24, 24):
            rv.filed(db, 2, "site", "error", failed=True)
            self.assertAlmostEqual(db.execute("select next from searches where n=2").fetchone()[0], time.time() + hours * rv.HOUR, delta=5)
        rv.filed(db, 2, "site", "error", failed=True)
        self.assertEqual(db.execute("select next from searches where n=2").fetchone()[0], 0)  # five times is enough

    def test_pay_brands_are_searched_like_the_others_and_first(self):
        rv.start("t")
        self.assertEqual(rv.due(rv.database("t"), "browser", order=rv.FIRST)[0]["name"], "DAZN 1")


class Telling(unittest.TestCase):
    def test_a_marathon_of_episodes_is_not_the_channel(self):
        for title, names in (("A SPOR CANLI YAYIN", ("A SPOR",)), ("Telefe en vivo", ("TELEFE",)), ("RedeTV", ("REDE TV", "RedeTV")), ("Echorouk News TV Live | البث المباشر", ("ECHOROUK NEWS",))):
            self.assertTrue(rv.antenna(title, names), title)
        for title in ("LIVE 24/7! Sofia the First Full Episodes", "LIVE! Bad Egg Co | ALL EPISODES", "Spécial Noël, épisodes Bugs Bunny", "Pop culture moments of the year"):
            self.assertFalse(rv.antenna(title, ("DISNEY JR",)), title)

    def test_brands(self):
        self.assertEqual([rv.brand(n) for n in ("DAZN 1", "NICKELODEON HD", "RTP 1")], ["dazn", "nickelodeon", ""])

    def test_kinds_in_their_languages_and_nothing_for_adults(self):
        kind = lambda g: next((k for k, w in rv.GENRES if w.search(g)), "General")  # noqa: E731
        self.assertEqual([kind(g) for g in ("Bambini", "Sport & Outdoor", "Notícias", "Películas", "Crime & Mystère", "Dokus & Wissen", "Musique", "Divertissement")],
                         ["Kids", "Sports", "News", "Movies", "Series", "Documentary", "Music", "General"])
        self.assertTrue(all(rv.GROWN.search(n) for n in ("Pluto TV Eros", "Pluto TV Notti di Passione", "Sinnliche Fantasien")))
        self.assertFalse(any(rv.GROWN.search(n) for n in ("Eroski TV", "Sussex TV", "Passion Pasta")))


if __name__ == "__main__":
    unittest.main()
