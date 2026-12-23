import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import refresh_catalog as rc


def cand(name, url, tvg_id, lang="por", cats=("General",), ok=True):
    return {"name": name, "url": url, "id": tvg_id, "lang": lang, "cats": list(cats), "authorised": ok, "drm": False, "logo": "", "source": "M3UPT", "group": "TV"}


CATALOG = {"rows": [{"cat": "live", "row": "pt", "items": [
    {"n": "A", "u": "https://a/1", "id": "A.pt", "a": ["https://a/2"], "l": "logo", "s": "M3UPT"}, {"n": "B", "u": "https://b/1", "id": "B.pt"},
    {"n": "C", "u": "https://c/1", "id": "C.pt"}, {"n": "D", "u": "https://d/1", "id": "D.pt"}]}]}
DEAD = {"status": "HTTP404", "r": "1100"}


class RefreshTest(unittest.TestCase):
    def run_it(self, history, cands=(), answers=None, plays=None):
        self.asked, self.played = [], []
        new, changed = rc.refresh(copy.deepcopy(CATALOG), list(cands), history, lambda u: self.asked.extend(u) or {x: {"status": (answers or {}).get(x, "OK")} for x in u},
                                  lambda u: self.played.extend(u) or {x: {"status": (plays or {}).get(x, "PLAYS")} for x in u}, 1_800_000_000)
        return {i["n"]: [i["u"], *i.get("a", [])] for r in new["rows"] for i in r["items"]}, changed

    def test_only_an_address_gone_twice_leaves_and_its_fallback_takes_over(self):
        got, changed = self.run_it({"https://a/1": DEAD, "https://b/1": {"status": "HTTP404", "r": "110"}, "https://c/1": {"status": "HTTP403", "r": "000"}, "https://d/1": DEAD})
        self.assertEqual(got, {"A": ["https://a/2"], "B": ["https://b/1"], "C": ["https://c/1"]})  # a refusal abroad says nothing
        self.assertEqual((changed["moved"], changed["dropped"]), (["A"], ["D"]))

    def test_the_lists_new_address_joins_once_it_answers_and_is_authorised(self):
        got, _ = self.run_it({"https://d/1": DEAD, "https://b/1": DEAD}, [cand("D", "https://d/new", "D.pt@HD"), cand("B", "https://b/new", "B.pt"), cand("B", "https://relay/b", "B.pt", ok=False),
                                                                        cand("C", "https://c/new", "C.pt")], {"https://b/new": "HTTP500"})
        self.assertEqual(got["D"], ["https://d/new"])
        self.assertNotIn("B", got)
        self.assertEqual(got["C"], ["https://c/1"])  # nothing wrong with C: not touched
        self.assertNotIn("https://relay/b", self.asked)

    def test_a_newcomer_enters_only_after_it_played_and_only_near_home_or_sport(self):
        cands = [cand("New", "https://n/1", "New.pt"), cand("Mute", "https://m/1", "Mute.pt"), cand("Far", "https://f/1", "Far.th", "eng"), cand("Goal", "https://g/1", "Goal.us", "eng", ["Sports"]),
                 cand("Old", "https://o/1", "Old.pt")]
        got, changed = self.run_it({"https://o/1": {"status": "NO_SOUND", "r": "0"}}, cands, plays={"https://m/1": "NO_SOUND"})
        self.assertEqual(self.played, ["https://n/1", "https://m/1", "https://g/1"])
        self.assertEqual(changed["added"], ["New", "Goal"])
        self.assertIn("Goal", got)

    def test_addresses_that_depend_on_the_country_are_never_judged_abroad(self):
        self.assertFalse(rc.gone("https://www.tf1.fr/lci/direct", {"https://www.tf1.fr/lci/direct": DEAD}))
        self.assertTrue(rc.gone("https://a/1", {"https://a/1": DEAD}))
        self.assertFalse(rc.gone("https://a/1", {"https://a/1": {"status": "EMPTY", "r": "0000"}}))  # never worked abroad: RTP Memoria, 2026-12-22


if __name__ == "__main__":
    unittest.main()
