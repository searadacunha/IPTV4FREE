import itertools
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


class FollowTest(unittest.TestCase):
    """Continuity from the playlist and its segments, without FFmpeg's clock."""

    def follow(self, playlists, seconds=30, cost=0.2):
        """follow() on a fake clock: each request takes [cost] seconds, the playlist shown depends on the time."""
        now = [0.0]

        def get(url, limit=0):
            now[0] += cost
            if url.endswith(".ts"):
                return 200, url, "video/mp2t", TS
            return 200, url, "application/vnd.apple.mpegurl", playlists(now[0]).encode()
        return cs.follow("https://x.example/live.m3u8", seconds, get, lambda: now[0], lambda s: now.__setitem__(0, now[0] + s))

    @staticmethod
    def live(now, late=0.0, broken=()):
        """A five-segment window of five seconds each, one more every five seconds, [late] seconds behind the clock."""
        first = max(0, int((now - late) // 5))
        return f"#EXTM3U\n#EXT-X-TARGETDURATION:5\n#EXT-X-MEDIA-SEQUENCE:{first}\n" + "".join(
            ("#EXT-X-DISCONTINUITY\n" if n in broken else "") + f"#EXTINF:5.0,\ns{n}.ts\n" for n in range(first, first + 5))

    def test_a_break_between_two_sources_is_not_a_stall(self):
        r = self.follow(lambda now: self.live(now, broken=(4, 6)))  # Pluto TV's advertising breaks: the timestamps jump, a player does not
        self.assertEqual((0, 0.0, 2, 0), (r["stalls"], r["stalled"], r["breaks"], r["seg_errors"]))

    def test_a_playlist_that_stops_moving_stalls(self):
        r = self.follow(lambda now: self.live(min(now, 10)), seconds=60)
        self.assertGreater(r["stalled"], 20)
        self.assertLess(r["media"], 57)

    def test_a_line_too_slow_for_the_stream_stalls(self):
        r = self.follow(lambda now: self.live(now), cost=6)
        self.assertGreater(r["stalls"], 0)

    def test_a_second_look_clears_a_stall_that_does_not_come_back(self):
        first = {"status": "UNSTABLE", "stalls": 1, "stalled": 142.0, "media": 120.0, "ttff": 1.2, "size": "1280x720"}
        with patch.object(cs, "variant", return_value=("https://x.example/v.m3u8", None, True)):
            for again, want in (({"stalls": 0, "stalled": 0.0, "media": 120.0, "breaks": 1, "seg_errors": 0}, "PLAYS"),
                                ({"stalls": 3, "stalled": 20.0, "media": 120.0, "breaks": 0, "seg_errors": 0}, "UNSTABLE"),
                                ({"stalls": 1, "stalled": 90.0, "media": 25.0, "breaks": 0, "seg_errors": 0}, "ENDED"),
                                ({"stalls": 0, "stalled": 0.0, "media": 0.0, "breaks": 0, "seg_errors": 9}, "UNSTABLE")):  # nothing came: the first look stands
                with patch.object(cs, "follow", return_value=again):
                    self.assertEqual(want, cs.recheck("https://x.example/m.m3u8", first, 120)["status"])


class CauseTest(unittest.TestCase):
    def test_network_failures_get_their_class(self):
        self.assertEqual("DNS", cs.cause("UNREACHABLE", "gaierror"))
        self.assertEqual("TLS", cs.cause("UNREACHABLE", "SSLCertVerificationError"))
        self.assertEqual("REFUSED", cs.cause("UNREACHABLE", "ConnectionRefusedError"))
        self.assertEqual("TIMEOUT", cs.cause("UNREACHABLE", "TimeoutError"))
        self.assertEqual("HTTP404", cs.cause("HTTP404", "404"))

    def test_a_word_of_the_address_is_not_a_reason(self):
        self.assertEqual("HTTP400", cs.ffmpeg_failure(["[https @ 0x1] Error opening https://x.example/v.m3u8?x-plex-drm=&a=1", "Server returned 400 Bad Request"]))

    def test_ffmpeg_log_names_the_failure(self):
        self.assertEqual("HTTP403", cs.ffmpeg_failure(["[https @ 0x1] HTTP error 403 Forbidden"]))
        self.assertEqual("DNS", cs.ffmpeg_failure(["Failed to resolve hostname x.example: nodename nor servname provided"]))
        self.assertEqual("NO_PICTURE", cs.ffmpeg_failure(["something else"]))


class DeepTest(unittest.TestCase):
    def test_pluto_refusal_never_falls_back_to_the_list_redirector(self):
        url = "https://jmp2.uk/plu-0123456789abcdef01234567.m3u8"
        with patch.object(cs.ps, "public_url", return_value=True), fetch_from({".m3u8": (403, "")}):
            self.assertEqual(cs.deep_once(url, run=self.fail)["status"], "HTTP403")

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

    def test_a_stream_slower_than_real_time_is_unstable_not_ended(self):
        # Pluto TV, 20/12: the timer killed FFmpeg after 10 to 110 s of media while the playlist still moved
        seq = iter(range(7, 99))
        fetch = lambda url, limit=262144: (200, url, "application/vnd.apple.mpegurl", LIVE.replace(":7", f":{next(seq)}").encode())
        log = STREAMS + ["[out#0/null @ 0x1] video:900KiB audio:400KiB"]
        with patch.object(cs.ps, "fetch", side_effect=fetch), patch.object(cs.time, "monotonic", side_effect=itertools.count(0, 10)):
            r = cs.deep_once("http://x/live.m3u8", 10, run=lambda *a, **k: FakeFfmpeg(4, log, rc=-9))
        self.assertEqual(("UNSTABLE", True), (r["status"], r["renewed"]))
        with fetch_from({"/live.m3u8": (200, LIVE)}), patch.object(cs.time, "monotonic", side_effect=itertools.count(0, 10)):
            r = cs.deep_once("http://x/live.m3u8", 10, run=lambda *a, **k: FakeFfmpeg(4, log, rc=-9))
        self.assertEqual(("ENDED", False), (r["status"], r["renewed"]))  # the playlist stopped moving: it ended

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


class MeasuresTest(unittest.TestCase):
    """What an HTTP 200 and even a decoded picture do not say: is it the channel, how late, at what bit rate."""

    def test_a_still_card_without_sound_is_not_the_channel(self):
        tail = ["[in#0/hls @ 0x1]   Input stream #0:0 (video): 750 packets read (3000000 bytes); 750 frames decoded; 0 decode errors;",
                "[in#0/hls @ 0x1]   Input stream #0:1 (audio): 900 packets read (750000 bytes); 900 frames decoded; 0 decode errors;",
                "[out#0/null @ 0x1] video:900KiB audio:400KiB"]
        card = ["[Parsed_freezedetect_1 @ 0x1] lavfi.freezedetect.freeze_start: 0.5", "[silencedetect @ 0x2] silence_start: 0"]
        with fetch_from({"/live.m3u8": (200, LIVE)}):
            r = cs.deep_once("http://x/live.m3u8", 30, run=lambda *a, **k: FakeFfmpeg(30, STREAMS + card + tail))
            self.assertEqual(("SLATE", 29.5, 30.0, 1000, "1920x1080"), (r["status"], r["frozen"], r["silent"], r["kbps"], r["size"]))
            # the same still picture with sound is a radio with its logo: it plays
            self.assertEqual("PLAYS", cs.deep_once("http://x/live.m3u8", 30, run=lambda *a, **k: FakeFfmpeg(30, STREAMS + card[:1] + tail))["status"])
        self.assertNotIn("SLATE", cs.WORKING)

    def test_pictures_are_taken_by_a_run_of_their_own(self):
        # as a second output of the measure they made half the channels "stall" (2026-12-20): FFmpeg reports the slower output's time
        calls = []

        def run(cmd, **k):
            calls.append(cmd)
            f = FakeFfmpeg(10, STREAMS + ["[out#0/null @ 0x1] video:900KiB audio:400KiB"])
            f.wait = lambda timeout=None: 0
            return f
        with fetch_from({"/live.m3u8": (200, LIVE)}):
            self.assertEqual("PLAYS", cs.deep_once("http://x/live.m3u8", 10, run=run, pictures="/tmp/x")["status"])
        self.assertEqual([False, True], [any(str(c).endswith(".jpg") for c in cmd) for cmd in calls])

    def test_technique_rights_drm_and_network_are_never_mixed_up(self):
        for family, statuses in {"plays": ("PLAYS", "UNSTABLE", "OK", "DECODES"), "technical": ("HTTP404", "ENDED", "SLATE", "NO_SOUND", "CODEC", "WEBPAGE", "VARIANT404"),
                                 "access": ("HTTP403", "HTTP401"), "drm": ("DRM",), "network": ("DNS", "TIMEOUT", "TLS", "HTTP503", "SEGMENT502", "VARIANT0"), "local": (cs.LOCAL,)}.items():
            for s in statuses:
                self.assertEqual(family, cs.family(s), s)

    def test_spans_add_up_closed_and_open_intervals(self):
        log = ["black_start:0 black_end:6 black_duration:6", "[silencedetect @ 0x1] silence_start: 2", "[silencedetect @ 0x1] silence_end: 10 | silence_duration: 8",
               "[silencedetect @ 0x1] silence_start: 50"]
        self.assertEqual((6.0, 18.0, 0), (cs.spans(log, "black", 60), cs.spans(log, "silence", 60), cs.spans(log, "freeze", 60)))

    def test_delay_behind_live_from_the_last_date_of_the_playlist(self):
        text = "#EXTM3U\n#EXT-X-PROGRAM-DATE-TIME:2026-12-20T12:00:00.000Z\n#EXTINF:6.0,\na.ts\n#EXT-X-PROGRAM-DATE-TIME:2026-12-20T12:00:06+0000\n#EXTINF:6.0,\nb.ts\n#EXTINF:4.0,\nc.ts\n"
        noon = 1797768000
        self.assertEqual(9.0, cs.behind_live(text, noon + 25))  # it ends at 12:00:16
        self.assertIsNone(cs.behind_live(text, noon + 7200))  # a clock two hours off says nothing
        self.assertIsNone(cs.behind_live(LIVE, noon))

    def test_history_keeps_the_last_real_playback_when_a_later_run_only_probes(self):
        h = cs.update_history({}, {"u": {"status": "PLAYS", "ttff": 1.2, "stalls": 0, "size": "1280x720", "kbps": 2500, "media": 120}}, 100)
        h = cs.update_history(h, {"u": {"status": "OK"}}, 200)
        self.assertEqual({"ttff": 1.2, "stalls": 0, "size": "1280x720", "kbps": 2500, "at": 100, "seconds": 120, "status": "PLAYS"}, h["u"]["played"])

    def test_health_file_keeps_the_weeks_playback_of_a_stream_this_run_only_probed(self):
        day = 86400
        h = cs.update_history({}, {"a": {"status": "PLAYS", "ttff": 1, "media": 120}, "b": {"status": "PLAYS", "ttff": 1, "media": 120},
                                   "c": {"status": "ENDED", "ttff": 1, "media": 30}}, 0)
        now = 8 * day  # "b" was played more than a week ago
        h["a"]["played"]["at"] = now - 2 * day
        res = {"a": {"status": "OK"}, "b": {"status": "OK"}, "c": {"status": "OK"}, "d": {"status": "HTTP404"}}
        s = cs.health_file(res, "home-pt", now * 1000, h)["s"]
        self.assertEqual(["PLAYS", "OK", "OK", "HTTP404"], [s[cs.url_key(u)] for u in "abcd"])


class SchedulingTest(unittest.TestCase):
    def test_hosts_are_interleaved_in_priority_order(self):
        urls = ["http://a/1", "http://a/2", "http://a/3", "http://b/1", "http://c/1"]
        self.assertEqual(["http://a/1", "http://b/1", "http://c/1", "http://a/2", "http://a/3"], cs.interleave(urls))

    def test_relays_get_one_reader_fast_platforms_four(self):
        self.assertEqual(1, cs.per_host("88.212.7.14"))
        self.assertEqual(4, cs.per_host("jmp2.uk"))  # Pluto TV: sixteen sessions at once made its channels look unstable (2026-12-20)
        self.assertEqual(4, cs.per_host("bein-xtra-bein.amagi.tv"))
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

    def test_wrong_language_or_territory_cannot_rescue_a_failed_feed(self):
        for a, b in [("English", "Arabic"), ("Australia", "SD"), ("Portugal", "Spain")]:
            entries = [{"list": "catalog", "url": "a", "id": "Channel.us@" + a},
                       {"list": "catalog", "url": "b", "id": "Channel.us@" + b}]
            states = {"a": {"status": "HTTP404"}, "b": {"status": "PLAYS"}}
            self.assertEqual("HTTP404", cs.channel_status(entries, states, {})[("catalog", "a")])

    def test_a_channel_works_through_a_catalog_alternate_with_the_same_tvg_id(self):
        entries = [{"list": "portugal", "url": "dead", "id": "TVI.pt@HD"}, {"list": "catalog", "url": "ok", "id": "TVI.pt"},
                   {"list": "alternate", "url": "alt", "id": "TVI.pt"}]
        res = {"dead": {"status": "ENDED"}, "ok": {"status": "PLAYS"}, "alt": {"status": "OK"}}
        self.assertEqual({("portugal", "dead"): "PLAYS", ("catalog", "ok"): "PLAYS"}, cs.channel_status(entries, res, res))
        # 2.0 stopped on the ended playlist: the working alternate was never tried
        self.assertEqual("ENDED", cs.channel_status(entries, res, res, stop_at={"ENDED"})[("portugal", "dead")])


if __name__ == "__main__":
    unittest.main()
