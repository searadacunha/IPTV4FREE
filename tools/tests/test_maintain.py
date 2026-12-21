import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import maintain  # noqa: E402
import sources  # noqa: E402


def folder(root, name, pt=20, sport=20, available=10, at=0, source="a"):
    """A catalog folder with that many channels per row and that many priority channels with a source."""
    d = Path(root) / name
    d.mkdir(parents=True)
    row = lambda cat, r, n: {"cat": cat, "row": r, "items": [{"n": f"{r}{i}", "id": f"{r}{i}", "u": f"https://{source}.example/{r}{i}"} for i in range(n)]}
    (d / "catalog.json").write_text(json.dumps({"rows": [row("live", "pt", pt), row("sport", "int", sport)]}))
    (d / "registry.json").write_text(json.dumps({"channels": [{"id": f"c{i}", "priority": "P0", "status": "AVAILABLE" if i < available else "NO_SOURCE"} for i in range(12)]}))
    if at:
        os.utime(d / "catalog.json", (at, at))
    return d


class MaintainTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        names = {"CATALOG": self.root / "catalog", "CURRENT": self.root / "catalog/current", "BACKUPS": self.root / "catalog/backups", "LAB": self.root / "lab"}
        for k, v in names.items():
            p = patch.object(maintain, k, v)
            p.start()
            self.addCleanup(p.stop)
        (self.root / "lab/assets").mkdir(parents=True)

    def test_a_refresh_that_lost_too_much_is_refused(self):
        old = folder(self.root, "old")
        self.assertEqual([], maintain.regressions(old, folder(self.root, "fine", pt=18, sport=25)))
        self.assertIn("40 -> 20 channels", maintain.regressions(old, folder(self.root, "half", pt=10, sport=10)))
        self.assertIn("row live/pt: 20 -> 9", maintain.regressions(old, folder(self.root, "row", pt=9, sport=40)))  # the total grew: one row collapsed
        self.assertIn("5 priority channels", maintain.regressions(old, folder(self.root, "priority", available=5))[0])
        (self.root / "empty").mkdir()
        self.assertIn("no channel", maintain.regressions(old, self.root / "empty"))
        self.assertEqual([], maintain.regressions(self.root / "nothing yet", old))

    def test_promote_backs_up_and_restore_brings_the_catalog_before_back(self):
        now = time.time()
        maintain.promote(folder(self.root, "catalog/new1", pt=20, at=now - 300))
        maintain.promote(folder(self.root, "catalog/new2", pt=21, at=now - 200))
        self.assertEqual(21, len(maintain.rows(maintain.CURRENT)["live/pt"]))
        self.assertEqual(maintain.rows(maintain.CURRENT), maintain.rows(self.root / "lab/assets"))  # the next lab build ships it
        maintain.restore()
        self.assertEqual(20, len(maintain.rows(maintain.CURRENT)["live/pt"]))
        maintain.promote(folder(self.root, "catalog/new3", pt=22, at=now - 100))
        maintain.restore(bad=True)  # what the maintenance does when channels play worse: the bad catalog is no backup
        self.assertNotIn(22, [len(maintain.rows(d)["live/pt"]) for d in maintain.BACKUPS.iterdir()])
        self.assertEqual(22, len(maintain.rows(maintain.CATALOG / "refused")["live/pt"]))
        self.assertRaises(RuntimeError, maintain.restore, "20200101-000000")

    def test_same_channels_and_sources_make_no_new_backup(self):
        maintain.promote(folder(self.root, "catalog/new1", at=time.time() - 300))
        maintain.promote(folder(self.root, "catalog/new2", at=time.time() - 200))
        self.assertEqual([], list(maintain.BACKUPS.iterdir()))
        maintain.promote(folder(self.root, "catalog/new3", at=time.time() - 100, source="b"))  # same channels, other sources
        self.assertEqual(1, len(list(maintain.BACKUPS.iterdir())))

    def test_priority_channels_playing_worse_undo_the_refresh(self):
        self.assertTrue(maintain.worse((90, 100), (75, 100)))
        self.assertFalse(maintain.worse((90, 100), (84, 100)))  # an ordinary evening
        self.assertFalse(maintain.worse((0, 0), (10, 100)))  # no run before
        self.assertEqual((1, 2), maintain.playing({"entries": [{"prio": True, "status": "PLAYS"}, {"prio": True, "status": "HTTP404"},
                                                               {"prio": True, "status": "LOCAL"}, {"prio": False, "status": "PLAYS"}]}))

    def test_nothing_is_published_without_the_switch(self):
        with patch.object(maintain, "PUBLISH", False), patch.object(maintain, "run", side_effect=AssertionError("ran a command")):
            self.assertIn("skipped", maintain.publish())

    def test_a_lock_left_by_a_dead_process_is_taken_over(self):
        lock = self.root / "lock"
        self.assertTrue(maintain.take_lock(lock))
        self.assertFalse(maintain.take_lock(lock))  # this very process holds it
        (lock / "pid").write_text("999999999")
        self.assertTrue(maintain.take_lock(lock))

    def test_install_only_on_an_idle_tv(self):
        idle = {"power": "mWakefulness=Dreaming", "media": "", "focus": "mCurrentFocus=Window{1 u0 com.neilturner.aerialviews/x}",
                "cec": "<Report Power Status> 40:90:00 ... <Report Power Status> 40:90:01"}
        self.assertTrue(maintain.tv_idle(idle))
        self.assertFalse(maintain.tv_idle({**idle, "cec": "<Report Power Status> 40:90:01 <Report Power Status> 40:90:00"}))  # the HDMI device is on
        self.assertFalse(maintain.tv_idle({**idle, "power": "mWakefulness=Awake"}))
        self.assertFalse(maintain.tv_idle({**idle, "power": ""}))  # TV not reachable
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
