import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import check_streams as cs  # noqa: E402

MPD = b"""<MPD type="static"><Period><AdaptationSet mimeType="video/mp4">
<SegmentTemplate initialization="init.mp4" media="seg_$Number$.m4s" startNumber="1" duration="2" timescale="1"/>
<Representation id="v" height="720"/></AdaptationSet></Period></MPD>"""
FFMPEG_LOG = """Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'x.mp4':
  Stream #0:0[0x1](und): Video: h264 (Main) (avc1 / 0x31637661), yuv420p, 1280x720, 25 fps
Stream mapping:
  Stream #0:0 -> #0:0 (h264 (native) -> wrapped_avframe (native))
frame=   50 fps=0.0 q=-0.0 Lsize=N/A time=00:00:02.00 bitrate=N/A speed= 20x
video:21KiB audio:0KiB subtitle:0KiB other streams:0KiB global headers:0KiB muxing overhead: unknown
"""


class LevelTest(unittest.TestCase):
    def test_ladder(self):
        self.assertEqual("L2", cs.level("HTTP403"))  # it answered, nothing more
        self.assertEqual("L2", cs.level("WEBPAGE"))  # an HTTP 200 page is not a stream
        self.assertEqual("L0", cs.level("DNS"))
        self.assertEqual("L3", cs.level("SEGMENT404"))  # manifest read, segments gone
        self.assertEqual("L4", cs.level("OK"))
        self.assertEqual("L5", cs.level("OK", {"status": "DECODES", "frames": 50}))  # DASH, one segment: never L6
        self.assertEqual("L5", cs.level("OK", {"status": "UNSTABLE"}))
        self.assertEqual("L6", cs.level("OK", {"status": "PLAYS"}))
        self.assertEqual("L4", cs.level("OK", {"status": "TIMEOUT"}))


class DashDecodeTest(unittest.TestCase):
    """DASH without FFmpeg's dash demuxer: initialization + one media segment, decoded as one file."""

    def routes(self, media=(200, b"\x00\x00\x00\x18moof" + b"\x00" * 100)):
        table = {"m.mpd": (200, MPD), "init.mp4": (200, b"\x00\x00\x00\x18ftypiso6" + b"\x00" * 50), "seg_1.m4s": media}

        def fetch(url, limit=262144):
            code, body = next(v for k, v in table.items() if url.endswith(k))
            return code, url, "", body
        return patch.object(cs.ps, "fetch", side_effect=fetch)

    def test_decoded_segment_is_level_5_with_its_codec(self):
        seen = {}

        def run(cmd, **kw):
            seen["bytes"] = Path(cmd[cmd.index("-i") + 1]).read_bytes()
            return subprocess.CompletedProcess(cmd, 0, "", FFMPEG_LOG)
        with self.routes():
            r = cs.dash_decode("https://cdn.example.com/live/m.mpd", run=run)
        self.assertEqual(("DECODES", 50), (r["status"], r["frames"]))
        self.assertIn("h264 Main 1280x720", r["codecs"])
        self.assertTrue(seen["bytes"].startswith(b"\x00\x00\x00\x18ftyp") and b"moof" in seen["bytes"])  # init then media
        self.assertEqual("L5", cs.level("OK", r))

    def test_missing_media_segment_is_a_failure_not_a_pass(self):
        with self.routes(media=(404, b"")):
            r = cs.dash_decode("https://cdn.example.com/live/m.mpd", run=lambda *a, **k: self.fail("decoded"))
        self.assertEqual("SEGMENT404", r["status"])

    def test_private_address_never_reaches_ffmpeg(self):
        with patch.object(cs.ps, "ALLOW_PRIVATE", False):
            r = cs.deep_once("http://192.168.0.42:8080/live.m3u8", run=lambda *a, **k: self.fail("ffmpeg started"))
        self.assertEqual("PRIVATE", r["status"])


if __name__ == "__main__":
    unittest.main()
