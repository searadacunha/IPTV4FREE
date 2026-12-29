package com.local.streaming4free

import android.content.Context
import android.util.Log
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import java.util.concurrent.Callable
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/**
 * Sport en direct: the matches and fights of the coming days, each with where to watch it from Portugal. Fixtures come
 * from ESPN's public API and from what the broadcasters announce themselves (SPORT TV's and DAZN's own schedules, the
 * broadcasters' YouTube channels: Grids.kt, YouTube.kt), which also know the finals and fights ESPN does not list.
 * A source is "announced" when one of those schedules, or a programme of the loaded TV guides on air 15 minutes after
 * kick-off, names the event; the competition's usual broadcaster is only suggested, and said to be so, when none does.
 * Sorted: free and playable here, free with an account, then the subscriptions this TV has an app for, then the others.
 */
object Sport {
    private const val ESPN = "https://site.api.espn.com/apis/site/v2/sports/"
    private const val MIN = 60_000L
    private const val HOUR = 60 * MIN
    private const val DAY = 24 * HOUR
    private const val FREE = 0
    private const val ACCOUNT = 1
    private const val MINE = 2
    private const val OTHER = 3
    private val PAY = listOf("sporttv", "dazn", "eurosport", "bein", "espn", "skysports", "tntsports", "canalplus", "rmcsport")
    internal val BOXING = Regex("(?i)\\bbox(e|ing|eo)\\b(?! day)|pugilato") // "Boxing Day" is football (LiveModeTV, 21/12)
    // the three below read folded text: no capitals, no accents
    private val COMBAT = Regex("\\bbox(e|ing|eo)\\b(?! day)|\\bmma\\b|\\bufc\\b|kickbox|muay|artes marciais|desportos combate|oktagon|\\bpfl\\b|bellator|one championship")
    private val MAJOR = Regex("supertaca|super ?cup|supercopa|\\btaca d|\\bcopa d|coppa|fa cup|champions|campeoes|liga europa|europa league|confer[ee]nc|nacoes|nations league|" +
        "\\bmundial|world cup|\\beuro 20|qualific|libertadores|arabia saudita|saudi|premier league|laliga ea|bundesliga|serie a\\b|ligue 1|liga portugal")
    private val FEDERATION = Regex("liga 3|liga bpi|campeonato de portugal|taca de portugal|liga placard|next gen|selecao")
    private val FOOTBALL = Regex("futebol|supertaca|supercup")
    private val RESERVE = Regex("(?i)\\bb\\b|\\bsub[- ]?\\d\\d|\\bu-?\\d\\d\\b|feminin|frauen|women|\\(f\\)")
    private val REPLAY = Regex("(?i)re-?air|replay|re-?run|recorded|rediff|gravado|highlights")
    /** Two names, but not their match: people talking over a match they cannot show ("WATCHPARTY ... SEM IMAGENS"), or an old one. */
    private val NO_MATCH = Regex("(?i)watch ?-?(party|parties|along)|sem imagens|sin im[aá]genes|sans images|no (footage|pictures)|\\b(r[aá]dio|[aá]udio|relato)\\b|react|rea[cç]|" +
        "(jogo|partido|match) (completo|complet|entier)|full (match|game|event|fight(?! card))|gameplay|e-?football|podcast")
    /** The match's own title, but a description that says people tell it, without its pictures (A BOLA, 29/12): TALK in tools/sport_watch.py. */
    private val TOLD = Regex("(?i)\\brelato (do|da|em|ao|completo)\\b|watch ?-?(party|parties|along)|sem imagens|sin im[aá]genes|sans images|no (footage|pictures)|\\baudio only\\b")
    private val VERSUS = Regex("(?i)\\s+(?:–|x|vs?\\.?|@)\\s+")
    private val LIVE = Regex("(?i)direto|direct|\\blive\\b|ao vivo|en vivo|\\(d\\)")
    private val NON_WORD = Regex("[^a-z0-9]+")
    // too common to name a team alone; the whole name still does ("real madrid", "man united")
    private val STOP = setOf("club", "clube", "futebol", "football", "soccer", "united", "city", "real", "athletic", "atletico", "deportivo",
        "olympique", "saint", "borussia", "internacional", "sport", "sports", "town", "rovers", "wanderers", "the")
    private val SUB = listOf(Access.SUBSCRIPTION_REQUIRED, Access.PROVIDER_INTEGRATION_UNAVAILABLE)
    /** The usual broadcasters of sport.json's "pt" ("id:..." there is a channel of the catalog): OK opens the official app, or the operators' apps. */
    private val BRANDS = mapOf(
        "sporttv" to Channel("SPORT TV", "https://sporttv.pt/", access = SUB, app = "sporttv", operators = true),
        "dazn" to Channel("DAZN", "https://www.dazn.com/", access = SUB, app = "dazn", operators = true),
        "btv" to Channel("BTV", "https://www.slbenfica.pt/pt-pt/btv", access = SUB, operators = true),
        "eurosport" to Channel("Eurosport", "https://www.eurosport.pt/", access = SUB, app = "hbomax", operators = true),
        "canal11" to Channel("Canal 11", "https://www.canal11.pt/", id = "Canal.11.HD.pt", access = listOf(Access.PROVIDER_INTEGRATION_UNAVAILABLE), operators = true),
    )

    class Event(val id: String, val feed: String, val league: String, val start: Long, val state: String, val detail: String,
                val title: String, val teams: Set<String>, val sides: List<Set<String>>, val card: Boolean, val tv: List<String>, val logo: String,
                val timed: Boolean = true, end: Long = 0) {
        val stop = if (end > start) end else start + if (card) 6 * HOUR else 2 * HOUR
    }

    /** A way to watch. [announced]: a schedule names the event on that channel; false: only where the competition usually is. [cost]: see [Airing]. */
    class Source(val ch: Channel, val rank: Int, val announced: Boolean, val cost: Int = 0)

    /** A row of the rubric. [wanted]: a priority of its own; the others only show while they are on air or free. [free]: see [costsNothing]. */
    private class Entry(val p: Programme, val rank: Int, val star: Boolean, val combat: Boolean, val wanted: Boolean, val free: Boolean)

    /** Free here, or with a free account, on a channel that announces it: a usual broadcaster nobody confirms is no free match. */
    internal fun costsNothing(src: List<Source>) = src.any { it.announced && it.rank <= ACCOUNT }

    /** SPORT TV+ asks for no SPORT TV subscription (its own FAQ), only for a TV operator. */
    private fun withOperator(ch: Channel) = ch.operators && (ch.officialApp == null || "/canal/7133/" in ch.url)

    private class Conf(val feeds: List<JSONObject>, val teams: List<JSONObject>, val pt: JSONObject, val home: JSONObject, val seen: JSONObject, val aliases: Map<String, List<String>>)

    @Volatile private var conf: Conf? = null
    private val pages = ConcurrentHashMap<String, Pair<Long, String>>()
    @Volatile private var made: Pair<Long, List<Entry>> = 0L to emptyList()

    private fun conf(c: Context) = conf ?: JSONObject(c.assets.open("sport.json").bufferedReader().use { it.readText() }).let { o ->
        val al = o.optJSONObject("aliases") ?: JSONObject()
        Conf(o.getJSONArray("feeds").objects(), o.getJSONArray("teams").objects(), o.optJSONObject("pt") ?: JSONObject(), o.optJSONObject("home") ?: JSONObject(),
            o.optJSONObject("seen") ?: JSONObject(), al.keys().asSequence().associate { key(it).trim() to al.getJSONArray(it).strings() })
    }.also { conf = it }

    // ---------- matching, the same as tools/sport_grids.py ----------

    /** Lowercase, no accents, single spaces, padded: " man united ". */
    internal fun key(s: String) = " " + fold(s).split(NON_WORD).filter { it.isNotEmpty() }.joinToString(" ") + " "

    /** What a guide may write for a team: its names, their aliases, their distinctive words. */
    internal fun phrases(names: List<String>, aliases: Map<String, List<String>>): Set<String> {
        val whole = names.filter { it.isNotBlank() }.mapTo(HashSet()) { key(it) }
        whole += whole.toList().flatMap { n -> aliases[n.trim()].orEmpty().map(::key) }
        return whole + whole.flatMap { n -> n.trim().split(' ').filter { it.length >= 4 && it !in STOP }.map { " $it " } }
    }

    /** The title names this event: both teams of a match, "UFC" for a card; a show without two names is only found under its own title. */
    internal fun shows(e: Event, title: String) = key(title).let { t ->
        if (e.card) " ufc " in t else if (e.sides.size != 2) t == key(e.title) else e.sides.all { side -> side.any { it in t } }
    }

    /** The two names of a match or a fight title, without what surrounds them ("Final", a competition), or an empty list. */
    internal fun sides(title: String): List<String> = title.split(VERSUS).takeIf { it.size == 2 }
        ?.let { (a, b) -> listOf(a.substringAfterLast('|').substringAfterLast(": ").trim(), b.substringBefore(" - ").substringBefore('|').substringBefore(": ").trim()) }.orEmpty()

    /**
     * A live programme starting at [start] shows this event: it names both teams around kick-off (YouTube opens up to two
     * hours before), or one of them at kick-off, the other being spelt otherwise: a team plays one match at a time.
     */
    internal fun same(e: Event, start: Long, title: String, onAir: Boolean = false): Boolean {
        val t = key(title)
        val gap = if (onAir && start in e.start..e.stop) 0 else start - e.start // on air since an unknown hour: with an event that is on too
        if (e.card) return " ufc " in t && gap in -3 * HOUR..6 * HOUR
        if (e.sides.size != 2) return t == key(e.title) && gap in -HOUR..HOUR
        if (RESERVE.containsMatchIn(title) != RESERVE.containsMatchIn(e.title)) return false // the women's, the B or the youth team
        val named = e.sides.count { side -> side.any { it in t } }
        return named == 2 && gap in -150 * MIN..HOUR || named == 1 && gap in -45 * MIN..15 * MIN
    }

    /** On air 15 minutes after kick-off (a match), or during the first six hours (a card): not a replay, not the studio. */
    internal fun onAir(e: Event, p: Guide.Prog) = if (e.card) p.start < e.start + 6 * HOUR && p.stop > e.start else e.start + 15 * MIN in p.start until p.stop

    // ---------- fixtures ----------

    private val ISO = SimpleDateFormat("yyyy-MM-dd'T'HH:mm", Locale.ROOT).apply { timeZone = TimeZone.getTimeZone("UTC") }
    internal fun time(s: String): Long? = try { synchronized(ISO) { ISO.parse(s.take(16))?.time } } catch (e: Exception) { null }

    /** ESPN scoreboard or team schedule to events; [only]: the teams to keep of a league. */
    internal fun parse(o: JSONObject, feed: String, only: Set<String>?, aliases: Map<String, List<String>>): List<Event> {
        val league = o.optJSONArray("leagues")?.optJSONObject(0)?.optString("name").orEmpty()
        return o.optJSONArray("events")?.objects().orEmpty().mapNotNull { e -> try { event(e, feed, league, only, aliases) } catch (x: Exception) { null } }
    }

    private fun event(e: JSONObject, feed: String, leagueName: String, only: Set<String>?, aliases: Map<String, List<String>>): Event? {
        val c = e.getJSONArray("competitions").getJSONObject(0)
        val type = (e.optJSONObject("status") ?: c.optJSONObject("status"))?.optJSONObject("type")
        val lg = e.optJSONObject("league")
        val start = time(e.getString("date")) ?: return null
        val sport = feed.substringBefore('/')
        val f = lg?.optString("slug")?.takeIf { it.isNotEmpty() }?.let { "$sport/$it" } ?: feed
        val league = lg?.optString("name")?.takeIf { it.isNotEmpty() } ?: leagueName
        val state = type?.optString("state").orEmpty()
        val detail = type?.optString("shortDetail").orEmpty()
        val tv = c.optJSONArray("broadcasts")?.objects().orEmpty().flatMap { b -> b.optJSONArray("names")?.strings() ?: listOfNotNull(b.optJSONObject("media")?.optString("shortName")) }
        if (sport == "mma") return Event(e.getString("id"), f, league, start, state, detail, e.optString("name"), emptySet(), emptyList(), true, tv, "")
        val sides = c.optJSONArray("competitors")?.objects().orEmpty().sortedBy { it.optString("homeAway") != "home" }
        if (sides.size != 2) return null
        val teams = sides.map { it.optJSONObject("team") ?: JSONObject() }
        val ids = teams.mapTo(HashSet()) { it.optString("id") }
        if (only != null && ids.none { it in only }) return null
        val names = teams.map { t -> listOf("displayName", "shortDisplayName", "name", "location").map { t.optString(it) } }
        val score = sides.map { s -> s.opt("score").let { if (it is JSONObject) it.optString("displayValue") else it?.toString().orEmpty() } }
        val title = if (state == "pre" || score.any { it.isEmpty() }) "${names[0][0]} – ${names[1][0]}" else "${names[0][0]} ${score[0]}–${score[1]} ${names[1][0]}"
        val timed = c.optBoolean("timeValid", true) && e.optBoolean("timeValid", true) // false: the day is set, the hour is not
        val logo = teams[0].optString("logo").ifEmpty { teams[0].optJSONArray("logos")?.optJSONObject(0)?.optString("href").orEmpty() }
        return Event(e.getString("id"), f, league, start, state, detail, title, ids, names.map { phrases(it, aliases) }, false, tv, logo, timed)
    }

    private fun page(url: String, ttl: Long): JSONObject? = try {
        val now = System.currentTimeMillis()
        JSONObject(pages[url]?.takeIf { now - it.first in 0 until ttl }?.second ?: httpText(url).also { pages[url] = now to it })
    } catch (e: Exception) { // one league that does not answer never empties the rubric
        Log.w(TAG, "sport $url: $e")
        null
    }

    /** Runs the jobs six at a time; what has not answered in 25 seconds is left out. */
    private fun <T> parallel(jobs: List<() -> T>): List<T> {
        if (jobs.isEmpty()) return emptyList()
        val pool = Executors.newFixedThreadPool(6)
        return try {
            pool.invokeAll(jobs.map { j -> Callable { j() } }, 25, TimeUnit.SECONDS).filter { !it.isCancelled }.mapNotNull { try { it.get() } catch (e: Exception) { null } }
        } finally {
            pool.shutdownNow()
        }
    }

    /** The matches and cards from three hours ago to a week ahead (two months for the followed teams), not finished, by start. Blocking. */
    private fun events(k: Conf, now: Long): List<Event> {
        val fmt = SimpleDateFormat("yyyyMMdd", Locale.ROOT).apply { timeZone = TimeZone.getTimeZone("UTC") }
        val window = (-1..7).mapTo(HashSet()) { fmt.format(Date(now + it * 24 * HOUR)) }
        val today = fmt.format(Date(now))
        val firsts = parallel(k.feeds.map { f -> { f to page(ESPN + f.getString("k") + "/scoreboard", if (f.getString("k").startsWith("mma/")) 5 * MIN else 6 * HOUR) } })
        val jobs = ArrayList<() -> List<Event>>()
        for (t in k.teams) jobs += { page(ESPN + "${t.getString("sport")}/all/teams/${t.getString("id")}/schedule?fixture=true", 30 * MIN)?.let { parse(it, t.getString("sport") + "/all", null, k.aliases) }.orEmpty() }
        for ((f, first) in firsts) {
            first ?: continue
            val feed = f.getString("k")
            val only = f.optJSONArray("teams")?.strings()?.toSet()
            if (feed.startsWith("mma/")) { jobs += { parse(first, feed, only, k.aliases) }; continue } // the next card
            val cal = first.optJSONArray("leagues")?.optJSONObject(0)?.optJSONArray("calendar")
            val days = (0 until (cal?.length() ?: 0)).mapNotNullTo(HashSet()) { (cal?.opt(it) as? String)?.take(10)?.replace("-", "") }.filter { it in window }
            for (d in days) jobs += { page(ESPN + feed + "/scoreboard?dates=$d", if (d == today) 2 * MIN else 3 * HOUR)?.let { parse(it, feed, only, k.aliases) }.orEmpty() }
        }
        val byId = LinkedHashMap<String, Event>()
        parallel(jobs).flatten().forEach { e -> if (e.state == "in" || byId[e.id]?.state != "in") byId[e.id] = e } // a scoreboard's live state wins
        val mine = ids(k)
        return byId.values.filter { e -> e.state != "post" && e.start in now - (if (e.card) 8 else 3) * HOUR..now + (if (e.card || e.teams.any { it in mine }) 60 else 7) * DAY }
            .sortedBy { it.start }
    }

    /** The followed team a side is, by its whole name ("Portugal", never "Portugal Sub-21"), or null. */
    private fun followed(k: Conf, side: String): String? = key(side).let { s -> k.teams.firstOrNull { t ->
        val n = key(t.getString("n"))
        s == n || k.aliases[n.trim()].orEmpty().any { key(it) == s }
    }?.getString("id") }

    /** What the broadcasters announce and no fixture list has: one event per match or fight, whoever shows it. */
    private fun announced(k: Conf, airings: List<Airing>, known: List<Event>, now: Long): List<Event> {
        val out = ArrayList<Event>()
        for (a in airings.sortedBy { it.start }) {
            if (a.stop <= now || (known + out).any { same(it, a.start, a.title, a.onAir) }) continue
            val names = sides(a.title)
            out += Event("tv:" + a.ch.url + a.start, "", a.league, a.start, if (a.start <= now) "in" else "pre", "", a.title, names.mapNotNullTo(HashSet()) { followed(k, it) },
                names.map { phrases(listOf(it), k.aliases) }, false, emptyList(), "", timed = !a.onAir, end = a.stop)
        }
        return out
    }

    // ---------- sources ----------

    private fun rank(c: Context, ch: Channel, cost: Int = 0): Int = when {
        ch.isYouTube -> FREE // read from this country: a video refused here is left out (YouTube.kt)
        ch.blocked.isEmpty() -> if (Checks.works(ch.url) == false) OTHER else FREE
        cost == R.string.sl_account -> ACCOUNT
        ch.officialApp?.let { id -> APPS.firstOrNull { it.id == id }?.ready(c.packageManager) } == true -> MINE
        ch.operators && OPERATORS.any { id -> APPS.first { it.id == id }.ready(c.packageManager) } -> MINE
        else -> OTHER
    }

    /** A pay channel's guide: under its registry name, else its brand name ("DAZN 1 · Portugal" is "DAZN 1" in the guide). */
    private fun schedule(ch: Channel): List<Guide.Prog> {
        val country = if (ch.operators) "pt" else countryOf(ch.id)
        return Guide.schedule(ch, country).ifEmpty { Guide.schedule(ch.copy(title = ch.title.substringBefore(" · "), url = "sport:" + ch.url), country) }
    }

    /** The free feed of Canal 11 is its international one: what the federation owns is there, a match of others (the AFC's) may not be. */
    internal fun certain(ch: Channel, title: String) = channelKey(ch.id) != "canal11.pt" || ch.blocked.isNotEmpty() || FEDERATION.containsMatchIn(fold(title))

    /** The channels of sport.json "home" that show this match: the club at home owns it. */
    internal fun atHome(clubs: JSONObject?, e: Event): List<String> = clubs?.keys()?.asSequence()
        ?.firstOrNull { e.sides.size == 2 && key(it) in e.sides[0] }?.let { clubs.getJSONArray(it).strings() }.orEmpty()

    /** "id:RTP1.pt": that channel of the catalog. */
    private fun listed(c: Context, b: String) = Catalog.all(c).firstOrNull { channelKey(it.id) == b.drop(3).lowercase(Locale.ROOT) }

    private fun sources(c: Context, k: Conf, e: Event, guided: List<Pair<Channel, List<Guide.Prog>>>, airings: List<Airing>): List<Source> {
        val out = LinkedHashMap<String, Source>()
        for (a in airings) if (same(e, a.start, a.title, a.onAir)) out.getOrPut(a.ch.url) { Source(a.ch, rank(c, a.ch, a.cost), true, a.cost) }
        for ((ch, progs) in guided) progs.firstOrNull { onAir(e, it) && shows(e, it.title) }?.let { p -> out.getOrPut(ch.url) { Source(ch, rank(c, ch), certain(ch, p.title)) } }
        // a club whose home matches are all on free channels: on one of them, which the guide only names the day before
        for (id in atHome(k.home.optJSONObject(e.feed), e)) listed(c, id)?.let { ch -> out.getOrPut(ch.url) { Source(ch, rank(c, ch), true) } }
        val have = out.values.mapNotNullTo(HashSet()) { it.ch.officialApp ?: it.ch.title.substringBefore(' ').lowercase(Locale.ROOT) }
        val found = out.isNotEmpty()
        for (b in k.pt.optJSONArray(e.feed)?.strings().orEmpty()) {
            val listed = if (b.startsWith("id:")) listed(c, b) else null
            // a free channel is always worth a try; the pay ones only while nobody announces the event
            val ch = listed ?: BRANDS[b]?.takeIf { !found && b !in have }?.let { it.copy(url = it.url + "#" + e.id, logo = e.logo) } ?: continue // one per event: its own key in the rows
            out.getOrPut(ch.url) { Source(ch, rank(c, ch), false) }
        }
        return out.values.sortedWith(compareBy({ it.rank }, { !it.announced }))
    }

    private fun label(c: Context, s: Source) = c.getString(if (s.cost != 0) s.cost else if (withOperator(s.ch)) R.string.sl_operator else listOf(R.string.sl_free, R.string.sl_account, R.string.sl_sub, R.string.sl_sub_other)[s.rank]) +
        ", " + c.getString(if (s.announced) R.string.sl_announced else R.string.sl_usual)

    private fun programme(c: Context, k: Conf, e: Event, src: List<Source>): Programme {
        val best = src.firstOrNull()?.ch ?: Channel(c.getString(R.string.sl_none), "sport:" + e.id, e.logo, access = listOf(Access.NO_SOURCE))
        val lines = src.take(6).map { "• " + it.ch.title + " · " + label(c, it) }
        val abroad = (k.seen.optJSONArray(e.feed)?.objects().orEmpty().filter { it.optString("c") != "pt" }
            .map { it.getString("n") + " (" + it.getString("c").uppercase(Locale.ROOT) + ")" } + e.tv.map { "$it (US)" }).distinct().take(8)
        val desc = (listOfNotNull(c.getString(R.string.sl_tbd).takeIf { !e.timed && e.state != "in" }) + lines +
            listOfNotNull(abroad.takeIf { it.isNotEmpty() }?.let { c.getString(R.string.sl_also, it.joinToString(", ")) })).joinToString("\n")
        val live = if (e.state == "in") listOf((c.getString(R.string.sl_live) + " " + e.detail).trim()) else emptyList()
        return Programme(if (best.logo.isEmpty() && e.logo.isNotEmpty()) best.copy(logo = e.logo) else best,
            Guide.Prog(e.start, e.stop, e.title, desc, (listOf(e.league) + live).filter { it.isNotBlank() }.joinToString(" · ")),
            src.take(8).map { it.ch to label(c, it) }, e.timed, likely = src.firstOrNull()?.announced == false)
    }

    /** The YouTube lives that show a match or a fight (two names), not a podcast, a draw or a replay. */
    internal fun youtube(lives: List<YouTubeLives.Live>, now: Long): List<Airing> = lives.filter { sides(it.title).size == 2 && !REPLAY.containsMatchIn(it.title) && !NO_MATCH.containsMatchIn(it.title) && !TOLD.containsMatchIn(it.about) }.map { l ->
        val start = if (l.start > 0) l.start else now
        Airing(start, start + 3 * HOUR, l.title, "YouTube", "", Channel(l.ch.source, l.ch.url, l.ch.logo, l.ch.group, l.ch.source), onAir = l.start == 0L)
    }

    /** The checked catalog's channels: a relay of the owner's lists (a "DAZN 3" of the lab build) is never offered as a free source of a match. */
    internal fun official(lib: List<Info>) = lib.filter { i -> i.ch.blocked.isEmpty() && !i.ch.isYouTube && i.groups.any { it.startsWith("row:") } }

    /** Every event with its sources, then the guides' live boxing; kept a minute. Blocking. */
    @Synchronized
    private fun all(c: Context, lib: List<Info>): List<Entry> {
        val now = System.currentTimeMillis()
        made.takeIf { now - it.first in 0 until MIN }?.let { return it.second }
        val k = conf(c)
        var fixtures = emptyList<Event>()
        var grids = emptyList<Airing>()
        var lives = emptyList<Airing>()
        parallel(listOf({ fixtures = events(k, now) }, { grids = parallel(Grids.jobs(c, now)).flatten() },
            { lives = youtube(YouTubeLives.all(c, "sport"), now) }))
        val airings = (grids + lives).filter { it.stop > now }
        val extra = announced(k, airings, fixtures, now)
        val guided = official(lib).map { it.ch to Guide.schedule(it.ch, it.country) } +
            PAY.flatMap { g -> Registry.channels(c, g) }.filter { it.blocked.isNotEmpty() }.map { it to schedule(it) } +
            listOf("canal11", "btv").map { BRANDS.getValue(it) }.map { it to Guide.schedule(it, "pt") }
        val withGuide = guided.filter { it.second.isNotEmpty() }
        val mine = ids(k)
        val matches = (fixtures + extra).map { e ->
            val src = sources(c, k, e, withGuide, airings)
            val a = if (e.feed.isEmpty()) airings.first { "tv:" + it.ch.url + it.start == e.id } else null
            val combat = e.card || a != null && COMBAT.containsMatchIn(fold(a.sport + " " + a.league + " " + a.title))
            val star = e.teams.any { it in mine }
            // DAZN's " - Lebanon", " - Albania": a competition of the same name elsewhere
            val major = a == null || FOOTBALL.containsMatchIn(fold(a.sport + a.league)) && " - " !in a.league && MAJOR.containsMatchIn(fold(a.league)) && !RESERVE.containsMatchIn(a.title + a.league)
            Entry(programme(c, k, e, src), src.firstOrNull()?.rank ?: OTHER + 1, star, combat, star || combat || major, costsNothing(src))
        }
        val titles = matches.mapTo(HashSet()) { key(it.p.prog.title) }
        val fights = withGuide.flatMap { (ch, progs) ->
            progs.filter { it.stop > now && it.start < now + 30 * HOUR && LIVE.containsMatchIn(it.title) && (BOXING.containsMatchIn(it.title) || BOXING.containsMatchIn(it.category)) }
                .map { rank(c, ch).let { r -> Entry(Programme(ch, it), r, false, true, true, r <= ACCOUNT) } }
        }
        val list = (matches + fights.filter { key(it.p.prog.title) !in titles }.distinctBy { key(it.p.prog.title) + it.p.prog.start / HOUR }).sortedBy { it.p.prog.start }
        Log.i(TAG, "sport: ${fixtures.size} fixtures, ${grids.size} announced on SPORT TV, DAZN and RTP or checked, ${lives.size} on YouTube, ${list.size} rows in ${System.currentTimeMillis() - now} ms")
        made = now to list
        return list
    }

    private fun ids(k: Conf) = k.teams.mapTo(HashSet()) { it.getString("id") }

    private fun rows(c: Context, lib: List<Info>, keep: (Entry, Long) -> Boolean): List<Item> = System.currentTimeMillis().let { t -> all(c, lib).filter { keep(it, t) }.map { it.p } }

    /** Live, or starting within half an hour: the followed teams first, then what is free. */
    fun now(c: Context, lib: List<Info>): List<Item> = System.currentTimeMillis().let { t ->
        all(c, lib).filter { it.p.prog.start < t + 30 * MIN && it.p.prog.stop > t }.sortedWith(compareBy({ !it.star }, { !it.wanted }, { it.rank }, { it.p.prog.start })).map { it.p }
    }

    /** The rest of the week. */
    fun next(c: Context, lib: List<Info>): List<Item> = rows(c, lib) { e, t -> e.wanted && e.p.prog.start in t + 30 * MIN..t + 7 * DAY }

    /** Cristiano Ronaldo's teams (sport.json "teams"): the match on air and the next ones, whatever the month. */
    fun star(c: Context, lib: List<Info>): List<Item> = rows(c, lib) { e, _ -> e.star }.take(12)

    /** Boxing, MMA, kickboxing: on air and to come. */
    fun fights(c: Context, lib: List<Info>): List<Item> = rows(c, lib) { e, _ -> e.combat }

    /** What this week costs nothing in Portugal, here, on YouTube or in DAZN's app with a free account: the great matches and the fights first. */
    fun free(c: Context, lib: List<Info>): List<Item> = System.currentTimeMillis().let { t ->
        all(c, lib).filter { it.free && it.p.prog.start < t + 7 * DAY && it.p.prog.stop > t }.sortedBy { !it.wanted }.map { it.p }
    }
}
