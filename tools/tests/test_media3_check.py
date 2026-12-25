import unittest

from tools import media3_check as m

AWAKE, SAVER = "  mWakefulness=Awake\n", "  mWakefulness=Dreaming\n"
STANDBY = "[R] time=1 message=<Report Power Status> 40:90:00\n[R] time=2 message=<Report Power Status> 40:90:01\n"
CONSOLE = "[R] time=1 message=<Report Power Status> 40:90:01\n[R] time=2 message=<Report Power Status> 40:90:00\n"


class TvTest(unittest.TestCase):
    """The TV belongs to whoever watches it: the check only starts on the screen saver, with no HDMI device on."""

    def test_only_the_screen_saver_is_free(self):
        self.assertIsNone(m.busy(SAVER, STANDBY))
        self.assertIsNone(m.busy(SAVER, ""))
        self.assertIn("awake", m.busy(AWAKE, STANDBY))
        self.assertIn("asleep", m.busy("  mWakefulness=Asleep\n", STANDBY))  # nobody turned it on: neither does the check
        self.assertIn("HDMI", m.busy(SAVER, CONSOLE))

    def test_status(self):
        played = {"ttff_ms": 900, "stalls": 0, "shots": 12, "same": 0}
        self.assertEqual("PLAYS", m.status(played))
        self.assertEqual("UNSTABLE", m.status({**played, "stalls": 2}))
        self.assertEqual("SLATE", m.status({**played, "same": 11}))  # STZ TV, 2026-12-21: the picture never moved
        self.assertEqual("CODEC", m.status({"ttff_ms": -1, "failed": True, "error": "CODEC"}))
        self.assertEqual("TIMEOUT", m.status({"ttff_ms": -1}))


if __name__ == "__main__":
    unittest.main()
