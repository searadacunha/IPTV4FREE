package com.local.streaming4free

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ClassifyTest {
    @Test fun httpStatuses() {
        assertEquals(Kind.FORBIDDEN, classify(2004, 403))
        assertEquals(Kind.GEO, classify(2004, 403, mapOf("X-ErrorType" to listOf("GeoBlocked"))))
        assertEquals(Kind.GEO, classify(2004, 403, body = "<h1>Not available in your country</h1>".toByteArray()))
        assertEquals(Kind.GEO, classify(2004, 403, listGeo = true))
        assertEquals(Kind.GEO, classify(2004, 451))
        assertEquals(Kind.NOT_FOUND, classify(2004, 404))
        assertEquals(Kind.NOT_FOUND, classify(2004, 410))
        assertEquals(Kind.SERVER, classify(2004, 503))
        assertEquals(Kind.SERVER, classify(2004, 429))
    }

    @Test fun htmlWithStatus200IsNotMedia() {
        assertEquals(Kind.NOT_MEDIA, classify(2003)) // text/html content type
        assertEquals(Kind.NOT_MEDIA, classify(3002)) // an HTML page parsed as a playlist
    }

    @Test fun networkErrorsDependOnTheTvBeingOnline() {
        assertEquals(Kind.NETWORK, classify(2001, offline = false))
        assertEquals(Kind.LOCAL_NETWORK, classify(2001, offline = true))
        assertEquals(Kind.TIMEOUT, classify(2002))
        assertEquals(Kind.LOCAL_NETWORK, classify(1003, offline = true))
    }

    @Test fun decoderDrmLiveWindowAndStuck() {
        assertEquals(Kind.CODEC, classify(4003))
        assertEquals(Kind.CODEC, classify(4005)) // a format this TV lacks
        assertEquals(Kind.DRM, classify(6004))
        assertEquals(Kind.BEHIND_LIVE, classify(1002))
        assertEquals(Kind.TIMEOUT, classify(1004, stuck = true))
        assertEquals(Kind.OTHER, classify(1004))
    }

    @Test fun stuckOrNoPictureWhileOfflineIsTheTvsNetwork() {
        assertEquals(Kind.LOCAL_NETWORK, classify(1004, stuck = true, offline = true))
        assertEquals(Kind.LOCAL_NETWORK, classify(1003, stuck = true, offline = true))
        assertEquals(Kind.LOCAL_NETWORK, classify(2003, offline = true)) // captive portal page
        assertEquals(Kind.LOCAL_NETWORK, classify(2004, 403, offline = true))
        assertEquals(Kind.BEHIND_LIVE, classify(1002, offline = true))
    }

    @Test fun anHttpAnswerOtherThanAPortalIsTheServersEvenWhenAndroidSaysOffline() {
        assertEquals(Kind.NOT_FOUND, classify(2004, 404, offline = true))
        assertEquals(Kind.SERVER, classify(2004, 503, offline = true))
        assertEquals(Kind.LOCAL_NETWORK, classify(2004, 511, offline = true))
    }

    @Test fun geoOnlyWhenTheBodySaysSo() {
        assertEquals(Kind.FORBIDDEN, classify(2004, 403, body = """{"error":"token expired","region":"eu-west-1"}""".toByteArray()))
        assertEquals(Kind.FORBIDDEN, classify(2004, 403, body = "<div role=\"region\">Access denied</div>".toByteArray()))
        assertEquals(Kind.GEO, classify(2004, 403, body = "Sorry, this content is geo-blocked".toByteArray()))
        assertEquals(Kind.GEO, classify(2004, 403, body = "You are outside the country".toByteArray()))
    }

    @Test fun afterPlayingBadDataOrALostDecoderIsRetried() {
        assertEquals(Kind.NETWORK, classify(3001, played = true))
        assertEquals(Kind.NETWORK, classify(4003, played = true))
        assertEquals(Kind.NETWORK, classify(4006))
        assertTrue(classify(3001, played = true).transient)
        val r = Recovery(2)
        assertTrue(r.fail(classify(3001, played = true), live = true, now = 0) is Step.Retry)
    }
}

class LeadingTest {
    /** M6's first pictures as sent: the I and P fields, six B fields shown before them, then what follows. */
    @Test fun picturesBuiltOnMissingOnesAreThrownAwayAtTheStartOnly() {
        val l = Leading()
        assertEquals(listOf(707, 727, 867, 887), listOf(707, 727, 627, 647, 587, 607, 667, 687, 867, 887).filterNot { l.orphan(it == 707, it * 1000L) })
        assertFalse(l.orphan(true, 1_200_000)); assertFalse(l.orphan(false, 1_100_000)) // the next group has its references
        l.reset()
        assertTrue(!l.orphan(true, 5_000_000) && l.orphan(false, 4_900_000))
    }
}

class FrenchProviderHandoffTest {
    @Test fun molotovIsAnOfficialApplicationAndNeverAnExtractedStream() {
        val molotov = APPS.single { it.id == "molotov" }
        assertEquals(listOf("tv.molotov.app"), molotov.packages)
        assertEquals(Terms.FREEMIUM, molotov.terms)
        assertTrue(Cat.LIVE in molotov.cats)
        assertFalse(molotov.packages.any { it.startsWith("http") })
    }

    @Test fun providerOnlyForRecognizedFrenchChannels() {
        assertEquals("TF1+", rightsService("TF1.fr", "TF1"))
        assertEquals("M6+", rightsService("M6.fr", "M6"))
        assertNull(rightsService("RTP1.pt", "RTP1"))
    }
}

class RecoveryTest {
    @Test fun deadLinkSwitchesToTheNextSource() {
        val r = Recovery(3)
        assertEquals(Step.Next(1), r.fail(Kind.NOT_FOUND, false, 0))
        assertEquals(1, r.source)
    }

    @Test fun geoSwitchesAtOnce() {
        assertEquals(Step.Next(1), Recovery(2).fail(Kind.GEO, true, 0))
    }

    @Test fun interruptedLiveStreamRetriesWithBackoffAtTheLiveEdgeThenLowersQuality() {
        val r = Recovery(2)
        r.ready(0)
        assertEquals(Step.Retry(1000, 0, true), r.fail(Kind.NETWORK, true, 120_000))
        assertEquals(Step.Retry(2000, 0, true), r.fail(Kind.NETWORK, true, 121_000))
        assertEquals(Step.Retry(4000, 1, true), r.fail(Kind.TIMEOUT, true, 123_000)) // 720p
        r.ready(127_000)
        assertEquals(0, r.source)
        // a minute later the stream has proved itself: a new outage gets its full retries again
        assertEquals(Step.Retry(1000, 1, true), r.fail(Kind.NETWORK, true, 200_000))
    }

    @Test fun everySourceFailingEndsWithGiveUpAndNoLoop() {
        val r = Recovery(2)
        val steps = (0 until 20).map { r.fail(Kind.TIMEOUT, true, it * 100_000L) }
        assertEquals(listOf(1000L, 2000L, 4000L, 8000L), steps.take(4).map { (it as Step.Retry).delayMs })
        assertEquals(listOf(0, 0, 1, 2), steps.take(4).map { (it as Step.Retry).quality })
        assertEquals(Step.Next(1), steps[4])
        assertEquals(Step.Retry(1000, 0, true), steps[5]) // the new source starts at full quality
        assertEquals(Step.GiveUp, steps[9])
        assertTrue(steps.drop(9).all { it == Step.GiveUp })
    }

    @Test fun streamThatDropsEverySecondsDoesNotRetryForever() {
        val r = Recovery(1)
        var t = 0L
        val steps = (0 until 6).map { r.ready(t); t += 5_000; r.fail(Kind.NETWORK, true, t) }
        assertEquals(Step.GiveUp, steps[4])
    }

    @Test fun deadHostBeforeTheFirstPictureGetsOneRetryEvenAsTheLastSource() {
        val r = Recovery(2)
        assertEquals(Step.Retry(1000, 0, false), r.fail(Kind.NETWORK, false, 0, played = false))
        assertEquals(1, r.limit)
        assertEquals(Step.Next(1), r.fail(Kind.TIMEOUT, false, 21_000, played = false))
        // the last source too: one more try, then the message (OK tries again), not a minute and a half of "reconnecting"
        assertEquals(Step.Retry(1000, 0, false), r.fail(Kind.TIMEOUT, false, 50_000, played = false))
        assertEquals(Step.GiveUp, r.fail(Kind.TIMEOUT, false, 80_000, played = false))
        // once it has played, a source gets its full retries back
        val s = Recovery(1)
        assertEquals(4, (0 until 5).map { s.fail(Kind.TIMEOUT, true, it * 30_000L, played = true) }.count { it is Step.Retry })
    }

    @Test fun liveStreamDroppingEveryThirtySecondsKeepsPlaying() {
        val r = Recovery(1)
        var t = 0L
        repeat(10) { r.ready(t); t += 30_000; assertEquals(Step.Retry(1000, 0, true), r.fail(Kind.NETWORK, true, t)) }
    }

    @Test fun offlineTvWaitsWithoutUsingTriesThenRecovers() {
        val r = Recovery(2)
        assertEquals(Step.WaitForNetwork, r.fail(Kind.LOCAL_NETWORK, true, 0))
        assertEquals(Step.WaitForNetwork, r.fail(Kind.LOCAL_NETWORK, true, 1_000))
        assertEquals(0, r.tries)
        assertEquals(0, r.source)
        r.ready(5_000)
        assertEquals(Step.Retry(1000, 0, true), r.fail(Kind.NETWORK, true, 100_000))
    }

    @Test fun behindLiveWindowRejoinsThreeTimesAMinuteThenCountsAsTimeout() {
        val r = Recovery(1)
        repeat(3) { assertEquals(Step.Retry(0, 0, true), r.fail(Kind.BEHIND_LIVE, true, it * 1_000L)) }
        assertEquals(Step.Retry(1000, 0, true), r.fail(Kind.BEHIND_LIVE, true, 4_000))
        assertEquals(Step.Retry(0, 0, true), r.fail(Kind.BEHIND_LIVE, true, 70_000))
    }

    @Test fun nonLiveStreamKeepsItsQuality() {
        val r = Recovery(1)
        val steps = (0 until 4).map { r.fail(Kind.SERVER, false, 0) as Step.Retry }
        assertTrue(steps.all { it.quality == 0 && !it.toLiveEdge })
    }
}

class CandidatesTest {
    private val chosen = Channel("RTP 1", "https://a.example/rtp1.m3u8", id = "RTP1.pt", source = "Free-TV",
        alts = listOf("https://b.example/rtp1.m3u8", "http://203.0.113.7:8080/rtp1.m3u8", "http://[2001:db8::1]/rtp1.m3u8"))

    @Test fun identityIsTheTvgIdWithoutFeed() {
        assertEquals("rtp1.pt", channelKey("RTP1.pt@HD"))
        assertEquals("rtp1.pt", channelKey("rtp1.pt"))
        assertEquals("rtp2.pt", channelKey("RTP.2.HD.pt")) // the way a TV guide writes it
        assertEquals("sicaltadefinicao.pt", channelKey("SIC.Alta.Definição.pt"))
        assertEquals("horse.tdt", channelKey("horse.tdt")) // an id of our own: no country
        assertEquals("", channelKey(""))
    }

    @Test fun aChannelNeverFallsBackOnAnotherLanguage() {
        assertEquals("france24.fr@arabic", channelIdentity("France24.fr@Arabic"))
        assertEquals("rtp1.pt", channelIdentity("RTP1.pt@HD"))
        assertEquals("moviesphere.us", channelIdentity("MovieSphere.us@US"))
        assertEquals("plutotvsport.se", channelIdentity("PlutoTVSport.se@NO")) // Pluto TV lists its Swedish channel again for each neighbour
        assertEquals("", channelIdentity(""))
        val french = Channel("France 24", "https://a.example/fr.m3u8", id = "France24.fr@French")
        val catalog = listOf(Channel("France 24 Arabic", "https://a.example/ar.m3u8", id = "France24.fr@Arabic"),
            Channel("France 24", "https://b.example/fr.m3u8", id = "France24.fr@French"))
        assertEquals(listOf(french.url, "https://b.example/fr.m3u8"), candidates(french, catalog, emptyList()))
    }

    @Test fun bareIpAlternatesAreExcluded() {
        assertTrue(isBareIp("http://203.0.113.7:8080/x"))
        assertTrue(isBareIp("http://user@[2001:db8::1]/x"))
        assertFalse(isBareIp("https://cdn1.example.pt/x?ip=1.2.3.4"))
        assertEquals(listOf(chosen.url, "https://b.example/rtp1.m3u8"), candidates(chosen, emptyList(), emptyList()))
    }

    @Test fun catalogAndM3uptAreUsedButNotFreeTvOrIptvOrgRuntimeEntries() {
        val catalog = listOf(Channel("RTP 1", "https://c.example/rtp1.m3u8", id = "rtp1.pt@SD", source = "iptv-org", alts = listOf("https://d.example/rtp1.m3u8")))
        val runtime = listOf(
            Channel("RTP1", "https://m3upt.example/rtp1.m3u8", id = "RTP1.pt", source = "M3UPT"),
            Channel("RTP1", "https://relay.example/rtp1.m3u8", id = "RTP1.pt", source = "Free-TV"),
            Channel("RTP1", "https://relay2.example/rtp1.m3u8", id = "RTP1.pt", source = "iptv-org"),
            Channel("RTP1", chosen.url, id = "RTP1.pt", source = "M3UPT"), // same URL: kept once
        )
        assertEquals(listOf(chosen.url, "https://b.example/rtp1.m3u8", "https://c.example/rtp1.m3u8", "https://d.example/rtp1.m3u8",
            "https://m3upt.example/rtp1.m3u8"), candidates(chosen, catalog, runtime))
    }

    @Test fun namesAreNeverMatched() {
        val sic = Channel("SIC", "https://sic.example/live.m3u8", id = "SIC.pt")
        val catalog = listOf(Channel("SIC Alta Definição", "https://sicad.example/live.m3u8", id = "SICAltaDefinicao.pt"),
            Channel("SIC", "https://other.example/sic.m3u8")) // no tvg-id: no identity
        assertEquals(listOf(sic.url), candidates(sic, catalog, emptyList()))
        assertEquals(listOf("https://x.example/sic.m3u8"), candidates(Channel("SIC", "https://x.example/sic.m3u8"), catalog, emptyList()))
    }

    @Test fun chosenUrlStaysFirstUnlessItFailedAndAnotherWorked() {
        val now = 100 * Health.DAY
        val ch = Channel("X", "https://a.example/x", alts = listOf("https://b.example/x", "https://c.example/x"))
        val failed = Health().fail(Kind.FORBIDDEN, now - 1000)
        val worked = Health().ok(now - 2000)
        // failed, but nothing else is known to work: the user's choice is tried first
        assertEquals(listOf(ch.url, "https://b.example/x", "https://c.example/x"),
            candidates(ch, emptyList(), emptyList(), { if (it == ch.url) failed else null }, now))
        val h = mapOf(ch.url to failed, "https://c.example/x" to worked)
        assertEquals(listOf("https://c.example/x", "https://b.example/x", ch.url), candidates(ch, emptyList(), emptyList(), h::get, now))
        // the chosen URL has not failed: it stays first, the others sorted by health
        assertEquals(listOf(ch.url, "https://c.example/x", "https://b.example/x"),
            candidates(ch, emptyList(), emptyList(), mapOf("https://c.example/x" to worked)::get, now))
    }
}

class HealthTest {
    private val now = 100 * Health.DAY

    @Test fun deadOnlyForStreamFailuresOfTheLastDayWithoutSuccessSince() {
        assertTrue(Health().fail(Kind.GEO, now - 1000).dead(now))
        assertTrue(Health().fail(Kind.TIMEOUT, now - 1000).dead(now))
        assertFalse(Health().fail(Kind.NETWORK, now - 1000).dead(now))
        assertFalse(Health().fail(Kind.LOCAL_NETWORK, now - 1000).dead(now))
        assertFalse(Health().fail(Kind.GEO, now - Health.DAY - 1).dead(now))
        assertFalse(Health().fail(Kind.GEO, now - 2000).ok(now - 1000).dead(now))
    }

    /** A Fire TV Stick whose TV is off, or whose decoder is taken (2026-12-24): good channels were hidden for a day. */
    @Test fun theTvsOwnFaultIsNeverHeldAgainstTheChannel() {
        for (code in listOf(4001, 4002, 5001, 5002)) assertEquals(Kind.DEVICE, classify(code)) // decoder or sound output not opened
        assertEquals(Kind.DEVICE, Kind.TIMEOUT.with(tvOff = true))
        assertEquals(Kind.TIMEOUT, Kind.TIMEOUT.with(tvOff = false))
        assertEquals(Kind.GEO, Kind.GEO.with(tvOff = true)) // the server's own answer still counts
        assertEquals(Kind.DEVICE, overdue(offline = false, stuck = true)) // the player is held by the decoder
        assertEquals(Kind.TIMEOUT, overdue(offline = false, stuck = false)) // it waits for a picture: the stream
        assertEquals(Kind.LOCAL_NETWORK, overdue(offline = true, stuck = false))
        assertFalse(Health().fail(Kind.DEVICE, now - 1000).dead(now))
        assertEquals(Health(okAt = 5), Health(okAt = 5).fail(Kind.DEVICE, now)) // what was known is kept
        val r = Recovery(1)
        assertEquals(Step.Retry(1000, 0, true), r.fail(Kind.DEVICE, true, 0, played = false))
        assertEquals(Step.GiveUp, r.fail(Kind.DEVICE, true, 20_000, played = false))
    }

    @Test fun offlineFailuresDoNotCount() {
        val h = Health().fail(Kind.LOCAL_NETWORK, now - 1000)
        assertEquals(0, h.fails)
        assertFalse(h.failedRecently(now))
        assertEquals(2, Health().fail(Kind.GEO, now - 2).fail(Kind.GEO, now - 1).fails)
        assertTrue(Health().fail(Kind.GEO, now - 2).fail(Kind.LOCAL_NETWORK, now - 1).dead(now))
        assertEquals(2, Health().ok(now - 2).fail(Kind.LOCAL_NETWORK, now - 1).score(now))
    }

    @Test fun entriesUnseenForAMonthAreStale() {
        assertFalse(Health().ok(now - 29 * Health.DAY).stale(now))
        assertTrue(Health().fail(Kind.GEO, now - 31 * Health.DAY).stale(now))
        assertFalse(Health().ok(now - 40 * Health.DAY).fail(Kind.GEO, now - 1).stale(now))
        assertTrue(Health().ok(now + 1000).stale(now))
    }

    @Test fun timesInTheFutureAreIgnored() {
        val ahead = Health().fail(Kind.GEO, now + 3600_000)
        assertFalse(ahead.dead(now))
        assertEquals(1, ahead.score(now))
        assertFalse(Health().ok(now + 3600_000).succeeded(now))
    }

    @Test fun scoreOrdersWorkedUnknownFailed() {
        assertEquals(2, Health().ok(now - 1).score(now))
        assertEquals(-3, Health().fail(Kind.GEO, now - 3).fail(Kind.GEO, now - 2).fail(Kind.GEO, now - 1).score(now))
    }

    @Test fun storedFormatRoundTrips() {
        val h = Health(1, 2, Kind.FORBIDDEN, 3)
        assertEquals(h, Health.decode(h.encode()))
        assertEquals(Health(5, 0, null, 0), Health.decode(Health(5).encode()))
        assertNull(Health.decode("1788000000000"))
        assertNull(Health.decode(null))
    }
}

class RightsTest {
    @Test fun frenchChannelsWithoutLegalFreeLiveFromPortugal() {
        assertEquals("TF1+", rightsService("TF1.fr@HD", "TF1 HD"))
        assertEquals("TF1+", rightsService("", "TMC"))
        assertEquals("M6+", rightsService("", "M6 HD"))
        assertEquals("france.tv", rightsService("", "France 2 (1080p)"))
        assertNull(rightsService("franceinfo.fr", "franceinfo:")) // free on its own YouTube channel
        assertEquals("YouTube", officialApp("Franceinfo.fr@SD", "Franceinfo (720p)"))
        assertEquals("YouTube", officialApp("", "franceinfo:"))
        assertNull(rightsService("France24.fr", "France 24"))
        assertNull(rightsService("", "TV5MONDE Europe"))
    }

    @Test fun rtpChannelsPointToTheFreeOfficialApp() {
        assertEquals("RTP Play", officialApp("RTP1.pt", "RTP 1"))
        assertEquals("RTP Play", officialApp("", "RTP 2 HD"))
        assertEquals("RTP Play", officialApp("", "RTP Notícias (720p)"))
        assertNull(officialApp("TVI.pt", "TVI"))
        assertNull(officialApp("", "RTP"))
        assertNull(rightsService("RTP1.pt", "RTP 1"))
    }

    @Test fun codecNames() {
        assertEquals("E-AC-3", mimeLabel("audio/eac3"))
        assertEquals("HEVC", mimeLabel("video/hevc"))
        assertEquals("OPUS", mimeLabel("audio/opus"))
        assertEquals("?", mimeLabel(null))
    }

    @Test fun retryDelaysGetUpToAQuarterOfJitterNeverLess() {
        assertEquals(4000L, jittered(4000, 0.0))
        assertEquals(4999L, jittered(4000, 0.99975))
        assertEquals(0L, jittered(0, 0.9)) // a jump back to the live edge stays immediate
        repeat(100) { assertTrue(jittered(2000) in 2000L..2500L) }
    }

    @Test fun aSourceThatPlayedAFullMinuteComesBeforeOneThatOnlyStarted() {
        val a = "https://a.example/rtp1.m3u8"; val b = "https://b.example/rtp1.m3u8"; val c = "https://c.example/rtp1.m3u8"
        val ch = Channel("RTP 1", a, id = "RTP1.pt", alts = listOf(b, c))
        val stable = { u: String -> u == c } // c played a minute without a stall in the last check, b only started
        assertEquals(listOf(a, c, b), candidates(ch, emptyList(), emptyList(), checked = { true }, stable = stable))
        assertEquals(listOf(c, b, a), candidates(ch, emptyList(), emptyList(), checked = { it != a }, stable = stable)) // a failed: last
    }
}
