import gzip
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_streams as cs
import guide

NOW = 1_797_964_000  # 2026-12-22 18:26 UTC
PLUTO = "5f8ed0f17564a300082b676a"


def xmltv(*channels):
    """channels: (id, names, [(start, stop, title)])"""
    out = ["<tv>"]
    for i, names, _ in channels:
        out.append(f'<channel id="{i}">' + "".join(f"<display-name>{n}</display-name>" for n in names) + "</channel>")
    for i, _, progs in channels:
        out += [f'<programme channel="{i}" start="{a}" stop="{b}"><title>{t}</title><desc>About\t{t}</desc></programme>' for a, b, t in progs]
    return guide.read(io.BytesIO("".join(out + ["</tv>"]).encode()), NOW)


HOUR = [("20261222180000 +0000", "20261222190000 +0000")]


class GuideTest(unittest.TestCase):
    def setUp(self):
        self.guides = {n: ({}, {}) for n in guide.GUIDES}

    def lines(self, *items):
        return guide.build({"rows": [{"cat": "live", "row": "pt", "items": list(items)}]}, self.guides)[0]

    def test_a_platform_channel_is_named_by_the_id_in_its_address(self):
        self.guides["pluto"] = xmltv((PLUTO, ["Other name"], [(*HOUR[0], "Film")]))
        c = {"n": "Cine", "u": f"https://jmp2.uk/plu-{PLUTO}.m3u8"}
        got = self.lines(c)
        self.assertEqual(got[0], f"C\tk:{cs.url_key(c['u'])}\tCine")
        self.assertEqual(got[1].split("\t")[2:5], ["1797962400000", "1797966000000", "Film"])

    def test_a_country_channel_is_found_by_its_id_then_by_a_name_no_other_has(self):
        self.guides["pt-0"] = xmltv(("RTP.2.HD.pt", ["RTP 2 HD"], [(*HOUR[0], "Jornal 2")]), ("A.pt", ["Canal A"], [(*HOUR[0], "A")]),
                                    ("B1.pt", ["Canal B"], [(*HOUR[0], "B1")]), ("B2.pt", ["Canal B HD"], [(*HOUR[0], "B2")]))
        self.assertIn("Jornal 2", self.lines({"n": "x", "u": "https://a/1", "id": "RTP2.pt@SD", "c": "pt"})[1])
        self.assertIn("\tA\t", self.lines({"n": "canal a", "u": "https://a/2", "id": "", "c": "pt"})[1])
        self.assertEqual(self.lines({"n": "Canal B (720p)", "u": "https://a/3", "c": "pt"}), [])  # two channels share that name
        self.assertEqual(self.lines({"n": "Canal A", "u": "https://a/4", "c": "es"}), [])  # another country's namesake

    def test_rakuten_answers_in_json(self):
        page = {"data": [{"id": "red-bull-tv-eu-new", "live_programs": [{"title": "Cliff Diving", "starts_at": "2026-12-22T18:00:00.000+00:00", "ends_at": "2026-12-22T19:00:00.000+00:00"},
                                                                        {"title": None, "starts_at": "2026-12-22T19:00:00.000+00:00", "ends_at": "2026-12-22T20:00:00.000+00:00"}]}]}
        self.guides["rakuten"] = guide.rakuten([page])
        got = self.lines({"n": "Red Bull TV", "u": "https://www.rakuten.tv/pt/live_channels/red-bull-tv-eu-new#ENG", "id": "RedBullTV.at"})
        self.assertEqual(got, ["C\tRedBullTV.at\tRed Bull TV", "P\tRedBullTV.at\t1797962400000\t1797966000000\tCliff Diving\t\t"])

    def test_only_the_next_hours_without_summary(self):
        self.guides["pt-0"] = xmltv(("A.pt", ["Canal A"], [("20261222010000 +0000", "20261222020000 +0000", "past"), ("20261222190000 +0100", "20261222200000 +0100", "now"),
                                                           ("20261225010000 +0000", "20261225020000 +0000", "far")]))
        got = self.lines({"n": "Canal A", "u": "https://a/1", "id": "A.pt", "c": "pt"})
        self.assertEqual([g.split("\t")[4] for g in got[1:]], ["now"])
        self.assertEqual(got[1].split("\t")[6], "")  # the summaries are their authors' texts: not published


if __name__ == "__main__":
    unittest.main()
