package com.local.streaming4free

import androidx.media3.common.PlaybackException
import java.security.MessageDigest
import java.util.Locale
import java.util.concurrent.ConcurrentHashMap

/** Why a source failed. Pure Kotlin, so the player's decisions are unit-tested without a TV. */
enum class Kind {
    GEO, FORBIDDEN, NOT_FOUND, NOT_MEDIA, DRM, CODEC, SERVER, TIMEOUT, NETWORK, LOCAL_NETWORK, BEHIND_LIVE, ENDED, DEVICE, OTHER;

    /** Waiting may fix it: the same source is tried again. */
    val transient get() = this == NETWORK || this == TIMEOUT || this == SERVER || this == LOCAL_NETWORK || this == DEVICE

    /** About this TV, not the stream (no network, a decoder it cannot open now, no TV on the HDMI cable): never held against the channel. */
    val ours get() = this == LOCAL_NETWORK || this == DEVICE

    /** With no TV on at the end of the cable no stream plays, however good: only a server's own answer still counts. */
    fun with(tvOff: Boolean) = if (tvOff && (this == TIMEOUT || this == CODEC)) DEVICE else this

    /** About the stream itself, so the card is greyed for a day. */
    val dead get() = this in setOf(GEO, FORBIDDEN, NOT_FOUND, NOT_MEDIA, DRM, CODEC, SERVER, TIMEOUT, ENDED)
}

private val GEO_TEXT = Regex("(?i)geo.?(block|restrict|fenc)|not available in your (country|region|location)|outside (of )?(the |your )?(country|region)|territor(y|ial) restrict")

/** Reads a failure from what ExoPlayer gives: error code, HTTP status, response headers and the first bytes of the body. */
fun classify(
    code: Int, http: Int? = null, headers: Map<String, List<String>> = emptyMap(), body: ByteArray? = null,
    offline: Boolean = false, listGeo: Boolean = false, stuck: Boolean = false, played: Boolean = false, unknownHost: Boolean = false,
): Kind {
    if (code == PlaybackException.ERROR_CODE_BEHIND_LIVE_WINDOW) return Kind.BEHIND_LIVE
    // without a validated network, a timeout, a portal page or a 401/403/511 says nothing about the stream;
    // any other HTTP status is the server's answer (Android's check may just be blocked by a DNS filter or VPN)
    if (offline && (http == null || http == 401 || http == 403 || http == 511)) return Kind.LOCAL_NETWORK
    if (stuck) return Kind.TIMEOUT
    // the TV is online and its DNS has no such host: the stream's server is gone, waiting will not bring it back
    if (unknownHost && !offline && !played) return Kind.NOT_FOUND
    if (http != null) {
        val geo = listGeo || headers.any { (k, v) -> k.equals("x-errortype", true) && v.any { "geo" in it.lowercase(Locale.ROOT) } } ||
            body != null && GEO_TEXT.containsMatchIn(String(body, 0, minOf(body.size, 1024), Charsets.UTF_8))
        return when (http) {
            451 -> Kind.GEO
            401, 403 -> if (geo) Kind.GEO else Kind.FORBIDDEN
            404, 410 -> Kind.NOT_FOUND
            408 -> Kind.TIMEOUT
            429 -> Kind.SERVER
            in 500..599 -> Kind.SERVER
            else -> Kind.OTHER
        }
    }
    return when (code) {
        PlaybackException.ERROR_CODE_IO_UNSPECIFIED, PlaybackException.ERROR_CODE_IO_NETWORK_CONNECTION_FAILED ->
            Kind.NETWORK
        PlaybackException.ERROR_CODE_IO_NETWORK_CONNECTION_TIMEOUT, PlaybackException.ERROR_CODE_TIMEOUT ->
            Kind.TIMEOUT
        // once the source has played, a bad packet or a decoder taken by another app passes: retried, not blamed on the stream
        PlaybackException.ERROR_CODE_DECODING_RESOURCES_RECLAIMED -> Kind.NETWORK
        PlaybackException.ERROR_CODE_DECODING_FAILED -> if (played) Kind.NETWORK else Kind.CODEC
        // an HTML or JSON page where the playlist or the video should be: portal, error or paywall page
        PlaybackException.ERROR_CODE_IO_INVALID_HTTP_CONTENT_TYPE, in 3001..3004 -> if (played) Kind.NETWORK else Kind.NOT_MEDIA
        // the decoder or the sound output did not open: busy, or a TV turned off (Fire TV Stick, 2026-12-24); a format the TV lacks says so with 4004 or 4005
        PlaybackException.ERROR_CODE_DECODER_INIT_FAILED, PlaybackException.ERROR_CODE_DECODER_QUERY_FAILED,
        PlaybackException.ERROR_CODE_AUDIO_TRACK_INIT_FAILED, PlaybackException.ERROR_CODE_AUDIO_TRACK_WRITE_FAILED -> Kind.DEVICE
        in 4001..4006 -> Kind.CODEC
        in 6000..6008 -> Kind.DRM
        else -> Kind.OTHER
    }
}

/**
 * Nothing on screen after the start-up limit. [stuck]: the player itself does not answer any more, held in the opening of a decoder
 * that never comes; any channel would do the same until the stick is restarted (Fire TV Stick, 2026-12-24). A stream that came without
 * a picture to start on, or whose video is missing, leaves the player free: its own fault (ADB TV, Laura Dave TV, 2026-12-25).
 */
fun overdue(offline: Boolean, stuck: Boolean): Kind = if (offline) Kind.LOCAL_NETWORK else if (stuck) Kind.DEVICE else Kind.TIMEOUT

private val GUIDE_QUALITY = Regex("\\.(u?hd|fhd|sd|4k)$")
// drawing a row compares a channel with every channel of the catalog: each id is worked out once
private val KEYS = ConcurrentHashMap<String, String>()
private val IDENTITIES = ConcurrentHashMap<String, String>()

/**
 * The channel's identity across lists: tvg-id without its "@feed" part, nor what the guides add to theirs: "RTP.2.HD.pt" is
 * "RTP2.pt", "SIC.Alta.Definição.pt" is "SICAltaDefinicao.pt". Empty means unknown; names are never matched.
 */
fun channelKey(tvgId: String): String = KEYS.getOrPut(tvgId) {
    val id = fold(tvgId.substringBefore('@').trim())
    val country = id.substringAfterLast('.', "")
    if (country.length == 2 && id.length > 3) id.dropLast(3).replace(GUIDE_QUALITY, "").replace(".", "") + "." + country else id
}

private val QUALITY_FEED = setOf("", "sd", "hd", "fhd", "uhd", "4k")
private val NORDIC = setOf("se", "dk", "no", "fi")

/**
 * The programme behind a tvg-id: its quality feeds and its own country's feed are the same, another feed is not:
 * "France24.fr@Arabic" never stands in for "France24.fr@French". Same rule as identity() in tools/probe_streams.py.
 */
fun channelIdentity(tvgId: String): String = IDENTITIES.getOrPut(tvgId) {
    val base = channelKey(tvgId)
    val feed = tvgId.substringAfter('@', "").trim().lowercase(Locale.ROOT)
    val own = base.substringAfterLast('.', "")
    if (feed in QUALITY_FEED || feed == own || own == "se" && feed in NORDIC) base else "$base@$feed"
}

private val IPV4 = Regex("""\d{1,3}(\.\d{1,3}){3}""")

/** Bare-IP hosts are unofficial relays in these lists: never offered as a fallback. */
fun isBareIp(url: String): Boolean {
    val host = url.substringAfter("://").substringBefore('/').substringBefore('?').substringAfterLast('@')
    return host.startsWith('[') || IPV4.matches(host.substringBefore(':'))
}

/**
 * The URLs to try for [chosen], in order. Alternates come from the chosen entry, the checked catalog and M3UPT only:
 * Free-TV and iptv-org runtime entries include unofficial relays, so only the URL the user picked is used from them.
 * The chosen URL stays first unless it failed recently and another candidate has played since. What the TV saw
 * ([health]) comes first; for a URL it never opened, the last check made outside the TV ([checked]: true = played,
 * false = failed, null = not checked) decides.
 */
fun candidates(chosen: Channel, catalog: List<Channel>, runtime: List<Channel>, health: (String) -> Health? = { null }, now: Long = 0,
               checked: (String) -> Boolean? = { null }, stable: (String) -> Boolean = { false }): List<String> {
    val key = channelIdentity(chosen.id)
    val same = if (key.isEmpty()) emptyList() else
        catalog.filter { channelIdentity(it.id) == key }.flatMap { listOf(it.url) + it.alts } +
            runtime.filter { it.source == "M3UPT" && channelIdentity(it.id) == key }.map { it.url }
    // the TV's own history first; else the last check, a minute without a stall (PLAYS) before a mere start (OK, DECODES)
    fun rank(u: String) = health(u)?.score(now) ?: when (checked(u)) { true -> if (stable(u)) 3 else 2; false -> -1; null -> 1 }
    fun works(u: String) = health(u)?.succeeded(now) ?: (checked(u) == true)
    val others = (chosen.alts + same).filter { it != chosen.url && !isBareIp(it) }.distinct().sortedByDescending(::rank)
    val failing = health(chosen.url)?.failedRecently(now) ?: (checked(chosen.url) == false)
    return if (failing && others.any(::works)) (others + chosen.url).sortedByDescending(::rank) else listOf(chosen.url) + others
}

fun sha256(b: ByteArray): String = MessageDigest.getInstance("SHA-256").digest(b).joinToString("") { "%02x".format(it) }

/** The key of a URL in the health files of tools/check_streams.py: 12 hex digits of its SHA-1, the URL itself is not published. */
fun urlKey(url: String): String = URL_KEYS.getOrPut(url) {
    val sha = MessageDigest.getInstance("SHA-1").digest(url.toByteArray())
    String(CharArray(12) { i -> "0123456789abcdef"[sha[i / 2].toInt() shr (if (i % 2 == 0) 4 else 0) and 15] })
}

// each row asks for the state of its channel, and the menu for every channel's: worked out once
private val URL_KEYS = ConcurrentHashMap<String, String>()

/** One run of tools/check_streams.py: the status of each URL (by [urlKey]), where it ran (home-pt, github-actions) and when. */
class Checked(val vantage: String, val at: Long, private val status: Map<String, String>) {
    val home get() = vantage.startsWith("home")
    fun status(url: String): String? = status[urlKey(url)]

    /** true = it played in that check, false = it failed, null = not checked, or a check too old (or dated in the future) to trust. */
    fun works(url: String, now: Long): Boolean? = if (at !in 1..now || now - at > MAX_AGE) null else status(url)?.let { it in WORKING }

    companion object {
        const val MAX_AGE = 7 * Health.DAY
        val WORKING = setOf("OK", "PLAYS", "UNSTABLE", "DECODES") // DECODES: a DASH stream decoded from its segments

        /** The status of the last real playback of [url] among [checks] of the week: PLAYS or UNSTABLE, null when none played it. */
        fun played(checks: List<Checked>, url: String, now: Long): String? =
            checks.filter { it.works(url, now) == true && it.status(url) in setOf("PLAYS", "UNSTABLE") }.maxByOrNull { it.at }?.status(url)

        /**
         * The newest of [checks] that has a usable answer for [url]. A failure seen abroad does not undo what worked at home
         * this week: RTP answers an empty playlist outside Portugal (2026-12-22).
         */
        fun latest(checks: List<Checked>, url: String, now: Long): Checked? {
            val known = checks.filter { it.works(url, now) != null }.sortedByDescending { it.at }
            val newest = known.firstOrNull() ?: return null
            return if (newest.works(url, now) == true || newest.home) newest else known.firstOrNull { it.home && it.works(url, now) == true } ?: newest
        }
    }
}

/** What this TV saw of one URL. Times are wall-clock; one stored in the future (clock corrected since) is ignored. */
data class Health(val okAt: Long = 0, val failAt: Long = 0, val kind: Kind? = null, val fails: Int = 0) {
    private fun valid(t: Long, now: Long) = t in 1..now

    fun ok(now: Long) = Health(okAt = now)
    /** A failure of the TV itself ([Kind.ours]) says nothing about the stream: what was known is kept. */
    fun fail(k: Kind, now: Long) = if (k.ours) this else copy(failAt = now, kind = k, fails = fails + 1)

    fun succeeded(now: Long) = valid(okAt, now) && (!valid(failAt, now) || okAt >= failAt)
    fun failedRecently(now: Long) = valid(failAt, now) && !succeeded(now) && now - failAt < DAY
    fun dead(now: Long) = failedRecently(now) && kind?.dead == true
    /** Higher plays first: worked last time, then unknown, then failed (the more often, the later). */
    fun score(now: Long) = when { succeeded(now) -> 2; failedRecently(now) -> -fails; else -> 1 }
    /** Nothing seen for a month (or a time in the future): dropped from storage. */
    fun stale(now: Long) = maxOf(okAt, failAt).let { !valid(it, now) || now - it > 30 * DAY }

    fun encode() = "$okAt,$failAt,${kind?.name.orEmpty()},$fails"

    companion object {
        const val DAY = 24 * 3600_000L
        fun decode(s: String?): Health? = s?.split(',')?.takeIf { it.size == 4 }?.let { p ->
            Health(p[0].toLongOrNull() ?: 0, p[1].toLongOrNull() ?: 0, Kind.entries.find { it.name == p[2] }, p[3].toIntOrNull() ?: 0)
        }
    }
}

/** A retry delay plus up to 25 % at random, so TVs that lost the same source do not all come back at once. */
fun jittered(delayMs: Long, r: Double = kotlin.random.Random.nextDouble()) = delayMs + (delayMs * 0.25 * r).toLong()

/** What the player does next after a failure. */
sealed interface Step {
    /** Same source again after [delayMs]; [quality] 0 = the user's setting, 1 = 720p at most, 2 = SD. */
    data class Retry(val delayMs: Long, val quality: Int, val toLiveEdge: Boolean) : Step
    data class Next(val source: Int) : Step
    data object WaitForNetwork : Step
    data object GiveUp : Step
}

/** Retries, quality drops and source switches for one channel. Bounded: it always ends in [Step.GiveUp]. */
class Recovery(private val sources: Int) {
    var source = 0; private set
    var tries = 0; private set
    var quality = 0; private set
    /** Retries allowed on this source: 1 before its first picture, [MAX_TRIES] once it has played. */
    var limit = MAX_TRIES; private set
    private var readyAt = -1L
    private val behind = ArrayDeque<Long>()
    private val drops = ArrayDeque<Long>()

    fun ready(now: Long) { readyAt = now }

    fun fail(kind: Kind, live: Boolean, now: Long, played: Boolean = true): Step {
        // a stream that played 15 s since its last drop gets its retries back; one that drops every few seconds does not
        if (readyAt >= 0 && now - readyAt >= 15_000) tries = 0
        readyAt = -1
        var k = kind
        if (k == Kind.BEHIND_LIVE) {
            while (behind.isNotEmpty() && now - behind.first() >= 60_000) behind.removeFirst()
            if (behind.size < 3) { behind.addLast(now); return Step.Retry(0, quality, true) }
            k = Kind.TIMEOUT
        }
        if (k == Kind.LOCAL_NETWORK) return Step.WaitForNetwork
        // a source that keeps dropping is left for the next one, so retries never loop on it while another may hold
        if (played && k.transient && source + 1 < sources) {
            while (drops.isNotEmpty() && now - drops.first() >= DROP_WINDOW) drops.removeFirst()
            drops.addLast(now)
            if (drops.size >= MAX_DROPS) return next()
        }
        // a host that never answered is not waited on for minutes, even as the last source: OK tries again on demand
        // (home line, 2026-12-13, two runs: a second probe of the failed streams recovered 0 of 138, then 5 of 143)
        limit = if (played) MAX_TRIES else 1
        if (k.transient && tries < limit) {
            tries++
            if (live && tries > 2 && quality < 2) quality++
            return Step.Retry(1000L shl (tries - 1), quality, live)
        }
        return next()
    }

    fun next(): Step {
        if (source + 1 >= sources) return Step.GiveUp
        source++
        tries = 0
        quality = 0
        behind.clear()
        drops.clear()
        return Step.Next(source)
    }

    companion object {
        const val MAX_TRIES = 4
        const val MAX_DROPS = 6
        const val DROP_WINDOW = 600_000L
    }
}

/** A codec name people know, for "format non lu" messages. */
fun mimeLabel(mime: String?): String = when (mime) {
    null, "" -> "?"
    "audio/eac3" -> "E-AC-3"
    "audio/eac3-joc" -> "E-AC-3 JOC"
    "audio/ac3" -> "AC-3"
    "audio/ac4" -> "AC-4"
    "audio/vnd.dts", "audio/vnd.dts.hd" -> "DTS"
    "audio/mpeg-L2" -> "MP2"
    "video/hevc" -> "HEVC"
    "video/av01" -> "AV1"
    "video/x-vnd.on2.vp9" -> "VP9"
    else -> mime.substringAfter('/').uppercase(Locale.ROOT)
}

// checked 2026-11-17: TF1+ live only in France, Belgium, Luxembourg, Switzerland and some African countries;
// M6+ only France, Monaco, Andorra; france.tv excludes its main channels' live abroad
private val RIGHTS_BY_ID = mapOf(
    "tf1.fr" to "TF1+", "tmc.fr" to "TF1+", "tfx.fr" to "TF1+", "tf1seriesfilms.fr" to "TF1+", "lci.fr" to "TF1+",
    "m6.fr" to "M6+", "w9.fr" to "M6+", "6ter.fr" to "M6+",
    "france2.fr" to "france.tv", "france3.fr" to "france.tv", "france4.fr" to "france.tv", "france5.fr" to "france.tv",
)
private val RIGHTS_BY_NAME = mapOf(
    "tf1" to "TF1+", "tmc" to "TF1+", "tfx" to "TF1+", "lci" to "TF1+", "m6" to "M6+", "w9" to "M6+", "6ter" to "M6+",
    "france 2" to "france.tv", "france 3" to "france.tv", "france 4" to "france.tv", "france 5" to "france.tv",
)
private val BRACKETS = Regex("""\(.*?\)|\[.*?]""")
private val SPACES = Regex("\\s+")
private val QUALITY = Regex("""\s+(hd|fhd|uhd|sd|4k)$""", RegexOption.IGNORE_CASE)

private fun plainTitle(title: String) = title.replace(BRACKETS, " ").replace(SPACES, " ").trim().replace(QUALITY, "").lowercase(Locale.ROOT)

/** The official service of a French channel that has no free legal live from Portugal, or null. */
fun rightsService(id: String, title: String): String? = RIGHTS_BY_ID[channelKey(id)] ?: RIGHTS_BY_NAME[plainTitle(title)]

// checked 2026-11-23: RTP 1 and RTP 2 left plain HLS for DASH with a DRM key (old URLs 404); RTP's live stays free in RTP Play
private val RTP = setOf("rtp1.pt", "rtp2.pt", "rtp3.pt", "rtpnoticias.pt", "rtpmemoria.pt", "rtpacores.pt", "rtpmadeira.pt", "rtpafrica.pt", "rtpmundo.pt")
private val RTP_NAMES = Regex("rtp ?(1|2|3|notícias|noticias|memória|memoria|açores|acores|madeira|áfrica|africa|mundo)")

/** The free official app that carries this channel's live here, or null. franceinfo (checked 2026-11-23): its own YouTube live. */
fun officialApp(id: String, title: String): String? = when {
    channelKey(id) in RTP || RTP_NAMES.matches(plainTitle(title)) -> "RTP Play"
    channelKey(id) == "franceinfo.fr" || plainTitle(title).trimEnd(':') == "franceinfo" -> "YouTube"
    else -> null
}
