import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import clean_lists

LIST = """#EXTM3U
#EXTINF:-1 tvg-id="A.pt" group-title="Portugal · Favoris",Canal A
https://a/1.m3u8
#EXTINF:-1,Canal A again
https://a/1.m3u8
#EXTINF:-1,Canal B
https://a/down.m3u8
#EXTINF:-1,Canal C
https://a/unknown.m3u8
#EXTINF:-1,DAZN 3 Portugal
https://a/dazn.m3u8
#EXTINF:-1,DAZN Combat
https://a/combat.m3u8
#EXTINF:-1 http-user-agent="Mozilla/5.0",Canal D
#EXTVLCOPT:http-referrer=https://x/
https://a/headers.m3u8
#EXTINF:-1,Canal F
#EXTVLCOPT:http-referrer=https://x/
https://a/refused.m3u8
#EXTINF:-1,Canal E
https://www.youtube.com/watch?v=abcdefgh
"""


class CleanListsTest(unittest.TestCase):
    def test_only_what_was_seen_playing_stays_once_and_unchanged(self):
        ok = {f"https://a/{n}.m3u8": "PLAYS" for n in ("1", "dazn", "combat", "headers")} | {"https://a/down.m3u8": "HTTP404", "https://a/refused.m3u8": "HTTP403"}
        text, left = clean_lists.clean(LIST, ok)
        self.assertEqual(text, '#EXTM3U\n#EXTINF:-1 tvg-id="A.pt" group-title="Portugal · Favoris",Canal A\nhttps://a/1.m3u8\n#EXTINF:-1,DAZN Combat\nhttps://a/combat.m3u8\n#EXTINF:-1,Canal D\nhttps://a/headers.m3u8\n')
        self.assertEqual({k: len(v) for k, v in left.items()}, {"twice": 1, "HTTP404": 1, "never seen playing": 1, "pay channel": 1, "wants headers": 1, "YouTube page": 1})

    def test_of_the_world_list_only_what_was_watched(self):
        text, left = clean_lists.clean(LIST, {"https://a/1.m3u8": "PLAYS", "https://a/combat.m3u8": "PLAYS"}, only={"https://a/combat.m3u8"})
        self.assertEqual((text, left), ("#EXTM3U\n#EXTINF:-1,DAZN Combat\nhttps://a/combat.m3u8\n", {}))

    def test_an_entry_named_like_one_catalog_channel_of_the_country_takes_its_id(self):
        catalog = {"rows": [{"items": [{"n": "Canal A", "id": "CanalA.pt", "c": "pt"}, {"n": "Canal B", "id": "B1.pt", "c": "pt"}, {"n": "Canal B", "id": "B2.pt", "c": "pt"},
                                       {"n": "Canal C", "id": "CanalC.br", "c": "br"}]}]}
        known = clean_lists.names(catalog, "pt")
        self.assertEqual(clean_lists.named("#EXTINF:-1 group-title=\"X\",Canal A HD", known), '#EXTINF:-1 tvg-id="CanalA.pt" group-title="X",Canal A HD')
        self.assertEqual(clean_lists.named('#EXTINF:-1 tvg-id="old",Canal A', known), '#EXTINF:-1 tvg-id="CanalA.pt",Canal A')
        for line in ("#EXTINF:-1,Canal B", "#EXTINF:-1,Canal C", "#EXTINF:-1,Canal Z"):  # two of that name, another country, unknown
            self.assertEqual(clean_lists.named(line, known), line)


if __name__ == "__main__":
    unittest.main()
