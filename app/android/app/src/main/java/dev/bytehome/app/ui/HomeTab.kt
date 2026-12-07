package dev.bytehome.app.ui

import androidx.compose.foundation.background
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
import androidx.compose.material.icons.filled.AcUnit
import androidx.compose.material.icons.filled.Alarm
import androidx.compose.material.icons.filled.Description
import androidx.compose.material.icons.filled.EventAvailable
import androidx.compose.material.icons.filled.Lightbulb
import androidx.compose.material.icons.filled.MusicNote
import androidx.compose.material.icons.filled.NotificationsActive
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material.icons.filled.WaterDrop
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import dev.bytehome.app.HomeState
import dev.bytehome.app.conditionLabel
import dev.bytehome.app.money
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.time.LocalDate
import java.time.YearMonth
import kotlin.math.roundToInt

@Composable
fun HomeTab(go: (Tab) -> Unit, onSystem: () -> Unit, onDocs: () -> Unit) {
    WeatherHero()
    SystemNotice(onSystem)
    Section("Controles rápidos", "Casa") { go(Tab.House) }
    Loaded(load = { state() }) { QuickControls(it, onMore = { go(Tab.House) }) }
    Section("Hoje", "Agenda") { go(Tab.Agenda) }
    TodayTimeline(fallback = { TodayCard() })
    HealthCard()
    Panel(padding = 14.dp, onClick = onDocs) {
        ListRow(Icons.Filled.Description, Cyan, "Documentos", "Relatórios escritos pelo Byte") {
            Text("Abrir", color = Cyan, style = MaterialTheme.typography.labelLarge)
        }
    }
    Section("Este mês", "Gastos") { go(Tab.Money) }
    MonthCard()
}

@Composable
private fun WeatherHero() = Loaded(load = { weather() }) { w ->
    val f = w.forecast ?: return@Loaded Panel { Empty(Icons.Filled.WaterDrop, "Clima indisponível agora.") }
    val now = f.current
    val tint = weatherTint(now.condition, now.isDay)
    Panel(glow = tint) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(f.place.label.uppercase(), style = MaterialTheme.typography.labelSmall, color = Fg2)
                Text("${now.temperature.roundToInt()}°", style = MaterialTheme.typography.displayLarge, color = Fg)
                Text(conditionLabel(now.condition), style = MaterialTheme.typography.titleMedium, color = Fg)
                val today = f.days.firstOrNull()
                Text(
                    listOfNotNull(
                        today?.let { "Máx ${it.high.roundToInt()}° · Mín ${it.low.roundToInt()}°" },
                        "Sensação ${now.feelsLike.roundToInt()}°",
                    ).joinToString(" · "),
                    color = Fg2, style = MaterialTheme.typography.bodySmall,
                )
            }
            Icon(weatherIcon(now.condition, now.isDay), null, tint = tint, modifier = Modifier.size(84.dp))
        }
        Spacer(Modifier.height(18.dp))
        Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            f.hours.take(12).forEach { h ->
                Column(
                    Modifier.clip(RoundedCornerShape(16.dp)).background(Bg.copy(alpha = 0.35f)).padding(horizontal = 12.dp, vertical = 10.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Text(h.time.substringAfter('T').take(5), color = Fg3, style = MaterialTheme.typography.labelMedium)
                    Spacer(Modifier.height(6.dp))
                    Icon(weatherIcon(h.condition, h.isDay), null, tint = weatherTint(h.condition, h.isDay), modifier = Modifier.size(20.dp))
                    Spacer(Modifier.height(6.dp))
                    Text("${h.temperature.roundToInt()}°", color = Fg, style = MaterialTheme.typography.titleSmall)
                    if (h.rainChance >= 20) Text("${h.rainChance}%", color = Cyan, style = MaterialTheme.typography.labelMedium)
                }
            }
        }
        if (f.days.size > 1) {
            Spacer(Modifier.height(14.dp))
            f.days.drop(1).take(3).forEach { d ->
                Row(Modifier.fillMaxWidth().padding(vertical = 5.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(dayLabel(LocalDate.parse(d.day)), color = Fg, modifier = Modifier.weight(1f))
                    if (d.rainChance > 0) Text("${d.rainChance}%  ", color = Cyan, style = MaterialTheme.typography.bodySmall)
                    Icon(weatherIcon(d.condition), null, tint = weatherTint(d.condition), modifier = Modifier.size(18.dp))
                    Text("${d.low.roundToInt()}°", color = Fg3, modifier = Modifier.width(44.dp), textAlign = androidx.compose.ui.text.style.TextAlign.End)
                    Text("${d.high.roundToInt()}°", color = Fg, modifier = Modifier.width(40.dp), textAlign = androidx.compose.ui.text.style.TextAlign.End)
                }
            }
        }
    }
}

/** A square device tile: tap toggles it, long press opens the full controls. */
@Composable
fun Tile(
    icon: ImageVector, name: String, status: String, on: Boolean, tint: Color,
    modifier: Modifier = Modifier, busy: Boolean = false, available: Boolean = true,
    onClick: () -> Unit, onLongClick: (() -> Unit)? = null,
) {
    Panel(modifier, glow = if (on) tint else null, padding = 16.dp, onClick = if (available) onClick else null, onLongClick = onLongClick) {
        Row(verticalAlignment = Alignment.Top) {
            Badge(icon, if (available) tint else Fg3, size = 44, filled = on)
            Spacer(Modifier.weight(1f))
            if (busy) Spinner(16, tint)
        }
        Spacer(Modifier.height(16.dp))
        Text(name.replaceFirstChar { it.uppercase() }, color = Fg, style = MaterialTheme.typography.titleMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
        Text(status, color = if (on) tint else Fg3, style = MaterialTheme.typography.bodySmall, maxLines = 1)
    }
}

@Composable
private fun QuickControls(s: HomeState, onMore: () -> Unit) {
    val ui = LocalUi.current
    val tiles = buildList<@Composable (Modifier) -> Unit> {
        s.lights.orEmpty().forEach { l ->
            add { m ->
                Tile(
                    Icons.Filled.Lightbulb, l.name,
                    if (!l.available) "Indisponível" else if (l.power) "Acesa · ${l.brightness}%" else "Apagada",
                    l.power && l.available, lampColor(l), m, busy = "light:${l.name}" in ui.busy, available = l.available,
                    onClick = { ui.run("light:${l.name}") { light(l.name, buildJsonObject { put("power", !l.power) }) } },
                    onLongClick = onMore,
                )
            }
        }
        s.climates.orEmpty().forEach { c ->
            add { m ->
                Tile(
                    Icons.Filled.AcUnit, c.name,
                    if (!c.available) "Indisponível" else if (c.power) "${c.target.roundToInt()}° · ${modeLabel(c.mode)}" else "Desligado · ${c.current.roundToInt()}° agora",
                    c.power && c.available, Cyan, m, busy = "climate:${c.name}" in ui.busy, available = c.available,
                    onClick = { ui.run("climate:${c.name}") { climate(c.name, buildJsonObject { put("power", !c.power) }) } },
                    onLongClick = onMore,
                )
            }
        }
    }
    tiles.chunked(2).forEach { row ->
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            row.forEach { it(Modifier.weight(1f)) }
            if (row.size == 1) Spacer(Modifier.weight(1f))
        }
    }
    if (s.errors.isNotEmpty()) Text("Sem resposta: ${s.errors.joinToString()}", color = Danger, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(start = 4.dp))
    s.music?.let { m ->
        Panel(glow = if (m.playing) Violet else null, padding = 14.dp, onClick = onMore) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Badge(Icons.Filled.MusicNote, Violet, size = 48, filled = m.playing)
                Spacer(Modifier.width(14.dp))
                Column(Modifier.weight(1f)) {
                    Text(m.item?.name ?: "Nada tocando", color = Fg, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.titleMedium)
                    Text(listOf(m.item?.artist.orEmpty(), m.device).filter { it.isNotBlank() }.joinToString(" · ").ifEmpty { "Spotify" }, color = Fg2, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall)
                }
                if ("music" in ui.busy) Spinner(16, Violet)
                RoundButton(if (m.playing) Icons.Filled.Pause else Icons.Filled.PlayArrow, "Tocar/pausar", Violet, filled = true) {
                    ui.run("music") { if (m.playing) control(buildJsonObject { put("paused", true) }) else play(null) }
                }
                Spacer(Modifier.width(8.dp))
                RoundButton(Icons.Filled.SkipNext, "Próxima", Violet) { ui.run("music") { control(buildJsonObject { put("skip", "next") }) } }
            }
        }
    }
}

@Composable
private fun TodayCard() = Panel {
    val today = LocalDate.now().toString()
    Loaded(key = today, load = { agenda(today) }) { e ->
        if (e.events.isEmpty()) Row(verticalAlignment = Alignment.CenterVertically) {
            Badge(Icons.Filled.EventAvailable, Mint)
            Spacer(Modifier.width(14.dp))
            Text("Nada marcado para hoje", color = Fg2)
        }
        e.events.take(4).forEachIndexed { i, ev ->
            Row(Modifier.padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(clock(ev.start), color = Cyan, style = MaterialTheme.typography.titleSmall, modifier = Modifier.width(52.dp))
                Box(Modifier.size(width = 3.dp, height = 28.dp).clip(CircleShape).background(Series[i % Series.size]))
                Spacer(Modifier.width(12.dp))
                Text(ev.title, color = Fg, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            }
        }
    }
    Loaded(load = { reminders() }) { r ->
        val next = r.reminders.sortedBy { it.at }.take(3)
        if (next.isNotEmpty()) {
            Box(Modifier.fillMaxWidth().padding(vertical = 10.dp).height(1.dp).background(Line))
            next.forEach { rem ->
                val alarm = rem.kind == "alarme"
                ListRow(if (alarm) Icons.Filled.Alarm else Icons.Filled.NotificationsActive, if (alarm) Amber else Violet, rem.text, whenLabel(rem.at))
            }
        }
    }
}

@Composable
private fun MonthCard() {
    val ym = YearMonth.now()
    Loaded(key = ym, load = { expenses(ym.year, ym.monthValue) }) { e ->
        Panel {
            Row(verticalAlignment = Alignment.Bottom) {
                Text(money(e.totalCents), style = MaterialTheme.typography.headlineMedium, color = Fg, modifier = Modifier.weight(1f))
                Text("${e.expenses.size} lançamentos", color = Fg3, style = MaterialTheme.typography.bodySmall)
            }
            val cats = categoryTotals(e.expenses)
            if (cats.isNotEmpty()) {
                Spacer(Modifier.height(12.dp))
                ShareBar(cats.map { it.second })
                Spacer(Modifier.height(10.dp))
                cats.take(3).forEachIndexed { i, (cat, cents) ->
                    Row(Modifier.padding(vertical = 3.dp), verticalAlignment = Alignment.CenterVertically) {
                        Box(Modifier.size(8.dp).clip(CircleShape).background(Series[i % Series.size]))
                        Spacer(Modifier.width(10.dp))
                        Text(cat, color = Fg2, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
                        Text(money(cents), color = Fg, style = MaterialTheme.typography.bodyMedium)
                    }
                }
            }
        }
    }
}
