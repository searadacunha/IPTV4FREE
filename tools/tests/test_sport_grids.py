import unittest

from tools import sport_grids as sg

ALIASES = {"internazionale": ["inter"], "al nassr": ["nassr"]}


def match(a, b, kick=1000.0):
    return {"kind": "match", "start": kick, "sides": [sg.phrases([a], ALIASES), sg.phrases([b], ALIASES)]}


class MatchingTest(unittest.TestCase):
    # titles of the Portuguese guide (epgshare01 PT1, 2026-12-20)
    def test_both_teams_as_the_portuguese_guide_writes_them(self):
        self.assertTrue(sg.shows(match("Famalicao", "FC Porto"), "Liga Portugal Betclic - Famalicão x FC Porto (Direto)"))
        self.assertTrue(sg.shows(match("Man United", "Arsenal"), "Premier League 26/27 - Arsenal x Man. United (Direto)"))
        self.assertTrue(sg.shows(match("Internazionale", "Lazio"), "Supercoppa Italiana - Inter Milão x Lazio (Direto)"))
        self.assertTrue(sg.shows(match("Al Nassr", "Al Kholood"), "Saudi Super Cup - Al Nassr x Al Kholood - Meias-finais"))

    def test_one_team_is_not_the_match(self):
        self.assertFalse(sg.shows(match("Famalicao", "FC Porto"), "Liga Portugal Betclic - Rio Ave x FC Porto"))
        self.assertFalse(sg.shows(match("Real Madrid", "Arsenal"), "Premier League 26/27 - Arsenal x Man. United"))  # "real" alone names nobody

    def test_a_ufc_card(self):
        self.assertTrue(sg.shows({"kind": "card", "start": 0}, "UFC Fight Night: Rodriguez vs. Garcia (Direto)"))
        self.assertFalse(sg.shows({"kind": "card", "start": 0}, "Boxe: Fury vs. Usyk"))

    def test_on_air_fifteen_minutes_after_kick_off_not_the_replay(self):
        e = match("A", "B", kick=10_000)
        self.assertTrue(sg.on_air(e, 10_000 - 700, 10_000 + 7000))
        self.assertFalse(sg.on_air(e, 10_000 + 20_000, 10_000 + 27_000))

    def test_channel_names_without_spaces_nor_quality(self):
        self.assertEqual(sg.compact("Sport TV 1"), sg.compact("SPORT TV1 HD"))
        self.assertEqual("rtp1", sg.compact("RTP1 HD"))

    def test_a_citys_copy_is_the_channel(self):
        import collections
        rows = sg.merged(collections.Counter({("br", "São Paulo/SP  Espn 4", "a"): 3, ("br", "ESPN 4 HD", "b"): 3, ("br", "ESPN 4", "c"): 2, ("br", "ESPN", "d"): 2}))
        self.assertEqual([(("br", "ESPN 4", "c"), 3), (("br", "ESPN", "d"), 2)], rows)

    def test_espn_events(self):
        payload = {"events": [{"id": "1", "date": "2026-12-27T16:00Z", "name": "Al Wasl at Al Nassr", "league": {"slug": "afc.champions"},
                               "competitions": [{"competitors": [{"team": {"id": "817", "displayName": "Al Nassr"}},
                                                                 {"team": {"id": "9", "displayName": "Al Wasl"}}]}]},
                              {"id": "2", "date": "2026-12-27T18:00Z", "competitions": [{"competitors": [
                                  {"team": {"id": "5", "displayName": "Al Hilal"}}, {"team": {"id": "6", "displayName": "Al Ahli"}}]}]}]}
        ev = sg.events_of(payload, "soccer/ksa.1", ALIASES, only={"817"})
        self.assertEqual(["1"], [e["id"] for e in ev])
        self.assertEqual("soccer/afc.champions", ev[0]["feed"])
        self.assertIn(" nassr ", ev[0]["sides"][0])


if __name__ == "__main__":
    unittest.main()
