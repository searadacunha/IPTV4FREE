"""On some servers one address gives every channel and a number says which: DW must not be El Rey, nor fall back on a children's channel."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sources  # noqa: E402

OTTERA = "https://stream.ads.ottera.tv/playlist.m3u8?network_id={}&avod=1&coppa=0&custom_4=lg_channels_pt"
NEWID = "https://ads.its-newid.net/api/manifest.m3u8?tp=lg_channels&channel_name={}&channel_id={}&mpf=1"
XUMO = "https://d1bl6tskrpq9ze.cloudfront.net/hls/master.m3u8?ads.xumo_channelId={}&ads.csid=x"


class Address(unittest.TestCase):
    def test_the_number_says_which_channel(self):
        self.assertNotEqual(sources.address(OTTERA.format(16658)), sources.address(OTTERA.format(13165)))
        self.assertNotEqual(sources.address(NEWID.format("a", "newid_001")), sources.address(NEWID.format("b", "newid_002")))
        self.assertNotEqual(sources.address(XUMO.format(1)), sources.address(XUMO.format(2)))
        self.assertEqual(sources.address(OTTERA.format(16658)), sources.address(OTTERA.format(16658).replace("lg_channels_pt", "lg_channels_fr") + "&player_height=720"))

    def test_other_parameters_say_nothing(self):
        self.assertEqual(sources.address("https://live.example/a/index.m3u8?token=1&ads.app_name=x"), "live.example/a/index.m3u8")
        self.assertEqual(sources.address("https://live.example/a/index.m3u8"), sources.provenance.key("https://live.example/a/index.m3u8"))

    def test_a_line_up_keeps_its_channels_apart(self):
        lg = sources.LINEUPS[0]
        ctx = {"id_of": {sources.address(OTTERA.format(999)): "ElRey.us@SD"}, "id_named": {}, "id_index": {}, "langs_of": {}, "ids": set()}
        ids = []
        for name, number in (("DW", 16658), ("ducktv", 13165), ("CANAL GOAT", 17183), ("El Rey", 999)):
            c = {"name": name, "url": OTTERA.format(number), "group": "General"}
            lg.select(c, ctx)
            ids.append(c["id"])
        self.assertEqual(len(set(ids)), 4)
        self.assertEqual(ids[3], "ElRey.us@SD")


if __name__ == "__main__":
    unittest.main()
