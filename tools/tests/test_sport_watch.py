import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import sport_grids as sg  # noqa: E402
import sport_watch as sw

NOW = 1797970000  # 2026-12-22 20:06 in Lisbon


def item(vid, title, badge):
    return {"lockupViewModel": {"contentId": vid, "metadata": {"lockupMetadataViewModel": {"title": {"content": title}}}, "x": {"text": badge}}}


def page_of(*items):
    return "<script>var ytInitialData = " + json.dumps({"contents": list(items)}) + ";</script>"


class AnnouncedTest(unittest.TestCase):
    def test_rtps_event_channels(self):  # RTP Play, 2026-12-22
        page = ('<a  title="Emiss&atilde;o em direto RTP Desporto 1 - 13 JAN | 16H30 Sérvia x Uruguai | IHF Campeonato do Mundo Andebol Masculino 2027"  href="/play/direto/rtpdesporto1" class="x">'
                '<a title="Emiss&atilde;o em direto RTP Desporto 2 - Portugal x Suécia | Futsal"  href="/play/direto/rtpdesporto2">'
                '<a title="Emiss&atilde;o em direto RTP1 - Telejornal" href="/play/direto/rtp1">')
        a, b = sw.rtp(page, NOW)
        self.assertEqual(("Sérvia x Uruguai", 1799857800, "stream"), (a["title"], a["start"], a["src"]["k"]))  # 13 January of the next year, 16:30 in Lisbon
        self.assertEqual("https://streaming-live.rtp.pt/liverepeater/smil:desporto1HD.smil/playlist.m3u8", a["src"]["u"])
        self.assertEqual(NOW, b["start"])  # no date: on air

    def test_sport_tv_plus_needs_an_operator_and_its_studio_is_no_match(self):
        def show(title, league, cid):
            return [{"descricao": 1, "canal": 2, "tipoEmissao": 4, "data": 5, "duracao": 6, "agregador2": 7}, title, {"id": 3, "nome": 9}, cid, "DIRETO", NOW * 1000, 7200000, {"nome": 8}, league, "SPORT.TV1"]
        read = lambda *a: sw.sporttv('<script id="__NUXT_DATA__" x>' + json.dumps(show(*a)) + "</script>")
        a = read("CD FEIRENSE X CD TONDELA", "LIGA PORTUGAL 2 - FUTEBOL", 7133)[0]
        self.assertEqual(("CD Feirense – CD Tondela", "operators"), (a["title"], a["src"]["k"]))
        self.assertEqual([], read("SPORTING CP X ESTORIL PRAIA", "JOGO GRANDE - INFORMAÇÃO", 7133))
        self.assertEqual("paid", read("AL AHLI X AL NASSR", "SAUDI SUPER CUP - FUTEBOL", 727)[0]["src"]["k"])

    def test_dazn_free_is_an_account_and_the_rest_is_paid(self):
        t = {"Type": "UpComing", "Title": "KF Tirana vs. AF Elbasani", "Start": "2026-12-23T12:30:00Z", "End": None, "EventId": "e", "IsPlayForFree": True, "Competition": None, "Sport": None}
        kinds = [a["src"]["k"] for a in sw.dazn({"Tiles": [t, {**t, "IsPlayForFree": False}, {**t, "IsLinear": True}, {**t, "Type": "CatchUp"}]})]
        self.assertEqual(["dazn", "paid"], kinds)

    def test_the_guide_only_says_live_when_it_says_so(self):
        cat = {"TVI.pt": {"n": "TVI", "u": "https://t"}, "RTP2.pt": {"n": "RTP 2", "u": "https://r"}, "Canal11.pt": {"n": "Canal 11", "u": "https://c"}}
        g = sw.guide([("TVI.HD.pt", NOW, NOW + 7200, "Liga Portugal Betclic - Moreirense x FC Porto (Direto)"), ("TVI.HD.pt", NOW, NOW + 7200, "Batman x Superman"),
                      ("RTP.2.HD.pt", NOW, NOW + 7200, "Voleibol Feminino: Liga Solverde.pt Feminina - Clube K x Sporting CP"),
                      ("Canal.11.HD.pt", NOW, NOW + 7200, "Liga 3 Placard - AD Fafe x Leça (Direto)"), ("Canal.11.HD.pt", NOW, NOW + 7200, "Liga 3 Placard - AD Fafe x Leça"),
                      ("Canal.11.HD.pt", NOW, NOW + 7200, "AFC Champions League Elite - Al Nassr x Al Wasl (Direto)")], cat, NOW)
        self.assertEqual([("Moreirense – FC Porto", True), ("Clube K – Sporting CP", False), ("AD Fafe – Leça", True), ("Al Nassr – Al Wasl", False)], [(a["title"], a["sure"]) for a in g])

    def test_moreirense_at_home_is_on_tvi(self):
        def get(url):
            if "dates=" not in url:
                return {"leagues": [{"calendar": ["2027-01-03T05:00Z", "2027-05-01T05:00Z"]}]}
            self.assertTrue(url.endswith("dates=20270103"))
            team = lambda n: {"team": {"displayName": n}}
            return {"events": [{"id": "1", "date": "2027-01-03T15:30Z", "name": "Académico de Viseu at Moreirense", "competitions": [{"competitors": [team("Moreirense"), team("Académico de Viseu")]}]},
                               {"id": "2", "date": "2027-01-03T18:00Z", "name": "Moreirense at Arouca", "competitions": [{"competitors": [team("Arouca"), team("Moreirense")]}]}]}
        conf = {"home": {"soccer/por.1": {"Moreirense": ["id:TVI.pt", "id:VPlusTVI.pt"]}}, "aliases": {}}
        l = sw.at_home(conf, {"TVI.pt": {"n": "TVI", "u": "https://t"}, "VPlusTVI.pt": {"n": "V+ TVI", "u": "https://v"}}, NOW, get)
        self.assertEqual([("Moreirense – Académico de Viseu", 1798990200, "TVI"), ("Moreirense – Académico de Viseu", 1798990200, "V+ TVI")], [(a["title"], a["start"], a["src"]["n"]) for a in l])

    def test_a_site_that_fails_keeps_its_last_answer_and_waits(self):
        st = {"grids": {}}
        self.assertEqual([1], sw.kept(st, "x", 3600, lambda: [1], NOW))
        with mock.patch.object(sw, "log"):
            self.assertEqual([1], sw.kept(st, "x", 3600, lambda: 1 / 0, NOW + 3600))
        self.assertEqual([1], sw.kept(st, "x", 3600, lambda: self.fail("asked again too soon"), NOW + 3700))
        self.assertIn("ZeroDivisionError", st["grids"]["x"]["error"])


class YouTubeTest(unittest.TestCase):
    def test_priority_accounts_keep_cooldowns_and_leave_room_for_other_sports(self):
        names = ["Local league", "SPORT TV", "DAZN Portugal", "beIN Sports USA", "LiveModeTV"]
        known = {n: {"n": n} for n in names}
        history = {"SPORT TV": {"at": NOW}, "beIN Sports USA": {"at": NOW - sw.HOUR, "match": True}}
        self.assertEqual(sw.due_accounts(known, history, NOW, 2), ["DAZN Portugal", "Local league"])
        self.assertEqual(sw.due_accounts(known, history, NOW, 0), [])
        self.assertEqual(set(sw.due_accounts(known, history, NOW, 10)), set(names) - {"SPORT TV"})

    def test_what_is_scheduled_not_what_is_over(self):
        p = page_of(item("a" * 11, "FULHAM X ARSENAL", "Scheduled for 12/30/26"), item("b" * 11, "A X B", "LIVE"), item("c" * 11, "C X D", "Streamed 2 days ago"))
        self.assertEqual(["a" * 11, "b" * 11], [v for v, _ in sw.scheduled(p)])
        with self.assertRaises(OSError):  # a consent page is a failure, not an empty channel
            sw.scheduled("<html>Before you continue</html>")

    def test_the_names_without_what_surrounds_them(self):
        self.assertEqual(["FULHAM", "ARSENAL"], sw.sides("OS CAMPEÕES JOGAM NA LIVEMODETV | FULHAM X ARSENAL| Premier League 2026/2027"))
        self.assertEqual(["Jake Paul", "Doumbe"], sw.sides("Jake Paul vs. Doumbe: Pesagem"))
        self.assertEqual(["O'Malley", "Vera"], sw.sides("🔴 O'Malley vs Vera | UFC"))
        self.assertEqual([], sw.sides("Telejornal"))

    def test_a_video_refused_in_portugal(self):
        page = '"playabilityStatus":{"status":"%s"} "scheduledStartTime":"1798653600" "GL":"PT" "availableCountries":[%s] %s'
        self.assertEqual({"state": "waiting", "start": 1798653600}, sw.video(page % ("LIVE_STREAM_OFFLINE", '"FR","PT"', "")))
        self.assertEqual("refused", sw.video(page % ("LIVE_STREAM_OFFLINE", '"FR","SA"', ""))["state"])
        self.assertEqual("refused", sw.video(page % ("UNPLAYABLE", '"PT"', ""))["state"])
        self.assertEqual("ok", sw.video(page % ("OK", '"PT"', '"isLiveNow":true'))["state"])
        self.assertEqual("over", sw.video(page % ("OK", '"PT"', '"isLiveContent":true'))["state"])

    def test_people_talking_over_a_match_are_no_match(self):  # LiveModeTV, 2026-12-22
        for title in ("WATCHPARTY: O DÉRBI LISBOETA | SLBENFICA X SPORTING CP | INIMIGOS DO FIM (SEM IMAGENS)", "RE-AIR Benfica x Porto", "NOTTINGHAM FOREST X EVERTON | JOGO COMPLETO", "Full Fight | Fury vs Usyk", "🔴 O'Malley vs Vera 2 | UFC 299 | FULL EVENT"):
            self.assertTrue(sw.NOT_LIVE.search(title), title)
        for title in ("EM DIRETO 🔴 BOXING DAY HULL CITY X LIVERPOOL | PREMIER LEAGUE 2026/2027", "LIVE - LANDAU Lions v SL Benfica | FIBA Europe Cup 2026-27", "FULL FIGHT CARD LIVE | A vs B"):
            self.assertFalse(sw.NOT_LIVE.search(title), title)

    def test_people_telling_a_match_under_its_own_title(self):  # A BOLA, 2026-12-29: "🔴 EM DIRETO | Benfica x Sporting", offered as the match itself
        page = '"playabilityStatus":{"status":"LIVE_STREAM_OFFLINE"} "scheduledStartTime":"1798574400" "GL":"PT" "shortDescription":"%s","isCrawlable":true'
        for about in (r"Relato do jogo entre Benfica e Sporting, o dérbi eterno, narrado por João Lotra e comentado por Nuno Travassos", r"Benfica x Sporting em direto!\nUma WATCH PARTY cheia de rivalidade", r"Acompanha connosco \u0026 comenta, sem imagens do jogo"):
            self.assertEqual({"state": "talk", "start": 1798574400}, sw.video(page % about), about)
        for about in ("", r"Transmissão em direto na Volei TV da 14ª Jornada, com \"narração\" e comentários", "Relatos: Rodolfo De Paoli. Comentarios: Diego Latorre", "Acompanha em direto na LiveModeTV um grande dérbi londrino"):
            self.assertEqual("waiting", sw.video(page % about)["state"], about)
        st = {"found": {}, "yt": {}, "videos": {"a": {"at": 0, "start": 0, "state": "new", "who": "A BOLA", "title": "🔴 EM DIRETO | Benfica x Sporting"}}}
        self.assertEqual([], sw.youtube(st, 1798560000, get=lambda url: page % "Relato do jogo entre Benfica e Sporting", accounts=0))

    def test_a_replay_kept_from_before_goes(self):  # its title was not refused yet, or the account renamed it
        v = lambda title: {"at": NOW, "start": NOW + 9000, "state": "waiting", "who": "UFC", "title": title}
        st = {"found": {}, "yt": {}, "videos": {"a": v("O'Malley vs Vera 2 | UFC 299 | FULL EVENT"), "b": v("LANDAU Lions v SL Benfica | FIBA Europe Cup")}}
        self.assertEqual(["LANDAU Lions – SL Benfica"], [a["title"] for a in sw.youtube(st, NOW, accounts=0)])

    def test_the_official_site_is_the_proof_and_the_account_keeps_its_own_name(self):
        pages = {"https://liga/": 'x youtube.com/@scb y youtube.com/@gone', "https://www.youtube.com/@scb?hl=en":
                 '<meta property="og:title" content="SC Braga"><link rel="canonical" href="https://www.youtube.com/channel/UC' + "x" * 22 + '">'}
        st = {"sites": {}, "found": {}}
        with mock.patch.object(sw.time, "sleep"):
            sw.discover(st, NOW, [{"n": "Liga", "u": "https://liga/", "l": "por"}], get=lambda u: pages.get(u, ""))
            sw.discover(st, NOW + 60, [{"n": "Liga", "u": "https://liga/", "l": "por"}], get=lambda u: self.fail("read twice in a week"))
        self.assertEqual([("SC Braga", "https://liga/")], [(c["n"], c["proof"]) for c in st["found"].values()])


class EventsTest(unittest.TestCase):
    A = staticmethod(lambda title, kind, name, start=NOW + 1800, sure=True, league="": sw.airing(start, start + 7200, title, league, "Futebol", kind, name, "https://x/" + name, sure))

    def test_one_match_with_its_sources_and_only_the_free_ones_go_to_the_app(self):
        evs = sw.events([self.A("EM DIRETO 🔴 BOXING DAY HULL CITY X LIVERPOOL | PREMIER LEAGUE", "youtube", "LiveModeTV", NOW + 600), self.A("Hull City – Liverpool", "paid", "DAZN"),
                         self.A("Celta B – Eldense", "paid", "DAZN"), self.A("Celta – Eldense", "dazn", "DAZN2")], {}, NOW)
        self.assertEqual(["Hull City – Liverpool", "Celta B – Eldense", "Celta – Eldense"], [e["title"] for e in evs])
        self.assertEqual([["LiveModeTV"]], [[x["n"] for x in e["x"]] for e in sw.live(evs)])

    def test_never_free_when_likely_down_refused_or_paid(self):
        for change in ({"k": "paid"}, {"k": "operators"}, {"k": "dazn"}, {"sure": False}, {"state": "down"}, {"state": "refused"}):
            e = sw.events([self.A("A – B", "stream", "RTP")], {}, NOW)[0]
            e["sources"][0].update(change)
            self.assertEqual([], sw.live([e]), change)

    def test_priorities(self):
        t = lambda *a: sw.tier(*(a + ("", ""))[:3])
        self.assertEqual(0, t("Al Ahli – Al Nassr", "Saudi Super Cup"))
        self.assertEqual(0, t("Portugal – País de Gales", "Liga das Nações"))
        self.assertEqual(4, t("Al Nasr – Fanja", "Sultan Cup - Oman"))
        self.assertEqual(1, t("CD Feirense – CD Tondela", "Liga Portugal 2"))
        self.assertEqual(2, t("Jake Paul vs. Doumbe", "Most Valuable Promotions", "Boxe"))
        self.assertEqual(4, t("HULL CITY X LIVERPOOL", "Boxing Day"))
        self.assertEqual((3, 4), (t("Hull City – Liverpool", "Premier League"), t("Bo Rangers – Kallon", "Premier League - Sierra Leone")))

    def test_the_spare_address_takes_over(self):
        st, s = {"played": {}}, {"u": "https://dead", "alts": ["https://spare"]}
        probe = lambda u: {"status": "OK" if u == "https://spare" else "HTTP404"}
        deep = mock.Mock(return_value={"status": "PLAYS", "size": "1280x720", "media": 121, "stalls": 0})
        self.assertEqual("ok", sw.check_stream(st, s, True, NOW, probe, deep))
        self.assertEqual(("https://spare", ["https://dead"]), (s["u"], s["alts"]))
        sw.check_stream(st, s, True, NOW + 900, probe, deep)
        deep.assert_called_once_with("https://spare", 120)  # two minutes, not again before an hour
        dead = lambda u: {"status": "EMPTY"}
        self.assertEqual("down", sw.check_stream(st, s, True, NOW, dead, deep))
        self.assertEqual("waiting", sw.check_stream(st, s, False, NOW, dead, deep))  # an event channel before its event

    def test_a_dead_source_has_the_broadcasters_read_again(self):
        st = {"played": {}, "grids": {"SPORT TV": {"next": NOW + 9000, "fails": 0}, "RTP": {"next": NOW + 9000, "fails": 2}}, "yt": {"c": {"at": NOW, "match": True}}}
        evs = sw.events([self.A("A – B", "stream", "RTP", NOW - 1800)], {}, NOW)
        with mock.patch.object(sw, "log"):
            sw.verify(st, evs, NOW, check=lambda *a: "down")
        self.assertEqual((NOW + 600, NOW + 9000, NOW - 3600), (st["grids"]["SPORT TV"]["next"], st["grids"]["RTP"]["next"], st["yt"]["c"]["at"]))

    def test_nothing_is_published_unless_asked(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(sw, "STATE", Path(d)), mock.patch.dict(sw.os.environ, {"IPTV4FREE_PUBLISH": ""}), \
                mock.patch.object(sw.subprocess, "run", side_effect=AssertionError("git")):
            sw.publish({}, [], NOW)
            self.assertEqual([], json.loads((Path(d) / "sport-live.json").read_text())["events"])


class SitesTest(unittest.TestCase):
    def test_every_site_is_https_and_listed_once(self):
        sites = json.loads((sw.ROOT / "tools/sport_sites.json").read_text("utf-8"))["sites"]
        self.assertEqual(len(sites), len({s["u"] for s in sites}))
        self.assertTrue(all(s["u"].startswith("https://") and s["n"] and s["l"] for s in sites))

    def test_a_pay_match_is_looked_for_again_a_day_three_hours_half_an_hour_before_and_at_the_start(self):
        start = NOW + 30 * sw.HOUR
        paid = {"kind": "match", "title": "Sporting CP – FC Porto", "league": "Liga Portugal", "start": start, "stop": start + 7200, "tier": 1, "sides": [sg.phrases(["Sporting CP"], {}), sg.phrases(["FC Porto"], {})],
                "sources": [{"k": "paid", "n": "SPORT TV1", "u": "x", "sure": True}]}
        def st(): return {"grids": {"SPORT TV": {"at": NOW, "next": NOW + 9e6, "fails": 0, "l": []}, "RTP": {"at": NOW, "next": NOW + 9e6, "fails": 2, "l": []}}, "yt": {"porto": {"at": NOW}, "other": {"at": NOW}}}
        s, names, asked = st(), {"porto": "FC Porto", "other": "UFC"}, []
        for before in (30, 25, 24, 23, 4, 3, 2, 1, 0.5, 0.25, 0, -0.25):
            if sw.look_again(s, [paid], start - before * sw.HOUR, names):
                asked.append(before)
        self.assertEqual([24, 3, 0.5, 0], asked)  # once each, whatever the number of passes
        self.assertEqual((0, NOW), (s["yt"]["porto"]["at"], s["yt"]["other"]["at"]))  # the club's own account, not everybody's
        self.assertEqual(NOW + 9e6, s["grids"]["RTP"]["next"])  # a site that fails keeps its own patience
        shown = {**paid, "sources": paid["sources"] + [{"k": "youtube", "n": "FC Porto", "u": "y", "sure": True}]}
        self.assertFalse(sw.look_again(st(), [shown], start, names))  # somebody already shows it for free

if __name__ == "__main__":
    unittest.main()
