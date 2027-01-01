import copy
import datetime
import fcntl
import gzip
import io
import json
import math
import random
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import harvest as h  # noqa: E402
import probe_streams as ps  # noqa: E402
import sources  # noqa: E402

TODAY = datetime.date.today().isoformat()
META = {"Canal.pt": {"id": "Canal.pt", "name": "Canal Um", "country": "PT", "categories": ["general"], "website": "http://canalum.pt/direto"},
        "Goal.us": {"id": "Goal.us", "name": "Goal Boxing TV", "country": "US", "categories": ["sports"], "website": "https://goal.example/live"},
        "Film.us": {"id": "Film.us", "name": "Film Max", "country": "US", "categories": ["movies"], "website": "https://film.example/"},
        "News.pt": {"id": "News.pt", "name": "World News", "country": "PT", "categories": ["news"], "website": "https://news-pt.example/"},
        "News.uk": {"id": "News.uk", "name": "World News", "country": "UK", "categories": ["news"], "website": "https://news-uk.example/"},
        "Fight.us": {"id": "Fight.us", "name": "Fight", "country": "US", "categories": ["sports"], "website": "https://pluto.tv/en/live-tv/fight"},
        "NewsRussian.fr": {"id": "NewsRussian.fr", "name": "Globe Russian", "alt_names": ["Globe по-русски"], "country": "FR", "categories": ["news"], "website": "https://globe.example/"}}
CTX = {"channel_meta": META, "id_of": {}, "speaks": {"Goal.us": "eng"}, "bearers": {"canalum": {"Canal.pt"}, "goalboxing": {"Goal.us"}, "filmmax": {"Film.us"}, "worldnews": {"News.pt", "News.uk"}, "goalboxingtv": {"Goal.us"}, "fight": {"Fight.us"}},
       "written": {i: {h.squeeze(n) for n in h.names(m)} for i, m in META.items()},
       "logos": {"Canal.pt": "https://logo.example/um.png"}, "tenants": {"canalum.pt": ["Canal.pt"], "goal.example": ["Goal.us"]}}
CATALOG = {"rows": [{"cat": "live", "row": "pt", "items": [
    {"n": "Old", "u": "https://old.example/1.m3u8", "id": "Old.pt", "a": ["https://old.example/2.m3u8"]}, {"n": "France 24", "u": "https://f24.example/fr.m3u8", "id": "France24.fr@French", "c": "fr"},
    {"n": "Canal 11", "u": "https://onze.example/1.m3u8", "id": "Canal11.pt", "c": "pt"}]}]}


def entry(name, url, cid="", **more):
    return {"name": name, "url": url, "id": cid, "group": "", "headers": False, "drm": False, **more}


class HarvestTest(unittest.TestCase):
    def setUp(self):
        self.db, self.base = h.database(":memory:"), h.Base(copy.deepcopy(CATALOG))
        self.addCleanup(self.db.close)

    def offer(self, *a, proof=None, **k):
        return h.offer(self.db, self.base, CTX, entry(*a, **k), "https://github.com/x/y", proof)

    def stream(self, key):
        return dict(self.db.execute("select * from streams where url=?", (key,)).fetchone())

    def valid(self, url, cid, name, into="", size="1920x1080", r="11"):
        """A validated stream on a free platform."""
        self.db.execute("insert into streams(key,url,id,name,grp,lang,site,logo,upstream,prio,added,rights,r,played,identity,into_id,valid) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)",
                        (h.cs.url_key(url), url, cid, name, "Sports", "eng", "https://site.example/", "", "https://github.com/x/y", 2, 1, "official platform", r,
                         json.dumps({"at": 1000, "seconds": 120, "status": "PLAYS", "vantage": "home-pt", "size": size}), "picture", into))

    def test_an_entry_becomes_a_candidate_only_when_its_channel_is_known_wanted_and_free(self):
        self.assertEqual(self.offer("Canal Um HD", "https://live.canalum.pt/um.m3u8"), "new")
        s = self.stream("https://live.canalum.pt/um.m3u8")
        self.assertEqual((s["id"], s["lang"], s["prio"], s["rights"], s["logo"]), ("Canal.pt", "por", 0, "broadcaster's own domain", "https://logo.example/um.png"))
        for want, args in {"known": ("Canal Um", "https://live.canalum.pt/um.m3u8"), "unusable": ("Canal Um", "https://live.canalum.pt/x.m3u8?token=1"), "unknown channel": ("Nobody", "https://a.example/x.m3u8"),
                           "off topic": ("Film Max", "https://a.example/f.m3u8"), "relay": ("Canal Um", "https://151.80.18.177/x.m3u8"),
                           }.items():
            self.assertEqual(self.offer(*args), want, args)
        self.assertEqual(self.offer("Old", "https://old.example/2.m3u8"), "known")  # the catalog's spare source
        self.assertEqual(self.offer("Canal Um", "https://live.canalum.pt/um_500.m3u8"), "known")  # a smaller picture of the same stream is no spare
        self.assertEqual(self.offer("Canal Um", "https://live.canalum.pt/b/um.m3u8"), "new")
        self.assertEqual(self.offer("SPORT TV 1", "https://a.example/s.m3u8", "Canal.pt"), "unknown channel")  # a list's wrong id is not believed

    def test_a_name_several_channels_have_does_not_tell_which_one_it_is(self):
        who = lambda name, url, cid="": h.resolve(entry(name, url, cid), CTX)
        self.assertEqual(who("World News", "https://worldnews-nz.amagi.tv/a.m3u8", "News.pt"), "")  # the list's id is a guess
        self.assertEqual(who("World News", "https://live.news-uk.example/a.m3u8"), "News.uk")  # its own domain
        self.assertEqual(who("Canal Um HD", "https://a.example/a.m3u8", "Canal.pt@SD"), "Canal.pt@SD")
        self.assertEqual(h.names(META["NewsRussian.fr"]), ["Globe Russian"])  # not "Globe"
        self.assertEqual(who("Fight", "https://a.example/a.m3u8"), "Fight.us")
        self.assertEqual(who("Fight TV", "https://a.example/a.m3u8"), "")  # another channel
        with patch.dict(META, {"Plus.cm": {"id": "Plus.cm", "name": "Africa+ News", "alt_names": ["Africa Plus News"], "country": "FR", "categories": ["news"], "website": None}}), patch.dict(CTX["bearers"], {"africanews": {"Plus.cm"}}):
            self.assertEqual((who("Africanews", "https://a.amagi.tv/a.m3u8"), who("Africa+ News", "https://a.amagi.tv/a.m3u8")), ("", "Plus.cm"))
        self.assertEqual(who("Fight", "https://a.example/a.m3u8", "Goal.us"), "Fight.us")
        self.assertEqual(who("Goal Boxing", "https://a.example/a.m3u8", "News.pt"), "Goal.us")
        self.assertEqual([h.clean(n) for n in ("US | Fight TV FHD [24/7]", "RTP - 1 (720p)", "Canal 11 HD", "Swerve Combat alt", "One FC via Canela.tv Geo")],
                         ["Fight TV", "RTP - 1", "Canal 11", "Swerve Combat", "One FC"])

    def test_names_a_letter_apart_are_one_channel_but_a_number_makes_another(self):
        self.assertTrue(h.alike("worldoffreesport", "worldoffreesports"))
        self.assertFalse(h.alike("premiersports", "premiersports2") or h.alike("canalgov", "canalgol") or h.alike("fight", "fights"))
        self.valid("https://w1.amagi.tv/a.m3u8", "worldoffreesport.fast", "World of Free Sport")
        self.valid("https://w2.amagi.tv/a.m3u8", "WorldofFreesports.de", "World of Freesports")
        self.assertEqual(len({s["id"] for s in h.chosen(self.db, self.base)}), 1)

    def test_a_shared_name_or_simulcast_does_not_merge_national_feeds(self):
        self.valid("https://a.amagi.tv/a.m3u8", "WorldPokerTour.br", "World Poker Tour")
        self.valid("https://b.amagi.tv/b.m3u8", "WorldPokerTour.fr", "World Poker Tour")
        self.valid("https://c.amagi.tv/c.m3u8", "France24.fr@Arabic", "France 24", into="France24.fr@French")
        self.assertEqual({s["id"] for s in h.chosen(self.db, self.base)}, {"WorldPokerTour.br", "WorldPokerTour.fr"})

    def test_a_free_platforms_channel_no_database_names_keeps_its_own_name_for_sport_and_children_only(self):
        sofast = "https://streams2.sofast.tv/v1/master/1/fight/manifest.m3u8"
        self.assertEqual(self.offer("US | Fight TV HD", sofast, group="Sports"), "new")
        s = self.stream(sofast)
        self.assertEqual((s["name"], s["id"], s["grp"], s["rights"], s["prio"]), ("Fight TV", "fight.fast", "Sports", "official platform", 1))
        self.assertEqual(self.offer("Fight TV", "https://d1.cloudfront.net/fight/a.m3u8", group="Sports"), "unknown channel")  # anybody's server
        self.assertEqual(self.offer("Conflict", "https://conflict-uk-1.amagi.tv/a.m3u8"), "unknown channel")  # no "nfl" in it
        self.assertEqual(self.offer("Matchroom Boxing Geo", "https://matchroom-gb-1.amagi.tv/a.m3u8"), "new")
        self.assertEqual((self.stream("https://matchroom-gb-1.amagi.tv/a.m3u8")["name"], self.stream("https://matchroom-gb-1.amagi.tv/a.m3u8")["geo"]), ("Matchroom Boxing", 1))
        self.assertEqual(self.offer("Old Movies", "https://old-br-1.amagi.tv/a.m3u8", group="Movies"), "unknown channel")
        self.assertEqual(self.offer("Turma da Hora", "https://turma-br-1.amagi.tv/a.m3u8", group="Infantil"), "new")
        self.assertEqual(self.stream("https://turma-br-1.amagi.tv/a.m3u8")["lang"], "por")

    def lined(self, name, url, page="https://platform.example/list", **more):
        """An entry of a free platform's own line-up, as platforms() gives it to offer()."""
        return h.offer(self.db, self.base, CTX, entry(name, url, **{"logo": "", "lined": True, "said": "eng", **more}), page, {"how": "line-up", "page": page, "proved": TODAY})

    def test_scooore_is_not_missed_again(self):
        """2026-12-28: the only free channel that announced Benfica - Sporting live, missed for its address, its name and its lack of a category."""
        link, about = "https://jmp2.uk/stvp-{}", "SCOOORE zeigt die besten internationalen Fußball Top-Spiele Live & Re-Live sowie wöchentliche Highlights"
        self.assertEqual(self.lined("Scooore", link.format("DEBD260000692"), group="Fußball", about=about, number="DEBD260000692"), "new")
        s = self.stream(link.format("DEBD260000692"))
        self.assertEqual((s["id"], s["grp"], s["prio"], s["rights"]), ("scooore.fast", "Sports", 1, "official platform"))
        self.assertEqual(self.lined("Scooore", link.format("ATBD26000124P"), group="Fußball"), "new")  # Austria's and Switzerland's are spares of it, not the same stream
        self.assertEqual(self.offer("SCOOORE", link.format("CHBD2600014C0"), group="Undefined"), "new")  # in somebody's list, without its platform's word
        with patch.dict(META, {"Scooore.de": {"id": "Scooore.de", "name": "Scooore", "country": "DE", "categories": [], "website": None}}), patch.dict(CTX["bearers"], {"scooore": {"Scooore.de"}}):
            self.assertEqual(self.offer("Scooore", link.format("DE1")), "new")  # as iptv-org's database has it: no category
            self.assertEqual((self.stream(link.format("DE1"))["id"], self.stream(link.format("DE1"))["prio"]), ("Scooore.de", 1))

    def test_what_a_list_writes_around_a_name_is_not_the_name(self):
        for said, want in {"Sport: Scooore": "Scooore", "Great Britain:MMA TV": "MMA TV", "09.Bike Mag": "Bike Mag", "Fight Network | EUA 3": "Fight Network", "BBC Top Gear - França": "BBC Top Gear", "DFB Play TV samsung.": "DFB Play TV",
                           "WOW: Women of Wrestling": "WOW: Women of Wrestling", "360 TuneBox": "360 TuneBox", "Man City 24/7": "Man City 24/7", "7. Kanal": "Kanal"}.items():
            self.assertEqual(h.clean(said), want)
        self.assertEqual(self.offer("Action News 5 Memphis", "https://x.wurl.tv/n.m3u8", group="Sports"), "unknown channel")

    def test_a_word_is_known_in_every_spelling_and_language(self):
        for name in ("Scooore", "Goool TV", "Fußball Total", "FÚTBOL", "Solocalcio", "Voetbal International", "TRT Spor", "Fotbollskanalen", "Piłka nożna", "축구 TV", "كرة القدم", "サッカー", "Canal Vôlei", "Σπορ FM"):
            self.assertEqual(h.subject(name), ("sports", "name"), name)
        for name in ("Bigfoot TV", "Golfo TV", "Firefighters", "Box Office Action", "The Great Christmas Light Fight", "Surface", "My Wife And Kids", "Stock Footage"):
            self.assertEqual(h.subject(name), ("", ""), name)
        self.assertEqual((h.squeeze("Fußball"), h.squeeze("Łódź Sørlandet")), ("fussball", "lodzsorlandet"))

    def test_a_channel_without_a_category_is_judged_by_what_its_platform_says(self):
        self.assertEqual(h.subject("RBN", "Calcio"), ("sports", "heading"))
        self.assertEqual(h.subject("Terra X", "", "Live-Fußballspiele, Bundesliga und Champions League"), ("sports", "description"))
        self.assertEqual(h.subject("Boston 25", "News", "Local news, sport and weather"), ("", ""))
        self.assertEqual((h.subject("Eins", events=3), h.subject("Eins", events=2)), (("sports", "guide"), ("", "")))
        self.assertEqual(self.lined("RBN", "https://jmp2.uk/stvp-IT1", group="Calcio"), "new")
        self.assertEqual(self.stream("https://jmp2.uk/stvp-IT1")["grp"], "Sports")
        self.assertEqual(self.lined("Kakao", "https://jmp2.uk/stvp-DE9", group="Entertainment", about="Shows"), "unknown channel")
        self.assertEqual(self.lined("Cuisine", "https://jmp2.uk/stvp-FR9", group="Lifestyle", said="fra"), "new")  # any kind in French and Portuguese...
        self.assertEqual(self.lined("Polar", "https://jmp2.uk/stvp-FR8", group="Séries", said="fra"), "off topic")  # ...but films and series
        self.assertEqual([self.lined(n, f"https://jmp2.uk/stvp-KR{i}", group="스포츠", number=f"KR{i}") for i, n in enumerate(("힙으뜸", "요가소년"))], ["new", "new"])
        self.assertEqual({r[0] for r in self.db.execute("select id from streams where url like '%-KR%'")}, {"kr0.fast", "kr1.fast"})  # names no Latin letter writes are not one channel

    def test_a_generalist_is_wanted_once_the_guides_show_it_airing_sport(self):
        meta = {"id": "Eins.de", "name": "Eins", "country": "DE", "categories": ["general"]}
        self.assertEqual((h.focus(meta, "deu"), h.focus(meta, "deu", 3), h.focus({**meta, "categories": ["movies"]}, "deu", 9)), (None, 2, None))
        for title, want in {"Fußball: Bayern vs. Dortmund": True, "Türkiye Kupasi: Adana - Amed": True, "LIVE Fußball": True, "Olive et Tom, champions de foot": False, "Fight To Survive": False}.items():
            self.assertEqual(bool(h.EVENT.search(h.fold(title))), want, title)
        page = "<channel id='1'></channel><channel id=\"eins\"><display-name>Eins HD</display-name></channel>" + "".join(
            f'<programme start="2026122920{i}000 +0100" channel="eins"><title>Bundesliga {i}</title><sub-title>Live</sub-title></programme>' for i in range(3))
        with patch.object(ps.OPENER, "open", return_value=io.BytesIO(gzip.compress(page.encode()))):
            read = list(sources.guide("https://guide.example/de.xml.gz"))
        self.assertEqual(read[0], ("eins", "Eins HD", "20261229200000 +0100", "Bundesliga 0 Live"))
        ctx = {**CTX, "channel_meta": {**META, "Eins.de": meta}, "bearers": {"eins": {"Eins.de"}}}
        def broken():
            raise zlib.error("incorrect header")
            yield
        with patch.object(sources, "DIRECTORIES", [SimpleNamespace(guide=broken)]), patch.object(sources, "GUIDES", {"de": "x"}), patch.object(sources, "guide", return_value=read), patch.object(h, "log"):
            h.guides(self.db, self.base, ctx, 10 * h.DAY)
        self.assertEqual(ctx["events"], {"Eins.de": 3})
        with patch.object(sources, "DIRECTORIES", []), patch.object(sources, "GUIDES", {}), patch.object(h, "log"):
            h.guides(self.db, self.base, ctx, 20 * h.DAY)
        self.assertEqual(ctx["events"], {"Eins.de": 3})  # a week without sport does not make it forgotten

    def test_a_platforms_address_loses_its_adverts_and_keeps_its_channel(self):
        self.assertEqual(sources.bare("https://stream.ads.ottera.tv/playlist.m3u8?network_id=13952&did=[DEVICE_ID]&avod=1"), "https://stream.ads.ottera.tv/playlist.m3u8?network_id=13952")
        self.assertEqual(sources.bare("https://a.amagi.tv/x/playlist.m3u8?ads.token=1&channel_id=[ID]"), "https://a.amagi.tv/x/playlist.m3u8")
        self.assertEqual(sources.bare("https://jmp2.uk/stvp-AT1#fb:somebody"), "https://jmp2.uk/stvp-AT1")
        self.assertEqual(sources.bare("https://jmp2.uk/plu-63a0e33a45264d000850ed7e-alt.m3u8"), "https://jmp2.uk/plu-63a0e33a45264d000850ed7e.m3u8")
        self.assertEqual([h.platform(u) for u in ("https://jmp2.uk/stvp-AT1", "https://jmp2.uk/sam-AT1.m3u8", "https://epg.provider.plex.tv/library/parts/5e20-68a7.m3u8", "https://notsamsungtv.plus/x")], [True, False, True, False])
        self.assertEqual(self.offer("Goal Boxing TV", "http://a.wurl.tv/goal/playlist.m3u8?did=%5BID%5D", headers=True), "new")
        self.assertTrue(self.stream("https://a.wurl.tv/goal/playlist.m3u8")["rights"])
        two = [f"https://cdn1.cloudfront.net/hls/master.m3u8?ads.xumo_channelId={i}" for i in (1, 2)]
        self.assertEqual([self.lined("Fight Club TV", u) for u in two], ["new", "new"])  # one path, two channels' numbers
        self.assertEqual({self.stream(u)["rights"] for u in two}, {"official platform"})
        self.assertEqual(self.offer("Fight Club TV", "https://cdn1.cloudfront.net/hls/master.m3u8?ads.xumo_channelId=3"), "unusable")  # the same CDN on a list's word alone
        self.lined("DAZN 1", "https://jmp2.uk/stvp-DE7", group="Sport")
        self.assertEqual(self.stream("https://jmp2.uk/stvp-DE7")["rights"], "")  # a pay brand never
        old = {**h.candidate(self.stream(two[0])), "proof": {"how": "line-up", "date": "2026-01-01", "id": "x"}}
        self.assertEqual(h.GATE.rights(old), "")  # nor a line-up read long ago

    def test_a_channel_the_catalog_has_under_another_spelling_is_not_a_new_one(self):
        self.assertEqual(h.signature("beIN SPORTS XTRA en Español"), h.signature("The BeIN Sports Xtra Espanol TV"))
        self.assertNotEqual(h.signature("Premier Sports 2"), h.signature("Premier Sports"))
        base = h.Base({"rows": [{"cat": "sport", "row": "int", "items": [{"n": "beIN Sports Xtra en Español", "u": "https://x.example/1.m3u8", "id": "Xtra.us"}, {"n": "Golazo Network", "u": "https://x.example/2.m3u8", "id": "Golazo.us"}]}]})
        self.assertEqual([i["n"] for i in base.near("CBS Sports Golazo Network")], ["Golazo Network"])
        self.assertEqual(base.near("Tennis Channel"), [])
        self.assertEqual(base.find("xtra.fast", "The Xtra beIN Sports Espanol")[0]["id"], "Xtra.us")  # look() then wants the same sound, or it is "other"
        s = {"key": "k", "url": "https://jmp2.uk/stvp-US8", "id": "cbsgolazo.fast", "name": "CBS Sports Golazo Network", "identity": "", "how": "line-up", "site": ""}
        played = {"status": "PLAYS", "media": 120, "silent": 0, "frozen": 0, "black": 0}
        for same, told in ((True, ("picture", "Golazo.us")), (False, ("", ""))):  # not the same sound: a look decides
            with patch.object(h.cs, "variant", return_value=("v", "a", True)), patch.object(h, "ffmpeg"), patch.object(h, "read_text", return_value=[]), patch.object(h.logos, "logo", return_value=None), \
                    patch.object(h, "on_picture", return_value=True), patch.object(h, "same_sound", return_value=same), tempfile.TemporaryDirectory() as d, patch.object(h, "FRAMES", Path(d)):
                r = h.look(s, played, base, CTX)
                self.assertEqual((r["identity"], r.get("into", "")), told)
        with patch.object(h.cs, "variant", return_value=("v", "a", True)), patch.object(h, "ffmpeg"), patch.object(h, "read_text", return_value=[]), patch.object(h.logos, "logo", return_value=None), \
                patch.object(h, "on_picture", return_value=False), tempfile.TemporaryDirectory() as d, patch.object(h, "FRAMES", Path(d)), patch.object(h, "LOGOS", Path(d)):
            self.assertEqual(h.look({**s, "name": "Fight Eins"}, played, base, CTX)["identity"], "")  # a line-up says where it comes from, not what is on the screen

    def test_a_waiting_screen_is_not_the_channel(self):
        s = {"key": "k", "url": "https://jmp2.uk/stvp-DE1", "id": "scooore.fast", "name": "Scooore", "identity": "", "how": "line-up", "site": ""}
        played = {"status": "PLAYS", "media": 120, "silent": 0, "frozen": 0, "black": 0}
        for seen, status in ((["1 1\tscooore\n2 2\tBLEIB DRAN"] * 4, "CARD"), (["1 1\tplutotv"] * 4, "CARD"), (["1 1\tscooore\n1 9\tWERBUNG"] * 2 + ["1 1\tscooore\n5 5\t44:10"] * 2, None)):
            with patch.object(h.cs, "variant", return_value=("v", "a", True)), patch.object(h, "ffmpeg"), patch.object(h, "read_text", return_value=seen), patch.object(h.logos, "logo", return_value=None), \
                    tempfile.TemporaryDirectory() as d, patch.object(h, "FRAMES", Path(d)), patch.object(h, "LOGOS", Path(d)):
                self.assertEqual(h.look(s, played, self.base, CTX).get("status"), status)

    def test_what_appears_on_a_platform_and_what_moves_are_told(self):
        def line_up(*channels):
            a = SimpleNamespace(name="LG Channels DE", url="https://lists.example/delg.m3u", said="deu", entries=lambda refresh: [entry(n, u, logo="") for n, u in channels])
            return patch.object(sources, "COUNTRIES", [a])
        with patch.object(sources, "DIRECTORIES", []), patch.object(h, "log"):
            with line_up(("Fight Eins", "https://a.amagi.tv/1.m3u8")):
                h.platforms(self.db, self.base, {**CTX, "events": {}}, 10 * h.DAY)
            self.assertEqual((h.get(self.db, "lineup")["fresh"], h.get(self.db, "lineup")["moved"]), ([], []))  # the first reading is no news
            with line_up(("Fight Eins", "https://b.amagi.tv/9.m3u8"), ("Tennis Neu", "https://a.amagi.tv/2.m3u8")):
                h.platforms(self.db, self.base, {**CTX, "events": {}}, 11 * h.DAY)
        self.assertEqual((h.get(self.db, "lineup")["fresh"], h.get(self.db, "lineup")["moved"]), (["Tennis Neu (LG Channels DE)"], ["Fight Eins (LG Channels DE)"]))
        self.assertEqual(h.get(self.db, "moved"), [h.cs.url_key("https://b.amagi.tv/9.m3u8")])

    def test_a_repository_taken_whole_is_read_for_every_kind_and_what_changes_there_is_told(self):
        org, film = "https://github.com/iptv-org/iptv", "https://film-1.amagi.tv/a.m3u8"
        self.assertEqual(self.offer("Film Max", film), "off topic")
        self.assertEqual(h.offer(self.db, self.base, CTX, entry("Film Max", film, whole=True), org), "new")
        self.assertEqual((self.stream(film)["prio"], self.stream(film)["rights"]), (4, "official platform"))
        self.assertEqual([h.rest({"country": c, "categories": k}, "eng") for c, k in (("PT", ["movies"]), ("BR", ["shop"]), ("FR", ["series"]), ("DE", []), ("DE", ["xxx"]))], [0, 2, 3, 4, None])
        self.assertIsNone(h.rest({"country": "PT", "is_nsfw": True}, "por"))
        self.assertEqual(h.offer(self.db, self.base, CTX, entry("Nobody Knows", "https://nobody-1.amagi.tv/a.m3u8", whole=True), org), "new")  # on a platform, under its own name
        self.assertEqual(h.offer(self.db, self.base, CTX, entry("Nobody Knows", "https://nobody.example/a.m3u8", whole=True), org), "unknown channel")

        def reading(day, *lines):
            with patch.object(sources.IptvOrgWhole, "entries", lambda a, refresh: [entry(n, u, i) for n, u, i in lines]), patch.object(h, "log"):
                h.whole(self.db, self.base, CTX, day * h.DAY)
            return self.db.execute("select what, name, url from changes where at=? order by what, url", (day * h.DAY,)).fetchall()
        one, two = "https://live.canalum.pt/one/a.m3u8", "https://live.canalum.pt/two/a.m3u8"
        self.assertEqual(reading(10, ("Canal Um [Not 24/7]", one.replace("https", "http"), "Canal.pt"), ("Fight", "https://f-1.amagi.tv/a.m3u8", "Fight.us")), [])  # the first is no news
        self.db.execute("update streams set r='0', next=99 where url=?", (one,))
        self.assertEqual([tuple(r) for r in reading(11, ("Canal Um", one.replace("https", "http"), "Canal.pt"), ("Goal", "https://g-1.amagi.tv/a.m3u8", "Goal.us"))],
                         [("appeared", "Goal", "https://g-1.amagi.tv/a.m3u8"), ("edited", "Canal Um", one), ("left", "Fight", "https://f-1.amagi.tv/a.m3u8")])
        self.assertEqual(self.stream(one)["next"], 0)  # it failed, its line changed: played again
        self.assertEqual([tuple(r)[0] for r in reading(12, ("Canal Um", two, "Canal.pt"), ("Goal", "https://g-1.amagi.tv/a.m3u8", "Goal.us"), ("Fight", "https://f-1.amagi.tv/a.m3u8", "Fight.us"))], ["came back", "left", "moved"])
        self.assertEqual(h.get(self.db, "whole")["moved"], [h.cs.url_key(two)])

    def test_an_app_that_sells_nothing_of_its_own_gives_no_right(self):
        """2026-12-29: all 18 044 lines of a list of the VAVOO app go to its own relay of pay channels, under the app's own signature."""
        self.assertEqual(self.offer("Canal Um", "https://vavoo.to/play/51258455/index.m3u8"), "relay")
        self.assertIn(self.offer("Canal Um", "https://vavoo.to/play/51258455/index.m3u8", headers=True), ("unusable", "relay"))

    def test_a_domain_that_carries_the_channels_name_counts_from_iptv_org_only(self):
        c = {"name": "Noroc TV", "id": "NorocTV.md", "group": "Music", "url": "https://live.noroc.tv/a.m3u8", "site": "", "headers": False, "drm": False}
        self.assertEqual(h.GATE.rights({**c, "upstream": "https://github.com/x/y"}), "")
        self.assertEqual(h.GATE.rights({**c, "upstream": "https://github.com/iptv-org/iptv"}), "own domain")
        self.assertEqual(h.GATE.rights({**c, "group": "Movies", "upstream": "https://github.com/iptv-org/iptv"}), "")  # nothing shows who holds the films
        self.assertEqual(h.GATE.rights({**c, "url": "https://noroc.cloudfront.net/a.m3u8", "upstream": "https://github.com/iptv-org/iptv"}), "")  # anybody's server
        self.assertEqual(h.GATE.rights({**c, "name": "HBO", "url": "https://hbo-1.amagi.tv/a.m3u8", "group": "Movies"}), "")

    def test_lists_are_read_again_when_the_rules_change(self):
        self.db.execute("insert into repos(name, pushed, seen, checked) values('a/b', '1', '1', 5)")
        self.db.execute("insert into blobs values('sha')")
        read = []
        with patch.object(h, "gh", return_value=None), patch.object(h, "playlists", side_effect=lambda r, seen: read.append((r["name"], set(seen))) or ([], 0, [])):
            h.github(self.db, self.base, CTX, 10 * h.DAY)
            h.github(self.db, self.base, CTX, 10 * h.DAY)
        self.assertEqual(read, [("a/b", set())])  # once, everything; then only what changed

    def test_a_repository_is_not_read_when_the_quota_is_spent(self):
        said = lambda text: patch.object(h, "run", return_value=SimpleNamespace(returncode=1, stdout=text, stderr=""))  # noqa: E731
        with said('{"message": "API rate limit exceeded for user ID 1."}'):  # whatever the counter of rate_limit says
            self.assertIsNone(h.playlists({"name": "a/b", "branch": "main"}, set()))
        with said('{"message": "Not Found"}'):
            self.assertEqual(h.playlists({"name": "a/b", "branch": "main"}, set()), ([], 0, []))  # deleted or empty: read, nothing there
        self.db.execute("insert into repos(name, pushed) values('a/b', '1')")
        with patch.object(h, "gh", side_effect=h.Spent), patch.object(h, "playlists", return_value=None):
            h.github(self.db, self.base, CTX, 10 * h.DAY)
        self.assertEqual(self.db.execute("select checked from repos").fetchone()[0], 0)

    def test_a_shared_server_needs_the_channels_own_page_and_a_platform_does_not(self):
        cdn = "https://d1.cloudfront.net/goal.m3u8"
        self.assertEqual(self.offer("Goal Boxing TV", cdn), "new")
        self.assertEqual(self.stream(cdn)["rights"], "")
        self.assertEqual(self.offer("Goal Boxing TV", cdn, proof={"how": "stream", "page": "https://goal.example/live", "proved": TODAY}), "new")
        self.assertEqual(self.stream(cdn)["rights"], "exact stream shown by broadcaster")
        self.offer("Goal Boxing TV", "https://goal-x.amagi.tv/playlist.m3u8")
        self.assertEqual(self.stream("https://goal-x.amagi.tv/playlist.m3u8")["rights"], "official platform")
        old = {**self.stream(cdn), "proved": (datetime.date.today() - datetime.timedelta(days=40)).isoformat()}
        self.assertEqual(h.rights(old), "")  # a page is read again within the month

    def test_only_two_clean_minutes_with_picture_and_sound_pass(self):
        good = {"status": "PLAYS", "media": 120.0, "silent": 3, "frozen": 0, "black": 0}
        self.assertTrue(h.passes(good))
        for bad in ({"status": "OK"}, {"status": "UNSTABLE"}, {"media": 60}, {"silent": 100}, {"frozen": 90}, {"media": None}):
            self.assertFalse(h.passes({**good, **bad}), bad)

    def test_a_working_stream_without_a_recognised_channel_is_not_valid_and_two_failures_end_it(self):
        self.offer("Canal Um", "https://live.canalum.pt/um.m3u8")
        good, get = {"status": "PLAYS", "media": 120.0, "size": "1280x720"}, lambda: self.stream("https://live.canalum.pt/um.m3u8")
        h.record(self.db, get(), good, 1000, {"identity": ""})
        self.assertEqual((get()["valid"], get()["r"], get()["next"]), (0, "1", 1000 + 6 * h.HOUR))
        h.record(self.db, get(), good, 2000, {"identity": "picture"})
        self.assertEqual((get()["valid"], get()["first_valid"], json.loads(get()["played"])["size"]), (1, 2000, "1280x720"))
        h.record(self.db, get(), {"status": "HTTP404"}, 3000)
        self.assertEqual((get()["valid"], get()["next"]), (1, 3000 + 6 * h.HOUR))
        h.record(self.db, get(), good, 4000, {"status": "CARD"})  # plays, but only a notice
        self.assertEqual((get()["valid"], get()["status"], get()["next"]), (0, "CARD", 4000 + h.DAY))
        self.assertEqual(h.later("0000000", 0, 0), 7 * h.DAY)

    def test_the_catalog_knows_a_channel_by_feed_by_channel_and_by_name(self):
        find = lambda *a: (lambda i, same: (i and i["n"], same))(*self.base.find(*a))
        self.assertEqual(find("Old.pt@SD", "Old"), ("Old", True))
        self.assertEqual(find("France24.fr@Arabic", "France 24"), ("France 24", False))
        self.assertEqual(find("Canal11.hn", "Canal 11"), (None, False))  # Honduras
        self.assertEqual(find("New.pt", "New"), (None, False))

    def test_delivery_keeps_three_spare_sources_and_never_doubles_a_channel(self):
        for i in range(6):
            self.valid(f"https://n{i}.amagi.tv/a.m3u8", "New.us", "New", size="1920x1080" if i else "640x360")
            self.valid(f"https://o{i}.amagi.tv/a.m3u8", "Old.pt", "Old", into="Old.pt")
        self.valid("https://f.amagi.tv/a.m3u8", "France24.fr@Arabic", "France 24")  # another feed: neither new nor spare
        self.valid("https://c.amagi.tv/a.m3u8", "Canal11.pt", "Canal 11")  # 4.0 got this channel in the meantime
        got = [(s["into_id"] or s["id"], s["url"]) for s in h.chosen(self.db, self.base)]
        self.assertEqual({k: sum(x == k for x, _ in got) for k, _ in got}, {"New.us": 4, "Old.pt": 2, "Canal11.pt": 1})
        self.assertNotIn(("New.us", "https://n0.amagi.tv/a.m3u8"), got)  # the smallest picture comes last
        self.valid("https://old.example/live/smil:x.smil/playlist.m3u8", "Old.pt", "Old", into="Old.pt")
        self.base.identity["old.pt"]["a"] = ["https://old.example/live/x.smil/manifest.mpd"]
        self.assertNotIn("smil:", str([s["url"] for s in h.chosen(self.db, self.base)]))  # what the catalog has, spelt otherwise
        self.assertEqual(h.folder("https://a.example/app/_definst_/x.stream_720p/playlist.m3u8"), h.folder("https://a.example/app/x.stream/manifest.mpd"))
        self.assertNotEqual(h.folder("https://a.example/live/one/x.m3u8"), h.folder("https://a.example/live/two/x.m3u8"))
        made = [h.entry(s) for s in h.chosen(self.db, self.base)]
        for e in made:
            self.assertTrue(h.GATE.authorised({**e, "headers": False, "drm": False, "logo": ""}), e)  # the catalog's own rule agrees

        catalog = copy.deepcopy(CATALOG)
        rows = {} if hasattr(ps, "row_of") else {"row_of": lambda c: ("sport", "int"), "item_of": lambda c: {"n": c["name"], "u": c["url"], "id": c["id"], "q": c["probe"]["quality"]}}
        with patch.multiple(ps, create=True, **rows) if rows else patch.dict({}):
            self.assertEqual(h.merge(catalog, made), (1, 6))
            self.assertEqual(h.merge(catalog, made), (0, 0))  # twice changes nothing
        old = catalog["rows"][0]["items"]
        self.assertEqual([i["u"] for i in old], [i["u"] for i in CATALOG["rows"][0]["items"]])  # first sources stay
        self.assertEqual((old[0]["a"][0], len(old[0]["a"]), len(old[2]["a"])), ("https://old.example/2.m3u8", 3, 1))
        self.assertEqual([len(i["a"]) for r in catalog["rows"][1:] for i in r["items"]], [3])

    def test_the_same_programme_is_recognised_by_its_sound_whatever_the_delay(self):
        rnd = random.Random(1)
        show, other = ([abs(rnd.gauss(4, 1)) for _ in range(900)] for _ in range(2))
        self.assertGreater(h.likeness(show[200:], [x * 0.8 + rnd.gauss(0, 0.1) for x in show[:700]]), 0.8)
        self.assertLess(h.likeness(show, other), 0.4)
        self.assertEqual(h.likeness([], show), 0)
        tone = b"".join(int(8000 * math.sin(i)).to_bytes(2, "little", signed=True) for i in range(1600))
        self.assertEqual(len(h.envelope(tone)), 2)

    def test_a_name_must_stay_on_the_screen_and_a_notice_is_not_a_channel(self):
        ctx = {"written": {"E.br": {"canaleducacao"}, "R.pt": {"rtp"}, "N.fr": {"globo"}, "P.fr": {"globoportugues"}}}
        seen = lambda cid, *texts: h.on_picture(cid, "", texts, ctx)
        self.assertTrue(seen("E.br", "CANAL EDUCACAO 12:30", "x", "canal educação"))
        self.assertFalse(seen("E.br", "canal educação hoje", "", ""))
        self.assertFalse(seen("R.pt", "RTP", "RTP"))  # too short to be sure
        self.assertFalse(seen("N.fr", "Globo", "GLOBO"))  # it may be Globo Português
        self.assertTrue(seen("P.fr", "Globo Português", "GLOBO PORTUGUÊS"))
        at = lambda *words: "\n".join(f"{x} {y}\t{w}" for x, y, w in words)  # noqa: E731  as tools/ocr.js writes it
        self.assertFalse(seen("R.pt", *(at((90, 8, "RTP"), (20 * n, 50, "RTP")) for n in (1, 2)), at((50, 50, "x"))))  # two pictures are not enough for three letters
        self.assertTrue(seen("R.pt", *(at((90, 8, "RTP"), (20, 50, f"goal {n}")) for n in range(3))))
        self.assertFalse(seen("R.pt", *(at((30 * n, 8, "RTP")) for n in range(3))))  # a banner that moves
        self.assertFalse(seen("R.pt", *(at((90, 8, "RTP Memoria")) for n in range(3))))  # not a word of its own
        self.assertTrue(seen("E.br", "САNАL ЕDUСАСАО", "canal educacac"))  # Cyrillic letters, a letter misread
        self.assertFalse(h.near("premiersports2", "premiersports1"))
        self.assertTrue(h.CARD.search("This channel is not available in your country") and h.CARD.search("Conteúdo não está disponível") and not h.CARD.search("Jornal da Tarde"))

    def test_a_name_loses_its_platform_number_and_its_decorations_and_nothing_else(self):
        for want, given in {"FIFA+": "700 FIFA+", "POP": "2. POP", "TENNIS CHANNEL": "15 | TENNIS CHANNEL", "Women's Sports Network": "7933 - Women's Sports Network", "Toon Goggles": "1009 Toon Goggles H265",
                            "Trace Sports": "Trace Sports 🇺🇸 🟤", "ZooMoo": "ZooMooᴴᴰ 🇺🇸 🟤", "Top Barca": "Top Barca - Link 1", "Horse and Country": "Horse and Country | Reino Unido",
                            "24 Horas": "24 Horas", "6ter": "6ter", "247 Retro TV": "247 Retro TV", "Vevo 90s & 00s": "Vevo 90s & 00s", "MTRSPRT 1": "MTRSPRT 1", "Fight TV": "US | Fight TV FHD [24/7]"}.items():
            self.assertEqual(h.clean(given), want)

    def test_a_generic_name_on_a_platform_is_not_a_channel_of_the_other_end_of_the_world(self):
        ctx = {**CTX, "channel_meta": {"CartoonTV.ao": {"id": "CartoonTV.ao", "name": "Cartoon TV", "country": "AO", "categories": ["kids"]}}, "bearers": {"cartoontv": {"CartoonTV.ao"}, "cartoon": {"CartoonTV.ao"}}}
        self.assertEqual(h.whose("Cartoon TV", "https://x.sofast.tv/a.m3u8", ctx), ("cartoon.fast", "Cartoon TV"))
        self.assertEqual(h.resolve(entry("Cartoon TV", "https://cartoon.ao/a.m3u8"), ctx), "CartoonTV.ao")

    def test_a_lists_heading_does_not_make_a_horror_channel_a_sport_one(self):
        for want, name in {"Movies": "Horror TV", "Documentary": "World War TV", "Music": "Saga Music", "General": "Come Dine With Me", "Sports": "RugbyPass TV"}.items():
            self.assertEqual(h.kind(name, "SPORTS " + name), want)

    def test_numbered_names_filed_before_are_looked_for_again(self):
        url = "https://x.wurl.com/a.m3u8"
        self.valid(url, "700goalboxing.fast", "700 Goal Boxing TV")
        self.db.execute("update streams set valid=0, identity='', next=99")
        with patch.object(h, "log"):
            h.tidy(self.db, self.base, CTX, 1)
        self.assertEqual([self.stream(url)[k] for k in ("name", "id", "next")], ["Goal Boxing TV", "Goal.us", 0])

    def test_a_look_names_a_channel_and_one_the_catalog_has_is_heard_again(self):
        url = "https://x.wurl.com/a.m3u8"
        with tempfile.TemporaryDirectory() as d, patch.object(h, "FRAMES", Path(d)), patch.object(h, "LOGOS", Path(d)):
            for note, want in {"Goal Boxing TV": ("Goal.us", "seen", 1, 99, "Kids"), "Old": ("old.fast", "", 0, 0, "Kids")}.items():
                self.db.execute("delete from streams")
                self.valid(url, "junk.fast", "Junk")
                self.db.execute("update streams set valid=0, identity='', next=99, id='Junk.ao', lang='por'")
                h.seen(self.db, self.base, CTX, h.cs.url_key(url), True, note, "Kids")
                self.assertEqual(self.stream(url)["lang"], "eng")  # not the language of the country its list gave
                self.assertEqual(tuple(self.stream(url)[k] for k in ("id", "identity", "valid", "next", "grp")), want)
            h.seen(self.db, self.base, CTX, h.cs.url_key(url), False, "a card")
            self.assertEqual((self.stream(url)["identity"], self.stream(url)["valid"]), ("wrong", 0))

    def test_an_official_site_gives_streams_of_its_own(self):
        with patch.object(h, "read_site", return_value=({}, {"https://live.canalum.pt/um.m3u8": "https://canalum.pt/direto"})), patch.object(h, "log"), patch.object(h.shutil, "which", return_value=None):
            h.sites(self.db, self.base, {**CTX, "channel_meta": {"Canal.pt": META["Canal.pt"]}}, 10 ** 9)
        self.assertEqual(self.stream("https://live.canalum.pt/um.m3u8")["how"], "stream")

    @unittest.skipIf(h.logos.np is None, "numpy and Pillow")
    def test_a_logo_is_what_stays_while_the_picture_moves(self):
        np, Image = h.logos.np, h.logos.Image
        rnd = np.random.default_rng(1)

        def film(mark, d, bars=False):
            out = []
            for n in range(4):
                a = np.full((270, 480), rnd.integers(0, 200), dtype="uint8")
                x, y = rnd.integers(0, 380), rnd.integers(0, 180)
                a[y:y + 90, x:x + 100] = rnd.integers(0, 255)
                if mark:
                    a[20:50, 400:460] = np.kron(np.array(mark, dtype="uint8") * 255, np.ones((10, 10), dtype="uint8"))
                if bars:
                    a[:, :60] = a[:, -60:] = 0
                out.append(f"{d}/{rnd.integers(1 << 40)}.png")
                Image.fromarray(a).save(out[-1])
            return h.logos.logo(out)
        one, two = [[1, 0, 1, 1, 0, 1], [0, 1, 0, 0, 1, 0], [1, 1, 0, 1, 0, 1]], [[0, 1, 1, 0, 1, 0], [1, 1, 0, 1, 1, 1], [0, 0, 1, 0, 1, 0]]
        with tempfile.TemporaryDirectory() as d:
            self.assertGreater(h.logos.alike(film(one, d), film(one, d)), h.logos.SAME)
            self.assertLess(h.logos.alike(film(one, d), film(two, d)), h.logos.SAME)
            self.assertIsNone(film(None, d, bars=True))

    def look(self, cid, name, sound, texts=("", ""), **more):
        """What look() says of a stream that played, with the pictures' text and the sound comparison given."""
        s = {"key": "k", "url": "https://x.example/a.m3u8", "id": cid, "name": name, "identity": "", "how": "", "site": "", **more}
        with tempfile.TemporaryDirectory() as d, patch.object(h, "FRAMES", Path(d)), patch.object(h, "ffmpeg"), patch.object(h.cs, "variant", return_value=("v", None, True)), \
                patch.object(h, "read_text", return_value=list(texts)), patch.object(h, "same_sound", return_value=sound):
            r = h.look(s, {"status": "PLAYS", "media": 120}, self.base, CTX)
        return r.get("status") or r["identity"], r.get("into")

    def test_a_channel_is_recognised_or_waits_and_another_version_is_neither_new_nor_spare(self):
        self.assertEqual(self.look("Old.pt", "Old", True), ("sound", "Old.pt"))
        self.assertEqual(self.look("Old.pt", "Old", False), ("", ""))  # somebody looks at it
        self.assertEqual(self.look("France24.fr@Arabic", "France 24", False, ("France 24", "FRANCE 24")), ("other", ""))
        self.assertEqual(self.look("France24.fr@Arabic", "France 24", None), ("", ""))  # the catalog's source was silent: no conclusion
        self.assertEqual(self.look("Goal.us", "Goal Boxing TV", None, ("goal boxing TV", "GOAL BOXING TV 2-1")), ("picture", ""))
        self.assertEqual(self.look("Goal.us", "Goal Boxing TV", None), ("", ""))
        self.assertEqual(self.look("Goal.us", "Goal Boxing TV", None, how="stream", site="https://goal.example/live"), ("page", ""))
        own = {"site": "https://goal.example/live", "rights": "broadcaster's own domain"}
        self.assertEqual(self.look("Goal.us", "Goal Boxing TV", None, **own), ("domain", ""))  # its own server, which has no other channel
        self.assertEqual(self.look("Goal.us", "Goal Boxing TV", None, ("Not available in your country",) * 2, **own)[0], "CARD")
        with patch.dict(CTX["tenants"], {"goal.example": ["Goal.us", "Other.us"]}):
            self.assertEqual(self.look("Goal.us", "Goal Boxing TV", None, **own), ("", ""))  # which of the two?
        self.assertEqual(self.look("Goal.us", "Goal Boxing TV", None, ("Not available in your country",) * 2)[0], "CARD")

    def test_other_work_and_a_loaded_computer_come_first(self):
        self.assertEqual(h.readers(0, 1, 1, 50e9, 8), 8)
        self.assertEqual(h.readers(3, 1, 1, 50e9, 8), 5)
        self.assertEqual(h.readers(0, 1, 18, 50e9, 8), 1)
        self.assertEqual(h.readers(0, 2, 1, 50e9, 8), 1)
        self.assertEqual((h.readers(0, 4, 1, 50e9, 8), h.readers(0, 1, 1, 1e9, 8), h.readers(0, 1, 1, 5e9, 8)), (0, 0, 8))
        self.assertEqual((h.readers(0, 1, 1, 50e9, 8, h.BATTERY - 1), h.readers(0, 1, 1, 50e9, 8, h.BATTERY)), (0, 8))
        self.assertEqual((h.charge("Now drawing from 'Battery Power'\n -x\t53%; discharging"), h.charge("Now drawing from 'AC Power'\n -x\t9%; charging"), h.charge("")), (53, 100, 100))

    def test_a_server_that_asks_to_wait_says_nothing_of_the_channel_and_is_asked_slowly(self):
        self.offer("Goal Boxing TV", "https://jmp2.uk/stvp-GB1")
        with patch.object(h, "room", return_value=(3, "")), patch.object(h, "here", return_value="PT"), patch.object(h.cs, "local_network_ok", return_value=True), \
                patch.object(ps, "probe_all", return_value={"https://jmp2.uk/stvp-GB1": {"status": "HTTP429"}}):
            h.play(self.db, self.base, CTX, 1000)
        s = self.stream("https://jmp2.uk/stvp-GB1")
        self.assertEqual((s["r"], s["next"]), ("", 1000 + h.HOUR))
        with patch.object(ps, "_turns", {"lock": ps._turns["lock"]}), patch.object(ps.time, "sleep") as slept, patch.object(ps.time, "monotonic", return_value=50.0):
            for url in ("https://jmp2.uk/stvp-GB1", "https://jmp2.uk/rok-1", "https://a.amagi.tv/a.m3u8"):
                ps.pace(url)
        self.assertEqual([c.args[0] for c in slept.call_args_list], [0.0, ps.PACES["jmp2.uk"]])

    def test_what_was_never_opened_goes_before_what_failed(self):
        s = lambda name, prio, r="", valid=0: {"name": name, "prio": prio, "r": r, "valid": valid, "added": 1}  # noqa: E731
        queue = [(s("spare", 0), True), (s("films", 4), False), (s("kids again", 2, "10"), False), (s("fight again", 1, "0"), False), (s("fight", 1), False), (s("kids", 3), False), (s("delivered", 4, "11", 1), False)]
        self.assertEqual([x["name"] for x, spare in sorted(queue, key=lambda w: h.turn(*w))], ["delivered", "fight", "kids", "fight again", "films", "kids again", "spare"])

    def test_a_paused_job_asks_nothing_to_anybody(self):
        with patch.object(h, "room", return_value=(0, "disk")), patch.object(h, "log"), patch.object(h, "here", side_effect=AssertionError("asked")), patch.object(h.ps, "probe_all", side_effect=AssertionError("probed")):
            self.assertEqual(h.play(self.db, self.base, CTX, 1), 0)

    def test_nothing_is_played_in_the_quiet_hours(self):
        with tempfile.TemporaryDirectory() as d, patch.object(h, "STATE", Path(d)), patch.object(h, "readers", return_value=5):
            self.assertEqual(h.room()[0], 5)
            for hours, n in ((-60, 60), 0), ((60, 120), 5), ((-120, -60), 5):
                Path(d, "quiet").write_text(" ".join(str(h.time.time() + x) for x in hours))
                self.assertEqual(h.room()[0], n)

    def test_one_process_at_a_time(self):
        with tempfile.TemporaryDirectory() as d, patch.object(h, "STATE", Path(d)), open(Path(d, "lock"), "w") as first:
            fcntl.flock(first, fcntl.LOCK_EX)
            with patch.object(h, "one_round", side_effect=AssertionError("ran")), patch("builtins.print"):
                self.assertEqual(h.work(1), 0)

    def test_nothing_unvalidated_feeds_the_catalog(self):
        fed = [a.name for a in sources.PUBLIC]
        self.assertIn("Harvested", fed)
        self.assertFalse({"Doubo", "AuditedPublic"} & set(fed))
        for e in sources.Harvested().entries(False):
            self.assertTrue(e["played"]["status"] == "PLAYS" and e["played"]["seconds"] >= 115 and e["played"]["vantage"] == "home-pt" and e["recognised"], e["url"])


if __name__ == "__main__":
    unittest.main()
