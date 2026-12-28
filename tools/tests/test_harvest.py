import copy
import datetime
import fcntl
import json
import math
import random
import sys
import tempfile
import unittest
from pathlib import Path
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
        self.assertEqual(self.look("Goal.us", "Goal Boxing TV", None, ("Not available in your country",) * 2)[0], "CARD")

    def test_other_work_and_a_loaded_computer_come_first(self):
        self.assertEqual(h.readers(0, 1, 1, 50e9, 8), 6)
        self.assertEqual(h.readers(3, 1, 1, 50e9, 8), 3)
        self.assertEqual(h.readers(0, 1, 18, 50e9, 8), 1)
        self.assertEqual(h.readers(0, 2, 1, 50e9, 8), 1)
        self.assertEqual((h.readers(0, 4, 1, 50e9, 8), h.readers(0, 1, 1, 1e9, 8), h.readers(0, 1, 1, 5e9, 8)), (0, 0, 6))

    def test_a_paused_job_asks_nothing_to_anybody(self):
        with patch.object(h, "room", return_value=(0, "disk")), patch.object(h, "log"), patch.object(h, "here", side_effect=AssertionError("asked")), patch.object(h.ps, "probe_all", side_effect=AssertionError("probed")):
            self.assertEqual(h.play(self.db, self.base, CTX, 1), 0)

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
