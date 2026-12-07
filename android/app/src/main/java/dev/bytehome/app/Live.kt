package dev.bytehome.app

import android.annotation.SuppressLint
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.os.SystemClock
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString

enum class LiveState { Off, Connecting, Listening, Speaking }

/**
 * A spoken conversation over WS /live: PCM16 mono 24 kHz both ways, 40 ms frames up,
 * half-duplex like the panel (the mic is not sent while Byte talks).
 */
class Live(
    private val api: Api,
    private val scope: CoroutineScope,
    private val onState: (LiveState) -> Unit,
    private val onTranscript: (role: String, text: String) -> Unit,
    private val onEnd: (String?) -> Unit,
) {
    private var socket: WebSocket? = null
    private var mic: Job? = null
    private var track: AudioTrack? = null
    @Volatile private var ready = false
    @Volatile private var speakingUntil = 0L
    private var replyFrames = 0L
    private var replyStartHead = 0L
    private val early = ArrayDeque<ByteArray>()

    @SuppressLint("MissingPermission") // the screen asks for RECORD_AUDIO before starting
    suspend fun start() {
        onState(LiveState.Connecting)
        track = AudioTrack.Builder()
            .setAudioAttributes(
                // media, not voice call: a call routes to the earpiece at call volume (too quiet);
                // echo is no issue, the mic is muted while Byte talks
                AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build(),
            )
            .setAudioFormat(
                AudioFormat.Builder().setSampleRate(RATE).setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build(),
            )
            .setTransferMode(AudioTrack.MODE_STREAM)
            .setBufferSizeInBytes(RATE * 2)
            .build().apply { play() }
        socket = api.live(listener)
        mic = scope.launch(Dispatchers.IO) { record() }
    }

    fun stop() {
        socket?.let { it.close(1000, null); end(it, null) }
    }

    @SuppressLint("MissingPermission")
    private fun record() {
        val min = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        // VOICE_COMMUNICATION turns on the platform echo canceller
        val rec = AudioRecord(
            MediaRecorder.AudioSource.VOICE_COMMUNICATION, RATE,
            AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(min, FRAME * 4),
        )
        rec.startRecording()
        try {
            val buf = ByteArray(FRAME)
            while (scope.isActive && mic?.isActive != false) {
                val n = rec.read(buf, 0, FRAME)
                if (n <= 0) continue
                val frame = buf.copyOf(n)
                if (SystemClock.elapsedRealtime() < speakingUntil) continue
                if (!ready) {
                    synchronized(early) {
                        early.addLast(frame)
                        if (early.size > EARLY_FRAMES) early.removeFirst()
                    }
                    continue
                }
                socket?.send(frame.toByteString())
            }
        } finally {
            rec.stop()
            rec.release()
        }
    }

    private val listener = object : WebSocketListener() {
        override fun onOpen(webSocket: WebSocket, response: Response) {
            webSocket.send(buildJsonObject {
                put("type", "start")
                put("segment", "auto")
                put("conversation_id", api.conversationId)
            }.toString())
        }

        override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
            val pcm = bytes.toByteArray()
            val now = SystemClock.elapsedRealtime()
            speakingUntil = maxOf(speakingUntil, now) + pcm.size / BYTES_PER_MS + TAIL_MS
            replyFrames += pcm.size / 2
            onState(LiveState.Speaking)
            track?.write(pcm, 0, pcm.size)
        }

        override fun onMessage(webSocket: WebSocket, text: String) {
            val event = runCatching { api.json.decodeFromString<JsonObject>(text) }.getOrNull() ?: return
            when (event["type"]?.jsonPrimitive?.content) {
                "ready" -> {
                    ready = true
                    synchronized(early) { early.forEach { webSocket.send(it.toByteString()) }; early.clear() }
                    onState(LiveState.Listening)
                }
                "transcript" -> onTranscript(
                    event["role"]?.jsonPrimitive?.content ?: "assistant",
                    event["text"]?.jsonPrimitive?.content ?: "",
                )
                "interrupt" -> {
                    val head = track?.playbackHeadPosition?.toLong() ?: 0
                    val playedMs = ((head - replyStartHead).coerceIn(0, replyFrames)) * 1000 / RATE
                    track?.apply { pause(); flush(); play() }
                    speakingUntil = 0
                    newReply()
                    webSocket.send(buildJsonObject { put("type", "played"); put("audio_end_ms", playedMs) }.toString())
                    onState(LiveState.Listening)
                }
                "turn_done" -> {
                    newReply()
                    onState(LiveState.Listening)
                }
                "error" -> onTranscript("system", "Erro na voz: ${event["code"]?.jsonPrimitive?.content}")
                "closed" -> webSocket.close(1000, null)
            }
        }

        override fun onClosed(webSocket: WebSocket, code: Int, reason: String) =
            end(webSocket, if (code == 4000) "Outro aparelho assumiu a conversa por voz." else null)

        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) =
            end(webSocket, "A conexão de voz caiu.")
    }

    private fun newReply() {
        replyFrames = 0
        replyStartHead = track?.playbackHeadPosition?.toLong() ?: 0
    }

    // `from`: a socket stopped a moment ago closes late and must not end the new session
    @Synchronized
    private fun end(from: WebSocket, reason: String?) {
        if (socket !== from) return
        socket = null
        ready = false
        mic?.cancel()
        mic = null
        track?.run { runCatching { stop() }; release() }
        track = null
        onState(LiveState.Off)
        onEnd(reason)
    }

    private companion object {
        const val RATE = 24_000
        const val FRAME = RATE / 25 * 2 // 40 ms of PCM16 mono
        const val BYTES_PER_MS = RATE * 2 / 1000
        const val TAIL_MS = 300L
        const val EARLY_FRAMES = 125 // 5 s cap, as in the panel
    }
}
