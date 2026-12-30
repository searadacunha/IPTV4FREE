package com.local.streaming4free

import android.content.Context
import android.util.Log
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.Callable
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/**
 * The broadcasters' and federations' own YouTube channels (assets/youtube.json, each with the page that proves it): what
 * each shows live now, or has scheduled next. YouTube's light page of a channel names that video, says whether it is on
 * air, when it starts and in which countries it plays: a live refused here is left out. No key, no stream address. OK
 * opens the video in the YouTube app, as Google requires.
 */
object YouTubeLives {
    private val WATCH = Regex("""<link rel="canonical" href="https://www\.youtube\.com/watch\?v=([\w-]{11})"""")
    private val STATUS = Regex(""""playabilityStatus":\{"status":"(\w+)"""")
    private val START = Regex(""""scheduledStartTime":"(\d+)"""")
    private val TITLE = Regex(""""videoDetails":\{"videoId":"[\w-]+","title":("(?:[^"\\]|\\.)*")""")
    private val ABOUT = Regex(""""shortDescription":("(?:[^"\\]++|\\.)*+")""") // possessive: 5 000 characters would overflow the stack
    private val HERE = Regex(""""GL":"([A-Z]{2})"""")
    private val COUNTRIES = Regex(""""availableCountries":\[([^\]]*)]""")
    private const val HEAD = 16_384
    private const val PAGE = 2 shl 20 // the light page of a live was 620 KB, 1.3 MB on 2026-12-29, what is read in it ending at 840 KB
    private const val FRESH = 5 * 60_000L
    private val cache = HashMap<String, Pair<Long, List<Live>>>()

    /** The next or current live of a channel, under its video's [title]: [start] is 0 once on air. [about]: its description. */
    class Live(val ch: Channel, val start: Long, val title: String, val about: String = "")

    /** The id of the live a channel's page points to (on air or scheduled), or null when it has none. */
    internal fun video(page: String): String? = WATCH.find(page)?.groupValues?.get(1)

    /** The watch page of the live an account's ".../live" address stands for now, or null when it has none. Blocking. */
    fun current(url: String): String? = try {
        video(httpText(url.replace("://www.", "://m."), head = HEAD))?.let { "https://www.youtube.com/watch?v=$it" }
    } catch (e: IOException) {
        null
    }

    /** (title, start or 0 when on air) of the live a channel's page shows, or null when it cannot be watched from this country. */
    internal fun read(page: String): Pair<String, Long>? {
        val status = STATUS.find(page)?.groupValues?.get(1)
        val start = when (status) {
            "OK" -> 0L
            "LIVE_STREAM_OFFLINE" -> START.find(page)?.groupValues?.get(1)?.toLong()?.times(1000) ?: return null
            else -> return null // UNPLAYABLE, LOGIN_REQUIRED...: not for this country, or not for everybody
        }
        val here = HERE.find(page)?.groupValues?.get(1)
        val countries = COUNTRIES.find(page)?.groupValues?.get(1)
        if (here != null && countries != null && "\"$here\"" !in countries) return null
        return TITLE.find(page)?.groupValues?.get(1)?.let { JSONObject("{\"t\":$it}").getString("t") }.orEmpty() to start
    }

    internal fun about(page: String): String = ABOUT.find(page)?.groupValues?.get(1)?.let { JSONObject("{\"t\":$it}").getString("t") }.orEmpty()

    /** What the channels of [groups] (sport, news, docs, kids) show now or next. Blocking, eight pages at a time; kept five minutes. */
    @Synchronized
    fun all(c: Context, vararg groups: String): List<Live> {
        val key = groups.joinToString(",")
        val at = System.currentTimeMillis()
        cache[key]?.takeIf { at - it.first in 0 until FRESH }?.let { return it.second }
        val all = Catalog.part(c, "youtube").getJSONArray("channels").objects()
        val pool = Executors.newFixedThreadPool(8)
        val live = try {
            pool.invokeAll(all.filter { it.getString("g") in groups }.map { o -> Callable { live(o) } }, 30, TimeUnit.SECONDS)
                .filter { !it.isCancelled }.mapNotNull { it.get() } // a slow evening shows the channels that answered
        } finally {
            pool.shutdownNow()
        }
        cache[key] = at to live
        return live
    }

    /** A broadcaster live round the clock on its own account: its antenna, or ([loop]) episodes one after the other, which is another programme. */
    class Permanent(val ch: Channel, val lang: String, val loop: Boolean)

    /** Those of youtube.json's "permanent". YouTube is asked nothing before one of them is opened ([openYouTube]). */
    fun permanent(c: Context): List<Permanent> = permanent(Catalog.part(c, "youtube"))

    internal fun permanent(o: JSONObject): List<Permanent> = o.optJSONArray("permanent")?.objects().orEmpty().map {
        Permanent(Channel(it.getString("n"), "https://www.youtube.com/channel/${it.getString("c")}/live", it.optString("i"), "YouTube", "YouTube"), it.getString("l"), it.optBoolean("loop"))
    }

    /** On air now. */
    fun now(c: Context, vararg groups: String): List<Channel> = all(c, *groups).filter { it.start == 0L }.map { it.ch }

    private fun live(o: JSONObject): Live? = try {
        val url = "https://m.youtube.com/channel/${o.getString("c")}/live"
        video(httpText(url, head = HEAD))?.let { id ->
            val page = httpText(url, head = PAGE)
            read(page)?.let { (title, start) ->
                Live(Channel(listOf(o.getString("n"), title).filter { it.isNotEmpty() }.joinToString(" · "), "https://www.youtube.com/watch?v=$id",
                    "https://i.ytimg.com/vi/$id/mqdefault.jpg", "YouTube", o.getString("n")), start, title, about(page))
            }
        }
    } catch (e: Exception) { // one channel that does not answer never empties the row
        Log.w(TAG, "youtube ${o.optString("n")}: $e")
        null
    }
}
