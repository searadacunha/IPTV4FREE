import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import registry  # noqa: E402

STATUSES = {"AVAILABLE", "SUBSCRIPTION_REQUIRED", "PROVIDER_INTEGRATION_UNAVAILABLE", "SOURCE_NOT_AUTHORIZED", "DRM_UNSUPPORTED", "GEO_RESTRICTED",
            "NO_SOURCE"}


class RegistryTest(unittest.TestCase):
    def test_self_check(self):
        registry.self_check()  # variants per country, closed channels out, a source never crosses countries

    def test_shipped_registry_is_consistent(self):
        entries = json.loads((ROOT / "hub/src/main/assets/registry.json").read_text())["channels"]
        self.assertEqual(len({e["id"] for e in entries}), len(entries))
        self.assertFalse(any(e["id"].split("@")[0] == "DAZN6.uk" and "PT" in e["countries"] for e in entries))
        for e in entries:
            self.assertIn(e["status"], STATUSES)
            self.assertEqual(e["status"] == "AVAILABLE", bool(e["sources"]), e["id"])  # listed is not accessible
            self.assertEqual(bool(e["sources"]), not e["access"], e["id"])
            self.assertRegex(e["country"], r"^[A-Z]{2}$")
            self.assertNotEqual(e["country"], "UK")  # ISO 3166: GB
            self.assertNotIn(None, e.values(), e["id"])  # Android's optString() would read a JSON null as "null"
        sport_tv = [e for e in entries if e.get("provider") == "sporttv"]
        self.assertEqual([e["name"] for e in sport_tv], [f"SPORT TV{i}" for i in range(1, 8)] + ["SPORT TV+"])
        self.assertTrue(all(e["page"].startswith("https://sporttv.pt/live/canal/") and e["app"] == "sporttv" for e in sport_tv))


if __name__ == "__main__":
    unittest.main()
