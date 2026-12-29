package com.local.streaming4free

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.io.IOException
import java.util.zip.GZIPOutputStream

/** 3.2: Pluto's own sessions, the catalog downloaded by the TV, JSON lists, the personal guide, official YouTube lives. */
class SourcesTest {
    // ---------- Pluto TV ----------

    @Test fun `a Pluto link of the lists is opened on Pluto's own server`() {
        assertEquals("5f92b625c1ffbc0007e60c37", Pluto.channel("https://jmp2.uk/plu-5f92b625c1ffbc0007e60c37.m3u8"))
        assertNull(Pluto.channel("https://jmp2.uk/stvp-FR200016Y5"))
        assertNull(Pluto.channel("https://example.com/plu-5f92b625c1ffbc0007e60c37.m3u8"))
        val session = JSONObject("""{"servers":{"stitcher":"https://stitcher.example"},"stitcherParams":"country=PT&sid=1","sessionToken":"tok"}""")
        assertEquals("https://stitcher.example/v2/stitch/hls/channel/abc/master.m3u8?country=PT&sid=1&jwt=tok&masterJWTPassthrough=true", Pluto.master("abc", session))
        assertTrue("clientID=me" in Pluto.boot("me"))
    }

    @Test fun `Plex and Rakuten channels are told by their lasting address`() {
        val plex = "https://epg.provider.plex.tv/library/parts/5e20b730f2f8d5003d739db7-66ccac69fdf9cd3a568ef135.m3u8"
        val redBull = "https://www.rakuten.tv/pt/live_channels/red-bull-tv-eu-new#ENG"
        assertTrue(Plex.handles(plex) && Platforms.handles(plex) && Platforms.handles(redBull))
        assertEquals("red-bull-tv-eu-new" to "ENG", Rakuten.channel(redBull))
        assertEquals("ENG", JSONObject(Rakuten.request("red-bull-tv-eu-new", "ENG")).getString("audio_language"))
        for (other in listOf("https://epg.provider.plex.tv/lineups/plex/channels", "https://www.rakuten.tv/es/live_channels/x#ENG", "https://example.com/a.m3u8"))
            assertTrue(other, !Platforms.handles(other) && Platforms.open(other) == null)
    }

    @Test fun `broadcasters' own sites are opened through their player's answer, and a refusal is a failure`() {
        val lci = "https://www.tf1.fr/lci/direct"
        val tvi = "https://video-auth1.iol.pt/live_tvi/live_tvi/playlist.m3u8"
        for (page in listOf(lci, tvi)) assertTrue(page, Platforms.handles(page))
        assertEquals("application/dash+xml", Platforms.mime(lci))
        assertEquals("application/x-mpegURL", Platforms.mime(tvi))
        assertNull(Platforms.mime("https://example.com/a.m3u8"))
        assertTrue(!Platforms.handles("https://www.tf1.fr/tf1/direct") && !Platforms.handles("https://video-auth1.iol.pt/beachcam/bcafife/playlist.m3u8"))
        assertEquals("https://cdn/lci.mpd", Tf1.stream(JSONObject("""{"delivery":{"code":200,"url":"https://cdn/lci.mpd"}}""")))
        assertThrows(IOException::class.java) { Tf1.stream(JSONObject("""{"delivery":{"code":403}}""")) }
        assertThrows(IOException::class.java) { Tf1.stream(JSONObject("""{"delivery":{"code":200,"url":"u","drms":[{"name":"widevine"}]}}""")) }
    }

    @Test fun `franceinfo is asked from its own site's player, for the feed it gives the world`() {
        val page = "https://www.franceinfo.fr/en-direct/tv.html"
        assertTrue(Platforms.handles(page) && !Platforms.handles("https://www.franceinfo.fr/en-direct/radio.html"))
        assertEquals("application/x-mpegURL", Platforms.mime(page))
        fun answer(drm: Boolean) = JSONObject("""{"video":{"drm":$drm,"url":"https://live/monde/index.m3u8?a=1","token":{"akamai":"https://pass/TA?format=json"}}}""")
        assertEquals("https://pass/TA?format=json&url=https%3A%2F%2Flive%2Fmonde%2Findex.m3u8%3Fa%3D1", FranceTv.pass(answer(false)))
        assertThrows(IOException::class.java) { FranceTv.pass(answer(true)) }
    }

    // ---------- the library ----------

    @Test fun `one entry per channel, what does not play here left out`() {
        val catalog = Channel("TVI", "https://official/tvi", id = "TVI.pt")
        val same = Channel("TVI HD", "https://list/tvi", id = "TVI.pt@HD")
        val other = Channel("TVI Reality", "https://list/reality", id = "TVIReality.pt")
        val page = Channel("franceinfo", "https://www.youtube.com/watch?v=abcdefgh")
        val locked = Channel("X", "https://list/x", headers = true)
        val unnamed = listOf(Channel("A", "https://list/a"), Channel("A", "https://list/b")) // no tvg-id: never merged by name
        val all = Library.merge(sequenceOf(Triple(catalog, "catalog", listOf("row:live/pt"))) +
            (listOf(same, other, page, locked) + unnamed).map { Triple(it, "portugal", listOf("Portugal · Favoris")) })
        assertEquals(listOf("TVI", "TVI Reality", "A", "A"), all.map { it.first.title })
        assertEquals(listOf("https://list/tvi"), all[0].first.alts)
        assertEquals("portugal", all[0].second) // still in the owner's list, with its group
        assertEquals(setOf("row:live/pt", "Portugal · Favoris"), all[0].third)
    }

    @Test fun `national channels come first, in their TV's order`() {
        val ids = listOf("Zzz.us", "TVI.pt", "RTP1.pt@SD", "CNews.fr", "TF1.fr", "")
        assertEquals(listOf("TF1.fr", "CNews.fr", "RTP1.pt@SD", "TVI.pt", "Zzz.us", ""), ids.sortedBy(::nationalRank))
    }

    // ---------- downloaded catalog ----------

    private fun catalog(n: Int, at: Long, url: String = "https://x.example/") = JSONObject("""{"checked":"2026-12-20","at":$at,"rows":[{"cat":"live","row":"pt","items":[""" +
        (0 until n).joinToString(",") { """{"n":"C$it","u":"$url$it"}""" } + "]}]}")

    @Test fun `a downloaded catalog replaces the shipped one only when newer and not collapsed`() {
        val shipped = catalog(100, 1000)
        assertNotNull(Catalog.accept(catalog(60, 2000).toString(), shipped))
        assertNull("older", Catalog.accept(catalog(100, 1000).toString(), shipped))
        assertNull("lost more than 40 %", Catalog.accept(catalog(59, 2000).toString(), shipped))
        assertNull("a portal page", Catalog.accept("<html>login</html>", shipped))
        assertNull("no date", Catalog.accept("""{"rows":[]}""", shipped))
        assertNull("addresses the player never opens", Catalog.accept(catalog(100, 2000, "file:///data/").toString(), shipped))
        assertNotNull("a catalog shipped before 3.2 has no date", Catalog.accept(catalog(100, 2000).toString(), catalog(100, 0).apply { remove("at") }))
    }

    @Test fun `every row of the shipped catalog has a title`() {
        val o = JSONObject(File("src/main/assets/catalog.json").readText())
        for (r in o.getJSONArray("rows").objects()) assertTrue("${r.getString("cat")}/${r.getString("row")}", "${r.getString("cat")}/${r.getString("row")}" in ROW_TITLES)
    }

    @Test fun `favourites follow a catalog channel to its new source, and nothing else moves`() {
        val rtp = Channel("My RTP", "https://old/rtp", "https://logo", id = "RTP1.pt@HD")
        val operator = Channel("TVI HD", "http://operator.example/1", id = "TVI.pt", source = "personal") // the user's own list
        val app = APPS.first { it.id == "rtp" }
        val byId = mapOf("rtp1.pt@hd" to Channel("RTP 1", "https://new/rtp", id = "RTP1.pt@HD"), "tvi.pt" to Channel("TVI", "https://new/tvi", id = "TVI.pt"))
        val now = setOf("https://new/rtp", "https://new/tvi")
        assertEquals(listOf(rtp.copy(url = "https://new/rtp"), operator, app), moved(listOf(rtp, operator, app), setOf("https://old/rtp"), now, byId))
        assertEquals(listOf(rtp), moved(listOf(rtp), setOf("https://old/rtp"), now + "https://old/rtp", byId)) // still in the catalog: it stays
        assertEquals(listOf(rtp), moved(listOf(rtp), emptySet(), now, byId)) // never was in it
        val renamed = rtp.copy(url = "https://new/rtp", id = "RTPUm.pt")
        assertEquals(listOf("https://new/rtp"), moved(listOf(rtp), setOf("https://old/rtp"), now, mapOf("https://old/rtp" to renamed)).map { (it as Channel).url }) // its tvg-id was corrected: the old address leads to it
        assertEquals(1, moved(listOf(rtp, rtp.copy(url = "https://new/rtp")), setOf("https://old/rtp"), now, byId).size) // no double
    }

    // ---------- lists: M3U or JSON ----------

    private fun file(text: String) = File.createTempFile("list", ".txt").apply { deleteOnExit(); writeText(text) }

    @Test fun `JSON lists keep names, ids, logos and groups`() {
        val tdt = """{"countries":[{"name":"Spain","ambits":[{"name":"Deportivos","channels":[{"name":"Real Madrid TV","logo":"https://l/a.png","epg_id":"RM.TV",
            "options":[{"format":"m3u8","url":"https://x.example/es.m3u8"},{"format":"rtmp","url":"rtmp://x.example/a"}]}]}]}]}"""
        val rm = parseList(file(tdt), "t").single()
        assertEquals(listOf("Real Madrid TV", "https://x.example/es.m3u8", "https://l/a.png", "Deportivos", "RM.TV"), listOf(rm.title, rm.url, rm.logo, rm.group, rm.id))
        val api = parseList(file("\uFEFF[{\"channel\":\"RTP1.pt\",\"feed\":\"HD\",\"title\":\"RTP 1\",\"url\":\"https://x.example/1.m3u8\",\"referrer\":\"https://r\",\"quality\":null}]"), "t").single()
        assertEquals("RTP1.pt@HD" to true, api.id to api.headers)
        val plain = parseList(file("""{"channels":[{"name":"A","stream":"https://x.example/a","category":"Sport"},{"name":"B","url":"https://x.example/b","drm":"clearkey"},{"name":"C"}]}"""), "t")
        assertEquals(listOf("A" to "Sport"), plain.map { it.title to it.group }) // B needs a key, C has no address
    }

    @Test fun `anything that is neither M3U nor JSON is refused`() {
        for (bad in listOf("<!DOCTYPE html><html></html>", "", "{broken", "not a list")) assertThrows(bad, IOException::class.java) { parseList(file(bad), "t") }
        assertEquals(1, parseList(file("\uFEFF#EXTM3U\n#EXTINF:-1 tvg-id=\"A.fr\",A\nhttps://x.example/a.ts\n"), "t").size)
    }

    @Test fun `the guide a personal list names is used when the app can read it`() {
        assertEquals("https://g.example/a.xml.gz", guideUrl("""#EXTM3U url-tvg="https://g.example/b.xml.xz, https://g.example/a.xml.gz" """))
        assertEquals("http://g.example/epg.php?u=1", guideUrl("""#EXTM3U x-tvg-url="http://g.example/epg.php?u=1""""))
        assertEquals("", guideUrl("#EXTM3U"))
        val xml = "<tv></tv>".toByteArray()
        val gz = java.io.ByteArrayOutputStream().also { o -> GZIPOutputStream(o).use { it.write(xml) } }.toByteArray()
        for (b in listOf(xml, gz)) assertEquals("<tv></tv>", String(Guide.inflated(b.inputStream()).readBytes()))
    }

    @Test fun `a personal guide serves its channels whatever their country`() {
        val ix = Guide.Index().apply { add("my.channel", listOf("My Channel")) }
        val guides = mapOf("personal" to Guide.Parsed(ix, emptyMap()))
        assertEquals("my.channel", Guide.match(Channel("My Channel", "https://x.example/1"), "pt", guides))
        assertEquals("my.channel", Guide.match(Channel("Other", "https://x.example/2", id = "my.channel"), "", guides))
    }

    // ---------- YouTube ----------

    @Test fun `a channel is live when its page points to a video`() {
        assertEquals("gCNeDWCI0vo", YouTubeLives.video("""<head><link rel="canonical" href="https://www.youtube.com/watch?v=gCNeDWCI0vo"></head>"""))
        assertNull(YouTubeLives.video("""<link rel="canonical" href="https://www.youtube.com/channel/UCNye-wNBqNL5ZzHSJj3l8Bg">"""))
    }

    @Test fun `a scheduled live is not on air, and one refused in this country is no source`() {
        fun page(status: String, countries: String) = """"GL":"PT" … "playabilityStatus":{"status":"$status","reason":"…","scheduledStartTime":"1798300800"},
            "videoDetails":{"videoId":"ptbtuz1gIlE","title":"HULL CITY X LIVERPOOL \u0026 \"MAIS\"","x":1},"availableCountries":[$countries]"""
        assertEquals("HULL CITY X LIVERPOOL & \"MAIS\"" to 1798300800000L, YouTubeLives.read(page("LIVE_STREAM_OFFLINE", "\"PT\"")))
        assertEquals(0L, YouTubeLives.read(page("OK", "\"BR\",\"PT\""))?.second)
        assertNull("rights for Brazil only", YouTubeLives.read(page("OK", "\"BR\"")))
        assertNull("refused by YouTube here", YouTubeLives.read(page("UNPLAYABLE", "\"PT\"")))
        assertEquals("Relato do jogo\n\"dérbi\"", YouTubeLives.about(""""videoDetails":{"title":"x","shortDescription":"Relato do jogo\n\"d\u00e9rbi\"","isCrawlable":true}"""))
        assertEquals("the longest one YouTube takes", 5000, YouTubeLives.about(""""shortDescription":"${"é\\n".repeat(2500)}","x":1""").length)
        assertEquals("", YouTubeLives.about("a page without a description"))
    }

    @Test fun `every official YouTube channel comes with its proof`() {
        val l = JSONObject(File("src/main/assets/youtube.json").readText()).getJSONArray("channels").objects()
        assertTrue(l.size > 60)
        assertEquals(l.size, l.map { it.getString("c") }.toSet().size)
        for (o in l) {
            assertTrue(o.getString("n"), Regex("UC[\\w-]{22}").matches(o.getString("c")))
            assertTrue(o.getString("n"), o.getString("g") in setOf("sport", "news", "docs", "kids"))
            assertTrue(o.getString("n"), o.getString("proof").let { it.startsWith("https://") || it == "verified badge" })
        }
    }

    // ---------- registry ----------

    @Test fun `every official app the registry names is known, and every status has a label`() {
        val l = JSONObject(File("src/main/assets/registry.json").readText()).getJSONArray("channels").objects()
        for (o in l) {
            o.optString("app").ifEmpty { null }?.let { id -> assertTrue(id, APPS.any { it.id == id }) }
            for (a in o.getJSONArray("access").strings()) assertTrue(a, Access.entries.any { it.name == a })
        }
        assertTrue(OPERATORS.all { id -> APPS.any { it.id == id } })
        assertTrue(listOf("sporttv", "dazn", "bein", "canalplus", "eurosport", "rmcsport", "espn", "skysports", "tntsports", "portugal", "france").all { g -> l.any { it.getString("group") == g } })
    }

    // ---------- channels live round the clock on YouTube ----------

    @Test fun `a permanent YouTube channel opens its live of the moment, and a marathon is not the channel`() {
        val o = JSONObject("""{"permanent":[{"n":"Telefe","c":"UCHc3el42hXKKhjs_1vzWk9A","l":"es","proof":"x"},{"n":"Boomerang France","c":"UC0123456789012345678901","l":"fr","loop":true,"proof":"y"}]}""")
        val (antenna, loop) = YouTubeLives.permanent(o)
        assertEquals("https://www.youtube.com/channel/UCHc3el42hXKKhjs_1vzWk9A/live", antenna.ch.url)
        assertTrue(antenna.ch.isYouTube && !antenna.loop && loop.loop)
        assertTrue(YouTubeLives.permanent(JSONObject("{}")).isEmpty())
    }

    @Test fun `every permanent channel shipped says who it is and what proves it`() {
        val l = JSONObject(File("src/main/assets/youtube.json").readText()).optJSONArray("permanent")?.objects().orEmpty()
        for (o in l) {
            assertTrue(o.getString("n"), Regex("UC[\\w-]{22}").matches(o.getString("c")) && o.getString("l").length == 2 && o.getString("proof").isNotEmpty() && o.getString("n").isNotBlank())
        }
        assertEquals(l.size, l.map { it.getString("c") }.toSet().size)
    }
}
