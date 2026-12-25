import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import probe_streams as ps  # noqa: E402
import provenance as pv  # noqa: E402

STREAM = "https://cdn.provider.example/acct42/live.m3u8?token=abc"
PAGES = {
    "https://channel.example/": '<a href="/en-direct">Direct</a><a href="https://other.example/live">x</a><script src="/app.js"></script>',
    "https://channel.example/en-direct": '<iframe src="https://player.example/embed/7"></iframe>',
    "https://player.example/embed/7": '{"src":"https:\\/\\/cdn.provider.example\\/acct42\\/live.m3u8?token=zzz"}',
    "https://channel.example/app.js": "nothing here",
}


def fetch(url, limit=0):
    return (200, url, "text/html", PAGES[url].encode()) if url in PAGES else (404, url, "", b"")


class SearchTest(unittest.TestCase):
    def test_the_stream_is_found_in_the_player_the_live_page_embeds(self):
        # two clicks away, escaped as JSON, with another token: same address
        self.assertEqual({STREAM: ("https://player.example/embed/7", "stream")}, pv.search("https://channel.example/", [STREAM], fetch))

    def test_the_host_alone_is_a_weaker_proof_and_a_silent_site_none(self):
        other = "https://cdn.provider.example/acct99/live.m3u8"
        self.assertEqual({other: ("https://player.example/embed/7", "host")}, pv.search("https://channel.example/", [other], fetch))
        self.assertEqual({}, pv.search("https://channel.example/", ["https://elsewhere.example/x.m3u8"], fetch))

    def test_other_sites_linked_by_the_channel_are_not_its_pages(self):
        seen = []
        pv.search("https://channel.example/", [STREAM], lambda u, n=0: (seen.append(u), fetch(u))[1])
        self.assertNotIn("https://other.example/live", seen)


class RightsTest(unittest.TestCase):
    def test_no_proof_speaks_for_a_pay_channel_or_a_film_channel(self):
        c = {"name": "Some Channel", "url": STREAM, "group": "General"}
        self.assertTrue(pv.allowed(c))
        for name in ("SPORT TV1", "beIN Sports 1 France", "Canal+ Sport", "Eurosport 1", "DAZN 2", "TF1", "M6", "SIC", "Sky Sports F1", "RMC Sport 1", "ESPN 2"):
            self.assertFalse(pv.allowed({**c, "name": name}), name)
        self.assertFalse(pv.allowed({**c, "group": "Movies"}))

    def test_shipped_proofs_are_complete_and_never_for_a_relay(self):
        proofs = json.loads(pv.FILE.read_text("utf-8"))
        self.assertGreater(len(proofs), 100)
        for k, v in proofs.items():
            self.assertIn(v["how"], ("stream", "host", "browser", "manual"), k)
            self.assertTrue(v["page"].startswith("http") and v["date"], k)
            self.assertTrue(v["how"] != "manual" or v["why"], k)
            self.assertFalse(ps.RELAYS.search(k.split("/")[0]), k)
            self.assertFalse(ps.PROTECTED.match(v["name"]), k)


if __name__ == "__main__":
    unittest.main()
