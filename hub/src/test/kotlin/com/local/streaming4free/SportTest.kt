package com.local.streaming4free

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SportTest {
    private val aliases = mapOf("internazionale" to listOf("inter"))

    private fun match(a: String, b: String, start: Long = 10 * 3600_000L) = Sport.Event("1", "soccer/ita.1", "", start, "pre", "", "$a – $b",
        emptySet(), listOf(Sport.phrases(listOf(a), aliases), Sport.phrases(listOf(b), aliases)), false, emptyList(), "")

    // titles of the Portuguese guide (epgshare01 PT1, 2026-12-20)
    @Test
    fun bothTeamsAsThePortugueseGuideWritesThem() {
        assertTrue(Sport.shows(match("Famalicao", "FC Porto"), "Liga Portugal Betclic - Famalicão x FC Porto (Direto)"))
        assertTrue(Sport.shows(match("Man United", "Arsenal"), "Premier League 26/27 - Arsenal x Man. United (Direto)"))
        assertTrue(Sport.shows(match("Internazionale", "Lazio"), "Supercoppa Italiana - Inter Milão x Lazio (Direto)"))
        assertFalse(Sport.shows(match("Famalicao", "FC Porto"), "Liga Portugal Betclic - Rio Ave x FC Porto"))
        val show = Sport.Event("1", "", "", 0, "pre", "", "Campeões Mundiais | DAZN F1", emptySet(), emptyList(), false, emptyList(), "")
        assertFalse("a show without two names is not on every channel", Sport.shows(show, "Jornal Nacional"))
        assertTrue(Sport.shows(show, "Campeões Mundiais - DAZN F1"))
        assertFalse(Sport.shows(match("Real Madrid", "Arsenal"), "Premier League 26/27 - Arsenal x Man. United")) // "real" alone names nobody
    }

    @Test
    fun onAirAfterKickOffNotTheReplay() {
        val e = match("A", "B")
        assertTrue(Sport.onAir(e, Guide.Prog(e.start - 12 * 60_000L, e.start + 2 * 3600_000L, "", "", "")))
        assertFalse(Sport.onAir(e, Guide.Prog(e.start + 6 * 3600_000L, e.start + 8 * 3600_000L, "", "", "")))
    }

    @Test
    fun espnScoreboardAndTeamSchedule() {
        val board = JSONObject("""{"leagues":[{"name":"Saudi Pro League"}],"events":[
          {"id":"1","date":"2027-01-01T16:30Z","status":{"type":{"state":"in","shortDetail":"67'"}},"competitions":[{"competitors":[
            {"homeAway":"away","score":"1","team":{"id":"929","displayName":"Al Hilal"}},
            {"homeAway":"home","score":"2","team":{"id":"817","displayName":"Al Nassr","logo":"https://x/817.png"}}]}]},
          {"id":"2","date":"2027-01-01T18:00Z","status":{"type":{"state":"pre"}},"competitions":[{"competitors":[
            {"homeAway":"home","team":{"id":"5","displayName":"Al Ahli"}},{"homeAway":"away","team":{"id":"6","displayName":"Al Fateh"}}]}]}]}""")
        val ev = Sport.parse(board, "soccer/ksa.1", setOf("817"), emptyMap())
        assertEquals(listOf("1"), ev.map { it.id }) // only Al-Nassr's match of the Saudi league
        assertEquals("Al Nassr 2–1 Al Hilal", ev[0].title)
        assertEquals("Saudi Pro League" to "67'", ev[0].league to ev[0].detail)
        assertEquals("https://x/817.png", ev[0].logo)
        assertEquals(Sport.time("2027-01-01T16:30Z"), ev[0].start)
        val schedule = JSONObject("""{"events":[{"id":"3","date":"2026-12-27T16:00Z","league":{"slug":"afc.champions","name":"AFC Champions League Elite"},
          "competitions":[{"status":{"type":{"state":"pre"}},"competitors":[
            {"homeAway":"home","score":{"displayValue":"0"},"team":{"id":"817","displayName":"Al Nassr"}},
            {"homeAway":"away","team":{"id":"9","displayName":"Al Wasl"}}]}]}]}""")
        val s = Sport.parse(schedule, "soccer/all", null, emptyMap()).single()
        assertEquals("soccer/afc.champions" to "Al Nassr – Al Wasl", s.feed to s.title)
        assertTrue(Sport.shows(s, "AFC Champions League Elite - Al Nassr x Al Wasl (Direto)"))
    }

    @Test
    fun aUfcCard() {
        val ufc = Sport.parse(JSONObject("""{"events":[{"id":"9","date":"2027-01-16T22:00Z","name":"UFC Fight Night: Rodriguez vs. Garcia",
          "competitions":[{}]}]}"""), "mma/ufc", null, emptyMap()).single()
        assertTrue(ufc.card)
        assertTrue(Sport.shows(ufc, "UFC Fight Night: Rodriguez vs. Garcia (Direto)"))
        assertFalse(Sport.shows(ufc, "Boxe: Fury vs. Usyk"))
    }

    // ---------- what the broadcasters announce themselves (their pages of 2026-12-21) ----------

    /** SPORT TV's guide: a flat array whose objects point to its other elements. */
    private val sportTv = """<html><script nonce="x" type="application/json" id="__NUXT_DATA__" data-ssr="true">[
        {"descricao":1,"canal":2,"tipoEmissao":5,"data":6,"duracao":7,"agregador2":8,"modalidade":10},"AL AHLI X AL NASSR - FINAL",
        {"id":3,"nome":4},727,"SPORT.TV1","DIRETO",1798040940000,8760000,{"nome":9},"SAUDI SUPER CUP - FUTEBOL",{"nomeModalidade":11},"FUTEBOL",
        {"descricao":1,"canal":2,"tipoEmissao":13,"data":6,"duracao":7,"agregador2":8,"modalidade":10},"Recorded",
        {"descricao":15,"canal":2,"tipoEmissao":5,"data":6,"duracao":7,"agregador2":16,"modalidade":10},"TARDE INFORMATIVA",{"nome":17},"TARDE INFORMATIVA - INFORMAÇÃO"
        ]</script></html>"""

    @Test
    fun theSaudiSuperCupFinalOnlySportTvAnnounces() {
        val tv1 = Channel("SPORT TV1", "https://sporttv.pt/live/canal/727/SPORT.TV1", app = "sporttv")
        val a = Grids.sportTv(sportTv, listOf(tv1)).single() // not the replay, not the news
        assertEquals(listOf("Al Ahli – Al Nassr - Final", "Saudi Super Cup", "FUTEBOL"), listOf(a.title, a.league, a.sport))
        assertEquals(tv1, a.ch)
        assertEquals(1798040940000 to 1798040940000 + 8760000, a.start to a.stop)
        assertEquals(listOf("Al Ahli", "Al Nassr"), Sport.sides(a.title))
    }

    @Test
    fun daznSaysWhatIsFreeAndWhatIsPayPerView() {
        val day = JSONObject("""{"Tiles":[
          {"Type":"UpComing","Title":"Athletic x Betis","Start":"2026-12-21T20:00:00Z","End":"2026-12-21T22:00:00Z","EventId":"e1","IsPlayForFree":false,"IsLinear":false,
           "EntitlementIds":[],"Competition":{"Title":"LALIGA EA Sports"},"Sport":{"Title":"Futebol"}},
          {"Type":"UpComing","Title":"Jake Paul vs. Doumbe","Start":"2026-12-24T19:00:00Z","End":null,"EventId":"e2","IsPlayForFree":false,"IsLinear":false,
           "EntitlementIds":["or_ppv_e_paul_doumbe","a_a"],"Competition":{"Title":"Most Valuable Promotions"},"Sport":{"Title":"Boxe"}},
          {"Type":"Live","Title":"Jake Paul vs. Doumbe: Treino Aberto","Start":"2026-12-21T14:00:00Z","End":"2026-12-21T16:00:00Z","EventId":"e3","IsPlayForFree":true,"IsLinear":false,
           "EntitlementIds":[],"Competition":{"Title":"Most Valuable Promotions"},"Sport":{"Title":"Boxe"}},
          {"Type":"CatchUp","Title":"Lions @ Vikings","Start":"2026-12-21T01:20:00Z","End":"2026-12-21T04:20:00Z","EventId":"e4","IsLinear":false,"Competition":null,"Sport":null},
          {"Type":"Live","Title":"DAZN 1","Start":"2024-05-23T10:00:00Z","End":"3000-01-01T00:00:00Z","EventId":"e5","IsLinear":true}]}""")
        val l = Grids.dazn(day)
        assertEquals(listOf("Athletic – Betis" to 0, "Jake Paul – Doumbe" to R.string.sl_ppv, "Jake Paul – Doumbe: Treino Aberto" to R.string.sl_account), l.map { it.title to it.cost })
        assertEquals("https://www.dazn.com/pt-PT/fixture/ContentId:e2", l[1].ch.url)
        assertEquals("no end before it starts: a night of boxing lasts", 5 * 3600_000L, l[1].stop - l[1].start)
    }

    @Test
    fun aLikelyBroadcasterIsNeverShownAsConfirmed() {
        val hilal = Programme(Channel("SPORT TV", "https://sporttv.pt/"), Guide.Prog(0, 1, "Al Nassr – Al Hilal", "", ""), likely = true)
        assertEquals("SPORT TV ?", hilal.where)
        assertEquals("SPORT TV", hilal.copy(likely = false).where)
    }

    @Test
    fun aRelayOfTheOwnersListsIsNoSource() {
        val relay = Info(Channel("DAZN 3 Portugal", "http://203.0.113.7/dazn3.m3u8"), 1, "portugal", setOf("Portugal · Sport"), "")
        val rtp = Info(Channel("RTP 1", "https://streaming-live.rtp.pt/x.m3u8", id = "RTP1.pt"), 2, "portugal", setOf("Portugal · TV", "row:live/pt"), "pt")
        val sporttv = Info(Channel("SPORT TV1", "https://sporttv.pt/live/canal/727/SPORT.TV1", access = listOf(Access.SUBSCRIPTION_REQUIRED)), 3, "catalog", setOf("row:sport/por"), "pt")
        assertEquals(listOf(rtp), Sport.official(listOf(relay, rtp, sporttv)))
    }

    @Test
    fun onlyMatchesAndFightsAmongTheYouTubeLives() {
        fun live(title: String, start: Long) = YouTubeLives.Live(Channel("UFC · $title", "https://www.youtube.com/watch?v=x", source = "UFC"), start, title)
        val l = Sport.youtube(listOf(live("EVERY MAIN EVENT FIGHT from 2026", 5), live("RE-AIR Benfica x Porto PREVIOUSLY RECORDED", 0), live("SORTEIO | TAÇA DE PORTUGAL", 0),
            live("JAKE PAUL VS. CEDRIC DOUMBE OPEN WORKOUTS", 0), live("HULL CITY X LIVERPOOL | PREMIER LEAGUE", 900)), 700)
        assertEquals(listOf(Triple("JAKE PAUL VS. CEDRIC DOUMBE OPEN WORKOUTS", 700L, true), Triple("HULL CITY X LIVERPOOL | PREMIER LEAGUE", 900L, false)), l.map { Triple(it.title, it.start, it.onAir) })
        assertEquals("UFC", l[0].ch.title)
    }

    @Test
    fun aProgrammeAndAFixtureAreTheSameEvent() {
        val h = 3600_000L
        val final = match("Al Ahli", "Al Nassr", 20 * h)
        assertTrue(Sport.same(final, 20 * h - 11 * 60_000L, "Al Ahli – Al Nassr - Final"))
        assertTrue(Sport.same(match("Hull City", "Liverpool", 20 * h), 20 * h - 90 * 60_000L, "LiveModeTV · EM DIRETO BOXING DAY HULL CITY X LIVERPOOL | PREMIER LEAGUE")) // YouTube opens early
        assertTrue("one name spelt otherwise, at kick-off", Sport.same(match("Athletic Club", "Real Betis", 20 * h), 20 * h, "Athletic – Betis"))
        assertTrue("on YouTube since an hour nobody states", Sport.same(match("Jake Paul", "Doumbe", 20 * h), 21 * h + h / 2, "JAKE PAUL VS. CEDRIC DOUMBE OPEN WORKOUTS", onAir = true))
        assertFalse("the replay of the evening", Sport.same(final, 25 * h, "Al Ahli – Al Nassr - Final"))
        assertFalse("another match of the hour", Sport.same(final, 20 * h, "Al Ittihad – Al Shabab"))
        assertFalse("the B team", Sport.same(match("Celta Vigo", "Eldense", 20 * h), 20 * h, "Celta Vigo B – Eldense"))
        assertFalse("a night without names is only itself", Sport.same(Sport.Event("1", "", "", 20 * h, "pre", "", "RWS Superfight Night", emptySet(), emptyList(), false, emptyList(), ""), 20 * h, "UFC Fight Night"))
    }

    @Test
    fun boxingFromTheGuidesNotBoxingDay() {
        assertTrue(Sport.BOXING.containsMatchIn("Boxe: Fury vs. Usyk (Direto)"))
        assertTrue(Sport.BOXING.containsMatchIn("DAZN Boxing"))
        assertFalse(Sport.BOXING.containsMatchIn("EM DIRETO BOXING DAY HULL CITY X LIVERPOOL | PREMIER LEAGUE 2026/2027"))
    }
}
