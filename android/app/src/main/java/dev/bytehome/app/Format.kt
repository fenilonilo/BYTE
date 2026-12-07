package dev.bytehome.app

import java.net.URI

/** The server root the app talks to, or null when it is not a plain https origin. */
fun normalizeServer(raw: String): String? {
    val trimmed = raw.trim()
    val text = (if ("://" in trimmed) trimmed else "https://$trimmed").trimEnd('/').removeSuffix("/api/v1").trimEnd('/')
    val uri = runCatching { URI(text) }.getOrNull() ?: return null
    if (uri.scheme != "https" || uri.host.isNullOrEmpty() || uri.userInfo != null) return null
    if (!uri.path.isNullOrEmpty() || uri.query != null || uri.fragment != null) return null
    val port = if (uri.port == -1) "" else ":${uri.port}"
    return "https://${uri.host.lowercase()}$port"
}

fun money(cents: Long): String {
    val sign = if (cents < 0) "-" else ""
    val abs = kotlin.math.abs(cents)
    val reais = (abs / 100).toString().reversed().chunked(3).joinToString(".").reversed()
    return "${sign}R$ $reais,${(abs % 100).toString().padStart(2, '0')}"
}

/** "12,50", "12.50", "1.234,56" or "12" to cents; null when it is not a positive amount. */
fun parseCents(raw: String): Long? {
    val text = raw.trim().removePrefix("R$").trim()
    val match = Regex("""^(\d{1,3}(?:\.\d{3})+|\d+)(?:[,.](\d{1,2}))?$""").matchEntire(text) ?: return null
    val whole = match.groupValues[1].replace(".", "").toLongOrNull() ?: return null
    val cents = match.groupValues[2].padEnd(2, '0').toLong()
    return (whole * 100 + cents).takeIf { it > 0 }
}

fun conditionLabel(condition: String): String = when (condition) {
    "clear" -> "Céu limpo"
    "partly_cloudy" -> "Parcialmente nublado"
    "cloudy" -> "Nublado"
    "fog" -> "Neblina"
    "drizzle" -> "Garoa"
    "rain" -> "Chuva"
    "storm" -> "Tempestade"
    else -> condition
}
