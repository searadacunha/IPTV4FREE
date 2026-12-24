"""Regression fixtures made by FFmpeg (tools/tests/fixtures, 250 KB): played or decoded, never trusted on their name."""
import functools
import http.server
import re
import shutil
import sys
import threading
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import check_streams as cs  # noqa: E402
import probe_streams as ps  # noqa: E402

FIX = HERE / "fixtures"


def video_nal_units(ts):
    """(nal_unit_type, first payload byte) of the H.264 video stream of an MPEG-TS file, from its PES payloads."""
    es, video = {}, set()
    for i in range(0, len(ts) - 187, 188):
        p = ts[i:i + 188]
        if p[0] != 0x47 or not (p[3] >> 4) & 1:
            continue
        pid = (p[1] & 0x1F) << 8 | p[2]
        off = 4 + (1 + p[4] if (p[3] >> 4) & 2 else 0)
        payload = p[off:]
        if p[1] & 0x40 and payload[:3] == b"\0\0\1":
            if payload[3] & 0xF0 == 0xE0:  # PES stream id of a video stream
                video.add(pid)
            payload = payload[9 + payload[8]:]
        es.setdefault(pid, bytearray()).extend(payload)
    data = b"".join(bytes(es[pid]) for pid in video)
    return [(m.group(1)[0] & 0x1F, m.group(1)[1]) for m in re.finditer(b"\x00\x00\x01(..)", data, re.S)]


class NoIdrFixtureTest(unittest.TestCase):
    """Like M6 or TMC on 2026-12-14: keyframes are I slices with a recovery point SEI, no IDR at all. Media3 shows
    nothing on such a stream without FLAG_ALLOW_NON_IDR_KEYFRAMES (Playback.kt)."""

    def test_keyframes_without_any_idr(self):
        nals = video_nal_units((FIX / "h264_no_idr_open_gop.ts").read_bytes())
        types = [t for t, _ in nals]
        self.assertNotIn(5, types)  # no IDR slice
        self.assertIn(1, types)  # coded slices (non-IDR)
        self.assertIn(7, types)  # SPS, so a player can start
        self.assertIn((6, 6), nals)  # SEI whose first message is a recovery point


class DashFixtureTest(unittest.TestCase):
    """A real (static) DASH stream from a local server: the probe needs a media segment, the decoder decodes it."""

    @classmethod
    def setUpClass(cls):
        cls.sandbox = tempfile.TemporaryDirectory()
        site = Path(cls.sandbox.name)
        shutil.copytree(FIX / "dash", site / "dash")
        shutil.copyfile(FIX / "h264_no_idr_open_gop.ts", site / "sample.ts")
        (site / "live.m3u8").write_text("#EXTM3U\n#EXT-X-TARGETDURATION:5\n#EXTINF:5,\nsample.ts\n")
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(site))
        handler.log_message = lambda *a: None
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.root = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.url = cls.root + "/dash/manifest.mpd"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.sandbox.cleanup()

    def test_parallel_hls_and_dash_use_real_local_segments(self):
        hls = self.root + "/live.m3u8"
        with patch.object(ps, "ALLOW_PRIVATE", True):
            results = ps.probe_all([hls, self.url], workers=2, per_host=2, second=False)
        self.assertEqual(["OK", "OK"], [results[url]["status"] for url in (hls, self.url)])
        self.assertTrue(results[hls]["detail"].startswith("HLS "))
        self.assertEqual(results[self.url]["detail"], "DASH segments")

    def test_probe_fetches_a_media_segment(self):
        with patch.object(ps, "ALLOW_PRIVATE", True):  # the lab's local test server
            r = ps.probe(self.url)
        self.assertEqual(("OK", "DASH segments"), (r["status"], r["detail"]))
        with patch.object(ps, "ALLOW_PRIVATE", False):
            self.assertEqual("UNREACHABLE", ps.probe(self.url)["status"])  # never the computer itself by default

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg not installed")
    def test_decoded_without_the_dash_demuxer(self):
        with patch.object(ps, "ALLOW_PRIVATE", True):
            r = cs.dash_decode(self.url)
        self.assertEqual("DECODES", r["status"], r)
        self.assertGreater(r["frames"], 10)
        self.assertTrue(any(c.startswith("h264") for c in r["codecs"]), r["codecs"])
        self.assertEqual("L5", cs.level("OK", r))


if __name__ == "__main__":
    unittest.main()
