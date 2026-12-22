import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sources
import probe_streams as ps
import check_streams as cs


def entry(cid, name, url, group="General", extra=""):
    return f'#EXTINF:-1 tvg-id="{cid}" group-title="{group}",{name}\n{extra}{url}\n'


class ExpansionTests(unittest.TestCase):
    def setUp(self):
        self.adapter = sources.Doubo()
        self.adapter.proofs = {}
        self.adapter.parts = ("languages/por.m3u", "categories/sports.m3u", "countries/mo.m3u")
        self.ctx = {"channel_meta": {
            name: {"name": display, "website": "https://public.example/live", "categories": ["sports"] if name == "Sport.pt" else []}
            for name, display in [("Public.pt", "Public"), ("Sport.pt", "Public Sport"), ("Paid.pt", "SPORT TV 1"),
                                  ("Geo.br", "Public Geo"), ("CDN.pt", "Public CDN"), ("DRM.pt", "Public DRM")]}}
        self.url = "https://public.example/live.m3u8"

    def test_select_deduplicate_and_fail_closed(self):
        playlist = entry("Public.pt", "Public", self.url)
        playlist += entry("Paid.pt", "Renamed", self.url)
        playlist += entry("Geo.br", "Geo [Geo-blocked]", self.url)
        playlist += entry("Public.pt", "Public", self.url + "?token=secret")
        playlist += entry("CDN.pt", "Public CDN", "https://cdn.example/live.m3u8")
        playlist += entry("DRM.pt", "Public DRM", self.url, extra="#KODIPROP:inputstream.adaptive.license_type=widevine\n")
        playlist += entry("Public.pt", "Public", self.url.replace("https", "http"))
        playlist += entry("Unknown.pt", "Unknown", self.url)
        sport = entry("Sport.pt", "Public Sport", "https://public.example/sport.m3u8", "Sports")
        def fetch(_name, url, _refresh):
            if "countries/mo" in url:
                raise RuntimeError("optional list absent")
            return playlist if "languages/por" in url else sport + entry("Public.pt", "Public", self.url)
        with patch.object(sources, "fetch_list", fetch):
            raw, selected = self.adapter.discover(self.ctx)
        self.assertEqual(len(raw), 9)
        self.assertEqual({c["id"] for c in selected if c["authorised"]}, {"Public.pt", "Sport.pt"})
        self.assertEqual({c["id"] for c in selected if not c["authorised"]}, {"CDN.pt"})
        self.assertIn("Doubo", [a.name for a in sources.PUBLIC])

    def test_new_url_requires_recent_two_minute_home_playback(self):
        valid = {"played": {"status": "PLAYS", "seconds": 119, "at": 1000, "vantage": "home-pt"}}
        self.assertTrue(ps.supplemental_verified(valid, now=1001))
        for edits in ({"status": "OK"}, {"seconds": 20}, {"at": -1000000}, {"vantage": "github-actions"}, {"seconds": None}):
            self.assertFalse(ps.supplemental_verified({"played": {**valid["played"], **edits}}, now=1001))
        self.assertFalse(ps.supplemental_verified({}, now=1001))
        h = cs.update_history({}, {self.url: {"status": "PLAYS", "ttff": 2, "media": 120}}, 1000, "home-pt")
        self.assertTrue(ps.supplemental_verified(h[self.url], now=1001))

    def test_unranked_preview_includes_only_eligible_new_fast_probed_urls(self):
        c = {"source": "Doubo", "id": "Public.pt", "name": "Public", "url": self.url, "authorised": True,
             "probe": {"status": "OK"}, "lang": "por", "cats": ["Sports"]}
        extra = [{**c, "url": f"https://public.example/{i}.m3u8"} for i in range(5)]
        rejected = [{**c, "url": self.url + "-x", "authorised": False},
                    {**c, "url": self.url + "-y", "probe": {"status": "HTTP403"}}]
        result = ps.supplemental_preview([c, *extra, *rejected, c], {self.url})
        self.assertTrue(result["preview_only"])
        self.assertEqual(len(result["rows"][0]["items"]), 5)

    def test_sport_overlaps_country_and_delta_keeps_fallback_group(self):
        def e(cid, url, row, kind="catalog"):
            return {"id": cid, "url": url, "row": row, "list": kind, "name": cid, "prio": True}
        old = [e("Sport.pt", "a", "sport/por"), e("Old.pt", "b", "live/pt")]
        new = [*old, e("Sport.pt", "c", "sport/por", "alternate"),
               e("Sport.fr", "d", "sport/fra"), e("Other.us", "e", "live/int")]
        self.assertTrue(cs.matches_priority(new[0], "sport"))
        self.assertTrue(cs.matches_priority(new[3], "sport"))
        self.assertFalse(cs.matches_priority(new[1], "sport"))
        self.assertEqual({x["url"] for x in cs.expanded_priority(new, old)}, {"a", "c", "d"})


if __name__ == "__main__":
    unittest.main()
