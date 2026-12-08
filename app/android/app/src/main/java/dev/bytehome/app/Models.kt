package dev.bytehome.app

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class TokenPair(
    @SerialName("access_token") val access: String,
    @SerialName("refresh_token") val refresh: String,
    @SerialName("expires_in") val expiresIn: Long,
)

@Serializable data class Pending(val summary: String)

@Serializable data class Hsv(val hue: Int = 0, val saturation: Int = 0, val brightness: Int = 0)

@Serializable
data class Light(
    val name: String,
    val available: Boolean = true,
    val power: Boolean = false,
    val mode: String = "white",
    val brightness: Int = 1,
    @SerialName("color_temperature") val colorTemperature: Int = 0,
    val color: Hsv = Hsv(),
    @SerialName("timer_seconds") val timerSeconds: Int = 0,
)

@Serializable
data class Climate(
    val name: String,
    val available: Boolean = true,
    val power: Boolean = false,
    val mode: String = "cool",
    @SerialName("target_temperature") val target: Double = 24.0,
    @SerialName("current_temperature") val current: Double = 0.0,
    @SerialName("fan_speed") val fan: String = "auto",
    val swing: Boolean = false,
    @SerialName("power_save") val powerSave: Boolean = false,
    @SerialName("has_error") val hasError: Boolean = false,
)

@Serializable data class MusicItem(val uri: String, val name: String, val kind: String, val artist: String = "")

@Serializable
data class Music(
    val playing: Boolean = false,
    val item: MusicItem? = null,
    @SerialName("progress_ms") val progressMs: Long = 0,
    @SerialName("duration_ms") val durationMs: Long = 0,
    val volume: Int = 0,
    val shuffle: Boolean = false,
    val repeat: String = "off",
    val device: String = "",
)

@Serializable data class MusicItems(val items: List<MusicItem>)

@Serializable data class MusicDevice(val name: String, val active: Boolean, val volume: Int? = null)

@Serializable data class MusicDevices(val devices: List<MusicDevice>, val default: String? = null)

@Serializable
data class HomeState(
    val lights: List<Light>? = null,
    val climates: List<Climate>? = null,
    val music: Music? = null,
    @SerialName("pending_confirmation") val pending: Pending? = null,
    val errors: List<String> = emptyList(),
)

@Serializable
data class Event(val id: String, val title: String, val start: String, @SerialName("duration_minutes") val minutes: Int)

@Serializable data class Events(val events: List<Event>)

@Serializable
data class Expense(
    @SerialName("amount_cents") val cents: Long,
    val category: String,
    val description: String,
    val date: String,
)

@Serializable
data class Expenses(val expenses: List<Expense>, @SerialName("total_cents") val totalCents: Long)

@Serializable data class Reminder(val id: String, val text: String, val at: String, val kind: String)

@Serializable data class Reminders(val reminders: List<Reminder>)

@Serializable data class Place(val name: String, val label: String = name)

@Serializable
data class Current(
    val temperature: Double,
    @SerialName("feels_like") val feelsLike: Double = temperature,
    val humidity: Int = 0,
    @SerialName("wind_kmh") val windKmh: Double = 0.0,
    val condition: String,
    val raining: Boolean = false,
    @SerialName("is_day") val isDay: Boolean = true,
)

@Serializable
data class Hour(
    val time: String,
    val temperature: Double,
    @SerialName("rain_chance") val rainChance: Int = 0,
    val condition: String,
    @SerialName("is_day") val isDay: Boolean = true,
)

@Serializable
data class Day(
    val day: String,
    val condition: String,
    val low: Double,
    val high: Double,
    @SerialName("rain_chance") val rainChance: Int = 0,
)

@Serializable
data class Forecast(val place: Place, val current: Current, val hours: List<Hour>, val days: List<Day>)

@Serializable
data class Weather(
    @SerialName("is_home") val isHome: Boolean = true,
    val forecast: Forecast? = null,
    @SerialName("home_now") val homeNow: Current? = null,
    val errors: List<String> = emptyList(),
)

@Serializable
data class Action(
    val status: String,
    val message: String = "",
    @SerialName("pending_confirmation") val pending: Pending? = null,
)

@Serializable
data class Reply(
    val content: String,
    @SerialName("pending_confirmation") val pending: Pending? = null,
)

@Serializable
data class DocumentItem(
    val id: String,
    val title: String = "",
    val status: String = "",
    val created: String = "",
    val reason: String = "",
    @SerialName("has_pdf") val hasPdf: Boolean = false,
)

@Serializable data class Documents(val documents: List<DocumentItem> = emptyList())

fun statusWord(status: String): String = when (status) {
    "queued" -> "na fila"
    "working" -> "escrevendo"
    "ready" -> "pronto"
    "failed" -> "falhou"
    else -> "?"
}

/** The server's own speaker, set by its voice client; [linked] false when that client is off. */
@Serializable data class Notice(val id: String, val title: String, val body: String, val priority: String = "default", val link: String? = null)

@Serializable data class Speaker(val linked: Boolean, val volume: Int? = null)

@Serializable data class Cameras(val cameras: List<String> = emptyList())
@Serializable data class CameraMessage(val message: String = "")
@Serializable data class CameraView(val camera: String, val quality: String = "auto")
@Serializable data class CameraLive(val live: CameraView? = null)
@Serializable data class Sdp(val sdp: String)
