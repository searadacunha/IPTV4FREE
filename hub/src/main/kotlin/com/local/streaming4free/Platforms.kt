package com.local.streaming4free

import androidx.media3.common.MimeTypes
import org.json.JSONException
import org.json.JSONObject
import java.io.IOException
import java.net.URLEncoder
import java.util.UUID

/**
 * The free platforms whose channels are opened through a session: Pluto TV, Plex, Rakuten TV, and the channels live on TVI's,
 * TF1's and France Télévisions' own sites. The catalog names a channel by a lasting address, which stays its
 * identity (favourites, checks); the playable one is asked from the platform's own server when the channel opens, as its
 * site does in a browser: no account, the TV's true location, the platform's own ads. Same calls in
 * tools/probe_streams.py (platform_url), so the checks test what the TV plays.
 */
object Platforms {
    fun handles(url: String) = Pluto.channel(url) != null || Plex.handles(url) || Rakuten.channel(url) != null ||
        Tf1.channel(url) != null || Iol.handles(url) || FranceTv.handles(url)

    /** What the platform answers with: its address in the catalog is a page's and does not say. Null for any other address. */
    fun mime(url: String): String? = if (Tf1.channel(url) != null) MimeTypes.APPLICATION_MPD else MimeTypes.APPLICATION_M3U8.takeIf { handles(url) }

    /** The playable address of a platform's channel, or null for any other address. Blocking: on the player's loading thread. */
    @Throws(IOException::class)
    fun open(url: String): String? = try {
        Pluto.channel(url)?.let(Pluto::open) ?: Tf1.channel(url)?.let(Tf1::open)
            ?: if (Plex.handles(url)) Plex.open(url) else if (Iol.handles(url)) Iol.open(url) else if (FranceTv.handles(url)) FranceTv.open() else Rakuten.channel(url)?.let { (id, lang) -> Rakuten.open(id, lang) }
    } catch (e: JSONException) {
        throw IOException("platform session: $e")
    }
}

/** The lists link Pluto TV's channels through a third party's redirector (jmp2.uk), which opens the session from its own country. */
object Pluto {
    private val LINK = Regex("^https?://jmp2\\.uk/plu-([0-9a-f]{24})")

    /** Pluto's id of the channel a list's link points to, or null for any other address. */
    fun channel(url: String): String? = LINK.find(url)?.groupValues?.get(1)

    internal fun boot(client: String) = "https://boot.pluto.tv/v4/start?appName=web&appVersion=9.1.2&deviceVersion=1.0&deviceModel=web" +
        "&deviceMake=unknown&deviceType=web&clientID=$client&clientModelNumber=1.0.0&serverSideAds=false"

    internal fun master(channel: String, session: JSONObject) = session.getJSONObject("servers").getString("stitcher") +
        "/v2/stitch/hls/channel/$channel/master.m3u8?" + session.getString("stitcherParams") +
        "&jwt=" + session.getString("sessionToken") + "&masterJWTPassthrough=true"

    /** One session per playback: the server answers an empty playlist to a shared one. */
    fun open(channel: String): String = master(channel, JSONObject(httpText(boot(UUID.randomUUID().toString()))))
}

/** Plex's live channels, in the line-up its server gives this country. */
object Plex {
    private val LINK = Regex("^https://epg\\.provider\\.plex\\.tv/library/parts/[0-9a-f-]+\\.m3u8$")
    private const val MAX_AGE = 6 * 3600_000L
    private var token: Pair<Long, String>? = null

    fun handles(url: String) = LINK.matches(url)

    /** The token Plex gives a visitor without an account; kept in memory only. */
    @Synchronized
    private fun visitor(): String {
        val now = System.currentTimeMillis()
        token?.takeIf { now - it.first in 0 until MAX_AGE }?.let { return it.second }
        val o = JSONObject(httpText("https://clients.plex.tv/api/v2/users/anonymous", post = "", headers = mapOf("Accept" to "application/json",
            "X-Plex-Client-Identifier" to UUID.randomUUID().toString(), "X-Plex-Product" to "Plex Web", "X-Plex-Version" to "4.145.1")))
        return o.getString("authToken").also { token = now to it }
    }

    fun open(url: String) = url + "?X-Plex-Token=" + visitor()
}

/** Rakuten TV's live channels of Portugal: the address is the channel's page, with the language of its sound. */
object Rakuten {
    private val LINK = Regex("^https://www\\.rakuten\\.tv/pt/live_channels/([\\w-]+)#(\\w{3})$")
    internal const val API = "https://gizmo.rakuten.tv/v3/avod/streamings?classification_id=64&device_identifier=web&device_stream_audio_quality=2.0" +
        "&device_stream_hdr_type=NONE&device_stream_video_quality=FHD&disable_dash_legacy_packages=false&locale=pt&market_code=pt"

    /** Rakuten's id of the channel and its language, or null for any other address. */
    fun channel(url: String): Pair<String, String>? = LINK.find(url)?.destructured?.let { (id, lang) -> id to lang }

    internal fun request(id: String, lang: String): String = JSONObject().put("audio_language", lang).put("audio_quality", "2.0").put("classification_id", 64)
        .put("content_id", id).put("content_type", "live_channels").put("device_serial", "not implemented").put("player", "web:HLS-NONE:NONE")
        .put("strict_video_quality", false).put("subtitle_language", "MIS").put("video_type", "stream").toString()

    fun open(id: String, lang: String): String = JSONObject(httpText(API, post = request(id, lang), headers = mapOf("Accept" to "application/json")))
        .getJSONObject("data").getJSONArray("stream_infos").getJSONObject(0).getString("url")
}

/** TVI's group (TVI, CNN Portugal, V+...): its site gives any visitor, without an account, a pass of one day for its addresses. */
object Iol {
    private val LINK = Regex("^https://video-auth\\d\\.iol\\.pt/live_\\w+/\\w+/playlist\\.m3u8$")
    private const val MAX_AGE = 6 * 3600_000L
    private var pass: Pair<Long, String>? = null

    fun handles(url: String) = LINK.matches(url)

    /** Kept in memory only. */
    @Synchronized
    private fun visitor(): String {
        val now = System.currentTimeMillis()
        return pass?.takeIf { now - it.first in 0 until MAX_AGE }?.second ?: httpText("https://services.iol.pt/matrix?userId=").trim().also { pass = now to it }
    }

    fun open(url: String) = url + "?wmsAuthSign=" + visitor()
}

/** LCI, on TF1's site: the only channel of the group its player gives without an account outside France (2026-12-22). */
object Tf1 {
    private val LINK = Regex("^https://www\\.tf1\\.fr/(lci)/direct$")

    fun channel(url: String): String? = LINK.find(url)?.groupValues?.get(1)

    /** The stream in the player's answer; a refusal (country, account) or a DRM is a failure. */
    @Throws(IOException::class)
    internal fun stream(o: JSONObject): String {
        val d = o.getJSONObject("delivery")
        if (d.optInt("code") != 200 || (d.optJSONArray("drms")?.length() ?: 0) > 0) throw IOException("TF1: ${d.optInt("code")}")
        return d.getString("url")
    }

    fun open(channel: String): String = stream(JSONObject(httpText("https://mediainfo.tf1.fr/mediainfocombo/L_${channel.uppercase()}?context=MYTF1&pver=5010000")))
}

/**
 * franceinfo, on its own site: France Télévisions' player gives every country the channel's world feed, without an account or a
 * DRM (2026-12-24, from Portugal). Its other channels are refused there: France 3, 4 and 5 by the player, France 2 by its segments.
 */
object FranceTv {
    private const val PAGE = "https://www.franceinfo.fr/en-direct/tv.html"
    private const val LIVE = "https://k7.ftven.fr/videos/35be22fb-1569-43ff-857c-99bf81defa2e?domain=www.franceinfo.fr&browser=media3"

    fun handles(url: String) = url == PAGE

    /** Where the feed gets its pass of six hours, from the player's answer; a refusal or a DRM is a failure. */
    @Throws(IOException::class)
    internal fun pass(o: JSONObject): String {
        val v = o.getJSONObject("video")
        if (v.optBoolean("drm")) throw IOException("France Télévisions: DRM")
        return v.getJSONObject("token").getString("akamai") + "&url=" + URLEncoder.encode(v.getString("url"), "UTF-8")
    }

    fun open(): String = JSONObject(httpText(pass(JSONObject(httpText(LIVE))))).getString("url")
}
