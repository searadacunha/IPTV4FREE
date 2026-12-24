"""On some servers one address gives every channel and a number says which: DW must not be El Rey, nor fall back on a children's channel."""
import json
import sys
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sources  # noqa: E402
import harvest

OTTERA = "https://stream.ads.ottera.tv/playlist.m3u8?network_id={}&avod=1&coppa=0&custom_4=lg_channels_pt"
NEWID = "https://ads.its-newid.net/api/manifest.m3u8?tp=lg_channels&channel_name={}&channel_id={}&mpf=1"
XUMO = "https://d1bl6tskrpq9ze.cloudfront.net/hls/master.m3u8?ads.xumo_channelId={}&ads.csid=x"


class Address(unittest.TestCase):
    def test_delivery_recognises_the_channel_parameter(self):
        base = harvest.Base({"rows": [{"items": [{"n": "one", "u": OTTERA.format(1)}]}]})
        self.assertIn(sources.address(OTTERA.format(1)), base.known)
        self.assertNotIn(sources.address(OTTERA.format(2)), base.known)

    def test_the_number_says_which_channel(self):
        self.assertNotEqual(sources.address(OTTERA.format(16658)), sources.address(OTTERA.format(13165)))
        self.assertNotEqual(sources.address(NEWID.format("a", "newid_001")), sources.address(NEWID.format("b", "newid_002")))
        self.assertNotEqual(sources.address(XUMO.format(1)), sources.address(XUMO.format(2)))
        self.assertEqual(sources.address(OTTERA.format(16658)), sources.address(OTTERA.format(16658).replace("lg_channels_pt", "lg_channels_fr") + "&player_height=720"))

    def test_other_parameters_say_nothing(self):
        self.assertEqual(sources.address("https://live.example/a/index.m3u8?token=1&ads.app_name=x"), "live.example/a/index.m3u8")
        self.assertEqual(sources.address("https://live.example/a/index.m3u8"), sources.provenance.key("https://live.example/a/index.m3u8"))

    @patch.object(sources, "shared_names", return_value=set())  # language detection must not download national schedules
    def test_a_line_up_keeps_its_channels_apart(self, _names):
        lg = sources.LINEUPS[0]
        ctx = {"id_of": {sources.address(OTTERA.format(999)): "ElRey.us@SD"}, "id_named": {}, "id_index": {}, "langs_of": {}, "ids": set()}
        ids = []
        for name, number in (("DW", 16658), ("ducktv", 13165), ("CANAL GOAT", 17183), ("El Rey", 999)):
            c = {"name": name, "url": OTTERA.format(number), "group": "General"}
            lg.select(c, ctx)
            ids.append(c["id"])
        self.assertEqual(len(set(ids)), 4)
        self.assertEqual(ids[3], "ElRey.us@SD")


class Apart(unittest.TestCase):
    def test_a_fallback_is_not_another_channel(self):
        items = [{"n": "DW English", "id": "DW.de@English", "u": "https://dw/en.m3u8", "a": ["https://dw/es.m3u8", "https://dw/en2.m3u8"]}, {"n": "DW Español", "id": "DW.de@Espanol", "u": "https://dw/es.m3u8?x=1"},
                 {"n": "DW", "id": "dwpt.fast", "u": OTTERA.format(16658), "a": [OTTERA.format(13165)]}, {"n": "ducktv", "id": "ducktv.sk", "u": OTTERA.format(13165)}, {"n": "RTP 1", "id": "RTP1.pt", "u": "https://rtp/1.m3u8", "a": ["https://rtp/1.m3u8?b"]}]
        self.assertEqual(sources.ps.keep_apart(items, sources.address), 2)
        self.assertEqual([i.get("a") for i in items], [["https://dw/en2.m3u8"], None, None, None, ["https://rtp/1.m3u8?b"]])

    def test_the_catalog_keeps_its_channels_apart(self):
        catalog = json.loads((sources.ps.ROOT / "hub/src/main/assets/catalog.json").read_text("utf-8"))
        self.assertEqual(sources.ps.keep_apart([i for r in catalog["rows"] for i in r["items"]], sources.address), 0)


class Family(unittest.TestCase):
    def test_a_fans_channel_is_refused_whatever_the_list(self):
        c = {"name": "Toonami Aftermath", "id": "x.tdt", "url": "http://api.toonamiaftermath.com:3000/est/playlist.m3u8", "group": "Kids"}
        self.assertFalse(sources.TDTChannels().authorised(c))
        self.assertFalse(sources.Harvested().authorised({"name": "NickOnline", "id": "NickOnline.br@HD", "url": "https://x1colegal.com/hls/0/stream.m3u8", "site": "https://x1colegal.com/", "group": "Kids"}))
        self.assertTrue(sources.TDTChannels().authorised({**c, "url": "https://live.example.es/kids/playlist.m3u8"}))

    def test_no_adult_channel(self):
        db = [{"name": "Miami TV Gold", "is_nsfw": True}, {"name": "Extreme", "is_nsfw": True}, {"name": "Red Light TV", "alt_names": ["Red Light"], "is_nsfw": True}, {"name": "Red Light", "is_nsfw": False}]
        self.assertEqual(sources.adult_names(db), {"miamigold"})  # one word, or a name somebody else has too, says nothing

    def test_a_grown_ups_cartoon_is_not_for_children(self):
        row = lambda name, lang="eng", cats=("Animation",): sources.ps.row_of({"name": name, "lang": lang, "cats": list(cats), "id": "x.us"})  # noqa: E731
        self.assertEqual(row("South Park: Colecao Cartman", "por"), ("series", "por"))
        self.assertEqual(row("South Park En Francais", "fra", ("Kids",)), ("series", "fra"))
        self.assertEqual(row("Pluto TV Adult Animation"), ("series", "int"))
        self.assertEqual(row("Peppa Pig"), ("live", "kids_int"))
        self.assertEqual(row("Stingray Pop Adult", cats=("Music",)), ("live", "int"))

    def test_the_catalog_is_fit_for_the_family(self):
        catalog = json.loads((sources.ps.ROOT / "hub/src/main/assets/catalog.json").read_text("utf-8"))
        kids = [i["n"] for r in catalog["rows"] if r["row"].startswith("kids") for i in r["items"]]
        self.assertEqual([n for n in kids if sources.ps.GROWN_UP.search(n)], [])
        self.assertEqual([i["n"] for r in catalog["rows"] for i in r["items"] if i["n"].lower().startswith("miami tv")], [])


if __name__ == "__main__":
    unittest.main()
