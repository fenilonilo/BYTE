package dev.bytehome.app.ui

import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale

val PtBr: Locale = Locale.forLanguageTag("pt-BR")
val HourFmt: DateTimeFormatter = DateTimeFormatter.ofPattern("HH:mm")
private val ShortDay = DateTimeFormatter.ofPattern("EEE, d MMM", PtBr)

fun local(iso: String): ZonedDateTime? = runCatching { OffsetDateTime.parse(iso).atZoneSameInstant(ZoneId.systemDefault()) }.getOrNull()

fun clock(iso: String): String = local(iso)?.format(HourFmt) ?: iso

/** "Hoje", "Amanhã", "Ontem" or "qua, 4 dez". */
fun dayLabel(day: LocalDate): String = when (day) {
    LocalDate.now() -> "Hoje"
    LocalDate.now().plusDays(1) -> "Amanhã"
    LocalDate.now().minusDays(1) -> "Ontem"
    else -> day.format(ShortDay).replace(".", "")
}

/** "Hoje · 08:00" for a timestamp. */
fun whenLabel(iso: String): String = local(iso)?.let { "${dayLabel(it.toLocalDate())} · ${it.format(HourFmt)}" } ?: iso
