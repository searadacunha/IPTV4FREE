package com.local.streaming4free

import android.content.Context
import android.util.Log
import java.io.FileNotFoundException

/** One channel and how the menu files it; computed once, when the lists are read. */
class Info(val ch: Channel, val n: Int, val list: String, val groups: Set<String>, catalogCountry: String) {
    val country = channelCountry(ch.id).ifEmpty { catalogCountry }.ifEmpty { if (list == "france") "fr" else if (list == "portugal") "pt" else "" }
    /** Stated by the list, the feed or the catalog row; else the country's languages. */
    val langs: Set<String> = (setOf(listLang(list), feedLanguage(ch.id)) + groups.map(::groupLanguage)).filter { it.isNotEmpty() }.toSet()
        .ifEmpty { countryLanguages(country).toSet() }
    val genres: Set<Genre> = groups.flatMap(::groupGenres).toSet().ifEmpty { nameGenres(ch.title) }
    val fast = fastProvider(ch.title, ch.url, ch.logo, ch.id)

    fun has(g: Genre) = g in genres
    fun speaks(lang: String) = lang in langs

    private companion object {
        fun listLang(list: String) = when (list) { "france" -> "fr"; "portugal" -> "pt"; else -> "" }
    }
}

/**
 * Every channel of IPTV4FREE: the checked catalog, then the owner's lists (France, Portugal, Monde, lab build only, see
 * docs/LAB.md). One entry per channel: another address of the same channel (its tvg-id) becomes one of its fallbacks, and
 * the entry gets the groups of both. A YouTube page is another app's, a stream that wants request headers never plays
 * here: neither is a channel. The national channels come first, in the order of their country's TV.
 */
object Library {
    val LISTS = listOf("france", "portugal", "monde")
    /** The source of a channel only the owner's lists have: nobody showed it is the broadcaster's own stream. */
    const val OWN = "IPTV4FREE"

    @Volatile private var all: List<Info>? = null
    @Volatile private var byUrl: Map<String, Info> = emptyMap()

    /** Blocking (about a second on the TV): call it off the main thread. */
    @Synchronized
    fun get(c: Context): List<Info> = all ?: build(c).also { l -> byUrl = l.associateBy { it.ch.url }; all = l }

    @Synchronized
    fun forget() { all = null }

    /** The channel's entry, for its number, country and groups; null for a channel of a public playlist. */
    fun info(url: String) = byUrl[url]

    private class Entry(var ch: Channel, var list: String, val groups: LinkedHashSet<String>)

    /** The entries of [found] (channel, list, groups), merged. */
    internal fun merge(found: Sequence<Triple<Channel, String, List<String>>>): List<Triple<Channel, String, Set<String>>> {
        val entries = LinkedHashMap<String, Entry>() // by address
        val same = HashMap<String, Entry>() // by identity
        for ((ch, list, groups) in found) {
            if (ch.isYouTube || ch.headers) continue
            val key = channelIdentity(ch.id)
            val e = entries[ch.url] ?: same[key]
            if (e == null) {
                val new = Entry(ch, list, LinkedHashSet(groups))
                entries[ch.url] = new
                if (key.isNotEmpty()) same[key] = new
                continue
            }
            e.groups += groups
            if (e.list == CATALOG) e.list = list
            if (ch.url != e.ch.url && ch.url !in e.ch.alts) e.ch = e.ch.copy(alts = e.ch.alts + ch.url)
        }
        return entries.values.map { Triple(it.ch, it.list, it.groups) }
    }

    private const val CATALOG = "catalog"

    private fun build(c: Context): List<Info> {
        val rows = Catalog.rows(c).asSequence().flatMap { row -> row.items.asSequence().map { Triple(it, CATALOG, listOf("row:${row.cat}/${row.row}")) } }
        val lists = LISTS.asSequence().flatMap { list ->
            val parsed = try {
                c.assets.open("tv/$list.m3u").bufferedReader().useLines { parseM3u(it, OWN) }
            } catch (e: FileNotFoundException) {
                Log.w(TAG, "list $list not in this build") // public and test builds: catalog only
                emptyList()
            }
            parsed.asSequence().map { ch ->
                val groups = ch.group.split(';').map { it.trim() }.filter { it.isNotEmpty() }
                Triple(ch.copy(group = groups.firstOrNull().orEmpty()), list, groups)
            }
        }
        val all = merge(rows + lists).sortedBy { (ch, _, _) -> nationalRank(ch.id) }
        Catalog.follow(c)
        return all.mapIndexed { i, (ch, list, groups) -> Info(ch, i + 1, list, groups, Catalog.countries[ch.url].orEmpty()) }
            .also { Log.i(TAG, "library: ${it.size} channels") }
    }
}
