import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import maintain  # noqa: E402
import sources  # noqa: E402


class MaintainTest(unittest.TestCase):
    def test_catalog_guard_keeps_the_old_one_after_a_collapse(self):
        self.assertTrue(maintain.keep_catalog(600, 1000))
        self.assertFalse(maintain.keep_catalog(590, 1000))  # a network failure is not a catalog
        self.assertTrue(maintain.keep_catalog(5, 0))

    def test_install_only_on_an_idle_tv(self):
        idle = {"power": "mWakefulness=Dreaming", "media": "", "focus": "mCurrentFocus=Window{1 u0 com.neilturner.aerialviews/x}",
                "cec": "<Report Power Status> 40:90:00 ... <Report Power Status> 40:90:01"}
        self.assertTrue(maintain.tv_idle(idle))
        self.assertFalse(maintain.tv_idle({**idle, "cec": "<Report Power Status> 40:90:01 <Report Power Status> 40:90:00"}))  # the HDMI device is on
        self.assertFalse(maintain.tv_idle({**idle, "power": "mWakefulness=Awake"}))
        self.assertFalse(maintain.tv_idle({**idle, "media": "state=PlaybackState {state=3, position=1"}))
        self.assertFalse(maintain.tv_idle({**idle, "focus": "mCurrentFocus=Window{2 u0 com.local.streaming4free/.MainActivity}"}))


class SourcesTest(unittest.TestCase):
    def test_self_check(self):
        sources.self_check()  # kids/sport FAST in every language, relays refused, conditional and keep-old downloads

    def test_lab_lists_never_enter_the_public_catalog(self):
        self.assertFalse(sources.LabLists("/nonexistent").authorised({"name": "x", "url": "https://x.example/a.m3u8"}))
        self.assertTrue(all(a.public for a in sources.PUBLIC))


if __name__ == "__main__":
    unittest.main()
