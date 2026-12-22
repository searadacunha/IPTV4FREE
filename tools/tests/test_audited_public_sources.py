import datetime
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sources  # noqa: E402
import provenance  # noqa: E402


class AuditedPublicTests(unittest.TestCase):
    def setUp(self):
        self.adapter = sources.AuditedPublic()
        self.adapter.proofs = {}
        self.entries = {c["id"]: c for c in self.adapter.entries(False)}

    def test_registered_source_and_candidates(self):
        self.assertIn("AuditedPublic", [a.name for a in sources.PUBLIC])
        self.assertEqual(len(self.entries), 7)
        for c in self.entries.values():
            self.assertTrue(c["upstream"].startswith("https://github.com/"))
            self.assertFalse(c["headers"] or c["drm"])

    def test_public_broadcaster_domain_and_sport_classification(self):
        _, candidates = self.adapter.discover({})
        accepted = {c["id"] for c in candidates if c["authorised"]}
        self.assertEqual(accepted, {"CanalGov.br", "CanalEducacao.br", "TDMSports.mo", "TVRISport.id"})
        tdm = next(c for c in candidates if c["id"] == "TDMSports.mo")
        self.assertEqual(tdm["group"], "Sports")
        self.assertEqual(tdm["lang"], "zho")

    def test_external_cdn_needs_fresh_exact_channel_proof(self):
        c = self.entries["ARTV.pt"]
        k = provenance.key(c["url"])
        self.assertFalse(self.adapter.authorised(c))
        today = datetime.date.today()
        proof = {"id": c["id"], "date": today.isoformat(), "how": "host"}
        self.adapter.proofs[k] = proof
        self.assertFalse(self.adapter.authorised(c))
        proof["how"] = "stream"
        self.assertTrue(self.adapter.authorised(c))
        proof["id"] = "Other.pt"
        self.assertFalse(self.adapter.authorised(c))
        proof["id"] = c["id"]
        proof["date"] = (today - datetime.timedelta(days=31)).isoformat()
        self.assertFalse(self.adapter.authorised(c))

    def test_no_tokens_drm_headers_pay_channels_or_relays(self):
        c = self.entries["CanalGov.br"]
        for edits in (
                {"name": "SPORT TV 1"}, {"name": "DAZN 2"}, {"drm": True}, {"headers": True},
                {"url": c["url"] + "?token=abc"}, {"url": c["url"] + "#fragment"},
                {"url": "https://foo:secret@canalgov-stream.ebc.com.br/index.m3u8"},
                {"url": "https://127.0.0.1/index.m3u8", "site": "https://127.0.0.1/live"},
                {"url": "https://netplus.ch/index.m3u8", "site": "https://netplus.ch/live"},
        ):
            with self.subTest(edits=edits):
                self.assertFalse(self.adapter.authorised({**c, **edits}))


if __name__ == "__main__":
    unittest.main()
