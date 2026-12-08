package dev.bytehome.app

import android.os.SystemClock
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import java.io.IOException
import java.util.concurrent.TimeUnit

class ApiError(val code: Int, message: String) : Exception(message)

/** The Byte HTTP API (docs/web-api-contract.md) behind a device session (Spec 8). */
class Api(private val vault: Vault) {
    val json = Json { ignoreUnknownKeys = true; explicitNulls = false }
    val http: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .callTimeout(40, TimeUnit.SECONDS)
        .pingInterval(20, TimeUnit.SECONDS)
        .build()

    private val renewing = Mutex()
    @Volatile private var access: String? = null
    @Volatile private var accessUntil = 0L

    private val _signedIn = MutableStateFlow(vault.refresh != null && vault.server != null)
    val signedIn: StateFlow<Boolean> = _signedIn

    val conversationId: String get() = vault.conversationId

    suspend fun login(server: String, master: String) {
        vault.server = server
        val pair = send(post(url("auth", "login"), "{}").header("Authorization", "Bearer $master"))
        keep(json.decodeFromString<TokenPair>(pair))
        _signedIn.value = true
    }

    suspend fun logout() {
        val refresh = vault.refresh
        forget()
        if (refresh != null) runCatching { send(post(url("auth", "logout"), refreshBody(refresh))) }
    }

    /** A live access token, renewed when close to expiry. */
    suspend fun token(): String {
        access?.takeIf { SystemClock.elapsedRealtime() < accessUntil }?.let { return it }
        renew()
        return access ?: throw ApiError(401, "Sessão encerrada. Entre de novo.")
    }

    private suspend fun renew() = renewing.withLock {
        if (access != null && SystemClock.elapsedRealtime() < accessUntil) return@withLock
        val refresh = vault.refresh ?: return@withLock forget()
        try {
            keep(json.decodeFromString<TokenPair>(send(post(url("auth", "refresh"), refreshBody(refresh)))))
        } catch (e: ApiError) {
            if (e.code == 401 || e.code == 422) forget()
            throw e
        }
    }

    private fun keep(pair: TokenPair) {
        vault.refresh = pair.refresh
        access = pair.access
        // renew at 80 % of the lifetime so a socket never opens with a dying token
        accessUntil = SystemClock.elapsedRealtime() + pair.expiresIn * 800
    }

    private fun forget() {
        access = null
        vault.refresh = null
        _signedIn.value = false
    }

    private fun refreshBody(refresh: String) =
        buildJsonObject { put("refresh_token", refresh) }.toString()

    fun url(vararg segments: String, query: Map<String, String> = emptyMap()): HttpUrl {
        val base = (vault.server ?: throw ApiError(401, "Servidor não configurado")).toHttpUrl()
        return base.newBuilder().addPathSegments("api/v1").apply {
            segments.forEach { addPathSegment(it) }
            query.forEach { (k, v) -> addQueryParameter(k, v) }
        }.build()
    }

    private fun post(url: HttpUrl, body: String) =
        Request.Builder().url(url).post(body.toRequestBody(JSON))

    private suspend fun send(request: Request.Builder): String = withContext(Dispatchers.IO) {
        try {
            http.newCall(request.build()).execute().use { res ->
                val text = res.body?.string().orEmpty()
                if (res.isSuccessful) return@withContext text
                val detail = runCatching {
                    json.decodeFromString<JsonObject>(text)["detail"]?.toString()?.trim('"')
                }.getOrNull()
                throw ApiError(res.code, detail ?: "Erro ${res.code}")
            }
        } catch (e: IOException) {
            throw ApiError(0, "Sem conexão com o Byte. A VPN do Tailscale está ligada?")
        }
    }

    /** An authenticated call; a 401 renews once and retries. */
    suspend fun call(method: String, url: HttpUrl, body: JsonObject? = null): String {
        suspend fun attempt(): String {
            val payload = body?.toString()?.toRequestBody(JSON)
                ?: if (method == "GET" || method == "DELETE") null else "{}".toRequestBody(JSON)
            return send(Request.Builder().url(url).method(method, payload).header("Authorization", "Bearer ${token()}"))
        }
        return try {
            attempt()
        } catch (e: ApiError) {
            if (e.code != 401) throw e
            access = null
            attempt()
        }
    }

    private suspend fun sendBytes(request: Request.Builder): ByteArray = withContext(Dispatchers.IO) {
        try {
            http.newCall(request.build()).execute().use { res ->
                if (res.isSuccessful) return@withContext res.body?.bytes() ?: ByteArray(0)
                throw ApiError(res.code, "Erro ${res.code}")
            }
        } catch (e: IOException) {
            throw ApiError(0, "Sem conexão com o Byte. A VPN do Tailscale está ligada?")
        }
    }

    /** Like [call] for binary bodies (PDF); a 401 renews once and retries. */
    suspend fun callBytes(url: HttpUrl): ByteArray {
        suspend fun attempt() = sendBytes(Request.Builder().url(url).get().header("Authorization", "Bearer ${token()}"))
        return try {
            attempt()
        } catch (e: ApiError) {
            if (e.code != 401) throw e
            access = null
            attempt()
        }
    }

    suspend inline fun <reified T> get(vararg segments: String, query: Map<String, String> = emptyMap()): T =
        json.decodeFromString(call("GET", url(*segments, query = query)))

    suspend fun act(method: String, vararg segments: String, body: JsonObject? = null): Action =
        json.decodeFromString(call(method, url(*segments), body))

    suspend fun state(): HomeState = get("state")
    suspend fun weather(): Weather = get("weather")
    suspend fun agenda(date: String): Events = get("agenda", query = mapOf("date" to date))
    suspend fun reminders(): Reminders = get("reminders")
    suspend fun expenses(year: Int, month: Int): Expenses =
        get("finance", "expenses", query = mapOf("year" to "$year", "month" to "$month"))
    suspend fun playlists(): MusicItems = get("music", "playlists")
    suspend fun search(q: String, kind: String): MusicItems =
        get("music", "search", query = mapOf("q" to q, "kind" to kind))
    suspend fun musicDevices(): MusicDevices = get("music", "devices")

    suspend fun today(): Today = get("today")
    suspend fun taskStatus(id: String, status: String) {
        call("POST", url("today", "tasks", id, "status"), buildJsonObject { put("status", status) })
    }
    suspend fun todayCard(front: String): TextCard = get("today", "card", query = mapOf("front" to front))
    suspend fun weeklyReport(): TextCard = get("weekly-report")
    private fun month(year: Int, month: Int) = mapOf("year" to "$year", "month" to "$month")
    suspend fun financeSummary(year: Int, month: Int): FinanceSummary = get("finance", "summary", query = month(year, month))
    suspend fun bills(year: Int, month: Int): Bills = get("finance", "bills", query = month(year, month))
    suspend fun cards(year: Int, month: Int): Cards = get("finance", "cards", query = month(year, month))
    suspend fun payBill(id: String) = act("POST", "finance", "bills", id, "pay")
    suspend fun examAlerts(): ExamAlerts = get("health-exams", "alerts")
    suspend fun documents(): Documents = get("documents")
    suspend fun deleteDocument(id: String) { call("DELETE", url("documents", id)) }
    suspend fun documentHtml(id: String): String = call("GET", url("documents", id, "html"))
    suspend fun documentPdf(id: String): ByteArray = callBytes(url("documents", id, "pdf"))
    suspend fun serverStatus(): ServerStatus = get("server")
    suspend fun speaker(): Speaker = get("speaker")
    suspend fun setSpeaker(volume: Int) = act("POST", "speaker", body = buildJsonObject { put("volume", volume) })
    suspend fun registerPhone(token: String) { call("POST", url("phone", "token"), buildJsonObject { put("token", token) }) }
    suspend fun notice(id: String): Notice = get("phone", "notices", id)
    suspend fun reportLocation(body: JsonObject) { call("PUT", url("phone", "location"), body) }
    suspend fun diagnostics(refresh: Boolean): Diagnostics =
        get("diagnostics", query = if (refresh) mapOf("refresh" to "1") else emptyMap())

    suspend fun cameras(): Cameras = get("cameras")
    /** The last snapshot, or null when the camera has none yet (404). */
    suspend fun cameraImage(name: String): ByteArray? =
        try { callBytes(url("cameras", name, "latest.jpg")) } catch (e: ApiError) { if (e.code == 404) null else throw e }
    suspend fun snapshotCamera(name: String): CameraMessage =
        json.decodeFromString(call("POST", url("cameras", name, "snapshot")))
    suspend fun cameraLive(): CameraLive = get("cameras", "live")
    suspend fun closeCameraLive() { call("DELETE", url("cameras", "live")) }
    suspend fun cameraWebrtc(name: String, offer: String, quality: String): String = json.decodeFromString<Sdp>(
        call("POST", url("cameras", name, "webrtc"), buildJsonObject { put("sdp", offer); put("quality", quality) }),
    ).sdp
    suspend fun moveCamera(name: String, pan: Int, tilt: Int, zoom: Int) {
        call("POST", url("cameras", name, "move"), buildJsonObject { put("pan", pan); put("tilt", tilt); put("zoom", zoom) })
    }
    suspend fun stopCamera(name: String) { call("POST", url("cameras", name, "stop")) }

    suspend fun light(name: String, body: JsonObject) = act("PATCH", "lights", name, body = body)
    suspend fun climate(name: String, body: JsonObject) = act("PATCH", "climate", name, body = body)
    suspend fun play(uri: String?) = act("POST", "music", "play", body = buildJsonObject { uri?.let { put("uri", it) } })
    suspend fun control(body: JsonObject) = act("POST", "music", "control", body = body)
    suspend fun musicDevice(name: String) = act("POST", "music", "device", body = buildJsonObject { put("name", name) })
    suspend fun addEvent(body: JsonObject) = act("POST", "agenda", body = body)
    suspend fun deleteEvent(id: String) = act("DELETE", "agenda", id)
    suspend fun addExpense(body: JsonObject) = act("POST", "finance", "expenses", body = body)
    suspend fun addReminder(body: JsonObject) = act("POST", "reminders", body = body)
    suspend fun deleteReminder(id: String) = act("DELETE", "reminders", id)
    suspend fun confirm(approve: Boolean) = act("POST", "confirm", body = buildJsonObject { put("approve", approve) })

    suspend fun message(content: String): Reply = json.decodeFromString(
        call("POST", url("messages"), buildJsonObject {
            put("content", content)
            put("conversation_id", conversationId)
        }),
    )

    /** WS /live with the bearer header (native clients can set it; no token in the URL). */
    suspend fun live(listener: WebSocketListener): WebSocket {
        val wss = url("live").toString().replaceFirst("https://", "wss://")
        return http.newWebSocket(
            Request.Builder().url(wss).header("Authorization", "Bearer ${token()}").build(), listener,
        )
    }

    private companion object {
        val JSON = "application/json".toMediaType()
    }
}
