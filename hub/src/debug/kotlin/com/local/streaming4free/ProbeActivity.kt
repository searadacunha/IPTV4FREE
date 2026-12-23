package com.local.streaming4free

import android.app.Activity
import android.graphics.Bitmap
import android.graphics.Color
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import android.view.PixelCopy
import android.view.SurfaceView
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.GridLayout
import android.widget.TextView
import androidx.annotation.OptIn
import androidx.media3.common.util.UnstableApi
import androidx.media3.ui.PlayerView
import org.json.JSONArray
import java.io.File
import kotlin.math.abs

/**
 * Plays addresses with the app's own player, several at a time, and writes what it measured: one JSON line each in
 * probe.jsonl, then "DONE" in the log. Debug builds only; driven by tools/media3_check.py. Extras: urls (a file of this
 * app's external folder, one "address<TAB>name" per line), seconds (of playback after the first picture), parallel, zap (one
 * player, the next address opened ahead as the app does: its time to the first picture is the zapping's).
 * The picture on screen is read back every five seconds: a frozen or black one shows even when frames keep coming, and
 * the last one is kept (<url key>.jpg) to see which channel it is. The sound is muted: nobody asked to hear the check.
 */
class ProbeActivity : Activity() {
    private val ui = Handler(Looper.getMainLooper())
    private val todo = ArrayDeque<Pair<String, String>>()
    private lateinit var out: File
    private var running = 0
    private val zap by lazy { intent.getBooleanExtra("zap", false) }

    override fun onCreate(b: Bundle?) {
        super.onCreate(b)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        Store.init(this)
        val dir = getExternalFilesDir(null)!!
        out = File(dir, "probe.jsonl").apply { delete() }
        File(dir, intent.getStringExtra("urls") ?: "urls.txt").forEachLine { l -> if (l.isNotBlank()) todo += l.substringBefore('\t') to l.substringAfter('\t', "") }
        val seconds = intent.getIntExtra("seconds", 30)
        val parallel = intent.getIntExtra("parallel", 4)
        val grid = GridLayout(this).apply { columnCount = 2 }
        setContentView(grid)
        val w = resources.displayMetrics.widthPixels / 2
        val h = resources.displayMetrics.heightPixels / ((parallel + 1) / 2)
        repeat(parallel) {
            val cell = FrameLayout(this)
            grid.addView(cell, w, h)
            Cell(cell, seconds).next()
        }
    }

    @OptIn(UnstableApi::class)
    private inner class Cell(box: FrameLayout, private val seconds: Int) {
        private val view = PlayerView(this@ProbeActivity).also(box::addView)
        private val playback = Playback(this@ProbeActivity, view, TextView(this@ProbeActivity).also(box::addView)) {}
        private var name = ""
        private var startedAt = 0L
        private var openedAt = 0L
        private var shotAt = 0L
        private var last: IntArray? = null
        private var shots = 0
        private var same = 0
        private var black = 0
        private val stalledAt = ArrayList<Int>()

        init { running++ }

        fun next() {
            val (url, title) = todo.removeFirstOrNull() ?: return finished()
            name = title
            startedAt = 0
            openedAt = SystemClock.elapsedRealtime()
            last = null
            shots = 0
            same = 0
            black = 0
            stalledAt.clear()
            playback.open(Channel(title.ifEmpty { "?" }, url)) // no tvg-id: this address only, never a fallback
            view.player?.volume = 0f
            ui.postDelayed(::watch, 500)
        }

        private fun watch() {
            val now = SystemClock.elapsedRealtime()
            if (playback.started && startedAt == 0L) {
                startedAt = now
                if (zap) todo.firstOrNull()?.let { (url, title) -> playback.prepare(Channel(title.ifEmpty { "?" }, url)) }
            }
            if (playback.started && playback.measures().optInt("stalls") > stalledAt.size) stalledAt += ((now - startedAt) / 1000).toInt()
            if (playback.started && now - shotAt >= 5_000) { shotAt = now; shoot() }
            val over = playback.failed || startedAt > 0 && now - startedAt >= seconds * 1000L || now - openedAt > 60_000L + seconds * 1000L
            if (!over) { ui.postDelayed(::watch, 500); return }
            val r = playback.measures().put("url", playback.channel?.url).put("name", name).put("failed", playback.failed).put("zap", zap)
                .put("played_s", if (startedAt > 0) (now - startedAt) / 1000.0 else 0.0)
                .put("stalled_at", JSONArray(stalledAt)).put("shots", shots).put("same", same).put("black", black)
            out.appendText(r.toString() + "\n")
            Log.w(TAG, "probe ${todo.size} left: $name ${if (playback.failed) "FAILED" else "ok"}")
            if (!zap || todo.isEmpty()) playback.stop() // stop() would give back the one opened ahead
            ui.post(::next)
        }

        /** The picture the TV shows, read back from the video layer: 64 x 36 points are enough to see it move. */
        private fun shoot() {
            val surface = view.videoSurfaceView as? SurfaceView ?: return
            if (!surface.holder.surface.isValid) return
            val url = playback.channel?.url ?: return
            val big = Bitmap.createBitmap(480, 270, Bitmap.Config.ARGB_8888)
            PixelCopy.request(surface, big, { result ->
                if (result != PixelCopy.SUCCESS || url != playback.channel?.url) return@request
                val px = IntArray(64 * 36)
                Bitmap.createScaledBitmap(big, 64, 36, true).getPixels(px, 0, 64, 0, 0, 64, 36)
                shots++
                if (px.all { Color.red(it) + Color.green(it) + Color.blue(it) < 40 }) black++
                last?.let { old -> if (px.indices.sumOf { i -> abs(Color.green(px[i]) - Color.green(old[i])) } < px.size / 2) same++ } // half a level a point: noise
                last = px
                File(out.parentFile, urlKey(url) + ".jpg").outputStream().use { big.compress(Bitmap.CompressFormat.JPEG, 70, it) }
            }, ui)
        }

        private fun finished() {
            if (--running == 0) Log.w(TAG, "probe DONE")
        }
    }
}
