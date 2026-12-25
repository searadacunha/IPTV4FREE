package com.local.streaming4free

import android.content.Context
import android.util.Log
import org.json.JSONArray
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale
import java.util.TimeZone

/**
 * A live programme a broadcaster announces itself. [cost]: 0 the channel's subscription, else the string that says it.
 * [onAir]: it is on now, since an hour nobody states (YouTube): [start] is then the moment it was seen.
 */
class Airing(val start: Long, val stop: Long, val title: String, val league: String, val sport: String, val ch: Channel, val cost: Int = 0, val onAir: Boolean = false)

/**
 * What SPORT TV and DAZN announce themselves for Portugal: SPORT TV's guide page (ten days) and DAZN's schedule (a page a
 * day), public and without a key. They confirm a match days before the TV guides do, and know those no fixture list has
 * (the Saudi Super Cup, boxing). Only live programmes are read: no replay, no magazine. Then RTP Play's event channels
 * (RTP Desporto), and the free events the home computer checked from Portugal (tools/sport_watch.py), once published.
 */
object Grids {
    private const val SPORTTV = "https://www.sporttv.pt/guia"
    private const val DAZN = "https://epg.discovery.indazn.com/eu/v5/Epg?country=pt&languageCode=pt&openBrowse=true&timeZoneOffset=0&date="
    private const val RTP = "https://www.rtp.pt/play/direto"
    private const val WATCH = "https://raw.githubusercontent.com/searadacunha/IPTV4FREE/health/sport-live.json"
    private const val DAYS = 7
    private const val HOUR = 3600_000L
    private const val MAX_AGE = 3 * HOUR
    private const val DAY = 24 * HOUR
    private val EVENT = Regex("""<a\s+title="([^"]*)"\s+href="/play/direto/rtpdesporto(\d+)"""")
    private val DATED = Regex("""(?i)(\d{1,2}) (\w{3}) \| (\d{1,2})H(\d\d)\s+(.+)""")
    private val MONTHS = "JAN FEV MAR ABR MAI JUN JUL AGO SET OUT NOV DEZ".split(' ')
    private val SUB = listOf(Access.SUBSCRIPTION_REQUIRED, Access.PROVIDER_INTEGRATION_UNAVAILABLE)
    private val STUDIO = Regex("(?i)informa|antevis|rescaldo|not[ií]cias|magazine|resumo")
    private val FIGHTS = setOf("Boxe", "Artes Marciais")
    private val UPPER = setOf("ac", "ad", "afs", "as", "ud", "scu", "eua", "uae", "ii", "iii")
    private val cache = HashMap<String, Pair<Long, List<Airing>>>()

    /** "AL AHLI X AL NASSR - FINAL" as people write it: "Al Ahli – Al Nassr - Final". */
    internal fun pretty(s: String): String {
        val words = s.trim().split(' ').filter { it.isNotEmpty() }
        val loud = s == s.uppercase(Locale.ROOT)
        return words.joinToString(" ") { w ->
            val l = w.lowercase(Locale.ROOT)
            when {
                l == "x" || l == "vs" || l == "vs." -> "–"
                !loud || l in UPPER || l.length in 2..3 && l.none { it in "aeiouyáéíóúâêôãõ" } -> w // FC, SL, NBA: initials
                else -> l.replaceFirstChar { it.titlecase(Locale.ROOT) }
            }
        }
    }

    /** SPORT TV's guide page holds the whole guide as one flat JSON array whose objects point to its other elements by index. */
    internal fun sportTv(page: String, channels: List<Channel>): List<Airing> {
        val tag = page.indexOf("id=\"__NUXT_DATA__\"")
        val from = page.indexOf('>', tag) + 1
        val a = JSONArray(page.substring(from, page.indexOf("</script>", from)))
        fun JSONObject.at(k: String): Any? = (opt(k) as? Int)?.let { a.opt(it) }
        fun JSONObject.name(k: String, field: String) = (at(k) as? JSONObject)?.at(field)?.toString().orEmpty()
        return (0 until a.length()).mapNotNull { i ->
            val o = a.opt(i) as? JSONObject ?: return@mapNotNull null
            if (!o.has("descricao") || !o.has("canal") || o.at("tipoEmissao") != "DIRETO") return@mapNotNull null
            val start = (o.at("data") as? Number)?.toLong() ?: return@mapNotNull null
            val league = o.name("agregador2", "nome")
            if (STUDIO.containsMatchIn(league)) return@mapNotNull null
            val id = o.name("canal", "id")
            val ch = channels.firstOrNull { "/canal/$id/" in it.url }
                ?: Channel(o.name("canal", "nome").replace('.', ' '), "https://sporttv.pt/live/canal/$id/", access = SUB, app = "sporttv", operators = true)
            Airing(start, start + ((o.at("duracao") as? Number)?.toLong() ?: (2 * HOUR)), pretty(o.at("descricao").toString()), pretty(league.substringBeforeLast(" - ")),
                o.name("modalidade", "nomeModalidade"), ch)
        }
    }

    /** A day of DAZN's schedule: the events, not its linear channels. */
    internal fun dazn(o: JSONObject): List<Airing> = o.getJSONArray("Tiles").objects().mapNotNull { t ->
        val start = Sport.time(t.optString("Start"))
        if (start == null || t.optBoolean("IsLinear") || t.optString("Type") !in setOf("Live", "UpComing")) return@mapNotNull null
        val paid = t.optJSONArray("EntitlementIds")?.strings().orEmpty()
        val cost = if (t.optBoolean("IsPlayForFree")) R.string.sl_account else if (paid.any { "_ppv_" in it }) R.string.sl_ppv else 0
        fun name(k: String) = t.optJSONObject(k)?.optString("Title").orEmpty().trim()
        val stop = Sport.time(t.optString("End")) ?: (start + if (name("Sport") in FIGHTS) 5 * HOUR else 5 * HOUR / 2) // no end before the event starts
        Airing(start, stop, pretty(t.optString("Title")), name("Competition"), name("Sport"),
            Channel("DAZN", "https://www.dazn.com/pt-PT/fixture/ContentId:" + t.optString("EventId"), access = SUB, app = "dazn"), cost)
    }

    /** RTP's event channels, "RTP Desporto 1 - 13 JAN | 16H30 Sérvia x Uruguai | IHF ..." (Portuguese time); without a date, it is on now. */
    internal fun rtp(page: String, now: Long): List<Airing> = EVENT.findAll(page).mapNotNull { m ->
        val n = m.groupValues[2]
        val all = m.groupValues[1].substringAfter("RTP Desporto $n - ").replace("&amp;", "&").trim()
        val d = DATED.matchEntire(all)?.groupValues
        val month = d?.let { MONTHS.indexOf(it[2].uppercase(Locale.ROOT)) } ?: -1
        val text = if (d != null && month >= 0) d[5] else all
        val start = if (d != null && month >= 0) Calendar.getInstance(TimeZone.getTimeZone("Europe/Lisbon")).run {
            timeInMillis = now
            set(get(Calendar.YEAR), month, d[1].toInt(), d[3].toInt(), d[4].toInt(), 0)
            set(Calendar.MILLISECOND, 0)
            if (timeInMillis < now - 30 * DAY) add(Calendar.YEAR, 1) // January, announced in December
            timeInMillis
        } else now
        val title = text.substringBefore(" | ")
        val league = text.substringAfter(" | ", "")
        if (Sport.sides(title).size != 2) null else Airing(start, start + 5 * HOUR / 2, pretty(title), league, league,
            Channel("RTP Desporto $n", "https://streaming-live.rtp.pt/liverepeater/smil:desporto${n}HD.smil/playlist.m3u8", source = "RTP"), onAir = start == now)
    }.toList()

    /** sport-live.json: only what plays here without an account, an https stream or a YouTube video; a file of yesterday says nothing. */
    internal fun watched(o: JSONObject, now: Long): List<Airing> {
        if (now - o.getLong("at") !in -HOUR..DAY) return emptyList()
        return o.getJSONArray("events").objects().flatMap { e ->
            e.getJSONArray("x").objects().mapNotNull { x ->
                val url = x.getString("u")
                val id = url.substringAfter("https://www.youtube.com/watch?v=", "")
                val ch = when (x.getString("k")) {
                    "youtube" -> if (id.isEmpty()) null else Channel(x.getString("n"), url, "https://i.ytimg.com/vi/$id/mqdefault.jpg", "YouTube", x.getString("n"))
                    "stream" -> if (!url.startsWith("https://")) null else Channel(x.getString("n"), url, alts = x.optJSONArray("alts")?.strings().orEmpty().filter { it.startsWith("https://") })
                    else -> null
                }
                ch?.let { Airing(e.getLong("a"), e.getLong("z"), e.getString("t"), e.optString("l"), e.optString("s"), it) }
            }
        }
    }

    private fun kept(key: String, age: Long = MAX_AGE, read: () -> List<Airing>): List<Airing> {
        val now = System.currentTimeMillis()
        synchronized(cache) { cache[key]?.takeIf { now - it.first in 0 until age }?.let { return it.second } }
        val l = try { read() } catch (e: Exception) { // a site that changed or does not answer: the rubric does without it
            Log.w(TAG, "grid $key: $e")
            return synchronized(cache) { cache[key]?.second.orEmpty() }
        }
        synchronized(cache) { cache[key] = now to l }
        return l
    }

    /** The downloads to run, each giving its programmes: SPORT TV's page, RTP's, the checked free events and DAZN's next days. */
    fun jobs(c: Context, now: Long): List<() -> List<Airing>> {
        val day = SimpleDateFormat("yyyy-MM-dd", Locale.ROOT).apply { timeZone = TimeZone.getTimeZone("UTC") }
        return listOf({ kept("sporttv") { sportTv(httpText(SPORTTV), Registry.channels(c, "sporttv")) } },
            { kept("rtp", HOUR / 2) { rtp(httpText(RTP), now) } }, { kept("watched", HOUR / 4) { watched(JSONObject(httpText(WATCH)), now) } }) +
            (0 until DAYS).map { d -> day.format(Date(now + d * 24 * HOUR)) }.map { date -> { kept("dazn $date") { dazn(JSONObject(httpText(DAZN + date))) } } }
    }
}
