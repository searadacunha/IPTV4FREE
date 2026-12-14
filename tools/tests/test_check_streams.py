import unittest
from unittest.mock import patch

from tools import check_streams as cs

TS = (b"\x47" + b"\x00" * 187) * 3
LIVE = "#EXTM3U\n#EXT-X-MEDIA-SEQUENCE:7\n#EXTINF:6,\nsegment.ts\n"
MASTER = ('#EXTM3U\n#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud",NAME="pt",DEFAULT=YES,URI="audio.m3u8"\n'
          '#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=640x360,CODECS="avc1.4d401e,mp4a.40.2",AUDIO="aud"\nlow.m3u8\n'
          '#EXT-X-STREAM-INF:BANDWIDTH=5000000,RESOLUTION=1920x1080,AUDIO="aud"\nhd.m3u8\n'
          '#EXT-X-STREAM-INF:BANDWIDTH=12000000,RESOLUTION=3840x2160,AUDIO="aud"\nuhd.m3u8\n')
STREAMS = ["Input #0, hls, from 'x':",
           "  Stream #0:0[0x100]: Video: h264 (High) ([27][0][0][0] / 0x001B), yuv420p, 1920x1080 [SAR 1:1 DAR 16:9], 25 fps, 25 tbr",
           "  Stream #0:1[0x101](por): Audio: aac (LC) ([15][0][0][0] / 0x000F), 48000 Hz, stereo, fltp",
           "Stream mapping:", "  Stream #0:0 -> #0:0 (h264 (native) -> wrapped_avframe (native))",
           "  Stream #0:1 -> #0:1 (aac (native) -> pcm_s16le (native))"]


def fetch_from(routes):
    def fetch(url, limit=262144):
        for suffix, (code, body) in routes.items():
            if url.endswith(suffix):
                return code, url, "application/vnd.apple.mpegurl", body.encode()
        return 404, url, "", b""
    return patch.object(cs.ps, "fetch", side_effect=fetch)


class FakeFfmpeg:
    """Popen stand-in: the progress blocks FFmpeg would print, then its log."""
    def __init__(self, seconds, stderr, frames_per_s=25, rc=0):
        self.stdout = iter([l for t in range(1, seconds + 1) for l in
                            (f"frame={t * frames_per_s}\n", f"out_time_us={t * 1_000_000}\n", "progress=continue\n")])
        self.stderr = iter(l + "\n" for l in stderr)
        self.rc = rc

    def wait(self):
        return self.rc

    def kill(self):
        pass


class StallsTest(unittest.TestCase):
    def test_live_stream_published_in_real_time_never_stalls(self):
        self.assertEqual((0, 0.0), cs.stalls([(t / 2, 18 + t / 2) for t in range(0, 120)]))

    def test_server_slower_than_the_stream_stalls(self):
        count, seconds = cs.stalls([(t / 2, 6 + 0.4 * t / 2) for t in range(0, 120)])
        self.assertGreater(count, 0)
        self.assertGreater(seconds, 5)

    def test_nothing_before_the_start_buffer_is_a_stall(self):
        self.assertEqual((0, 0.0), cs.stalls([(t / 2, 0.0) for t in range(20)]))


class CauseTest(unittest.TestCase):
    def test_network_failures_get_their_class(self):
        self.assertEqual("DNS", cs.cause("UNREACHABLE", "gaierror"))
        self.assertEqual("TLS", cs.cause("UNREACHABLE", "SSLCertVerificationError"))
        self.assertEqual("REFUSED", cs.cause("UNREACHABLE", "ConnectionRefusedError"))
        self.assertEqual("TIMEOUT", cs.cause("UNREACHABLE", "TimeoutError"))
        self.assertEqual("HTTP404", cs.cause("HTTP404", "404"))

    def test_ffmpeg_log_names_the_failure(self):
        self.assertEqual("HTTP403", cs.ffmpeg_failure(["[https @ 0x1] HTTP error 403 Forbidden"]))
        self.assertEqual("DNS", cs.ffmpeg_failure(["Failed to resolve hostname x.example: nodename nor servname provided"]))
        self.assertEqual("NO_PICTURE", cs.ffmpeg_failure(["something else"]))


class DeepTest(unittest.TestCase):
    def test_variant_is_the_best_up_to_1080p_with_its_audio_rendition(self):
        with fetch_from({"/master.m3u8": (200, MASTER)}):
            self.assertEqual(("http://x/hd.m3u8", "http://x/audio.m3u8", True), cs.variant("http://x/master.m3u8"))

    def test_ffmpeg_is_told_to_accept_any_segment_extension_on_hls_only(self):
        calls = []
        def run(cmd, **k):
            calls.append(cmd)
            return FakeFfmpeg(0, ["Server returned 404 Not Found"], rc=1)
        with fetch_from({"/live.m3u8": (200, LIVE)}):
            cs.deep_once("http://x/live.m3u8", 10, run=run)
        self.assertIn("-extension_picky", calls[-1])  # .fmp4 segments (TV Zimbo) were refused by FFmpeg 8, not by the stream
        with fetch_from({"/live.ts": (200, "not a playlist")}):
            cs.deep_once("http://x/live.ts", 10, run=run)
        self.assertNotIn("-extension_picky", calls[-1])  # an error for any other demuxer

    def test_a_stream_decoded_to_the_end_with_picture_and_sound_plays(self):
        log = STREAMS + ["[out#0/null @ 0x1] video:900KiB audio:400KiB subtitle:0KiB other streams:0KiB"]
        with fetch_from({"/live.m3u8": (200, LIVE)}):
            r = cs.deep_once("http://x/live.m3u8", 10, run=lambda *a, **k: FakeFfmpeg(10, log))
        self.assertEqual("PLAYS", r["status"], r)
        self.assertEqual(["h264 High 1920x1080", "aac LC"], r["codecs"])
        self.assertEqual(0, r["stalls"])

    def test_a_cdn_closing_kept_alive_connections_is_not_a_stream_error(self):
        log = STREAMS + ["[https @ 0x1] Error reading HTTP response: End of file"] * 15 + ["[out#0/null @ 0x1] video:900KiB audio:400KiB"]
        with fetch_from({"/live.m3u8": (200, LIVE)}):
            r = cs.deep_once("http://x/live.m3u8", 10, run=lambda *a, **k: FakeFfmpeg(10, log))
        self.assertEqual((0, "PLAYS"), (r["seg_errors"], r["status"]))
        log = STREAMS + ["[hls @ 0x1] Failed to open segment 7 of playlist 0"] + ["[out#0/null @ 0x1] video:900KiB audio:400KiB"]
        with fetch_from({"/live.m3u8": (200, LIVE)}):
            self.assertEqual("UNSTABLE", cs.deep_once("http://x/live.m3u8", 10, run=lambda *a, **k: FakeFfmpeg(10, log))["status"])

    def test_no_sound_is_not_working(self):
        log = STREAMS + ["[out#0/null @ 0x1] video:900KiB audio:0KiB subtitle:0KiB other streams:0KiB"]
        with fetch_from({"/live.m3u8": (200, LIVE)}):
            self.assertEqual("NO_SOUND", cs.deep_once("http://x/live.m3u8", 10, run=lambda *a, **k: FakeFfmpeg(10, log))["status"])

    def test_an_ended_playlist_on_a_channel_is_a_stopped_stream(self):
        log = STREAMS + ["[out#0/null @ 0x1] video:900KiB audio:400KiB"]
        with fetch_from({"/live.m3u8": (200, LIVE + "#EXT-X-ENDLIST\n")}):
            self.assertEqual("ENDED", cs.deep_once("http://x/live.m3u8", 10, run=lambda *a, **k: FakeFfmpeg(10, log))["status"])

    def test_codec_the_tv_cannot_decode(self):
        log = [l.replace("h264 (High)", "h264 (High 4:2:2)") for l in STREAMS] + ["[out#0/null @ 0x1] video:900KiB audio:400KiB"]
        with fetch_from({"/live.m3u8": (200, LIVE)}):
            self.assertEqual("CODEC", cs.deep_once("http://x/live.m3u8", 10, run=lambda *a, **k: FakeFfmpeg(10, log))["status"])

    def test_refused_before_the_first_picture(self):
        with fetch_from({"/live.m3u8": (200, LIVE)}):
            r = cs.deep_once("http://x/live.m3u8", 10, run=lambda *a, **k: FakeFfmpeg(0, ["[https @ 0x1] HTTP error 403 Forbidden"], rc=1))
        self.assertEqual("HTTP403", r["status"])

    def test_this_computers_network_failing_is_never_blamed_on_the_stream(self):
        with patch.object(cs, "deep_once", return_value={"status": "DNS"}), patch.object(cs, "local_network_ok", return_value=False):
            self.assertEqual(cs.LOCAL, cs.deep("http://x/live.m3u8", 10, wait=0)["status"])
        with patch.object(cs, "deep_once", return_value={"status": "DNS"}), patch.object(cs, "local_network_ok", return_value=True):
            self.assertEqual("DNS", cs.deep("http://x/live.m3u8", 10, wait=0)["status"])


class SchedulingTest(unittest.TestCase):
    def test_hosts_are_interleaved_in_priority_order(self):
        urls = ["http://a/1", "http://a/2", "http://a/3", "http://b/1", "http://c/1"]
        self.assertEqual(["http://a/1", "http://b/1", "http://c/1", "http://a/2", "http://a/3"], cs.interleave(urls))

    def test_relays_get_one_reader_fast_platforms_four(self):
        self.assertEqual(1, cs.per_host("88.212.7.14"))
        self.assertEqual(4, cs.per_host("jmp2.uk"))
        self.assertEqual(2, cs.per_host("streaming-live.rtp.pt"))


class BookkeepingTest(unittest.TestCase):
    def test_history_keeps_outages_and_a_score_and_skips_local_failures(self):
        h = cs.update_history({}, {"u": {"status": "PLAYS"}}, 100)
        h = cs.update_history(h, {"u": {"status": "HTTP404"}}, 200)
        h = cs.update_history(h, {"u": {"status": cs.LOCAL}}, 250)
        h = cs.update_history(h, {"u": {"status": "OK"}}, 300)
        self.assertEqual("101", h["u"]["r"])
        self.assertEqual([[200, 300, "HTTP404"]], h["u"]["outages"])
        self.assertEqual(0.67, h["u"]["score"])

    def test_a_run_where_far_fewer_streams_work_is_suspect(self):
        prev = {f"u{i}": {"status": "OK"} for i in range(100)}
        self.assertFalse(cs.suspect(prev, {**prev, "u1": {"status": "HTTP404"}}))
        self.assertTrue(cs.suspect(prev, {u: {"status": "DNS"} for u in prev}))

    def test_health_file_hides_urls_and_keeps_only_what_holds_from_anywhere_for_ci(self):
        res = {"https://example.com/live/a.m3u8": {"status": "PLAYS"}, "b": {"status": "HTTP403"}, "c": {"status": "HTTP404"}}
        home = cs.health_file(res, "home-pt", 1)
        self.assertEqual("PLAYS", home["s"]["0456c9d924a3"])  # same key as Kotlin's urlKey (ReliabilityTest)
        self.assertEqual(3, len(home["s"]))
        self.assertEqual({"PLAYS", "HTTP404"}, set(cs.health_file(res, "github-actions", 1)["s"].values()))

    def test_a_channel_works_through_a_catalog_alternate_with_the_same_tvg_id(self):
        entries = [{"list": "portugal", "url": "dead", "id": "TVI.pt@HD"}, {"list": "catalog", "url": "ok", "id": "TVI.pt"},
                   {"list": "alternate", "url": "alt", "id": "TVI.pt"}]
        res = {"dead": {"status": "ENDED"}, "ok": {"status": "PLAYS"}, "alt": {"status": "OK"}}
        self.assertEqual({("portugal", "dead"): "PLAYS", ("catalog", "ok"): "PLAYS"}, cs.channel_status(entries, res, res))
        # 2.0 stopped on the ended playlist: the working alternate was never tried
        self.assertEqual("ENDED", cs.channel_status(entries, res, res, stop_at={"ENDED"})[("portugal", "dead")])


if __name__ == "__main__":
    unittest.main()
