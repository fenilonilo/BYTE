package dev.bytehome.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Alarm
import androidx.compose.material.icons.filled.CalendarMonth
import androidx.compose.material.icons.filled.EventAvailable
import androidx.compose.material.icons.filled.NotificationsActive
import androidx.compose.material.icons.filled.NotificationsNone
import androidx.compose.material.icons.filled.Schedule
import androidx.compose.material.icons.outlined.Delete
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter

private val Weekday = DateTimeFormatter.ofPattern("EEE", PtBr)
private val LongDay = DateTimeFormatter.ofPattern("EEEE, d 'de' MMMM", PtBr)

@Composable
fun AgendaTab() {
    val ui = LocalUi.current
    var day by rememberSaveable { mutableStateOf(LocalDate.now().toString()) }
    var adding by remember { mutableStateOf<String?>(null) }
    var picking by remember { mutableStateOf(false) }
    val date = LocalDate.parse(day)
    DayStrip(date, onPick = { day = it.toString() }, onCalendar = { picking = true })
    Row(Modifier.fillMaxWidth().padding(top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(date.format(LongDay).replaceFirstChar { it.uppercase() }, style = MaterialTheme.typography.titleMedium, color = Fg, modifier = Modifier.weight(1f).padding(start = 4.dp))
        AddButton("Evento") { adding = "event" }
    }
    Loaded(key = day, load = { agenda(day) }) { e ->
        Panel(padding = 16.dp) {
            if (e.events.isEmpty()) Empty(Icons.Filled.EventAvailable, "Dia livre")
            e.events.sortedBy { it.start }.forEachIndexed { i, ev ->
                val end = local(ev.start)?.plusMinutes(ev.minutes.toLong())?.format(HourFmt)
                Row(Modifier.fillMaxWidth().padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.width(56.dp)) {
                        Text(clock(ev.start), color = Fg, style = MaterialTheme.typography.titleSmall)
                        end?.let { Text(it, color = Fg3, style = MaterialTheme.typography.bodySmall) }
                    }
                    Box(Modifier.size(width = 4.dp, height = 40.dp).clip(CircleShape).background(Series[i % Series.size]))
                    Spacer(Modifier.width(14.dp))
                    Column(Modifier.weight(1f)) {
                        Text(ev.title, color = Fg, maxLines = 2, overflow = TextOverflow.Ellipsis)
                        Text(duration(ev.minutes), color = Fg3, style = MaterialTheme.typography.bodySmall)
                    }
                    IconButton({ ui.run { deleteEvent(ev.id) } }) { Icon(Icons.Outlined.Delete, "Apagar", tint = Fg3) }
                }
            }
        }
    }
    Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        Text("Lembretes e alarmes", style = MaterialTheme.typography.titleMedium, color = Fg, modifier = Modifier.weight(1f).padding(start = 4.dp))
        AddButton("Lembrete") { adding = "reminder" }
    }
    Loaded(load = { reminders() }) { r ->
        Panel(padding = 12.dp) {
            if (r.reminders.isEmpty()) Empty(Icons.Filled.NotificationsNone, "Nenhum lembrete")
            r.reminders.sortedBy { it.at }.forEach { rem ->
                val alarm = rem.kind == "alarme"
                ListRow(
                    if (alarm) Icons.Filled.Alarm else Icons.Filled.NotificationsActive, if (alarm) Amber else Violet,
                    rem.text, "${if (alarm) "Alarme" else "Lembrete"} · ${whenLabel(rem.at)}",
                ) { IconButton({ ui.run { deleteReminder(rem.id) } }) { Icon(Icons.Outlined.Delete, "Apagar", tint = Fg3) } }
            }
        }
    }
    if (picking) PickDate(date, { picking = false }) { day = it.toString() }
    when (adding) {
        "event" -> TimedDialog("Novo evento", date, withDuration = true, onClose = { adding = null }) { text, at, minutes, _ ->
            ui.run { addEvent(buildJsonObject { put("title", text); put("start", at); put("duration_minutes", minutes) }) }
        }
        "reminder" -> TimedDialog("Novo lembrete", date, withDuration = false, onClose = { adding = null }) { text, at, _, alarm ->
            ui.run { addReminder(buildJsonObject { put("text", text); put("at", at); put("kind", if (alarm) "alarme" else "lembrete") }) }
        }
    }
}

private fun duration(minutes: Int) = when {
    minutes < 60 -> "$minutes min"
    minutes % 60 == 0 -> "${minutes / 60} h"
    else -> "${minutes / 60} h ${minutes % 60} min"
}

@Composable
fun AddButton(label: String, onClick: () -> Unit) {
    Row(
        Modifier.clip(PillShape).background(Cyan.copy(alpha = 0.14f)).clickable(onClick = onClick).padding(start = 10.dp, end = 14.dp, top = 8.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(Icons.Filled.Add, null, tint = Cyan, modifier = Modifier.size(18.dp))
        Spacer(Modifier.width(4.dp))
        Text(label, color = Cyan, style = MaterialTheme.typography.labelLarge)
    }
}

@Composable
private fun DayStrip(selected: LocalDate, onPick: (LocalDate) -> Unit, onCalendar: () -> Unit) {
    val today = LocalDate.now()
    val start = minOf(selected, today).minusDays(1)
    Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Box(
            Modifier.size(width = 52.dp, height = 70.dp).clip(RoundedCornerShape(18.dp)).background(Bg2).border(1.dp, Line, RoundedCornerShape(18.dp)).clickable(onClick = onCalendar),
            Alignment.Center,
        ) { Icon(Icons.Filled.CalendarMonth, "Escolher dia", tint = Cyan) }
        (0L until 21L).map { start.plusDays(it) }.forEach { d ->
            val on = d == selected
            Column(
                Modifier.size(width = 52.dp, height = 70.dp).clip(RoundedCornerShape(18.dp))
                    .background(if (on) Cyan else Bg2).border(1.dp, if (on) Cyan else Line, RoundedCornerShape(18.dp))
                    .clickable { onPick(d) },
                horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center,
            ) {
                Text(d.format(Weekday).take(3).uppercase(), style = MaterialTheme.typography.labelSmall, color = if (on) CyanInk else Fg3)
                Text("${d.dayOfMonth}", style = MaterialTheme.typography.titleLarge, color = if (on) CyanInk else Fg)
                Box(Modifier.size(4.dp).clip(CircleShape).background(if (d == today) (if (on) CyanInk else Cyan) else androidx.compose.ui.graphics.Color.Transparent))
            }
        }
    }
}

/** A button that looks like a field: icon, value; opens a picker. */
@Composable
fun FieldButton(icon: ImageVector, text: String, modifier: Modifier = Modifier, onClick: () -> Unit) {
    Row(
        modifier.clip(RoundedCornerShape(14.dp)).background(Bg).border(1.dp, Line, RoundedCornerShape(14.dp)).clickable(onClick = onClick).padding(14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(icon, null, tint = Cyan, modifier = Modifier.size(18.dp))
        Spacer(Modifier.width(10.dp))
        Text(text, color = Fg)
    }
}

@Composable
private fun TimedDialog(
    title: String, date: LocalDate, withDuration: Boolean, onClose: () -> Unit,
    onSave: (text: String, at: String, minutes: Int, alarm: Boolean) -> Unit,
) {
    var text by remember { mutableStateOf("") }
    var day by remember { mutableStateOf(date) }
    var time by remember { mutableStateOf(LocalTime.now().plusHours(1).withMinute(0).withSecond(0).withNano(0)) }
    var minutes by remember { mutableStateOf("60") }
    var kind by remember { mutableStateOf("lembrete") }
    var pickDay by remember { mutableStateOf(false) }
    var pickTime by remember { mutableStateOf(false) }
    val at = LocalDateTime.of(day, time).atZone(ZoneId.systemDefault()).toOffsetDateTime().toString()
    AlertDialog(
        onDismissRequest = onClose, containerColor = Bg2, title = { Text(title) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                OutlinedTextField(text, { text = it.take(200) }, Modifier.fillMaxWidth(), label = { Text(if (withDuration) "Título" else "Lembrar de…") }, singleLine = true)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    FieldButton(Icons.Filled.CalendarMonth, dayLabel(day), Modifier.weight(1f)) { pickDay = true }
                    FieldButton(Icons.Filled.Schedule, time.format(HourFmt), Modifier.weight(1f)) { pickTime = true }
                }
                if (withDuration) {
                    Text("Duração", color = Fg2, style = MaterialTheme.typography.bodySmall)
                    Pills(listOf("15" to "15 min", "30" to "30 min", "60" to "1 h", "90" to "1 h 30", "120" to "2 h", "240" to "4 h"), minutes) { minutes = it }
                } else {
                    Pills(listOf("lembrete" to "Lembrete", "alarme" to "Alarme"), kind, if (kind == "alarme") Amber else Violet) { kind = it }
                    Text(
                        if (kind == "alarme") "Toca no aparelho até você dizer \"Ei Byte\"." else "O Byte fala o lembrete na hora.",
                        color = Fg3, style = MaterialTheme.typography.bodySmall,
                    )
                }
            }
        },
        confirmButton = { TextButton({ onSave(text.trim(), at, minutes.toInt(), kind == "alarme"); onClose() }, enabled = text.isNotBlank()) { Text("Salvar") } },
        dismissButton = { TextButton(onClose) { Text("Cancelar", color = Fg2) } },
    )
    if (pickDay) PickDate(day, { pickDay = false }) { day = it }
    if (pickTime) PickTime(time, { pickTime = false }) { time = it }
}
