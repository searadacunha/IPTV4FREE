package com.local.streaming4free

import android.content.Context
import android.content.SharedPreferences
import android.content.res.Configuration
import android.util.Log
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.util.Locale
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors

const val TAG = "S4F"

/** Downloads, parsing and search run here, never on the main thread. */
val IO = Executors.newFixedThreadPool(2)

fun JSONArray.objects() = (0 until length()).map { getJSONObject(it) }

fun channel(o: JSONObject) = Channel(o.getString("n"), o.getString("u"), o.optString("l"), o.optString("g"), o.optString("s"), o.optString("id"), o.optString("q"),
    o.optJSONArray("a")?.strings().orEmpty(), o.optBoolean("geo"), o.optBoolean("h"),
    o.optJSONArray("ac")?.strings().orEmpty().mapNotNull { a -> Access.entries.firstOrNull { it.name == a } }, o.optString("oa").ifEmpty { null }, o.optBoolean("op"))

fun JSONArray.strings() = (0 until length()).map(::getString)

/** Text of an http(s) page, or only its first [head] bytes; [post]: a JSON body sent instead of a plain GET. Blocking; an HTTP error or a body over 8 MB throws. */
@Throws(IOException::class)
fun httpText(url: String, head: Int = 0, post: String? = null, headers: Map<String, String> = emptyMap()): String {
    val http = URL(url).openConnection() as HttpURLConnection
    try {
        http.connectTimeout = 10_000
        http.readTimeout = 20_000
        for ((name, value) in headers) http.setRequestProperty(name, value)
        if (post != null) {
            http.doOutput = true
            http.setRequestProperty("Content-Type", "application/json")
            http.outputStream.use { it.write(post.toByteArray()) }
        }
        if (http.responseCode !in 200..201) throw IOException("HTTP ${http.responseCode}")
        val max = if (head > 0) head else 8 shl 20
        val out = java.io.ByteArrayOutputStream()
        val buffer = ByteArray(16_384)
        http.inputStream.use { i ->
            while (out.size() < max) {
                val n = i.read(buffer, 0, minOf(buffer.size, max - out.size()))
                if (n < 0) break
                out.write(buffer, 0, n)
            }
        }
        if (head == 0 && out.size() >= max) throw IOException("over $max bytes")
        return out.toString("UTF-8")
    } finally {
        http.disconnect()
    }
}

/** Favorites, history, resume positions and settings: kept on the TV, nothing leaves it. */
object Store {
    private lateinit var prefs: SharedPreferences
    private lateinit var positions: SharedPreferences
    private lateinit var failures: SharedPreferences

    fun init(c: Context) {
        if (::prefs.isInitialized) return
        val app = c.applicationContext ?: c
        prefs = app.getSharedPreferences("hub", Context.MODE_PRIVATE)
        positions = app.getSharedPreferences("positions", Context.MODE_PRIVATE)
        failures = app.getSharedPreferences("failures", Context.MODE_PRIVATE)
        defaultLang = app.getString(R.string.default_ui_lang)
        defaultAudio = app.getString(R.string.default_audio_langs)
        val now = System.currentTimeMillis() // one entry per URL ever opened: forget the old ones
        val stale = failures.all.filter { (it.value as? String)?.let(Health::decode)?.stale(now) != false }.keys
        if (stale.isNotEmpty()) failures.edit().apply { stale.forEach(::remove) }.apply()
    }

    private var defaultLang = ""
    private var defaultAudio = ""

    /** Interface language; "" follows the TV's. Until chosen: the build's default (lab: French, public: the TV's). */
    var lang: String
        get() = prefs.getString("lang", null) ?: defaultLang
        set(v) = prefs.edit().putString("lang", v).apply()

    /** Preferred audio languages, comma-separated, independent of [lang]; "" follows the TV's language. */
    var audio: String
        get() = prefs.getString("audio", null) ?: defaultAudio
        set(v) = prefs.edit().putString("audio", v).apply()

    /** The user's own M3U list (an operator or subscription list): kept on this TV only, never logged or sent elsewhere. */
    var personalList: String
        get() = prefs.getString("personalList", "")!!
        set(v) = prefs.edit().putString("personalList", v).apply()

    /** Settings → display: hide the channels known to be down; the technical overlay in full screen. */
    var hideDead: Boolean
        get() = prefs.getBoolean("hideDead", true)
        set(v) = prefs.edit().putBoolean("hideDead", v).apply()
    var diag: Boolean
        get() = prefs.getBoolean("diag", false)
        set(v) = prefs.edit().putBoolean("diag", v).apply()

    /** 0 lets the player pick the quality from the bandwidth. */
    var maxHeight: Int
        get() = prefs.getInt("maxHeight", 0)
        set(v) = prefs.edit().putInt("maxHeight", v).apply()

    fun localized(c: Context): Context {
        init(c)
        if (lang.isEmpty()) return c
        val cfg = Configuration(c.resources.configuration)
        cfg.setLocale(Locale(lang))
        return c.createConfigurationContext(cfg)
    }

    /** Called on the main thread after favorites or history change, by the page on screen. */
    var onChange: (() -> Unit)? = null

    fun favorites() = list("favorites")
    fun history() = list("history")

    /** Returns true when [i] is now a favorite. */
    fun toggleFavorite(i: Item): Boolean {
        val l = favorites().toMutableList()
        val added = !l.removeAll { it.key == i.key }
        if (added) l.add(0, i)
        save("favorites", l)
        onChange?.invoke()
        return added
    }

    fun addHistory(i: Item) = save("history", (listOf(i) + history().filter { it.key != i.key }).take(40))

    fun clearHistory() {
        prefs.edit().remove("history").apply()
        positions.edit().clear().apply()
        onChange?.invoke()
    }

    /** Favourites and history after the catalog changed ([moved]), saved only when something moved. */
    fun follow(before: Set<String>, now: Set<String>, byId: Map<String, Channel>) {
        for (name in listOf("favorites", "history")) {
            val old = list(name)
            val new = moved(old, before, now, byId)
            if (new != old) save(name, new)
        }
    }

    /** Set while a downloaded catalog is being read for the first time: still set at the next start, that catalog crashed the app. */
    var catalogTrial: Long
        get() = prefs.getLong("catalogTrial", 0)
        @android.annotation.SuppressLint("ApplySharedPref") // written before the risk, not some time after
        set(v) { prefs.edit().putLong("catalogTrial", v).commit() }

    /** The guide the user's own list names in its header (url-tvg), or "". */
    var personalGuide: String
        get() = prefs.getString("personalGuide", "")!!
        set(v) = prefs.edit().putString("personalGuide", v).apply()

    /** Resume position of a film or replay; live streams have none. */
    fun position(url: String) = positions.getLong(url, 0)
    fun setPosition(url: String, ms: Long) = positions.edit().apply { if (ms > 0) putLong(url, ms) else remove(url) }.apply()

    /** What this TV saw of a URL. Entries of the old format (a bare failure time) read as unknown. */
    fun health(url: String): Health? = try { Health.decode(failures.getString(url, null)) } catch (e: ClassCastException) { null }
    fun recordOk(url: String) = setHealth(url, (health(url) ?: Health()).ok(System.currentTimeMillis()))
    fun recordFail(url: String, k: Kind) = setHealth(url, (health(url) ?: Health()).fail(k, System.currentTimeMillis()))
    private fun setHealth(url: String, h: Health) = failures.edit().putString(url, h.encode()).apply()

    /** A stream that failed on this TV for a reason of its own stays greyed out for a day, or until it plays again. */
    /** What the TV saw decides; a URL it never opened is greyed when the last check outside the TV saw it fail. */
    fun isDead(url: String) = health(url)?.dead(System.currentTimeMillis()) ?: (Checks.works(url) == false)

    private fun list(name: String): List<Item> = try {
        JSONArray(prefs.getString(name, "[]")).objects().mapNotNull { o ->
            if (o.has("app")) APPS.find { it.id == o.getString("app") } else channel(o)
        }
    } catch (e: Exception) { // unreadable after a format change: start empty rather than crash at launch
        Log.w(TAG, "$name unreadable: $e")
        emptyList()
    }

    private fun save(name: String, items: List<Item>) {
        val a = JSONArray()
        for (i in items) when (i) {
            is App -> a.put(JSONObject().put("app", i.id))
            is Channel -> a.put(JSONObject().put("n", i.title).put("u", i.url).put("l", i.logo).put("g", i.group).put("s", i.source).put("id", i.id).put("q", i.quality)
                .put("a", JSONArray(i.alts)).put("geo", i.geo).put("h", i.headers).put("ac", JSONArray(i.access.map { it.name })).put("oa", i.app).put("op", i.operators))
            else -> {}
        }
        prefs.edit().putString(name, a.toString()).apply()
    }
}

/**
 * The catalog may give a channel a better source. A channel saved with an address that was in the catalog [before] and is
 * not any more ([now]) takes the one its tvg-id has in [byId], under the name and logo it was saved with; when the tvg-id was
 * corrected since, the channel that keeps the old address as a spare one ([byId] holds those too). A channel of the user's own
 * list or of a public list never changes, whatever its tvg-id.
 */
internal fun moved(saved: List<Item>, before: Set<String>, now: Set<String>, byId: Map<String, Channel>): List<Item> = saved.map { i ->
    (i as? Channel)?.takeIf { it.url in before && it.url !in now }
        ?.let { was -> (byId[was.id.lowercase(Locale.ROOT)] ?: byId[was.url])?.copy(title = was.title, logo = was.logo) } ?: i
}.distinctBy { it.key }

/**
 * The channels checked from the TV's own network by tools/probe_streams.py: shipped inside the app, and kept the same on
 * every TV of an edition (public, lab) by the `health` branch, which tools/catalog_sync.py alone writes. Its manifest.json
 * gives each edition's version, number of channels, digest of their ids and SHA-256, and the commit that holds the file: a
 * download that is not that very file is refused. Asked at every start and every two hours in the background ([SyncJob]).
 * A catalog that lost more than 40 % of the shipped one's channels is refused too; the one before stays on the TV and
 * comes back by itself when the new one cannot be read. A refresh shows when the app is opened again ([pending]).
 */
object Catalog {
    class Row(val cat: String, val row: String, val items: List<Channel>)

    /** One edition's catalog, as the manifest describes it. */
    internal class Published(val at: Long, val channels: Int, val ids: String, val sha256: String, val url: String)

    private const val REPO = "https://raw.githubusercontent.com/searadacunha/IPTV4FREE/"
    private const val MANIFEST = "manifest.json"
    private const val CURRENT = "catalog.json"
    private const val PREVIOUS = "catalog.previous.json"
    private const val REJECTED = "catalog.rejected.json"
    private val COMMIT = Regex("[0-9a-f]{40}")
    private val NAME = Regex("[a-z-]+\\.json")

    var checked = ""
        private set
    /** SHA-256 of the catalog on screen: the same on two TVs, the same channels. */
    var digest = ""
        private set
    /** A newer catalog than the one on screen is on the TV: [reload] shows it. */
    @Volatile var pending = false
        private set
    private var rows: List<Row> = emptyList()
    private var bundled = JSONObject()
    /** URL -> country code the probe gave, for the menu's country and language sections. */
    var countries: Map<String, String> = emptyMap()
        private set

    internal fun size(o: JSONObject) = o.getJSONArray("rows").objects().sumOf { it.getJSONArray("items").length() }

    /** Digest of the channels' unique identifiers, whatever their order: same rule as ids() in tools/catalog_sync.py. */
    internal fun ids(o: JSONObject) = sha256(o.getJSONArray("rows").objects().flatMap { it.getJSONArray("items").objects() }
        .map { it.optString("id").ifEmpty { it.getString("u") } }.toSortedSet().joinToString("\n").toByteArray())

    /** The manifest's entry for [edition], or null: unreadable, of another format, or without a fixed commit. */
    internal fun published(manifest: String, edition: String): Published? = try {
        val o = JSONObject(manifest)
        val e = o.getJSONObject("editions").getJSONObject(edition)
        val commit = e.getString("commit")
        val file = e.getString("file")
        Published(e.getLong("at"), e.getInt("channels"), e.getString("ids"), e.getString("sha256"), "$REPO$commit/$file")
            .takeIf { o.getInt("v") == 1 && COMMIT.matches(commit) && NAME.matches(file) }
    } catch (e: JSONException) {
        null
    }

    /** [text] is the very catalog [p] describes: same bytes, same number of channels, same identifiers. */
    internal fun matches(text: String, p: Published): Boolean =
        sha256(text.toByteArray()) == p.sha256 && JSONObject(text).let { it.getLong("at") == p.at && size(it) == p.channels && ids(it) == p.ids }

    /** [text] as a catalog that may replace [shipped], or null: unreadable, older, or far smaller (a failed run is not a catalog). */
    internal fun accept(text: String, shipped: JSONObject): JSONObject? = try {
        JSONObject(text).takeIf { o ->
            o.getLong("at") > shipped.optLong("at") && size(o) * 10 >= size(shipped) * 6 && o.getJSONArray("rows").objects().all { r ->
                r.getString("cat").isNotEmpty() && r.getString("row").isNotEmpty() && r.getJSONArray("items").objects().all { i ->
                    i.getString("n").isNotEmpty() && i.getString("u").let { it.startsWith("http://") || it.startsWith("https://") }
                }
            }
        }
    } catch (e: JSONException) {
        null
    }

    /** The newest catalog did not load: out of the way, but remembered, so that the next check does not bring it straight back. */
    internal fun setAside(dir: File, now: Long) {
        File(dir, REJECTED).delete()
        if (File(dir, CURRENT).renameTo(File(dir, REJECTED))) File(dir, REJECTED).setLastModified(now)
    }

    /** That catalog was set aside less than a day ago (a TV unplugged while it was loading deserves another try). */
    internal fun refused(dir: File, sha256: String, now: Long) = File(dir, REJECTED).let { it.isFile && !playlistCacheExpired(it.lastModified(), now, 24 * 3600_000L) && sha256(it.readBytes()) == sha256 }

    /** [text] becomes the newest catalog, the one it replaces stays as `previous`. */
    @Throws(IOException::class)
    internal fun store(dir: File, text: String) {
        val file = File(dir, CURRENT)
        val tmp = File(dir, "catalog.tmp")
        tmp.writeText(text)
        if (file.isFile) file.copyTo(File(dir, PREVIOUS), overwrite = true)
        if (!tmp.renameTo(file)) throw IOException("cannot store the catalog")
    }

    /** The newest catalog of [dir] that may replace [shipped], else the one before it, or null. */
    internal fun stored(dir: File, shipped: JSONObject): Pair<String, JSONObject>? =
        listOf(CURRENT, PREVIOUS).firstNotNullOfOrNull { f -> File(dir, f).takeIf { it.isFile }?.readText()?.let { t -> accept(t, shipped)?.let { t to it } } }

    private fun shipped(c: Context) = c.assets.open(CURRENT).bufferedReader().use { it.readText() }.let { it to JSONObject(it) }

    /** The downloaded catalog if it is usable, else the one before it, else the shipped one. */
    private fun read(c: Context): Pair<String, JSONObject> {
        val shipped = shipped(c)
        if (Store.catalogTrial > 0) { // the last start never finished with the newest one: it goes
            Log.w(TAG, "catalog ${Store.catalogTrial} did not load last time: back to the one before")
            setAside(c.filesDir, System.currentTimeMillis())
        }
        val kept = stored(c.filesDir, shipped.second)
        Store.catalogTrial = kept?.second?.optLong("at") ?: 0
        return kept ?: shipped
    }

    /** The menu is built: the catalog in use is sound. */
    fun settled() { if (Store.catalogTrial > 0) Store.catalogTrial = 0 }

    /**
     * Blocking. Asks the manifest, at most every ten minutes unless [force]d, and downloads the catalog only when it is another
     * one. True when a newer catalog was stored; offline or refused, the last good one stays.
     */
    fun refresh(c: Context, force: Boolean = false): Boolean {
        val dir = c.filesDir
        val manifest = File(dir, MANIFEST)
        val now = System.currentTimeMillis()
        if (!force && !playlistCacheExpired(manifest.lastModified(), now, 600_000L)) return false
        val edition = c.getString(R.string.edition)
        return try {
            val text = httpText(REPO + "health/" + MANIFEST)
            val p = published(text, edition) ?: throw IOException("no $edition catalog in the manifest")
            val shipped = shipped(c).second
            val mine = stored(dir, shipped)
            val new = if (mine != null && (sha256(mine.first.toByteArray()) == p.sha256 || mine.second.getLong("at") > p.at)) null else { // a cache may serve an old manifest
                if (refused(dir, p.sha256, now)) throw IOException("version ${p.at} did not load on this TV")
                httpText(p.url).also { if (accept(it, shipped) == null || !matches(it, p)) throw IOException("version ${p.at} is not the one of the manifest") }
            }
            if (new != null) synchronized(this) {
                store(dir, new)
                pending = rows.isNotEmpty()
            }
            manifest.writeText(text)
            val used = new?.let { it to JSONObject(it) } ?: mine!!
            Log.i(TAG, state(edition, used)) // read by tools/catalog_parity.py
            new != null
        } catch (e: Exception) { // no network, a portal, a cut download
            Log.i(TAG, "catalog-sync $edition failed: $e")
            false
        }
    }

    internal fun state(edition: String, used: Pair<String, JSONObject>) =
        "catalog-sync $edition at=${used.second.getLong("at")} channels=${size(used.second)} ids=${ids(used.second)} sha256=${sha256(used.first.toByteArray())}"

    /** Forgets the catalog on screen: the next reading takes the newest one. The menu must be rebuilt after it. */
    fun reload() {
        synchronized(this) {
            rows = emptyList()
            flat = emptyList()
            pending = false
        }
        Registry.forget() // outside the lock: both take it while they hold their own
        Library.forget()
    }

    /** What the catalog brings with its channels ("registry", "youtube"), else the file of that name in the app: older catalogs have none. */
    @Synchronized
    fun part(c: Context, name: String): JSONObject {
        rows(c)
        return bundled.optJSONObject(name) ?: JSONObject(c.assets.open("$name.json").bufferedReader().use { it.readText() })
    }

    @Synchronized
    fun rows(c: Context): List<Row> {
        if (rows.isEmpty()) {
            val (text, o) = read(c)
            checked = o.getString("checked")
            digest = sha256(text.toByteArray())
            bundled = JSONObject().put("registry", o.opt("registry")).put("youtube", o.opt("youtube"))
            val codes = HashMap<String, String>()
            rows = o.getJSONArray("rows").objects().map { r ->
                Row(r.getString("cat"), r.getString("row"), r.getJSONArray("items").objects().map {
                    codes[it.getString("u")] = it.optString("c")
                    channel(it).copy(group = countryName(it.optString("c")))
                })
            }
            countries = codes
        }
        return rows
    }

    /** The favourites follow the channels whose source changed since the last start. Blocking. */
    fun follow(c: Context) {
        val file = File(c.filesDir, "catalog.urls")
        val now = all(c).mapTo(LinkedHashSet()) { it.url }
        val before = if (file.isFile) file.readLines().toSet() else emptySet()
        if (before == now) return
        Store.follow(before, now, all(c).flatMap { ch -> ch.alts.map { it to ch } }.toMap() + all(c).filter { it.id.isNotEmpty() }.associateBy { it.id.lowercase(Locale.ROOT) })
        file.writeText(now.joinToString("\n"))
    }

    private var flat: List<Channel> = emptyList()
    @Volatile private var byIdentity: Map<String, List<String>> = emptyMap()

    /** Every checked channel, for alternates and search; built once since cards ask for it on every bind. */
    @Synchronized
    fun all(c: Context): List<Channel> {
        if (flat.isEmpty()) {
            flat = rows(c).flatMap { it.items }
            byIdentity = flat.filter { it.id.isNotEmpty() }.groupBy({ channelIdentity(it.id) }, { listOf(it.url) + it.alts }).mapValues { (_, l) -> l.flatten() }
        }
        return flat
    }

    /** The catalog's addresses of the programme a tvg-id names ([channelIdentity]), fallbacks included; empty before [all]. */
    fun sources(id: String): List<String> = if (id.isEmpty()) emptyList() else byIdentity[channelIdentity(id)].orEmpty()
}

/**
 * The priority channels (tools/registry.py from tools/priority_channels.json): SPORT TV, DAZN, Canal 11, kids and sport
 * brands, with what IPTV4FREE may play of each. A channel with a checked catalog stream of the same country is that
 * stream; the others are listed with their statuses and never played.
 */
object Registry {
    private var entries: List<JSONObject>? = null

    @Synchronized
    private fun entries(c: Context) = entries ?: try {
        Catalog.part(c, "registry").getJSONArray("channels").objects()
    } catch (e: IOException) {
        Log.w(TAG, "no registry: $e")
        emptyList()
    }.also { entries = it }

    @Synchronized
    fun forget() { entries = null }

    fun channels(c: Context, group: String): List<Channel> {
        val all = Catalog.all(c)
        val mine = entries(c).filter { it.getString("group") == group }
        val names = mine.groupingBy { it.getString("name") }.eachCount()
        return mine.flatMap { e ->
            val id = e.getString("id").substringBefore('@')
            // the probe's country codes are iptv-org's (uk), the registry's ISO 3166 (GB)
            val ccs = e.getJSONArray("countries").strings().map { it.lowercase(Locale.ROOT).let { c -> if (c == "gb") "uk" else c } }
            val same = all.filter { it.id.substringBefore('@') == id }
            val own = same.filter { Catalog.countries[it.url].let { k -> k.isNullOrEmpty() || k in ccs } }
                .ifEmpty { if (e.optString("status") == "AVAILABLE") same else emptyList() } // the registry matched it on its only variant
            own.ifEmpty {
                val name = e.getString("name")
                val title = if (names.getValue(name) > 1) "$name · ${countryName(e.getString("country"))}" else name
                val access = e.getJSONArray("access").strings().mapNotNull { a -> Access.entries.firstOrNull { it.name == a } }
                listOf(Channel(title, e.optString("page").ifEmpty { "registry:" + e.getString("id") }, group = group.uppercase(Locale.ROOT),
                    source = e.optString("provider").uppercase(Locale.ROOT), id = e.optString("epg"),
                    access = access.ifEmpty { listOf(Access.NO_SOURCE) }, app = e.optString("app").ifEmpty { null }, operators = e.optBoolean("operators")))
            }
        }
    }
}

fun countryName(code: String) = if (code.length == 2) Locale("", code.uppercase(Locale.ROOT)).displayCountry else ""

/** The three public playlists, downloaded by the TV itself and kept 12 hours. */
internal fun playlistCacheExpired(modified: Long, now: Long, maxAge: Long = 12 * 3600_000L): Boolean =
    modified <= 0L || modified > now || now - modified > maxAge

/** An empty download is refused; so is a truncated one (less than half the old count) unless [force]d, as a list may really shrink. */
internal fun keepOldPlaylist(fresh: Int, old: Int, force: Boolean = false) = fresh == 0 || !force && fresh * 2 < old

/**
 * The last stream checks made outside the TV by tools/check_streams.py: those built into the APK (tv/health.json for the
 * TV lists, health-home.json for the catalog, both from the home line) and those published on the branch `health`:
 * GitHub's own every six hours, and the home line's real playback when the maintenance publishes it. A download that
 * does not parse keeps the last good copy.
 */
object Checks {
    private const val REMOTE = "https://raw.githubusercontent.com/searadacunha/IPTV4FREE/health/"
    private const val HOME = "health-home.json"
    private val FILES = listOf("health.json", HOME)
    @Volatile private var all: List<Checked> = emptyList()

    fun init(c: Context) = IO.execute {
        val app = c.applicationContext
        read(app)
        FILES.forEach { refresh(app, it) }
        Catalog.refresh(app)
    }

    fun latest(url: String): Checked? = Checked.latest(all, url, System.currentTimeMillis())
    fun works(url: String): Boolean? = latest(url)?.works(url, System.currentTimeMillis())
    /** "PLAYS" or "UNSTABLE": what the week's last real playback of this address said (two minutes, tools/check_streams.py), or null. */
    fun played(url: String): String? = Checked.played(all, url, System.currentTimeMillis())

    /** It works in the last check, and one of the week's checks played it for a minute or more without a stall (PLAYS, level L6). */
    fun stable(url: String): Boolean = System.currentTimeMillis().let { now -> works(url) == true && all.any { it.works(url, now) == true && it.status(url) == "PLAYS" } }

    private fun read(c: Context) {
        val bundled = listOf("tv/health.json", HOME).mapNotNull { try { c.assets.open(it).bufferedReader().use { r -> parse(r.readText()) } } catch (e: IOException) { null } }
        all = bundled + FILES.mapNotNull { f -> File(c.filesDir, f).takeIf { it.isFile }?.let { parse(it.readText()) } }
    }

    private fun refresh(c: Context, name: String) {
        val file = File(c.filesDir, name)
        if (!playlistCacheExpired(file.lastModified(), System.currentTimeMillis(), 6 * 3600_000L)) return
        try {
            val text = httpText(REMOTE + name)
            if (parse(text) == null) throw IOException("not a health file")
            val tmp = File(c.filesDir, "health.tmp")
            tmp.writeText(text)
            if (!tmp.renameTo(file)) throw IOException("cannot store the health file")
            read(c)
        } catch (e: Exception) {
            Log.w(TAG, "$name: $e")
        }
    }

    /** {"v":1,"vantage":"home-pt","checked":<ms>,"s":{"<urlKey>":"PLAYS",...}}, or null when it is anything else. */
    internal fun parse(text: String): Checked? = try {
        val o = JSONObject(text)
        val s = o.getJSONObject("s")
        val status = HashMap<String, String>(s.length())
        for (k in s.keys()) status[k] = s.getString(k)
        if (o.getInt("v") != 1 || status.isEmpty()) null else Checked(o.getString("vantage"), o.getLong("checked"), status)
    } catch (e: Exception) {
        null
    }
}

/** What is known of a channel: the colour of its dot in the lists, and the words of its details. */
enum class State(val color: Int, val label: Int) {
    PLAYS(0xFF43A047.toInt(), R.string.st_plays), UNSTABLE(0xFFFFA000.toInt(), R.string.st_unstable), DOWN(0xFFE53935.toInt(), R.string.dead),
    PAID(0xFF42A5F5.toInt(), R.string.access_subscription), UNKNOWN(0, 0);

    companion object {
        private val BEST = listOf(PLAYS, UNSTABLE, UNKNOWN, DOWN)

        /** What the player will show: the channel's own address, or when that one is dead, the best of those it tries next. */
        fun of(ch: Channel): State = if (ch.blocked.isNotEmpty()) (if (Access.SUBSCRIPTION_REQUIRED in ch.blocked) PAID else DOWN)
            else best(of(ch.url)) { (ch.alts + Catalog.sources(ch.id)).filter { it != ch.url }.distinct().map(::of) }

        internal fun best(own: State, others: () -> List<State>): State =
            if (own != DOWN) own else others().minByOrNull(BEST::indexOf) ?: DOWN

        private fun of(url: String): State = when {
            Store.isDead(url) -> DOWN
            Checks.played(url) == "UNSTABLE" -> UNSTABLE // the TV may have shown its first picture all the same
            Store.health(url)?.succeeded(System.currentTimeMillis()) == true || Checks.stable(url) -> PLAYS
            else -> UNKNOWN // it only answered, or nobody checked it
        }
    }
}

object Playlists {
    class Source(val name: String, val url: String)

    val SOURCES = listOf(
        Source("M3UPT", "https://m3upt.com/iptv"),
        Source("Free-TV", "https://raw.githubusercontent.com/Free-TV/IPTV/master/playlist.m3u8"),
        Source("iptv-org", "https://iptv-org.github.io/iptv/index.m3u"),
    )
    private const val MAX_AGE = 12 * 3600_000L
    private val memory = ConcurrentHashMap<String, List<Channel>>()
    private val folders = ConcurrentHashMap<String, List<Folder>>()
    private val failedAt = ConcurrentHashMap<String, Long>() // no new download for 10 minutes after a failed one
    private val FIRST = listOf("TV", "Portugal", "France", "Brazil", "Belgium", "Switzerland")
    const val PERSONAL = "personal"
    @Volatile private var mine: Source? = null

    /** The user's own list as a source, the same object while its address stays the same (downloads lock on it). */
    fun personal(): Source? = Store.personalList.takeIf { it.isNotEmpty() }?.let { u -> mine?.takeIf { it.url == u } ?: Source(PERSONAL, u).also { mine = it } }

    /** The public lists and the user's own, if any. */
    fun all(): List<Source> = SOURCES + listOfNotNull(personal())

    /** A new or removed personal list: its old copy goes, so nothing of a former subscription stays on the TV. */
    fun forgetPersonal(c: Context) {
        file(c, Source(PERSONAL, "")).delete()
        Store.personalGuide = ""
        Guide.forgetPersonal(c)
        memory.remove(PERSONAL)
        folders.remove(PERSONAL)
        failedAt.remove(PERSONAL)
    }

    fun file(c: Context, s: Source) = File(c.filesDir, s.name + ".m3u")

    /** Whatever is already in memory, for the search screen. */
    fun loaded(s: Source) = memory[s.name].orEmpty()

    /** The list's groups (country, category), Portuguese and French first, then the biggest. Blocking. */
    fun folders(c: Context, s: Source, refresh: Boolean = false): List<Folder> {
        // Cached folders must not defeat the on-disk 12-hour refresh policy.
        if (!refresh && !playlistCacheExpired(file(c, s).lastModified(), System.currentTimeMillis()))
            folders[s.name]?.let { return it }
        val groups = LinkedHashMap<String, MutableList<Channel>>()
        for (ch in load(c, s, refresh))
            for (g in ch.group.split(';')) groups.getOrPut(g.trim().ifEmpty { "-" }) { ArrayList() } += ch
        return groups.map { (g, l) -> Folder(g, l, s.name) }
            .sortedWith(compareBy({ FIRST.indexOf(it.title).let { i -> if (i < 0) FIRST.size else i } }, { -it.channels.size }))
            .also { folders[s.name] = it }
    }

    /** Blocking: call it off the main thread. Offline, the last downloaded copy is used, however old. */
    @Throws(IOException::class)
    fun load(c: Context, s: Source, refresh: Boolean = false): List<Channel> = synchronized(s) { // one download per list at a time
        val file = file(c, s)
        val now = System.currentTimeMillis()
        val expired = playlistCacheExpired(file.lastModified(), now, MAX_AGE)
        if (!refresh && !expired) memory[s.name]?.let { return it }
        var fresh: List<Channel>? = null
        if (refresh || expired && now - (failedAt[s.name] ?: 0L) !in 0 until 10 * 60_000L) try {
            val tmp = File(c.filesDir, s.name + ".tmp")
            val http = URL(s.url).openConnection() as HttpURLConnection
            try {
                http.connectTimeout = 10_000
                http.readTimeout = 20_000
                if (http.responseCode != 200) throw IOException("HTTP ${http.responseCode}")
                http.inputStream.use { i -> tmp.outputStream().use { i.copyTo(it) } }
            } finally {
                http.disconnect()
            }
            // a captive portal, an error page or a cut download must not replace a good list
            val parsed = parseList(tmp, s.name)
            if (s.name == PERSONAL) Store.personalGuide = tmp.useLines { guideUrl(it.firstOrNull().orEmpty()) }
            val old = memory[s.name] ?: if (file.exists()) parseList(file, s.name).also { memory[s.name] = it } else emptyList()
            if (keepOldPlaylist(parsed.size, old.size, refresh || now - file.lastModified() > 3 * 24 * 3600_000L)) throw IOException("${parsed.size} channels instead of ${old.size}")
            if (!tmp.renameTo(file)) throw IOException("cannot store the playlist")
            fresh = parsed
            failedAt.remove(s.name)
        } catch (e: IOException) {
            failedAt[s.name] = now
            Log.w(TAG, "playlist ${s.name}: $e")
            // Manual refresh must report a failure even if the last good copy is preserved.
            if (refresh || !file.exists()) throw e
        } else if (!file.exists()) throw IOException("${s.name}: download failed less than 10 minutes ago")
        if (fresh != null) folders.remove(s.name)
        return (fresh ?: memory[s.name] ?: parseList(file, s.name)).also { memory[s.name] = it }
    }
}

/** An M3U or a JSON list, told apart by its first character; anything else (a portal, an error page) is refused. */
@Throws(IOException::class)
internal fun parseList(file: File, source: String): List<Channel> {
    val head = file.reader().use { r -> CharArray(64).let { String(it, 0, maxOf(0, r.read(it))) } }.trimStart('\uFEFF', ' ', '\r', '\n', '\t')
    return when {
        head.startsWith("#EXTM3U") -> file.useLines { parseM3u(it, source) }
        (head.startsWith("{") || head.startsWith("[")) && file.length() < 16 shl 20 -> parseJson(file.readText(), source)
        else -> throw IOException("not a playlist")
    }
}

/** The guide an M3U header names (url-tvg, x-tvg-url), the first one this app reads (XML, gzip or not), or "". */
internal fun guideUrl(header: String): String = Regex("""(?:url-tvg|x-tvg-url)="([^"]*)"""").find(header)?.groupValues?.get(1).orEmpty()
    .split(',').map { it.trim() }.firstOrNull { it.startsWith("http") && !it.substringBefore('?').endsWith(".xz") }.orEmpty()

private fun JSONObject.first(vararg keys: String) = keys.firstNotNullOfOrNull { k -> opt(k)?.takeIf { it is String || it is Number }?.toString()?.ifEmpty { null } }.orEmpty()

/**
 * Entries of a JSON list, as [parseM3u] gives them (same rules as parse_json in tools/probe_streams.py): TDTChannels
 * (countries > ambits > channels > options), the iptv-org API (channel, title, url), or any objects with a name and an
 * address. Left out: entries that are not http(s) and those that need a DRM key.
 */
@Throws(IOException::class)
internal fun parseJson(text: String, source: String): List<Channel> {
    val out = ArrayList<Channel>()
    val address = arrayOf("url", "stream", "stream_url", "link", "src")

    fun add(o: JSONObject, group: String, up: JSONObject?) {
        val url = playable(o.first(*address)) ?: return
        if (o.first("drm", "license_key").isNotEmpty()) return
        val feed = o.first("feed").let { if (it.isNotEmpty() && o.has("channel")) "@$it" else "" }
        out += Channel(o.first("name", "title").ifEmpty { up?.first("name", "title").orEmpty() }, url, o.first("logo", "tvg_logo", "icon").ifEmpty { up?.first("logo").orEmpty() },
            o.first("group", "category", "genre").ifEmpty { group }, source, o.first("tvg_id", "tvg-id", "epg_id", "channel").ifEmpty { up?.first("epg_id", "id").orEmpty() } + feed,
            headers = o.first("user_agent", "referrer").isNotEmpty())
    }

    fun walk(x: Any?, group: String) {
        when (x) {
            is JSONArray -> for (i in 0 until x.length()) walk(x.opt(i), group)
            is JSONObject -> {
                val options = x.optJSONArray("options")
                when {
                    options != null -> for (i in 0 until options.length()) options.optJSONObject(i)?.let { add(it, group, x) } // one channel, several addresses
                    x.first(*address).isNotEmpty() -> add(x, group, null)
                    else -> {
                        val name = x.first("name", "group", "category").ifEmpty { group }
                        for (k in x.keys()) x.opt(k).let { if (it is JSONArray || it is JSONObject) walk(it, name) }
                    }
                }
            }
        }
    }
    try {
        walk(org.json.JSONTokener(text.trimStart('\uFEFF')).nextValue(), "")
    } catch (e: JSONException) {
        throw IOException("not a JSON list: ${e.message}")
    }
    return out
}

private val ATTR = Regex("""([\w-]+)="([^"]*)"""")
private val MARKERS = Regex("\\s*[ⓈⒼⓎⒹ]") // Free-TV's flags (geo-blocked, YouTube...), not part of the name

private val GEO_LABEL = Regex("""\s*\[Geo-blocked]\s*$""", RegexOption.IGNORE_CASE) // iptv-org's flag
private val HEADER_OPT = Regex("http-(referrer|user-agent)", RegexOption.IGNORE_CASE)
// license_type/license_key, drm_legacy=org.w3.clearkey|..., drm={...}: inputstream.adaptive's ways to declare a DRM key
private val DRM_PROP = Regex("license|drm|clearkey|widevine|playready", RegexOption.IGNORE_CASE)

/**
 * Reads an extended M3U playlist. Left out: entries that are not http(s) (Kodi's YouTube links become YouTube pages), and entries that only play with a DRM key
 * written in the list. Request headers a list declares (browser user agent, Referer) are never sent by the player:
 * such entries are only flagged, as are the geo-blocked ones.
 */
fun parseM3u(lines: Sequence<String>, source: String): List<Channel> {
    val out = ArrayList<Channel>()
    var info: String? = null
    var drm = false // option lines may come before or after #EXTINF: they hold until the entry's URL
    var headers = false
    for (raw in lines) {
        val line = raw.trim()
        when {
            line.startsWith("#EXTINF") -> info = line
            line.isEmpty() -> {}
            line.startsWith("#KODIPROP") && DRM_PROP.containsMatchIn(line) -> drm = true
            line.startsWith("#EXTVLCOPT") && HEADER_OPT.containsMatchIn(line) -> headers = true
            line.startsWith("#") -> {}
            else -> {
                val inf = info
                val url = playable(line)
                if (inf != null && !drm && url != null) {
                    val comma = nameComma(inf)
                    val a = ATTR.findAll(if (comma < 0) inf else inf.substring(0, comma)).associate { it.groupValues[1] to it.groupValues[2] }
                    val text = if (comma < 0) "" else inf.substring(comma + 1)
                    val name = text.replace(GEO_LABEL, "").replace(MARKERS, "").trim()
                    out += Channel(name.ifEmpty { a["tvg-name"].orEmpty() }, url, a["tvg-logo"].orEmpty(), a["group-title"].orEmpty(), source,
                        a["tvg-id"].orEmpty(), geo = 'Ⓖ' in text || GEO_LABEL.containsMatchIn(text),
                        headers = headers || "http-referrer" in a || "http-user-agent" in a)
                }
                info = null
                drm = false
                headers = false
            }
        }
    }
    return out
}

private val KODI_YOUTUBE = Regex("""^plugin://plugin\.video\.youtube/play/\?video_id=([\w-]{6,20})$""")

/** An http(s) URL as is; Kodi's YouTube add-on link (IPTV4FREE's franceinfo) as the YouTube page SmartTube opens; anything else null. */
internal fun playable(line: String): String? = when {
    line.startsWith("http://") || line.startsWith("https://") -> line
    else -> KODI_YOUTUBE.find(line)?.let { "https://www.youtube.com/watch?v=" + it.groupValues[1] }
}

/** The comma that ends the attributes: the first one outside double quotes, so quotes and commas in the name stay. */
private fun nameComma(info: String): Int {
    var quoted = false
    for ((i, ch) in info.withIndex()) {
        if (ch == '"') quoted = !quoted else if (ch == ',' && !quoted) return i
    }
    return -1
}
