package dev.bytehome.app.ui

import androidx.compose.foundation.Canvas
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
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.QueueMusic
import androidx.compose.material.icons.filled.AcUnit
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Album
import androidx.compose.material.icons.filled.BrightnessHigh
import androidx.compose.material.icons.filled.BrightnessLow
import androidx.compose.material.icons.filled.Lightbulb
import androidx.compose.material.icons.filled.MusicNote
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.PowerSettingsNew
import androidx.compose.material.icons.filled.Remove
import androidx.compose.material.icons.filled.Repeat
import androidx.compose.material.icons.filled.RepeatOne
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Shuffle
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material.icons.filled.SkipPrevious
import androidx.compose.material.icons.filled.Speaker
import androidx.compose.material.icons.automirrored.filled.VolumeDown
import androidx.compose.material.icons.automirrored.filled.VolumeUp
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextField
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import dev.bytehome.app.Climate
import dev.bytehome.app.Light
import dev.bytehome.app.Music
import dev.bytehome.app.MusicItem
import dev.bytehome.app.Speaker
import kotlinx.serialization.json.JsonObjectBuilder
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlin.math.cos
import kotlin.math.roundToInt
import kotlin.math.sin

private val WarmWhite = Color(0xFFFFC98A)
private val ColdWhite = Color(0xFFD8ECFF)

/** The colour a lamp is giving off, for its glow in the UI. */
fun lampColor(l: Light): Color = when {
    l.mode == "colour" -> Color.hsv(l.color.hue.coerceIn(0, 360).toFloat(), (l.color.saturation / 100f).coerceIn(0.3f, 1f), 1f)
    else -> lerp(WarmWhite, ColdWhite, l.colorTemperature / 100f)
}

fun modeLabel(mode: String) = Modes.firstOrNull { it.first == mode }?.second ?: mode

private val Modes = listOf("cool" to "Frio", "dry" to "Seco", "fan" to "Ventilar", "auto" to "Auto")
private val Fans = listOf("auto" to "Auto", "low" to "Baixa", "mid" to "Média", "high" to "Alta", "nature" to "Natural")

@Composable
fun HouseTab() {
    var part by rememberSaveable { mutableStateOf("room") }
    Segmented(listOf("room" to "Ambiente", "music" to "Música", "cams" to "Câmeras"), part) { part = it }
    if (part == "cams") CamerasPart()
    else if (part == "room") Loaded(load = { state() }) { s ->
        Section("Luzes")
        s.lights?.forEach { LightCard(it) } ?: Panel { Text("Luzes sem resposta.", color = Danger) }
        Section("Ar-condicionado")
        s.climates?.forEach { ClimateCard(it) } ?: Panel { Text("Ar sem resposta.", color = Danger) }
        Section("Voz do Byte no servidor")
        Loaded(load = { speaker() }) { ServerSpeakerCard(it) }
    } else MusicPart()
}

@Composable
private fun ServerSpeakerCard(s: Speaker) {
    val ui = LocalUi.current
    Panel {
        if (!s.linked || s.volume == null) {
            return@Panel Text("O cliente de voz do servidor está desligado.", color = Fg3)
        }
        var vol by remember(s) { mutableFloatStateOf(s.volume.toFloat()) }
        LabeledSlider(Icons.AutoMirrored.Filled.VolumeDown, Icons.AutoMirrored.Filled.VolumeUp, "Volume ${vol.roundToInt()}%", vol, 0f..100f, { vol = it }) {
            ui.run("speaker") { setSpeaker(vol.roundToInt()) }
        }
    }
}

@Composable
private fun Segmented(options: List<Pair<String, String>>, selected: String, onPick: (String) -> Unit) {
    Row(Modifier.fillMaxWidth().clip(PillShape).background(Bg2).border(1.dp, Line, PillShape).padding(4.dp)) {
        options.forEach { (value, label) ->
            val on = value == selected
            Box(
                Modifier.weight(1f).clip(PillShape).background(if (on) Cyan else Color.Transparent).clickable { onPick(value) }.padding(vertical = 10.dp),
                Alignment.Center,
            ) { Text(label, color = if (on) CyanInk else Fg2, style = MaterialTheme.typography.labelLarge) }
        }
    }
}

@Composable
private fun PowerRow(icon: androidx.compose.ui.graphics.vector.ImageVector, tint: Color, name: String, status: String, on: Boolean, busy: Boolean, onToggle: (Boolean) -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Badge(icon, tint, size = 48, filled = on)
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Text(name.replaceFirstChar { it.uppercase() }, color = Fg, style = MaterialTheme.typography.titleMedium)
            Text(status, color = if (on) tint else Fg3, style = MaterialTheme.typography.bodySmall)
        }
        if (busy) { Spinner(16, tint); Spacer(Modifier.width(10.dp)) }
        Switch(on, onToggle, colors = switchColors)
    }
}

@Composable
private fun LightCard(light: Light) {
    val ui = LocalUi.current
    val key = "light:${light.name}"
    fun patch(build: JsonObjectBuilder.() -> Unit) = ui.run(key) { light(light.name, buildJsonObject(build)) }
    val glow = lampColor(light)
    Panel(glow = if (light.power) glow else null) {
        if (!light.available) return@Panel PowerRow(Icons.Filled.Lightbulb, Fg3, light.name, "Indisponível agora", false, false) {}
        PowerRow(
            Icons.Filled.Lightbulb, glow, light.name,
            if (!light.power) "Apagada" else if (light.timerSeconds > 0) "Acesa · desliga em ${(light.timerSeconds + 59) / 60} min" else "Acesa · ${light.brightness}%",
            light.power, key in ui.busy,
        ) { on -> patch { put("power", on) } }
        if (!light.power) return@Panel
        Spacer(Modifier.height(12.dp))
        var bright by remember(light) { mutableFloatStateOf(light.brightness.toFloat()) }
        LabeledSlider(Icons.Filled.BrightnessLow, Icons.Filled.BrightnessHigh, "Brilho ${bright.roundToInt()}%", bright, 1f..100f, { bright = it }) {
            patch { put("brightness", bright.roundToInt()) }
        }
        var warm by remember(light) { mutableFloatStateOf(light.colorTemperature.toFloat()) }
        Text("Tom de branco", color = Fg2, style = MaterialTheme.typography.bodySmall)
        ThinSlider(warm, { warm = it }, 0f..100f, { patch { put("color_temperature", warm.roundToInt()) } },
            Modifier.padding(vertical = 2.dp), track = Brush.horizontalGradient(listOf(WarmWhite, ColdWhite)))
        Spacer(Modifier.height(8.dp))
        Text("Cor", color = Fg2, style = MaterialTheme.typography.bodySmall)
        Spacer(Modifier.height(8.dp))
        Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            listOf(0, 25, 50, 120, 190, 230, 280, 320).forEach { hue ->
                val c = Color.hsv(hue.toFloat(), 0.85f, 1f)
                val on = light.mode == "colour" && kotlin.math.abs(light.color.hue - hue) < 8
                Box(
                    Modifier.size(36.dp).clip(CircleShape).background(c)
                        .border(if (on) 3.dp else 0.dp, if (on) Fg else Color.Transparent, CircleShape)
                        .clickable { patch { put("hue", hue); put("saturation", 100) } },
                )
            }
        }
        Spacer(Modifier.height(14.dp))
        Text("Desligar em", color = Fg2, style = MaterialTheme.typography.bodySmall)
        Spacer(Modifier.height(8.dp))
        Pills(listOf("0" to "Nunca", "15" to "15 min", "30" to "30 min", "60" to "1 h", "120" to "2 h"), if (light.timerSeconds > 0) null else "0") { m ->
            patch { put("timer_minutes", m.toInt()) }
        }
    }
}

@Composable
private fun LabeledSlider(
    low: androidx.compose.ui.graphics.vector.ImageVector, high: androidx.compose.ui.graphics.vector.ImageVector,
    label: String, value: Float, range: ClosedFloatingPointRange<Float>, onChange: (Float) -> Unit, accent: Color = Cyan, onDone: () -> Unit,
) {
    Text(label, color = Fg2, style = MaterialTheme.typography.bodySmall)
    Row(verticalAlignment = Alignment.CenterVertically) {
        Icon(low, null, tint = Fg3, modifier = Modifier.size(20.dp))
        ThinSlider(value, onChange, range, onDone, Modifier.weight(1f).padding(horizontal = 10.dp), accent)
        Icon(high, null, tint = Fg2, modifier = Modifier.size(20.dp))
    }
}

@Composable
private fun ClimateCard(ac: Climate) {
    val ui = LocalUi.current
    val key = "climate:${ac.name}"
    fun patch(build: JsonObjectBuilder.() -> Unit) = ui.run(key) { climate(ac.name, buildJsonObject(build)) }
    Panel(glow = if (ac.power) Cyan else null) {
        if (!ac.available) return@Panel PowerRow(Icons.Filled.AcUnit, Fg3, ac.name, "Indisponível agora", false, false) {}
        PowerRow(
            Icons.Filled.AcUnit, Cyan, ac.name,
            if (ac.power) "${modeLabel(ac.mode)} · ambiente ${ac.current.roundToInt()}°" else "Desligado · ambiente ${ac.current.roundToInt()}°",
            ac.power, key in ui.busy,
        ) { on -> patch { put("power", on) } }
        if (ac.hasError) Text("O aparelho reportou erro.", color = Danger, modifier = Modifier.padding(top = 8.dp))
        if (!ac.power) return@Panel
        val t = ac.target.roundToInt()
        Row(Modifier.fillMaxWidth().padding(vertical = 12.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceEvenly) {
            RoundButton(Icons.Filled.Remove, "Menos", size = 52) { if (t > 18) patch { put("target_temperature", t - 1) } }
            Dial(t, ac.current)
            RoundButton(Icons.Filled.Add, "Mais", size = 52) { if (t < 30) patch { put("target_temperature", t + 1) } }
        }
        Text("Modo", color = Fg2, style = MaterialTheme.typography.bodySmall)
        Spacer(Modifier.height(8.dp))
        Pills(Modes, ac.mode) { m -> patch { put("mode", m) } }
        Spacer(Modifier.height(14.dp))
        Text("Ventilação", color = Fg2, style = MaterialTheme.typography.bodySmall)
        Spacer(Modifier.height(8.dp))
        Pills(Fans, ac.fan) { f -> patch { put("fan_speed", f) } }
        Spacer(Modifier.height(8.dp))
        SwitchRow("Oscilar", ac.swing) { on -> patch { put("swing", on) } }
        SwitchRow("Modo econômico", ac.powerSave) { on -> patch { put("power_save", on) } }
    }
}

@Composable
private fun SwitchRow(label: String, on: Boolean, onToggle: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth().padding(top = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(label, color = Fg, modifier = Modifier.weight(1f))
        Switch(on, onToggle, colors = switchColors)
    }
}

/** A thermostat ring: the arc fills from 18° to 30°. */
@Composable
private fun Dial(target: Int, current: Double) {
    Box(Modifier.size(170.dp), Alignment.Center) {
        Canvas(Modifier.size(170.dp)) {
            val stroke = 12.dp.toPx()
            val inset = stroke / 2
            val arc = Size(size.width - stroke, size.height - stroke)
            drawArc(Bg3, 135f, 270f, false, Offset(inset, inset), arc, style = Stroke(stroke, cap = StrokeCap.Round))
            val sweep = 270f * ((target - 18) / 12f).coerceIn(0.02f, 1f)
            drawArc(Brush.sweepGradient(listOf(Cyan, Violet, Cyan)), 135f, sweep, false, Offset(inset, inset), arc, style = Stroke(stroke, cap = StrokeCap.Round))
            val a = Math.toRadians((135f + sweep).toDouble())
            val r = arc.width / 2
            drawCircle(Fg, stroke * 0.6f, Offset(center.x + r * cos(a).toFloat(), center.y + r * sin(a).toFloat()))
        }
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Text("$target°", style = MaterialTheme.typography.displayMedium, color = Fg)
            Text("agora ${current.roundToInt()}°", color = Fg3, style = MaterialTheme.typography.bodySmall)
        }
    }
}

// ---------- Música ----------

@Composable
private fun MusicPart() {
    val ui = LocalUi.current
    Loaded(load = { state() }) { s -> s.music?.let { NowPlaying(it) } ?: Panel { Text("Spotify sem resposta.", color = Danger) } }
    Loaded(load = { musicDevices() }) { d ->
        if (d.devices.isNotEmpty()) {
            Section("Tocar em")
            Pills(d.devices.map { it.name to it.name }, d.devices.firstOrNull { it.active }?.name, Violet) { n -> ui.run("music") { musicDevice(n) } }
        }
    }
    Section("Buscar")
    var query by rememberSaveable { mutableStateOf("") }
    var kind by rememberSaveable { mutableStateOf("track") }
    var searched by rememberSaveable { mutableStateOf("") }
    TextField(
        query, { query = it.take(200) }, Modifier.fillMaxWidth(), singleLine = true,
        placeholder = { Text("Música, álbum, artista…") },
        leadingIcon = { Icon(Icons.Filled.Search, null, tint = Fg3) },
        shape = PillShape,
        colors = TextFieldDefaults.colors(
            focusedContainerColor = Bg2, unfocusedContainerColor = Bg2,
            focusedIndicatorColor = Color.Transparent, unfocusedIndicatorColor = Color.Transparent,
        ),
        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
        keyboardActions = KeyboardActions(onSearch = { searched = query.trim() }),
    )
    Pills(listOf("track" to "Músicas", "album" to "Álbuns", "playlist" to "Playlists", "artist" to "Artistas"), kind, Violet) {
        kind = it
        searched = query.trim()
    }
    if (searched.isNotEmpty()) Loaded(key = searched to kind, load = { search(searched, kind) }) { r ->
        Panel(padding = 12.dp) {
            if (r.items.isEmpty()) Empty(Icons.Filled.Search, "Nada encontrado.")
            r.items.forEach { ItemRow(it) }
        }
    }
    Section("Suas playlists")
    Loaded(load = { playlists() }) { p ->
        Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            p.items.forEachIndexed { i, item -> Cover(item, Series[i % Series.size]) }
        }
    }
}

private fun kindIcon(kind: String) = when (kind) {
    "album" -> Icons.Filled.Album
    "playlist" -> Icons.AutoMirrored.Filled.QueueMusic
    "artist" -> Icons.Filled.Person
    else -> Icons.Filled.MusicNote
}

@Composable
private fun ItemRow(item: MusicItem) {
    val ui = LocalUi.current
    ListRow(kindIcon(item.kind), Violet, item.name, item.artist, onClick = { ui.run("music") { play(item.uri) } }) {
        Icon(Icons.Filled.PlayArrow, "Tocar", tint = Fg3)
    }
}

@Composable
private fun Cover(item: MusicItem, tint: Color) {
    val ui = LocalUi.current
    Column(Modifier.width(140.dp).clip(RoundedCornerShape(20.dp)).clickable { ui.run("music") { play(item.uri) } }) {
        Box(
            Modifier.size(140.dp).clip(RoundedCornerShape(20.dp))
                .background(Brush.linearGradient(listOf(tint, tint.copy(alpha = 0.25f), Bg3))),
            Alignment.BottomStart,
        ) {
            Icon(Icons.AutoMirrored.Filled.QueueMusic, null, tint = Fg.copy(alpha = 0.85f), modifier = Modifier.padding(14.dp).size(30.dp))
        }
        Text(item.name, color = Fg, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 8.dp, start = 4.dp))
    }
}

private fun mmss(ms: Long) = "%d:%02d".format(ms / 60000, ms / 1000 % 60)

@Composable
private fun NowPlaying(m: Music) {
    val ui = LocalUi.current
    fun control(build: JsonObjectBuilder.() -> Unit) = ui.run("music") { control(buildJsonObject(build)) }
    Panel(glow = Violet) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(
                Modifier.size(84.dp).clip(RoundedCornerShape(20.dp)).background(Brush.linearGradient(listOf(Violet, Cyan.copy(alpha = 0.6f)))),
                Alignment.Center,
            ) { Icon(kindIcon(m.item?.kind ?: "track"), null, tint = Fg, modifier = Modifier.size(38.dp)) }
            Spacer(Modifier.width(16.dp))
            Column(Modifier.weight(1f)) {
                Text(m.item?.name ?: "Nada tocando", color = Fg, style = MaterialTheme.typography.titleLarge, maxLines = 2, overflow = TextOverflow.Ellipsis)
                m.item?.artist?.takeIf { it.isNotBlank() }?.let { Text(it, color = Fg2, maxLines = 1, overflow = TextOverflow.Ellipsis) }
                if (m.device.isNotBlank()) Row(Modifier.padding(top = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Filled.Speaker, null, tint = Violet, modifier = Modifier.size(14.dp))
                    Spacer(Modifier.width(4.dp))
                    Text(m.device, color = Violet, style = MaterialTheme.typography.labelMedium)
                }
            }
        }
        if (m.durationMs > 0) {
            Spacer(Modifier.height(16.dp))
            LinearProgressIndicator(
                progress = { (m.progressMs.toFloat() / m.durationMs).coerceIn(0f, 1f) },
                modifier = Modifier.fillMaxWidth().height(4.dp).clip(PillShape), color = Violet, trackColor = Bg3, drawStopIndicator = {},
            )
            Row(Modifier.fillMaxWidth().padding(top = 4.dp)) {
                Text(mmss(m.progressMs), color = Fg3, style = MaterialTheme.typography.labelSmall, modifier = Modifier.weight(1f))
                Text(mmss(m.durationMs), color = Fg3, style = MaterialTheme.typography.labelSmall)
            }
        }
        Row(Modifier.fillMaxWidth().padding(vertical = 10.dp), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
            RoundButton(Icons.Filled.Shuffle, "Aleatório", if (m.shuffle) Violet else Fg3) { control { put("shuffle", !m.shuffle) } }
            RoundButton(Icons.Filled.SkipPrevious, "Anterior", Fg, size = 52) { control { put("skip", "previous") } }
            Box(contentAlignment = Alignment.Center) {
                RoundButton(if (m.playing) Icons.Filled.Pause else Icons.Filled.PlayArrow, "Tocar/pausar", Violet, filled = true, size = 68) {
                    if (m.playing) control { put("paused", true) } else ui.run("music") { play(null) }
                }
                if ("music" in ui.busy) Spinner(72, Fg)
            }
            RoundButton(Icons.Filled.SkipNext, "Próxima", Fg, size = 52) { control { put("skip", "next") } }
            val next = mapOf("off" to "context", "context" to "track", "track" to "off")
            RoundButton(if (m.repeat == "track") Icons.Filled.RepeatOne else Icons.Filled.Repeat, "Repetir", if (m.repeat == "off") Fg3 else Violet) {
                control { put("repeat", next[m.repeat] ?: "off") }
            }
        }
        var vol by remember(m) { mutableFloatStateOf(m.volume.toFloat()) }
        LabeledSlider(Icons.AutoMirrored.Filled.VolumeDown, Icons.AutoMirrored.Filled.VolumeUp, "Volume ${vol.roundToInt()}", vol, 0f..100f, { vol = it }, Violet) {
            control { put("volume", vol.roundToInt()) }
        }
        PowerHint(m)
    }
}

@Composable
private fun PowerHint(m: Music) {
    if (m.item == null && !m.playing) Row(Modifier.padding(top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Icon(Icons.Filled.PowerSettingsNew, null, tint = Fg3, modifier = Modifier.size(14.dp))
        Spacer(Modifier.width(6.dp))
        Text("Escolha uma playlist abaixo para começar.", color = Fg3, style = MaterialTheme.typography.bodySmall)
    }
}
