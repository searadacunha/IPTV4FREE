"""A line-up says what is wanted: nothing of the account it came from may be kept, and nothing plays without a proven origin."""
import csv
import io
import json
import json
import sys
import tempfile
import unittest
import urllib.response
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import harvest as hv  # noqa: E402
import lineup as lu  # noqa: E402

COUNTRIES = [{"code": c, "name": n} for c, n in (("FR", "France"), ("PT", "Portugal"), ("UK", "United Kingdom"), ("TR", "Turkey"), ("CA", "Canada"), ("US", "United States"), ("HN", "Honduras"), ("SK", "Slovakia"), ("KR", "South Korea"), ("MX", "Mexico"), ("BE", "Belgium"), ("RO", "Romania"), ("MA", "Morocco"),
                                                      ("PK", "Pakistan"), ("NO", "Norway"))]


def channel(cid, name, *alt, closed=None, kinds=(), site=""):
    return {"id": cid, "name": name, "alt_names": list(alt), "country": cid.split(".")[1].upper(), "categories": list(kinds), "closed": closed, "is_nsfw": False, "website": site}


CHANNELS = [channel("CanalPlusSport.fr", "Canal+ Sport", kinds=["sports"]), channel("LEquipe.fr", "L'Equipe", "L'Équipe"), channel("C8.fr", "C8", closed="2025-02-28"), channel("RTP1.pt", "RTP 1"),
            channel("Canal11.pt", "Canal 11", kinds=["sports"]), channel("Canal11.hn", "Canal 11"), channel("BBCOne.uk", "BBC One", "BBC1"), channel("TRTSpor.tr", "TRT Spor", kinds=["sports"]),
            channel("AHaber.tr", "A Haber"), channel("SkyNews.uk", "Sky News"), channel("CNNPortugal.pt", "CNN Portugal"), channel("G1.kr", "G1"), channel("GlobalNews.ca", "Global News"), channel("CTVNews.ca", "CTV News")]


class Reading(unittest.TestCase):
    CONF = {"server": "https://tv.example.net:8080", "username": "bob", "password": "s3cret"}

    def serve(self, live, groups=None):
        asked = []

        def fetch(url):
            asked.append(url)
            return json.dumps((groups or [{"category_id": "7", "category_name": "PT | DESPORTO"}]) if url.endswith("get_live_categories") else live)
        return fetch, asked

    def test_an_account_gives_names_only(self):
        live = [{"num": 1, "name": "PT - CANAL 11 HD", "stream_id": 4242, "category_id": "7", "stream_icon": "http://tv.example.net:8080/logos/11.png?u=bob", "epg_channel_id": "Canal11.pt", "direct_source": "http://x/bob/s3cret/4242.ts"},
                {"num": 2, "name": "PT - RTP 1", "stream_id": 4243, "category_id": 7, "stream_icon": "https://i.imgur.com/rtp1.png", "epg_channel_id": None}]
        fetch, asked = self.serve(live)
        rows = lu.account(self.CONF, fetch)
        self.assertEqual([(r["group"], r["name"], r["epg"]) for r in rows], [("PT | DESPORTO", "PT - CANAL 11 HD", "Canal11.pt"), ("PT | DESPORTO", "PT - RTP 1", "")])
        self.assertEqual([r["logo"] for r in rows], ["", "https://i.imgur.com/rtp1.png"])
        kept = json.dumps(rows)
        for secret in ("bob", "s3cret", "4242", "tv.example.net", "8080"):
            self.assertNotIn(secret, kept)
        self.assertEqual(len(asked), 2)  # never a stream

    def test_a_list_gives_names_only(self):
        text = '#EXTM3U\n#EXTINF:-1 tvg-id="RTP1.pt" tvg-logo="https://tv.example.net/l.png" group-title="PT",RTP 1\nhttp://tv.example.net:8080/bob/s3cret/1.ts\n'
        rows = lu.account({"m3u": "https://tv.example.net:8080/get.php?username=bob&password=s3cret"}, lambda url: text)
        self.assertEqual(rows, [{"group": "PT", "name": "RTP 1", "logo": "", "epg": "RTP1.pt"}])
        with tempfile.TemporaryDirectory() as d:
            Path(d, "a.m3u").write_text(text)
            self.assertNotIn("s3cret", json.dumps(lu.read(Path(d, "a.m3u"))))

    def test_an_error_never_repeats_the_address(self):
        for answer in ("<html>bob s3cret</html>", '{"user_info": {"auth": 0, "username": "bob"}}'):
            with self.assertRaises(RuntimeError) as e:
                lu.account(self.CONF, lambda url: answer)
            self.assertNotRegex(str(e.exception), "bob|s3cret|example")
            self.assertTrue(e.exception.__suppress_context__)
        for conf in (self.CONF, {"m3u": "https://tv.example.net/?key=s3cret"}):
            with self.assertRaises(RuntimeError) as e:
                lu.account(conf, Mock(side_effect=OSError("bob s3cret example")))
            self.assertNotRegex(str(e.exception), "bob|s3cret|example")
            self.assertTrue(e.exception.__suppress_context__)

    def test_only_direct_https_before_fetch(self):
        fetch = Mock()
        for url in ("http://tv.example.net", "file:///list", "https://bob:s3cret@tv.example.net", "https://tv.example.net:s3cret"):
            for conf in ({"m3u": url}, {**self.CONF, "server": url}):
                with self.subTest(url=url), self.assertRaisesRegex(RuntimeError, "HTTPS") as e:
                    lu.account(conf, fetch)
                self.assertNotRegex(str(e.exception), "bob|s3cret|example")
        fetch.assert_not_called()

    def test_redirects_and_failures_stop_after_one_request(self):
        for code, destination in ((302, "http://tv.example.net"), (307, "https://other.example.net"), (403, "")):
            reply = urllib.response.addinfourl(io.BytesIO(b"bob s3cret"), {"location": destination}, self.CONF["server"], code)
            reply.msg = "secret error"
            with patch.object(lu._ACCOUNT_OPENER, "_open", return_value=reply) as send, self.assertRaises(RuntimeError) as e:
                lu.account(self.CONF)
            send.assert_called_once()
            self.assertEqual(str(e.exception), f"the account's server answered {code}")
            self.assertTrue(reply.closed)

    def test_private_addresses_never_connect(self):
        with patch("socket.getaddrinfo", return_value=[(None, None, None, None, ("127.0.0.1", 443))]) as resolve, \
                patch("socket.create_connection") as connect, self.assertRaises(RuntimeError):
            lu.account(self.CONF)
        resolve.assert_called_once()
        connect.assert_not_called()

    def test_https_list_reads_metadata_and_checks_size(self):
        body = b'#EXTM3U\n#EXTINF:-1 tvg-logo="https://images.example.net/a#s3cret",RTP 1\nhttps://tv.example.net/s3cret\n'
        url = "https://tv.example.net/list"
        with patch.object(lu._ACCOUNT_OPENER, "_open", side_effect=lambda *args: urllib.response.addinfourl(io.BytesIO(body), {}, url, 200)):
            self.assertEqual(lu.account({"m3u": url}), [{"name": "RTP 1", "group": "", "epg": "", "logo": ""}])
            with patch.object(lu.sources, "MAX_LIST", len(body) - 1), self.assertRaisesRegex(RuntimeError, "too large"):
                lu.account({"m3u": url})

    def test_private_csv_preserves_original_data(self):
        entry = {"name": "  =1", "group": "+Group; HD", "country": "pt", "state": "free", "reason": "@name",
                 "catalog": "-Channel", "id": "\tStation", "sources": 2, "copies": 1}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "report.csv")
            path.touch(mode=0o644)
            path.chmod(0o644)
            lu.write_report(path, [entry])
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with path.open(encoding="utf-8-sig", newline="") as f:
                header, row = csv.reader(f, delimiter=";")
            self.assertEqual(header[0], "channel")
            self.assertEqual(row, ["'  =1", "PT", "'+Group; HD", "free", "'@name", "2", "'-Channel", "'\tStation", "1"])
            self.assertEqual(entry["name"], "  =1")


class Naming(unittest.TestCase):
    names = lu.Names(CHANNELS, COUNTRIES)

    def who(self, name, group=""):
        n, where, prefix = lu.tidy({"name": name, "group": group}, self.names.known)
        return self.names.find(n, where, prefix)

    def test_decorations(self):
        for written, name in (("FR – CANAL SPORT FHD", "CANAL SPORT"), ("MX – A PLUS | SD", "A PLUS"), ("PT – RTP 1 HEVC", "RTP 1"), ("BE – CANVAS HD [HEVC]", "CANVAS"), ("|RO| TVR 1", "TVR 1"), ("MA - AL OULA HD +6H", "AL OULA"),
                              ("PK|EU – GEO TV", "GEO TV"), ("NO - NRK 1 HD (B)", "NRK 1"), ("UK: Sky News 1080p", "Sky News"), ("SPORT TV 4K UHD", "SPORT TV"), ("Canal 11", "Canal 11"), ("BBC 4", "BBC 4")):
            self.assertEqual(lu.tidy({"name": written, "group": ""}, self.names.known)[0], name, written)

    def test_channels(self):
        for name, group, cid in (("FR – CANAL SPORT FHD", "EU | FRANCE", "CanalPlusSport.fr"), ("FR – Equipe 21 FHD", "EU | FRANCE", "LEquipe.fr"), ("PT – CANAL 11 HEVC", "EU | PORTUGAL", "Canal11.pt"), ("UK – BBC1", "", "BBCOne.uk"),
                                 ("TR – A HABER PLUS HD", "AS | TURKEY", "AHaber.tr"), ("PT – SKY NEWS", "EU | PORTUGAL", "SkyNews.uk"), ("PT – TVI 24", "EU | PORTUGAL", "CNNPortugal.pt"), ("SK – G1", "AS | SOUTH KOREA", "G1.kr"), ("FR – C8 FHD", "EU | FRANCE", "C8.fr")):
            self.assertEqual(self.who(name, group), cid, name)

    def test_a_shared_name_is_nobody(self):
        self.assertEqual(self.who("CANAL 11", ""), "")  # Portugal's or Honduras'?
        self.assertEqual(self.who("XX NOBODY KNOWS", "EU | FRANCE"), "")
        names = lu.Names([*CHANNELS, channel("ABCNews.au", "ABC News"), channel("WatanTV.eg", "Watan TV")], [*COUNTRIES, {"code": "AF", "name": "Afghanistan"}])
        self.assertEqual([names.find(n, where) for n, where in (("ABC NEWS", ["us"]), ("WATAN TV", ["af"]), ("ABC NEWS", ["pt"]))], ["", "", "ABCNews.au"])

    def test_a_second_list_is_asked_last_and_in_the_group_s_countries_only(self):
        more = [channel("Q1.fr", "Comédie", "Sky News"), channel("Q2.us", "NBC 10 Providence", "NBC 10"), channel("Q3.us", "MyNetworkTV", "My TV")]
        names = lu.Names(CHANNELS, COUNTRIES, more=lu.Names(more, COUNTRIES))
        self.assertEqual(names.find("COMEDIE", ["fr"]), "Q1.fr")
        self.assertEqual(names.find("SKY NEWS", ["fr"]), "SkyNews.uk")  # the first list knows it, elsewhere
        self.assertEqual(names.find("COMEDIE", ["pt"]), "")  # an alias counts at home only
        self.assertEqual(names.find("NBC 10 (Knoxville TN)", ["us"]), "")  # another town's
        self.assertEqual(names.find("MY TV", ["mx", "us"]), "")  # too short a name to cross a border

    def test_a_plural_is_the_same_name(self):
        names = lu.Names([channel("TNTSports1.uk", "TNT Sports 1", "BT Sport 1")], COUNTRIES)
        self.assertEqual(names.find("BT SPORTS 1", ["uk"]), "TNTSports1.uk")

    def test_events_are_not_channels(self):
        for name in ("PPV: UFC 01", "NFL GAME 3", "ESPN PLUS 07", "PT – CORONA VIRUS INFO", "##### TR – COCUK #####", "NFL TEAMS – Bears | UHD", "MLB 12"):
            self.assertTrue(lu.SLOT.match(name) or lu.SLOT.match(lu.tidy({"name": name, "group": ""}, self.names.known)[0]), name)
        for name in ("NBA TV", "UFC", "Canal 11", "Match! Boets", "MLB Network", "24 Kitchen"):
            self.assertFalse(lu.SLOT.match(name), name)


class Matching(unittest.TestCase):
    def test_states(self):
        catalog = {"rows": [{"cat": "live", "row": "pt", "items": [{"n": "Canal 11 Internacional", "u": "https://a.pt/11.m3u8", "a": ["https://b.pt/11.m3u8"], "id": "Canal11.pt", "c": "pt"}]}]}
        rows = [{"group": g, "name": n, "logo": "", "epg": ""} for g, n in (("EU | PORTUGAL", "PT – CANAL 11 HD"), ("EU | PORTUGAL", "PT – CANAL 11 HEVC"), ("EU | FRANCE", "FR – CANAL SPORT FHD"), ("EU | FRANCE", "FR – C8"), ("AS | TURKEY", "TR – TRT SPOR HD"),
                                                                            ("EU | PORTUGAL", "PT – CARTOON NETWORK"), ("EU | PORTUGAL", "PT – RTP 1"), ("AM | USA", "PPV: UFC 01"), ("EU | FRANCE", "FR – PERSONNE"))]
        found = lu.match(rows, lu.Names(CHANNELS, COUNTRIES), hv.Base(catalog), {"TRTSpor.tr": [{"url": "https://tv-trtspor.medya.trt.com.tr/master.m3u8"}]}, {"RTP1.pt": 1}, {})
        self.assertEqual({m["name"]: (m["state"], m.get("reason", ""), m["copies"]) for m in found}, {
            "Canal 11": (lu.VERSION, "Canal 11 Internacional", 2), "Canal+ Sport": (lu.PAY, "SUBSCRIPTION_REQUIRED", 1), "C8": (lu.NONE, "CLOSED", 1), "TRT Spor": (lu.PLAYABLE, "", 1), "CARTOON NETWORK": (lu.PAY, "SUBSCRIPTION_REQUIRED", 1),
            "RTP 1": (lu.NONE, "SOURCE_NOT_AUTHORIZED", 1), "UFC 01": ("", "", 1), "PERSONNE": (lu.UNKNOWN, "", 1)})
        self.assertEqual({k: v for k, v in lu.summary(found).items() if k in ("rows", "slots", "channels", lu.FREE)}, {"rows": 9, "slots": 1, "channels": 7, lu.FREE: 0})

    def test_a_version_is_not_the_channel(self):
        chans = [channel("ABC.us", "ABC"), channel("POPTV.si", "POP TV"), channel("Pop.uk", "Pop"), channel("Channel24.ua", "Channel 24"), channel("France24.fr", "France 24"), channel("FuelTV.pt", "Fuel TV"), channel("CNN.us", "CNN"),
                 channel("CNNInternational.us", "CNN International"), channel("PinkPanther.ca", "Pink Panther Show"), channel("MoneyTV.us", "Money TV")]
        items = [("ABC KSTP-TV", "ABC.us@KSTPTV", "us"), ("Pop", "pop.fast", ""), ("Channel 24", "Channel24.ua", "ua"), ("France 24 Français", "France24.fr@French", "fr"), ("Fuel TV", "FuelTV.pt@EMEA", "pt"), ("CNN", "CNNInternational.us", "us"),
                 ("Retro Racing", "retroracing.fast", ""), ("Money TV +", "MoneyTV.us@Plus", "us"), ("Money TV Europe", "MoneyTV.us@Europe", "us")]
        base = hv.Base({"rows": [{"cat": "live", "row": "int", "items": [{"n": n, "u": f"https://x.example/{i}.m3u8", "id": cid, **({"c": c} if c else {})} for i, (n, cid, c) in enumerate(items)]}]})
        lands = COUNTRIES + [{"code": "SI", "name": "Slovenia"}, {"code": "UA", "name": "Ukraine"}]
        rows = [{"group": g, "name": n, "logo": "", "epg": ""} for g, n in (("AM | USA", "US – ABC"), ("EU | SLOVENIA", "POP TV"), ("AS | PAKISTAN", "PK – CHANNEL 24"), ("EU | FRANCE", "FR – FRANCE 24"), ("EU | PORTUGAL", "PT – FUEL TV HD"),
                                                                            ("AM | USA", "US – CNN"), ("AM | USA", "US – RETRO RACING"), ("EU | PORTUGAL", "PT – MONEY TV"))]
        found = {m["name"]: m["state"] for m in lu.match(rows, lu.Names(chans, lands), base, {}, {}, {})}
        self.assertEqual(found, {"ABC": lu.VERSION, "POP TV": lu.NONE, "CHANNEL 24": lu.UNKNOWN, "France 24": lu.FREE, "Fuel TV": lu.FREE, "CNN": lu.VERSION, "RETRO RACING": lu.FREE, "Money TV": lu.FREE})

    def test_free_elsewhere_is_not_a_pay_channel(self):
        chans = [channel("TF1.fr", "TF1"), channel("M6.fr", "M6"), channel("SportTV1.pt", "Sport TV 1"), channel("SportTVPlus.pt", "Sport TV+")]
        rows = [{"group": g, "name": n, "logo": "", "epg": ""} for g, n in (("EU | FRANCE", "FR – TF1 FHD"), ("EU | FRANCE", "FR – M6"), ("EU | PORTUGAL", "PT – SPORT TV 1 HD"), ("EU | PORTUGAL", "PT – SPORT TV + HEVC"))]
        found = lu.match(rows, lu.Names(chans, COUNTRIES), hv.Base({"rows": []}), {}, {},
                         {"TF1.fr": "GEO_RESTRICTED", "SportTV1.pt": "SUBSCRIPTION_REQUIRED", "M6.fr": "GEO_RESTRICTED", "SportTVPlus.pt": "PROVIDER_INTEGRATION_UNAVAILABLE"})
        self.assertEqual([(m["name"], m["state"], m["reason"]) for m in found], [("TF1", lu.NONE, "GEO_RESTRICTED"), ("M6", lu.NONE, "GEO_RESTRICTED"), ("Sport TV 1", lu.PAY, "SUBSCRIPTION_REQUIRED"),
                                                                                   ("Sport TV+", lu.NONE, "PROVIDER_INTEGRATION_UNAVAILABLE")])

    def test_brands(self):
        for name in ("CARTOON NETWORK", "Canal+ Cinéma", "SKY CINEMA", "Eleven Sports 1", "MTV Hits", "GLOBO", "Star Sports 1", "TELEFOOT STADIUM 3"):
            self.assertTrue(lu.BRANDS.match(name), name)
        for name in ("Sky News", "MTV Lebanon", "Globovision", "Canal 11", "Star TV", "Foxtel Arena", "Canal 31", "Sport en France"):
            self.assertFalse(lu.BRANDS.match(name), name)

    def test_what_refuses_here_is_no_source(self):
        found = [{"id": "TRTSpor.tr", "state": lu.PLAYABLE, "reason": ""}, {"id": "Rudaw.iq", "state": lu.NONE, "reason": "NO_SOURCE"}, {"id": "Free.pt", "state": lu.FREE, "reason": ""}, {"id": "New.fr", "state": lu.PLAYABLE, "reason": ""}]
        lu.played(found, [("TRTSpor.tr@SD", "HTTP403", "0", 0), ("Rudaw.iq", "HTTP404", "0", 0), ("Rudaw.iq@HD", "PLAYS", "1", 1), ("Free.pt", "HTTP403", "0", 0)])
        self.assertEqual([(m["state"], m["reason"]) for m in found], [(lu.NONE, "HTTP403"), (lu.PLAYABLE, ""), (lu.FREE, ""), (lu.PLAYABLE, "")])

    def test_portugal_and_sport_first(self):
        order = [{"country": "pt"}, {"country": "tr", "kinds": ["sports"]}, {"country": "br"}, {"country": "fr"}, {"country": "uk", "kinds": ["kids"]}, {"country": "in", "kinds": ["news"]}]
        self.assertEqual([lu.rank(m) for m in order], [0, 1, 2, 3, 4, 5])


class Origin(unittest.TestCase):
    def test_platform_only_name_keeps_its_identity_after_review(self):
        db = hv.database(":memory:")
        self.addCleanup(db.close)
        db.execute("insert into streams(key,id,name,rights,how,r) values('k','x.fast','X','platform','line-up','1')")
        with patch.object(lu, "bench", return_value=(db, None, {}, {})):
            lu.seen("test", "k", True)
            self.assertEqual(tuple(db.execute("select id,identity,valid from streams").fetchone()), ("x.fast","seen",1))
            lu.seen("test", "k", False)
            self.assertEqual(tuple(db.execute("select identity,valid from streams").fetchone()), ("wrong",0))

    def test_delivery_keeps_the_previous_manifest_and_requires_visual_review(self):
        catalog = {"rows": []}
        one = dict(name="One", id="One.fr", group="News", lang="fra", url="https://one.fr/x.m3u8", played={"seconds": 120})
        row = dict(one, r="1", identity="seen", played=json.dumps(one["played"]))
        with tempfile.TemporaryDirectory() as d, patch.object(lu, "CATALOG", Path(d)/"catalog.json"), \
                patch.object(lu, "MANIFEST", Path(d)/"wanted.json"), patch.object(lu, "bench", return_value=(None, hv.Base(catalog), None, None)), \
                patch.object(hv, "chosen", return_value=[dict(row, identity="line-up"), row]), patch.object(hv, "entry", return_value=one) as entry:
            lu.CATALOG.write_text(json.dumps(catalog))
            lu.MANIFEST.write_text('[{"url":"https://old.fr/live.m3u8"}]')
            self.assertEqual(lu.deliver("test"), (1, 0))
            entry.assert_called_once_with(row)
            self.assertEqual(len(json.loads(lu.MANIFEST.read_text())), 2)

    def test_a_site_with_several_streams_names_none(self):
        db = hv.database(":memory:")
        for i, cid in enumerate(("AzTV.az", "AzTV.az@SD", "Azur.fr")):
            db.execute("insert into streams(key, url, id, name, rights) values(?,?,?,?,'x')", (str(i), f"https://x.example/{i}.m3u8", cid, cid))
        self.assertTrue(lu.crowded(db, {"id": "AzTV.az"}))
        self.assertFalse(lu.crowded(db, {"id": "Azur.fr"}))

    def test_a_shared_cdn_proves_nothing(self):
        entry = lambda name, url, site="": {"name": name, "id": "X.in", "group": "General", "url": url, "site": site, "headers": False, "drm": False}  # noqa: E731
        ok = [entry("TRT Spor", "https://tv-trtspor1.medya.trt.com.tr/master.m3u8"), entry("Asianet News", "https://live.asianetnews.com/hls/live.m3u8", "https://www.asianetnews.com/"),
              entry("NTV", "https://live.ntv.com.tr/ntv/playlist.m3u8", "https://www.ntv.com.tr/")]
        no = [entry("Star Jalsha", "https://d1abc.cloudfront.net/star/index.m3u8"), entry("Zee News", "https://zee.akamaized.net/zeenews/index.m3u8"), entry("RT France", "https://rt-fra.rttv.com/live/rtfrance/playlist.m3u8", "https://francais.rttv.com/"),
              entry("NTV", "https://cdn.ntv.ru/ntv1/playlist.m3u8", "https://www.ntv.ru/"), entry("TRT Spor", "https://tv.medya.trt.com.tr/master.m3u8?token=1"), entry("TRT Spor", "http://tv.medya.trt.com.tr/master.m3u8")]
        self.assertTrue(all(map(lu.GATE.authorised, ok)))
        self.assertFalse(any(map(lu.GATE.authorised, no)))

    def test_a_pay_brand_is_free_where_its_own_site_plays_it(self):
        today = lu.sources.datetime.date.today().isoformat()
        def bein(url="https://cdn.example.net/xtra/live.m3u8", page="https://www.beinsports.com/live", how="browser", date=today):
            return {"name": "beIN SPORTS 1", "id": "beIN1.fr", "group": "Sports", "url": url, "site": "https://www.beinsports.com/", "headers": False, "drm": False, "proof": {"id": "beIN1.fr", "how": how, "page": page, "date": date}}
        self.assertTrue(lu.GATE.authorised(bein()))
        self.assertFalse(lu.GATE.authorised(bein(page="https://fakebeinsports.com/live")))
        self.assertFalse(lu.GATE.authorised(bein(date="2999-01-01")))
        for no in (bein(page="https://free-bein.example.com/live"), bein(how="host"), bein(url="https://cdn.example.net/xtra/live.m3u8?token=1"), bein(date="2026-01-01"), {**bein(), "proof": {}}, {**bein(), "drm": True}):
            self.assertFalse(lu.GATE.authorised(no), no)

    def test_a_platform_s_own_line_up_names_its_channels(self):
        def listed(name, url):
            return {"name": name, "id": "x.fr", "group": "General", "url": url, "site": "", "headers": False, "drm": False, "proof": {"id": "x.fr", "how": "line-up", "page": "Samsung TV Plus (FR)", "date": "2026-12-24"}}
        ok = listed("RMC Découverte", "https://sis-global.prod.samsungtv.plus/v1/tvpprd/sc-1.m3u8"), listed("DAZN Ringside", "https://jmp2.uk/plu-0123456789abcdef01234567.m3u8")
        no = (listed("RMC Découverte", "https://d1.cloudfront.net/v1/master/x.m3u8"), listed("TF1", "https://sis-global.prod.samsungtv.plus/v1/tvpprd/sc-1.m3u8"), listed("DAZN 1", "https://jmp2.uk/plu-0123456789abcdef01234567.m3u8"),
              listed("RMC Découverte", "https://jmp2.uk/stvp-FRBD41"), {**ok[0], "proof": {}})
        self.assertTrue(all(map(lu.GATE.authorised, ok)))
        self.assertFalse(lu.GATE.authorised(listed("Sports", "https://live.samsungtv.plus/live.m3u8?token=test")))
        self.assertFalse(any(map(lu.GATE.authorised, no)))


if __name__ == "__main__":
    unittest.main()
