package com.local.streaming4free

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Regressions for the fixes of December 2026 (measured from the home line, see tools/check_streams.py). */
class PlaybackFixesTest {
    @Test fun unknownHostBeforeThePictureIsAGoneServerNotANetworkHiccup() {
        assertEquals(Kind.NOT_FOUND, classify(2001, unknownHost = true))
        assertEquals(Kind.LOCAL_NETWORK, classify(2001, offline = true, unknownHost = true)) // the TV's own DNS
        assertEquals(Kind.NETWORK, classify(2001, unknownHost = true, played = true)) // it played: a passing failure
    }

    @Test fun anEndedPlaylistGoesStraightToTheNextSourceAndIsDead() {
        assertEquals(Step.Next(1), Recovery(2).fail(Kind.ENDED, false, 0))
        assertEquals(Step.GiveUp, Recovery(1).fail(Kind.ENDED, false, 0))
        assertTrue(Kind.ENDED.dead)
        assertFalse(Kind.ENDED.transient)
        assertEquals(Health(failAt = 5, kind = Kind.ENDED, fails = 1), Health.decode(Health(failAt = 5, kind = Kind.ENDED, fails = 1).encode()))
    }

    @Test fun aSourceDroppingSixTimesInTenMinutesLeavesForTheNextOne() {
        val r = Recovery(2)
        var t = 0L
        val steps = (0 until 6).map { r.ready(t); t += 30_000; r.fail(Kind.NETWORK, true, t) }
        assertTrue(steps.take(5).all { it is Step.Retry })
        assertEquals(Step.Next(1), steps[5])
    }

    @Test fun dropsSpreadOverMoreThanTenMinutesKeepTheSource() {
        val r = Recovery(2)
        var t = 0L
        repeat(10) { r.ready(t); t += 150_000; assertTrue(r.fail(Kind.NETWORK, true, t) is Step.Retry) }
    }

    @Test fun withoutAnotherSourceADroppingStreamKeepsPlaying() {
        val r = Recovery(1)
        var t = 0L
        repeat(10) { r.ready(t); t += 30_000; assertEquals(Step.Retry(1000, 0, true), r.fail(Kind.NETWORK, true, t)) }
    }
}

class StateTest {
    @Test fun aChannelIsAsGoodAsWhatThePlayerWillPlay() {
        assertEquals(State.PLAYS, State.best(State.PLAYS) { error("never asked while its own address plays") })
        assertEquals(State.PLAYS, State.best(State.DOWN) { listOf(State.UNKNOWN, State.PLAYS) }) // RTP 2 of an old list, 2026-12-21
        assertEquals(State.UNSTABLE, State.best(State.DOWN) { listOf(State.DOWN, State.UNSTABLE) })
        assertEquals(State.UNKNOWN, State.best(State.DOWN) { listOf(State.UNKNOWN) }) // tried, never measured: no verdict
        assertEquals(State.DOWN, State.best(State.DOWN) { emptyList() })
    }
}

class CheckedTest {
    private val day = Health.DAY

    @Test fun urlKeyIsTheSameAsThePythonChecker() {
        assertEquals("0456c9d924a3", urlKey("https://example.com/live/a.m3u8")) // tools/tests/test_check_streams.py
    }

    @Test fun aCheckCountsForAWeekAndNeverFromTheFuture() {
        val c = Checked("home-pt", 10 * day, mapOf(urlKey("a") to "PLAYS", urlKey("b") to "HTTP404", urlKey("c") to "UNSTABLE"))
        assertEquals(true, c.works("a", 11 * day))
        assertEquals(false, c.works("b", 11 * day))
        assertEquals(true, c.works("c", 11 * day))
        assertNull(c.works("z", 11 * day))
        assertNull(c.works("a", 18 * day))
        assertNull(c.works("a", 9 * day))
    }

    @Test fun theNewestCheckThatKnowsTheUrlWinsExceptAFailureSeenAbroad() {
        val old = Checked("home-pt", 1 * day, mapOf(urlKey("a") to "PLAYS", urlKey("b") to "PLAYS", urlKey("d") to "HTTP403"))
        val ci = Checked("github-actions", 2 * day, mapOf(urlKey("a") to "EMPTY", urlKey("c") to "HTTP404", urlKey("d") to "OK"))
        assertEquals("home-pt", Checked.latest(listOf(old, ci), "a", 3 * day)?.vantage) // RTP gives an empty playlist outside Portugal
        assertEquals("home-pt", Checked.latest(listOf(old, ci), "b", 3 * day)?.vantage)
        assertEquals("github-actions", Checked.latest(listOf(old, ci), "c", 3 * day)?.vantage)
        assertEquals("github-actions", Checked.latest(listOf(old, ci), "d", 3 * day)?.vantage)
        assertEquals("github-actions", Checked.latest(listOf(old, ci), "a", 8 * day + 1)?.vantage) // the home check is over a week old
        assertNull(Checked.latest(listOf(old, ci), "z", 3 * day))
        val home = Checked("home-pt", 2 * day, mapOf(urlKey("c") to "HTTP404"))
        assertEquals(2 * day, Checked.latest(listOf(home, Checked("github-actions", 1 * day, mapOf(urlKey("c") to "OK"))), "c", 3 * day)?.at)
    }

    @Test fun theLastRealPlaybackSaysPlaysOrUnstable() {
        val played = Checked("home-pt", 1 * day, mapOf(urlKey("a") to "PLAYS", urlKey("b") to "UNSTABLE", urlKey("c") to "PLAYS"))
        val again = Checked("home-pt", 2 * day, mapOf(urlKey("a") to "UNSTABLE", urlKey("b") to "OK"))
        val l = listOf(played, again)
        assertEquals("UNSTABLE", Checked.played(l, "a", 3 * day)) // the newer playback
        assertEquals("a later probe only answered: the playback stands", "UNSTABLE", Checked.played(l, "b", 3 * day))
        assertEquals("PLAYS", Checked.played(l, "c", 3 * day))
        assertNull("nobody played it", Checked.played(l, "z", 3 * day))
        assertNull("a week later", Checked.played(l, "a", 10 * day))
    }

    @Test fun aUrlTheTvNeverOpenedIsOrderedByTheLastCheck() {
        val ch = Channel("TVI", "https://dead.example/tvi.m3u8", id = "TVI.pt", alts = listOf("https://ok.example/tvi.m3u8"))
        val checked = mapOf("https://dead.example/tvi.m3u8" to false, "https://ok.example/tvi.m3u8" to true)
        assertEquals(listOf("https://ok.example/tvi.m3u8", "https://dead.example/tvi.m3u8"),
            candidates(ch, emptyList(), emptyList(), { null }, 0, { checked[it] }))
        // what the TV saw itself comes first: it played the "dead" URL an hour ago
        val now = 10 * day
        assertEquals("https://dead.example/tvi.m3u8",
            candidates(ch, emptyList(), emptyList(), { if (it.startsWith("https://dead")) Health(okAt = now - 3600_000) else null }, now, { checked[it] }).first())
    }
}

class SportTvTest {
    @Test fun sportTvChannelsAreListedNotPlayedAndOfferTheirAppSecond() {
        // the registry (tools/registry.py) lists them; a favourite saved before 3.0 has only the sporttv.pt page
        val legacy = Channel("SPORT TV1", "https://sporttv.pt/live/canal/727/SPORT.TV1", id = "SPORT.TV1.HD.pt")
        assertEquals(listOf(Access.SUBSCRIPTION_REQUIRED, Access.PROVIDER_INTEGRATION_UNAVAILABLE), legacy.blocked)
        assertEquals("sporttv", legacy.officialApp)
        val dazn = Channel("DAZN 1 · Portugal", "registry:DAZN1.uk@Portugal", access = listOf(Access.SUBSCRIPTION_REQUIRED), app = "dazn")
        assertEquals(listOf(Access.SUBSCRIPTION_REQUIRED), dazn.blocked)
        assertEquals("dazn", dazn.officialApp)
        val stream = Channel("Canal 11", "https://example.org/canal11.m3u8")
        assertTrue(stream.blocked.isEmpty() && stream.officialApp == null)
        assertEquals(listOf("pt.sporttv.app.androidtv"), APPS.first { it.id == "sporttv" }.packages)
        assertEquals(Terms.PAID, APPS.first { it.id == "sporttv" }.terms)
    }

    @Test fun ordinaryStreamsAreNotHandedOff() {
        assertNull(Channel("x", "https://sporttv.example.com/live.m3u8").officialApp)
        assertNull(Channel("x", "http://sporttv.pt/live/canal/727/SPORT.TV1").officialApp) // only the https pages the app declares
    }
}
