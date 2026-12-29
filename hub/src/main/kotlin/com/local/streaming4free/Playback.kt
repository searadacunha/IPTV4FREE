package com.local.streaming4free

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.media.AudioManager
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import android.view.View
import android.widget.TextView
import android.widget.Toast
import androidx.annotation.OptIn
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.Tracks
import androidx.media3.common.util.StuckPlayerException
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.datasource.HttpDataSource
import androidx.media3.datasource.ResolvingDataSource
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.exoplayer.DefaultRenderersFactory
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.LoadControl
import androidx.media3.exoplayer.analytics.AnalyticsListener
import androidx.media3.exoplayer.source.LoadEventInfo
import androidx.media3.exoplayer.source.MediaLoadData
import androidx.media3.common.util.Util
import androidx.media3.exoplayer.hls.DefaultHlsExtractorFactory
import androidx.media3.exoplayer.hls.HlsMediaSource
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.extractor.DefaultExtractorsFactory
import androidx.media3.extractor.ts.DefaultTsPayloadReaderFactory
import androidx.media3.exoplayer.upstream.DefaultLoadErrorHandlingPolicy
import androidx.media3.exoplayer.upstream.LoadErrorHandlingPolicy
import androidx.media3.ui.PlayerView
import java.io.IOException
import java.net.UnknownHostException
import java.util.Locale
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/** Google's and Android's own codecs run on the CPU; the TV maker's (OMX.realtek..., c2.mtk...) on the chip. */
private val SOFTWARE_DECODER = Regex("^(OMX\\.google\\.|c2\\.android\\.|c2\\.google\\.|OMX\\.ffmpeg)", RegexOption.IGNORE_CASE)

/** Keeps [AHEAD_US] of media while its player waits for a zap ([ahead]), then the usual buffers. */
@OptIn(UnstableApi::class)
private class ZapControl(@Volatile var ahead: Boolean) : DefaultLoadControl() {
    override fun shouldContinueLoading(p: LoadControl.Parameters) = !(ahead && p.bufferedDurationUs >= AHEAD_US) && super.shouldContinueLoading(p)

    private companion object {
        const val AHEAD_US = 3_000_000L
    }
}

/**
 * The one player of IPTV4FREE (HLS, DASH, MPEG-TS, MP4), shown full screen or in the preview box of the menu, trying
 * a channel's known sources in turn. The channel of the next press is opened ahead ([prepare]), so that zapping only has to
 * show it. Hardware decoders first, quality chosen from the bandwidth, audio and subtitle
 * tracks in the player's settings. No browser user agent, no Referer, no DRM: a stream that needs them is reported
 * as unavailable. Moved unchanged from the hub's PlayerActivity, minus the activity.
 */
@OptIn(UnstableApi::class)
class Playback(private val a: Activity, private val view: PlayerView, private val message: TextView, private val onPicture: () -> Unit = {}, private val onEnded: () -> Unit) {
    companion object {
        private const val STARTUP_MS = 15_000L // first picture, home line 2026-12-13: median 1.7 s, 99 % within 6.5 s (FFmpeg, 609 streams)
        private const val FILM_MS = 10 * 60_000L // shorter than this, an "ended" item is a live channel whose playlist stopped
        private const val EDGE_MS = 2_000L // a channel opened ahead this close to leaving the live window starts again at the live edge
        private const val AHEAD_MS = 180_000L // nobody zapped for three minutes: the player opened ahead gives its decoder back
        private const val SESSION_MS = 60_000L // a platform's session is not opened again more often than this
        private val PLAYERS = listOf("org.videolan.vlc" to "VLC", "is.xyz.mpv" to "mpv") // for codecs this TV lacks
    }

    /** The channel opened, kept while the activity is stopped so it can start again. */
    var channel: Channel? = null
        private set
    private var engine: Engine? = null
    private val player get() = engine?.player
    private var ahead: Ahead? = null
    private var sessionAt = 0L // when the current source was last opened
    private var urls: List<String> = emptyList()
    private var recovery = Recovery(1)
    private var mime: String? = null // forced to HLS when the URL does not tell the format
    @Volatile var started = false // the current source has played at least once
        private set
    var failed = false
        private set
    private var waiting = false // offline: waiting for the network or for OK
    private var watching = false
    private var notice: String? = null // a track this TV cannot decode
    // diagnostics overlay (Settings): measures only, never a URL or a host (a personal list may carry credentials)
    private var openedAt = 0L
    private var ttffMs = -1L
    private var rebuffers = 0
    private var rebufferMs = 0L
    private var bufferingSince = -1L
    private val decoder get() = engine?.decoder.orEmpty()
    private var lastKind: Kind? = null
    private var lastDetail = ""
    private var external: Pair<String, String>? = null // VLC or mpv, offered after a codec failure
    private var provider: App? = null // official app handoff, not an IPTV URL
    private val handler = Handler(Looper.getMainLooper())
    private val watchdog = Runnable { player?.let { val kind = overdue(offline(), stuck(it)); it.stop(); fail(kind, "") } }

    /** Whether the player's own thread is held, by a decoder in practice: it is given a third of a second to answer. */
    private fun stuck(p: ExoPlayer): Boolean {
        val answer = CountDownLatch(1)
        Handler(p.playbackLooper).post(answer::countDown)
        return !answer.await(300, TimeUnit.MILLISECONDS)
    }

    /** The channel the next zap opens, already open: silent, stopped on its first picture, on its first source only. */
    private class Ahead(val ch: Channel, val urls: List<String>, val engine: Engine)

    /** A player and what builds its sources: the one on screen, or the one opened [early] for the next zap. */
    private inner class Engine(early: Boolean, private val title: String) {
        private val control = ZapControl(early)
        val player: ExoPlayer
        var decoder = ""
            private set
        private val hls: HlsMediaSource.Factory
        private val others: MediaSource.Factory
        private var loadsLogged = 0 // media loads logged for the current source: its first three show the start-up throughput

        /**
         * Before the first picture, a playlist that fails (refused, missing, unknown host, no answer) fails at once: [Recovery]
         * decides on one more try or the next source, instead of Media3 retrying it six times behind the "opening" message.
         * Once playing, Media3 retries and switches variant itself.
         */
        private val loadErrors = object : DefaultLoadErrorHandlingPolicy(6) {
            override fun getRetryDelayMsFor(info: LoadErrorHandlingPolicy.LoadErrorInfo): Long =
                if (!(started && engine === this@Engine) && info.mediaLoadData.dataType == C.DATA_TYPE_MANIFEST) C.TIME_UNSET else super.getRetryDelayMsFor(info)
        }

        /**
         * What Media3 retries silently: every load error (playlist, segment, key), and the speed of the first segments of a
         * source. At W level: the TV's 64 KiB log is flooded at D/I by its picture service. Hosts only, never the URL.
         */
        private val loads = object : AnalyticsListener {
            override fun onVideoDecoderInitialized(t: AnalyticsListener.EventTime, decoderName: String, initializedTimestampMs: Long, initializationDurationMs: Long) {
                decoder = decoderName
            }

            override fun onLoadError(t: AnalyticsListener.EventTime, info: LoadEventInfo, data: MediaLoadData, error: IOException, wasCanceled: Boolean) {
                val code = (error as? HttpDataSource.InvalidResponseCodeException)?.responseCode
                Log.w(TAG, "$title: load error ${dataType(data.dataType)} ${info.uri.host} ${code?.let { "HTTP $it" } ?: error.javaClass.simpleName} ${error.message.orEmpty().take(60)}")
            }

            override fun onLoadCompleted(t: AnalyticsListener.EventTime, info: LoadEventInfo, data: MediaLoadData) {
                if (data.dataType != C.DATA_TYPE_MEDIA || loadsLogged >= 3) return
                loadsLogged++
                val kbps = if (info.loadDurationMs > 0) info.bytesLoaded * 8 / info.loadDurationMs else 0
                Log.w(TAG, "$title: segment ${info.uri.host} ${info.bytesLoaded / 1024} KiB in ${info.loadDurationMs} ms ($kbps kb/s), media ${(data.mediaEndTimeMs - data.mediaStartTimeMs).coerceAtLeast(0)} ms")
            }
        }

        init {
            val http = DefaultHttpDataSource.Factory()
                .setAllowCrossProtocolRedirects(true) // many lists still point to http:// that redirects to https://
                .setConnectTimeoutMs(10_000).setReadTimeoutMs(15_000)
            val data = ResolvingDataSource.Factory(DefaultDataSource.Factory(a, http)) { spec -> // on the loading thread
                Platforms.open(spec.uri.toString())?.let { spec.withUri(Uri.parse(it)) } ?: spec
            }
            // Broadcast feeds often carry no IDR frame, only I frames with a recovery point (M6, TMC, Gulli on their relay,
            // 2026-12-14: one IDR-less 1080i stream each). Media3 only starts video on an IDR by default: black screen, then
            // a time-out. FFmpeg and VLC start on the recovery point; so does this flag, for HLS and for direct MPEG-TS.
            val ts = DefaultTsPayloadReaderFactory.FLAG_ALLOW_NON_IDR_KEYFRAMES
            hls = HlsMediaSource.Factory(data).setExtractorFactory(DefaultHlsExtractorFactory(ts, true)).setLoadErrorHandlingPolicy(loadErrors)
            val sources = DefaultMediaSourceFactory(data, DefaultExtractorsFactory().setTsExtractorFlags(ts))
                .setLoadErrorHandlingPolicy(loadErrors)
            others = sources
            player = ExoPlayer.Builder(a, (if (FireTvRenderers.needed) FireTvRenderers(a) else DefaultRenderersFactory(a)).setEnableDecoderFallback(true))
                .setMediaSourceFactory(sources)
                .setLoadControl(control)
                .setStuckBufferingDetectionTimeoutMs(15_000) // the default is 10 minutes; past 15 s a retry at the live edge beats waiting
                .build()
            val langs = Store.audio.split(',') + Locale.getDefault().language.takeIf { Store.audio.isEmpty() }.orEmpty() // audio is not the menu's language
            val preferred = langs.map(String::trim).filter { it.isNotEmpty() }
            player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                .setPreferredAudioLanguages(*preferred.distinct().toTypedArray())
                .build()
            player.addAnalyticsListener(loads)
        }

        /** Loads [url], at its resume point for a film or replay; [type]: its format when the address does not tell. */
        fun source(url: String, type: String?) {
            loadsLogged = 0
            quality(player, 0)
            val mime = type ?: Platforms.mime(url)
            val item = MediaItem.Builder().setUri(url).setMimeType(mime).build()
            val source = (if (Util.inferContentTypeForUriAndMimeType(Uri.parse(url), mime) == C.CONTENT_TYPE_HLS) hls else others).createMediaSource(item)
            val resume = Store.position(url)
            if (resume > 0) player.setMediaSource(source, resume) else player.setMediaSource(source)
        }

        /** The zap came: the usual buffers from now on. */
        fun take() { control.ahead = false }
    }

    private val connectivity get() = a.getSystemService(ConnectivityManager::class.java)
    private val network = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(n: Network) { handler.post(::online) }
        override fun onCapabilitiesChanged(n: Network, caps: NetworkCapabilities) { handler.post(::online) }
    }

    init {
        view.setShowBuffering(PlayerView.SHOW_BUFFERING_ALWAYS)
        view.setShowSubtitleButton(true)
        view.setShowPreviousButton(false) // zapping is done by the menu's list, not by a playlist
        view.setShowNextButton(false)
        view.controllerAutoShow = false
    }

    val playing get() = player != null
    /** Stopped on an error or waiting for the network: OK means "try again" (see [ok]). */
    val stuck get() = failed || waiting
    val paused get() = player?.playWhenReady == false

    fun togglePause() { player?.let { it.playWhenReady = !it.playWhenReady } }

    /** Opens [ch] from its first source, with every counter reset. True when it was already open ahead ([prepare]). */
    fun open(ch: Channel): Boolean {
        val next = ahead?.takeIf { it.ch.url == ch.url && it.engine.player.playerError == null }
        if (next != null) ahead = null // its player goes on: only the one on screen is released
        release()
        channel = ch
        openedAt = SystemClock.elapsedRealtime()
        ttffMs = -1
        rebuffers = 0
        rebufferMs = 0
        bufferingSince = -1
        lastKind = null
        lastDetail = ""
        restart(next)
        return next != null
    }

    /**
     * Opens [ch] ahead of the press that would show it (the next zap, OK on the row the remote rests on), so that it only has
     * to appear; null gives the decoder back. A channel whose first source fails here is simply opened as usual when its turn
     * comes. Not on the server of the channel on screen when that is a bare address: those share their capacity between a
     * viewer's connections (2026-11-08).
     */
    fun prepare(ch: Channel?) {
        handler.removeCallbacks(giveBack)
        val now = ahead
        if (ch == null || now?.ch?.url != ch.url || now.engine.player.playerError != null) {
            ahead = null
            now?.engine?.player?.release()
        }
        if (ch == null) return
        handler.postDelayed(giveBack, AHEAD_MS)
        if (ahead != null) return
        val sources = sources(ch)
        val current = if (player == null) null else urls.getOrNull(recovery.source)
        if (current != null && isBareIp(current) && Uri.parse(current).host == Uri.parse(sources[0]).host) return
        val e = Engine(true, ch.title)
        e.source(sources[0], null)
        e.player.prepare()
        ahead = Ahead(ch, sources, e)
    }

    private val giveBack = Runnable { prepare(null) }

    /** What [ch] is played from, in order. */
    private fun sources(ch: Channel): List<String> {
        val m3upt = Playlists.SOURCES.first { it.name == "M3UPT" }
        return candidates(ch, Catalog.all(a), Playlists.loaded(m3upt), Store::health, System.currentTimeMillis(), Checks::works, Checks::stable)
    }

    /** Stops and forgets the channel. */
    fun stop() {
        release()
        channel = null
        message.visibility = View.GONE
    }

    /** Activity stopped: the player goes, the channel stays for [resume]. */
    fun suspend() = release()

    fun resume() { if (player == null && channel != null) restart() }

    /** From the first source, with every counter reset: on opening ([next]: already opened ahead), and on OK after a final error. */
    private fun restart(next: Ahead? = null) {
        val ch = channel ?: return
        urls = next?.urls ?: sources(ch)
        recovery = Recovery(urls.size)
        failed = false
        waiting = false
        external = null
        provider = null
        mime = null
        show(a.getString(R.string.opening, ch.title))
        val e = next?.engine ?: Engine(false, ch.title)
        engine = e
        e.player.addListener(listener)
        view.player = e.player
        if (next == null) load() else {
            Log.i(TAG, "${ch.title}: opened ahead, ${Uri.parse(urls[0]).host}")
            begin()
            e.take()
            // stopped, it slid back in the window as the live went on: a few seconds late is fine, segments that are gone are not
            if (e.player.isCurrentMediaItemLive && e.player.currentPosition < EDGE_MS) e.player.seekToDefaultPosition()
            arm()
            if (e.player.playbackState == Player.STATE_READY) { // told before this listener came
                listener.onTracksChanged(e.player.currentTracks)
                listener.onPlaybackStateChanged(Player.STATE_READY)
            }
        }
        e.player.playWhenReady = true
    }

    /** Opens the current source, at its resume point for a film or replay. */
    private fun load() {
        val e = engine ?: return
        val url = urls[recovery.source]
        begin()
        Log.i(TAG, "${channel?.title}: source ${recovery.source + 1}/${urls.size} ${Uri.parse(url).host}") // the host only: a personal list may carry credentials
        e.source(url, mime)
        prepare()
    }

    /** A source starts: nothing seen of it yet. */
    private fun begin() {
        started = false
        notice = null
        sessionAt = SystemClock.elapsedRealtime()
    }

    private fun arm() {
        handler.removeCallbacks(watchdog)
        handler.postDelayed(watchdog, STARTUP_MS)
    }

    private fun prepare() {
        arm()
        player?.prepare()
    }

    private fun retry(toLiveEdge: Boolean) {
        // an ended player ignores prepare(): seeking reopens the stream
        if (toLiveEdge || player?.playbackState == Player.STATE_ENDED) player?.seekToDefaultPosition()
        prepare()
    }

    /** 0 = the user's setting, 1 = 720p at most, 2 = SD. */
    private fun quality(p: Player, level: Int) {
        val max = Store.maxHeight
        p.trackSelectionParameters = p.trackSelectionParameters.buildUpon().apply {
            when (level) {
                0 -> if (max > 0) setMaxVideoSize(Int.MAX_VALUE, max) else clearVideoSizeConstraints()
                1 -> setMaxVideoSize(1280, if (max in 1..720) max else 720)
                else -> setMaxVideoSizeSd()
            }
        }.build()
    }

    private fun release() {
        handler.removeCallbacksAndMessages(null)
        unwatch()
        ahead?.engine?.player?.release()
        ahead = null
        val p = player ?: return
        // films and replays resume where they stopped; live channels have no position
        if (started && !p.isCurrentMediaItemLive && p.duration != C.TIME_UNSET && p.duration > 60_000) {
            val pos = p.currentPosition
            Store.setPosition(urls[recovery.source], if (pos > 10_000 && pos < p.duration - 60_000) pos else 0)
        }
        if (started) measures().let { Log.i(TAG, "${channel?.title}: watched ${(SystemClock.elapsedRealtime() - openedAt) / 1000} s, first picture ${it.opt("ttff_ms")} ms, ${it.opt("stalls")} interruption(s) ${it.opt("stalled_ms")} ms, ${it.opt("dropped")} of ${it.opt("frames")} frames dropped") }
        p.removeListener(listener)
        view.keepScreenOn = false
        p.release()
        engine = null
        view.player = null
    }

    private fun dataType(t: Int) = when (t) {
        C.DATA_TYPE_MANIFEST -> "playlist"
        C.DATA_TYPE_MEDIA -> "segment"
        C.DATA_TYPE_MEDIA_INITIALIZATION -> "init"
        C.DATA_TYPE_DRM -> "drm"
        else -> "data $t"
    }

    private val listener = object : Player.Listener {
        override fun onIsPlayingChanged(isPlaying: Boolean) {
            view.keepScreenOn = isPlaying
        }

        override fun onPlaybackStateChanged(state: Int) {
            val now = SystemClock.elapsedRealtime()
            if (state == Player.STATE_BUFFERING && started && bufferingSince < 0) { rebuffers++; bufferingSince = now }
            if (state != Player.STATE_BUFFERING && bufferingSince >= 0) { rebufferMs += now - bufferingSince; bufferingSince = -1 }
            if (state == Player.STATE_READY) {
                notice?.let(::show) ?: run { message.visibility = View.GONE }
                recovery.ready(SystemClock.elapsedRealtime())
                // with a picture to show, the stream plays once it is on screen (onRenderedFirstFrame): ready and black is not playing
                if (player?.currentTracks?.isTypeSupported(C.TRACK_TYPE_VIDEO) != true) playing()
            } else if (state == Player.STATE_ENDED) {
                val d = player?.duration ?: C.TIME_UNSET
                // a channel does not end: a direct stream (no duration) whose server closed the connection reconnects;
                // a short ended item is a live playlist the server closed (#EXT-X-ENDLIST, TVI on 2026-12-13), not a film
                if (d == C.TIME_UNSET) { handler.post { fail(Kind.NETWORK, "EOF") }; return }
                if (d < FILM_MS) { handler.post { fail(Kind.ENDED, "ENDLIST") }; return }
                Store.setPosition(urls[recovery.source], 0)
                handler.post(onEnded)
            }
        }

        override fun onRenderedFirstFrame() = playing()

        /** A track no decoder of this TV reads is left out silently by Media3: say so instead. */
        override fun onTracksChanged(tracks: Tracks) {
            val type = listOf(C.TRACK_TYPE_AUDIO, C.TRACK_TYPE_VIDEO).firstOrNull { tracks.containsType(it) && !tracks.isTypeSupported(it, true) } ?: return
            val format = tracks.groups.first { it.type == type }.getTrackFormat(0)
            val text = a.getString(if (type == C.TRACK_TYPE_AUDIO) R.string.no_audio_codec else R.string.no_video_codec, mimeLabel(format.sampleMimeType ?: format.codecs))
            Log.i(TAG, "${channel?.title}: $text")
            notice = text
            show(text)
        }

        override fun onPlayerError(e: PlaybackException) {
            if (player == null) return
            handler.removeCallbacks(watchdog)
            if (e.errorCode == PlaybackException.ERROR_CODE_PARSING_CONTAINER_UNSUPPORTED && mime == null && !started) {
                mime = MimeTypes.APPLICATION_M3U8 // ".php", "/live" and the like are nearly always HLS
                handler.post { load() } // not from inside the player's own callback
                return
            }
            val ch = channel ?: return
            val causes = generateSequence<Throwable>(e) { it.cause }.toList()
            val http = causes.filterIsInstance<HttpDataSource.InvalidResponseCodeException>().firstOrNull()
            val kind = classify(e.errorCode, http?.responseCode, http?.headerFields.orEmpty(), http?.responseBody,
                offline(), ch.geo && urls[recovery.source].let { it == ch.url || it in ch.alts }, causes.any { it is StuckPlayerException }, started,
                causes.any { it is UnknownHostException })
            fail(kind, http?.let { "HTTP ${it.responseCode}" } ?: e.errorCodeName)
        }
    }

    /** The picture (or, without video, the sound) is out: the watchdog stops, and the first time the source counts as working. */
    private fun playing() {
        handler.removeCallbacks(watchdog)
        if (started) return
        started = true
        if (ttffMs < 0) ttffMs = SystemClock.elapsedRealtime() - openedAt
        val url = urls[recovery.source]
        Log.i(TAG, "${channel?.title}: source ${recovery.source + 1} plays (${Uri.parse(url).host})")
        channel?.let(Store::addHistory)
        Store.recordOk(url)
        onPicture()
    }

    private fun fail(found: Kind, detail: String) {
        val p = player ?: return
        val kind = found.with(tvOff())
        lastKind = kind
        lastDetail = detail
        val url = urls[recovery.source]
        Log.i(TAG, "${channel?.title}: source ${recovery.source + 1}/${urls.size} ${Uri.parse(url).host} failed: $kind $detail")
        // a platform's session ends by itself (LCI's after four hours): the channel that was playing opens another
        if (started && kind == Kind.FORBIDDEN && Platforms.handles(url) && SystemClock.elapsedRealtime() - sessionAt > SESSION_MS) {
            handler.post { load() }
            return
        }
        when (val step = recovery.fail(kind, p.isCurrentMediaItemLive, SystemClock.elapsedRealtime(), started)) {
            is Step.Retry -> {
                if (step.delayMs > 0) show(a.getString(R.string.reconnecting, recovery.tries, recovery.limit))
                if (step.quality > 0) quality(p, step.quality)
                handler.postDelayed({ retry(step.toLiveEdge) }, jittered(step.delayMs))
            }
            is Step.Next -> {
                if (!started || kind == Kind.ENDED) Store.recordFail(url, kind) // a source that played here is not greyed for a later drop, unless it stopped for good
                show(a.getString(R.string.switching, step.source, reason(kind, detail), step.source + 1, urls.size))
                mime = null
                handler.post { load() }
            }
            Step.WaitForNetwork -> {
                waiting = true
                show(a.getString(R.string.waiting_network, channel?.title.orEmpty()))
                watch()
            }
            Step.GiveUp -> {
                if (!started || kind == Kind.ENDED) Store.recordFail(url, kind)
                giveUp(kind, detail, url)
            }
        }
    }

    /** Every source failed: say why in words, with the HTTP code and host, and what is left to try. */
    private fun giveUp(kind: Kind, detail: String, url: String) {
        val ch = channel ?: return
        failed = true
        external = if (kind == Kind.CODEC || kind == Kind.DEVICE) PLAYERS.firstOrNull { installed(it.first) } else null
        // Official app handoff is opt-in. Access depends on the subscriber's actual
        // French residence and EU travel eligibility; no extracted stream is used.
        provider = if (external == null && rightsService(ch.id, ch.title) != null)
            APPS.firstOrNull { it.id == "molotov" && it.launchIntent(a) != null }
        else null
        val where = listOf(detail.takeIf { it.startsWith("HTTP") }.orEmpty(), Uri.parse(url).host.orEmpty()).filter { it.isNotEmpty() }
        val lines = mutableListOf(a.getString(R.string.play_error, ch.title, kindText(kind), where.joinToString(", ")),
            if (urls.size > 1) a.getString(R.string.all_failed, urls.size) else a.getString(R.string.no_alternative))
        if (ch.headers) lines += a.getString(R.string.headers_needed)
        rightsService(ch.id, ch.title)?.let { lines += a.getString(R.string.rights_fr, it) }
        officialApp(ch.id, ch.title)?.let { lines += a.getString(R.string.official_app, it) }
        provider?.let { lines += a.getString(R.string.molotov_portability) }
        lines += when {
            external != null -> a.getString(R.string.ok_external, external!!.second)
            provider != null -> a.getString(R.string.ok_provider, provider!!.title)
            else -> a.getString(R.string.ok_retry)
        }
        show(lines.joinToString("\n"))
    }

    /** What this playback measured so far, for the checks of debug builds (ProbeActivity). */
    internal fun measures(): org.json.JSONObject {
        val p = player
        val v = p?.videoFormat
        val stalled = rebufferMs + if (bufferingSince >= 0) SystemClock.elapsedRealtime() - bufferingSince else 0
        return org.json.JSONObject().put("ttff_ms", ttffMs).put("stalls", rebuffers).put("stalled_ms", stalled).put("decoder", decoder)
            .put("size", v?.let { "${it.width}x${it.height}" }).put("video", v?.codecs ?: v?.sampleMimeType).put("kbps", v?.bitrate?.takeIf { it > 0 }?.div(1000))
            .put("audio", p?.audioFormat?.sampleMimeType).put("audio_buffers", p?.audioDecoderCounters?.renderedOutputBufferCount).put("frames", p?.videoDecoderCounters?.renderedOutputBufferCount).put("dropped", p?.videoDecoderCounters?.droppedBufferCount)
            .put("live_offset_s", p?.currentLiveOffset?.takeIf { it != C.TIME_UNSET }?.div(1000.0)).put("error", lastKind?.name).put("detail", lastDetail)
    }

    /** Settings → display: protocol, picture, decoder, first picture, interruptions, buffer, dropped frames, last error. */
    fun diagnostics(): String {
        val p = player ?: return ""
        val url = urls.getOrNull(recovery.source) ?: return ""
        val proto = when (Util.inferContentTypeForUriAndMimeType(Uri.parse(url), mime)) { C.CONTENT_TYPE_HLS -> "HLS"; C.CONTENT_TYPE_DASH -> "DASH"; else -> "HTTP" }
        val f = p.videoFormat
        val video = if (f == null) "-" else listOf("${f.width}x${f.height}", if (f.frameRate > 0) "%.0f fps".format(f.frameRate) else "", f.codecs ?: f.sampleMimeType.orEmpty(),
            if (f.bitrate > 0) "%.1f Mb/s".format(f.bitrate / 1e6) else "").filter { it.isNotEmpty() }.joinToString(" · ")
        val hw = decoder.isNotEmpty() && !SOFTWARE_DECODER.containsMatchIn(decoder)
        val seconds = { ms: Long -> "%.1f s".format(ms / 1000.0) }
        val stalled = rebufferMs + if (bufferingSince >= 0) SystemClock.elapsedRealtime() - bufferingSince else 0
        return listOf("$proto · $video",
            a.getString(R.string.diag_decoder, decoder.ifEmpty { "?" }, a.getString(if (hw) R.string.diag_hw else R.string.diag_sw)),
            a.getString(R.string.diag_timing, if (ttffMs >= 0) seconds(ttffMs) else "…", rebuffers, seconds(stalled), seconds(p.totalBufferedDuration)),
            a.getString(R.string.diag_errors, p.videoDecoderCounters?.droppedBufferCount ?: 0, lastKind?.let(::kindText) ?: "-"),
            a.getString(R.string.diag_source, recovery.source + 1, urls.size)).joinToString("\n")
    }

    private fun reason(kind: Kind, detail: String) = if (detail.startsWith("HTTP")) detail else kindText(kind)

    private fun kindText(kind: Kind) = a.getString(when (kind) {
        Kind.GEO -> R.string.kind_geo
        Kind.FORBIDDEN -> R.string.kind_forbidden
        Kind.NOT_FOUND -> R.string.kind_not_found
        Kind.NOT_MEDIA -> R.string.kind_not_media
        Kind.DRM -> R.string.kind_drm
        Kind.CODEC -> R.string.kind_codec
        Kind.SERVER -> R.string.kind_server
        Kind.TIMEOUT, Kind.BEHIND_LIVE -> R.string.kind_timeout
        Kind.ENDED -> R.string.kind_ended
        Kind.NETWORK -> R.string.kind_network
        Kind.LOCAL_NETWORK -> R.string.kind_local
        Kind.DEVICE -> R.string.kind_device
        Kind.OTHER -> R.string.kind_other
    })

    private fun installed(pkg: String) = try { a.packageManager.getApplicationInfo(pkg, 0); true } catch (e: PackageManager.NameNotFoundException) { false }

    /** A stick or box whose TV is off: Android keeps the last state of its HDMI sound output. A TV set has no such output, hence no state. */
    private fun tvOff() = a.registerReceiver(null, IntentFilter(AudioManager.ACTION_HDMI_AUDIO_PLUG))?.getIntExtra(AudioManager.EXTRA_AUDIO_PLUG_STATE, 1) == 0

    /** The TV itself has no working network, as Android sees it. */
    private fun offline(): Boolean = try {
        val cm = connectivity
        cm.getNetworkCapabilities(cm.activeNetwork)?.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED) != true
    } catch (e: Exception) {
        false
    }

    private fun watch() {
        if (watching) return
        try {
            val request = NetworkRequest.Builder().addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET).build()
            connectivity.registerNetworkCallback(request, network)
            watching = true
        } catch (e: Exception) {
            Log.w(TAG, "network callback: $e")
        }
    }

    private fun unwatch() {
        if (!watching) return
        watching = false
        try { connectivity.unregisterNetworkCallback(network) } catch (e: Exception) {}
    }

    /** Called on every network change while waiting; the same source resumes once Android validates the network. */
    private fun online() {
        if (!waiting || offline()) return
        waiting = false
        unwatch()
        show(a.getString(R.string.opening, channel?.title.orEmpty()))
        retry(player?.isCurrentMediaItemLive == true)
    }

    private fun show(text: String) {
        message.text = text
        message.visibility = View.VISIBLE
    }

    /** OK after a final error or while offline: the other player, the official app, or a new try. False when OK means nothing here. */
    fun ok(): Boolean {
        if (!failed && !waiting) return false
        val ext = external
        when {
            failed && ext != null -> openExternal(ext.first)
            failed && provider != null -> openProvider(provider!!)
            else -> { release(); restart() }
        }
        return true
    }

    /** Open the licensed app home screen; the provider checks entitlements itself. */
    private fun openProvider(app: App) {
        val launch = app.launchIntent(a)
        if (launch == null) {
            Toast.makeText(a, R.string.not_installed, Toast.LENGTH_LONG).show()
            return
        }
        try {
            a.startActivity(launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        } catch (e: ActivityNotFoundException) {
            Toast.makeText(a, R.string.not_installed, Toast.LENGTH_LONG).show()
        }
    }

    private fun openExternal(pkg: String) = try {
        a.startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(Uri.parse(urls[recovery.source]), "video/*").setPackage(pkg))
    } catch (e: ActivityNotFoundException) {
        Toast.makeText(a, R.string.not_installed, Toast.LENGTH_LONG).show()
    }
}
