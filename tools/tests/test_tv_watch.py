import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tv_watch as t  # noqa: E402

SAVER = "  mWakefulness=Dreaming\n [R] time=1 message=<Report Power Status> 40:90:01\nplaying 0\n[V] volume is 20 in range [0..100]\n"
PLAYED = {"ttff_ms": 900, "stalls": 0, "shots": 5, "same": 0, "black": 0, "played_s": 20, "audio_buffers": 900}


class Tv:
    """A TV that answers the commands the job sends, and a person who may come after a number of them."""

    def __init__(self, answers, comes_after=99, cut=False):
        self.answers, self.comes_after, self.cut, self.volume, self.said, self.streams, self.why, self.ours = answers, comes_after, cut, 20, [], [], None, False

    def shell(self, tv, command, timeout=12):
        self.said.append(command)
        if self.why and self.cut:
            return None
        for v in re.findall(r"--set (\d+)", command):
            if "= 'is 0' ]" not in command or self.volume == 0:
                self.volume = int(v)
        if "cat " in command:
            return "\n".join(json.dumps({"url": u, "name": n, **self.answers.get(u, PLAYED)}) for u, n in self.streams)
        return SAVER.replace("volume is 20", f"volume is {self.volume}")

    def adb(self, *cmd, **k):
        self.said.append(" ".join(map(str, cmd)))
        if cmd[0] == "push":
            self.streams = [tuple(l.split("\t")) for l in Path(cmd[1]).read_text().splitlines()]
        return ""

    def here(self):
        self.comes_after -= 1
        if self.comes_after < 0:
            self.why = self.why or "a key of the remote"
        return self.why

    def close(self):
        pass


class TvWatchTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for name, value in {"STATE": Path(d.name), "HOME": Path(d.name), "APK": Path(d.name, "probe.apk"), "log": lambda m: None}.items():
            p = patch.object(t, name, value)
            p.start()
            self.addCleanup(p.stop)
        t.APK.write_text("apk")
        self.db = t.database(":memory:")
        self.addCleanup(self.db.close)

    def session(self, tv, channels):
        class Quick:
            now = 1000.0
            def time(self): Quick.now += 3; return Quick.now  # noqa: E704, E702
            def sleep(self, s): pass  # noqa: E704
            strftime = staticmethod(lambda f: "x")
        with patch.object(t, "shell", tv.shell), patch.object(t.m, "adb", tv.adb), patch.object(t, "Human", lambda _: tv), patch.object(t, "catalog", lambda: channels), \
                patch.object(t.subprocess, "Popen"), patch.object(t, "time", Quick()):
            return t.session(self.db, "tv", 20)

    def test_the_tv_is_free_after_five_minutes_without_a_hole(self):
        f = t.Free()
        self.assertEqual([f.look(None, 0), f.look(None, 299), f.look(None, 300)], [False, False, True])
        self.assertEqual([f.look("used", 310), f.look(None, 320), f.look(None, 619), f.look(None, 620)], [False, False, False, True])
        self.assertIsNone(t.taken(SAVER))
        for other in (SAVER.replace("Dreaming", "Awake"), SAVER.replace("Dreaming", "Asleep"), SAVER.replace("90:01", "90:00"), SAVER.replace("playing 0", "playing 1"), "", None):
            self.assertTrue(t.taken(other))

    def test_a_session_plays_what_is_due_and_leaves_the_tv_as_it_was(self):
        tv = Tv({"https://b/": {**PLAYED, "stalls": 2}, "https://c/": {"ttff_ms": -1, "failed": True, "error": "CODEC"}})
        self.assertEqual(self.session(tv, [(f"https://{x}/", x, "live/pt") for x in "abc"]), 3)
        self.assertEqual({r["name"]: (r["status"], r["r"]) for r in self.db.execute("select * from streams")}, {"a": ("PLAYS", "1"), "b": ("UNSTABLE", "u"), "c": ("CODEC", "0")})
        self.assertEqual((tv.volume, t.get(self.db, "volume")), (20, None))
        self.assertTrue(any("Somnambulator" in c for c in tv.said) and tv.said[-1].startswith("uninstall"))
        self.assertLess(next(i for i, c in enumerate(tv.said) if "--set 0" in c), next(i for i, c in enumerate(tv.said) if "am start" in c))  # silent before anything shows

    def test_somebody_comes_and_gets_the_tv_back_with_its_sound(self):
        tv = Tv({}, comes_after=4)
        self.session(tv, [(f"https://{x}/", str(x), "live/pt") for x in range(200)])
        self.assertEqual(tv.volume, 20)
        self.assertFalse(any("Somnambulator" in c or "KEYCODE_HOME" in c for c in tv.said))
        close = next(c for c in tv.said if "--set 20" in c)
        self.assertIn("am force-stop", close)  # one command for both

    def test_a_sound_that_could_not_be_given_back_is_given_back_later_unless_somebody_set_it(self):
        tv = Tv({}, comes_after=4, cut=True)
        self.session(tv, [("https://a/", "a", "live/pt")])
        self.assertEqual((tv.volume, t.get(self.db, "volume")), (0, 20))
        tv.cut = False
        with patch.object(t, "shell", tv.shell):
            self.assertTrue(t.give_back(self.db, "tv", now=False))
            self.assertEqual((tv.volume, t.get(self.db, "volume")), (20, None))
            t.put(self.db, "volume", 20)
            tv.volume = 7
            t.give_back(self.db, "tv", now=False)
        self.assertEqual((tv.volume, t.get(self.db, "volume")), (7, None))

    def test_what_is_asked_and_what_failed_come_first_then_portugal(self):
        now = 10 ** 9
        t.record(self.db, {"https://f/": {"name": "f", "status": "CODEC"}, "https://ok/": {"name": "ok", "status": "PLAYS"}}, "alone", now - 2 * t.DAY)
        channels = [("https://int/", "int", "live/int"), ("https://ok/", "ok", "live/pt"), ("https://fr/", "fr", "live/fra"), ("https://f/", "f", "live/int"), ("https://pt/", "pt", "live/pt"), ("https://www.youtube.com/x", "y", "live/pt")]
        self.assertEqual([n for _, n in t.due(self.db, now, channels, [("https://int/", "int")])], ["int", "f", "pt", "fr"])
        self.assertEqual(t.later("100", 0), 3 * t.DAY)

    def test_what_the_probe_measured_is_judged(self):
        self.assertEqual(t.verdict(PLAYED), "PLAYS")
        self.assertEqual(t.verdict({**PLAYED, "black": 5}), "BLACK")
        self.assertEqual(t.verdict({**PLAYED, "audio_buffers": 0}), "NO_SOUND")
        self.assertEqual([t.verdict(PLAYED, True), t.verdict({**PLAYED, "zap": True}, True)], ["OLD_PROBE", "ZAPS"])

    def test_a_tv_that_is_off_is_waited_for(self):
        with patch.object(t.subprocess, "run", side_effect=t.subprocess.TimeoutExpired("adb", 15)):
            self.assertIsNone(t.connect("tv"))
            self.assertIsNone(t.shell("tv", t.LOOK))
        self.assertTrue(t.taken(None))

    def test_what_the_tv_logs_say(self):
        self.assertEqual(t.front("I/wm_set_resumed_activity(  719): [0,com.spocky.projengmenu/.ui.home.MainActivity,positionChildAt]"), "com.spocky.projengmenu")
        self.assertEqual(t.complaint("I/S4F ( 1): SIC: source 1/2 sic.example failed: FORBIDDEN HTTP 403"), ("sic.example", "FORBIDDEN HTTP 403"))
        self.assertIsNone(t.complaint("I/S4F ( 1): SIC: source 1 plays (sic.example)"))


if __name__ == "__main__":
    unittest.main()
