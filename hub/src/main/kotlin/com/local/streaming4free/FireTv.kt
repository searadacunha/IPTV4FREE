package com.local.streaming4free

import android.content.Context
import android.os.Build
import android.os.Handler
import androidx.annotation.OptIn
import androidx.media3.common.util.UnstableApi
import androidx.media3.decoder.DecoderInputBuffer
import androidx.media3.exoplayer.DefaultRenderersFactory
import androidx.media3.exoplayer.Renderer
import androidx.media3.exoplayer.mediacodec.MediaCodecSelector
import androidx.media3.exoplayer.video.MediaCodecVideoRenderer
import androidx.media3.exoplayer.video.VideoRendererEventListener

/**
 * The pictures sent after the one a decoder starts on but shown before it: they are built on pictures it never got. A broadcast
 * without IDR frames has some at every start (M6 and France 2, not TMC, 2026-12-25); FFmpeg and VLC throw them away too.
 */
internal class Leading {
    private var start = Long.MIN_VALUE
    fun reset() { start = Long.MIN_VALUE }
    fun orphan(key: Boolean, timeUs: Long): Boolean {
        if (start == Long.MIN_VALUE && key) start = timeUs
        return timeUs < start
    }
}

/**
 * Keeps such pictures from the hardware H.264 decoder of the Fire TV Stick 3 and Lite. It hung twice on 2026-12-25 while M6 and France 2
 * opened, the second time for good: no channel played until the stick was restarted. That these pictures are the cause is not proven:
 * twelve openings out of twelve went well with them too. Android's own decoder does not play these two channels at all.
 */
@OptIn(UnstableApi::class)
internal class FireTvRenderers(c: Context) : DefaultRenderersFactory(c) {
    override fun buildVideoRenderers(context: Context, extensionRendererMode: Int, mediaCodecSelector: MediaCodecSelector, enableDecoderFallback: Boolean,
        eventHandler: Handler, eventListener: VideoRendererEventListener, allowedVideoJoiningTimeMs: Long, out: ArrayList<Renderer>) {
        val b = MediaCodecVideoRenderer.Builder(context).setMediaCodecSelector(mediaCodecSelector).setCodecAdapterFactory(codecAdapterFactory)
            .setAllowedJoiningTimeMs(allowedVideoJoiningTimeMs).setEnableDecoderFallback(enableDecoderFallback)
            .setEventHandler(eventHandler).setEventListener(eventListener).setMaxDroppedFramesToNotify(MAX_DROPPED_VIDEO_FRAME_COUNT_TO_NOTIFY)
        out += object : MediaCodecVideoRenderer(b) {
            private val leading = Leading()

            override fun resetCodecStateForFlush() { // also called when a decoder is released
                super.resetCodecStateForFlush()
                leading.reset()
            }

            override fun shouldDiscardDecoderInputBuffer(buffer: DecoderInputBuffer) =
                leading.orphan(buffer.isKeyFrame, buffer.timeUs) || super.shouldDiscardDecoderInputBuffer(buffer)
        }
    }

    companion object {
        /** AFTSS and AFTSSS, the same MediaTek chip. shortcut: other Fire TV sticks were not measured, add the model that hangs. */
        val needed get() = Build.MODEL.orEmpty().startsWith("AFTSS")
    }
}
