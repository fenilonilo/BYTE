package dev.bytehome.app.widget

import android.content.Context
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.glance.GlanceId
import androidx.glance.GlanceModifier
import androidx.glance.action.ActionParameters
import androidx.glance.action.actionParametersOf
import androidx.glance.action.actionStartActivity
import androidx.glance.action.clickable
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.GlanceAppWidgetReceiver
import androidx.glance.appwidget.action.ActionCallback
import androidx.glance.appwidget.action.actionRunCallback
import androidx.glance.appwidget.provideContent
import androidx.glance.appwidget.updateAll
import androidx.glance.background
import androidx.glance.ColorFilter
import androidx.glance.Image
import androidx.glance.ImageProvider
import androidx.glance.layout.RowScope
import androidx.glance.layout.size
import dev.bytehome.app.R
import androidx.glance.layout.Alignment
import androidx.glance.layout.Column
import androidx.glance.layout.Row
import androidx.glance.layout.Spacer
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.fillMaxWidth
import androidx.glance.layout.height
import androidx.glance.layout.padding
import androidx.glance.layout.width
import androidx.glance.text.FontWeight
import androidx.glance.text.Text
import androidx.glance.text.TextStyle
import androidx.glance.unit.ColorProvider
import dev.bytehome.app.ApiError
import dev.bytehome.app.HomeState
import dev.bytehome.app.MainActivity
import dev.bytehome.app.Weather
import dev.bytehome.app.api
import dev.bytehome.app.conditionLabel
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlin.math.roundToInt

private val Cyan = Color(0xFF00DDF9)
private val Ink = Color(0xFF001519)
private val Fg = Color(0xFFD0EAF3)
private val Fg2 = Color(0xFF93AEBD)
private val Violet = Color(0xFFB98CFF)

private val Name = ActionParameters.Key<String>("name")
private val On = ActionParameters.Key<Boolean>("on")
private val Skip = ActionParameters.Key<String>("skip")

private data class Snapshot(val state: HomeState?, val weather: Weather?, val signedIn: Boolean, val error: String?)

/** Home-screen controls: weather, lamps, air conditioner, music. Refreshed every 30 min and after each tap. */
class ByteWidget : GlanceAppWidget() {
    override suspend fun provideGlance(context: Context, id: GlanceId) {
        val snap = load(context)
        provideContent { Content(snap) }
    }

    private suspend fun load(context: Context): Snapshot {
        val api = context.api
        if (!api.signedIn.value) return Snapshot(null, null, false, null)
        return try {
            coroutineScope {
                val state = async { withTimeoutOrNull(15_000) { api.state() } }
                val weather = async { withTimeoutOrNull(15_000) { runCatching { api.weather() }.getOrNull() } }
                Snapshot(state.await(), weather.await(), true, null)
            }
        } catch (e: ApiError) {
            Snapshot(null, null, api.signedIn.value, e.message)
        }
    }

    companion object {
        suspend fun refresh(context: Context) = ByteWidget().updateAll(context)
    }
}

@Composable
private fun Content(s: Snapshot) {
    Column(GlanceModifier.fillMaxSize().background(ImageProvider(R.drawable.widget_bg)).padding(14.dp)) {
        Row(GlanceModifier.fillMaxWidth().clickable(actionStartActivity<MainActivity>()), verticalAlignment = Alignment.CenterVertically) {
            Image(ImageProvider(R.drawable.ic_launcher_foreground), "Byte", GlanceModifier.size(30.dp))
            Text("Byte", style = TextStyle(color = ColorProvider(Fg), fontWeight = FontWeight.Bold, fontSize = 15.sp))
            Spacer(GlanceModifier.defaultWeight())
            s.weather?.homeNow?.let {
                Text("${it.temperature.roundToInt()}°", style = TextStyle(color = ColorProvider(Fg), fontWeight = FontWeight.Bold, fontSize = 15.sp))
                Text("  ${conditionLabel(it.condition)}", style = TextStyle(color = ColorProvider(Fg2), fontSize = 12.sp), maxLines = 1)
            }
            Spacer(GlanceModifier.width(8.dp))
            Icon(R.drawable.ic_w_refresh, Fg2, 20, actionRunCallback<Refresh>())
        }
        Spacer(GlanceModifier.height(10.dp))
        val state = s.state
        when {
            !s.signedIn -> Note("Abra o app para entrar.")
            state == null -> Note(s.error ?: "Sem resposta. A VPN está ligada?")
            else -> {
                Row(GlanceModifier.fillMaxWidth()) {
                    val lights = state.lights.orEmpty().filter { it.available }.take(2)
                    val acs = state.climates.orEmpty().filter { it.available }.take(1)
                    lights.forEachIndexed { i, l ->
                        if (i > 0) Spacer(GlanceModifier.width(8.dp))
                        Tile(R.drawable.ic_w_bulb, l.name, if (l.power) "Acesa · ${l.brightness}%" else "Apagada", l.power,
                            actionRunCallback<ToggleLight>(actionParametersOf(Name to l.name, On to !l.power)))
                    }
                    acs.forEach { c ->
                        if (lights.isNotEmpty()) Spacer(GlanceModifier.width(8.dp))
                        Tile(R.drawable.ic_w_ac, c.name, if (c.power) "${c.target.roundToInt()}° ligado" else "Desligado", c.power,
                            actionRunCallback<ToggleClimate>(actionParametersOf(Name to c.name, On to !c.power)))
                    }
                }
                state.music?.let { m ->
                    Spacer(GlanceModifier.height(8.dp))
                    Row(
                        GlanceModifier.fillMaxWidth().background(ImageProvider(R.drawable.widget_tile_music)).padding(horizontal = 12.dp, vertical = 8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Image(ImageProvider(R.drawable.ic_w_music), null, GlanceModifier.size(20.dp), colorFilter = ColorFilter.tint(ColorProvider(Violet)))
                        Spacer(GlanceModifier.width(10.dp))
                        Column(GlanceModifier.defaultWeight()) {
                            Text(m.item?.name ?: "Nada tocando", maxLines = 1, style = TextStyle(color = ColorProvider(Fg), fontSize = 13.sp, fontWeight = FontWeight.Medium))
                            m.item?.artist?.takeIf { it.isNotBlank() }?.let { Text(it, maxLines = 1, style = TextStyle(color = ColorProvider(Fg2), fontSize = 11.sp)) }
                        }
                        Icon(R.drawable.ic_w_prev, Fg, 22, actionRunCallback<SkipMusic>(actionParametersOf(Skip to "previous")))
                        Spacer(GlanceModifier.width(12.dp))
                        Icon(if (m.playing) R.drawable.ic_w_pause else R.drawable.ic_w_play, Violet, 28, actionRunCallback<ToggleMusic>(actionParametersOf(On to !m.playing)))
                        Spacer(GlanceModifier.width(12.dp))
                        Icon(R.drawable.ic_w_next, Fg, 22, actionRunCallback<SkipMusic>(actionParametersOf(Skip to "next")))
                    }
                }
            }
        }
    }
}

@Composable
private fun Note(text: String) = Text(text, style = TextStyle(color = ColorProvider(Fg2), fontSize = 13.sp))

@Composable
private fun Icon(res: Int, tint: Color, size: Int, action: androidx.glance.action.Action) =
    Image(ImageProvider(res), null, GlanceModifier.size(size.dp).clickable(action), colorFilter = ColorFilter.tint(ColorProvider(tint)))

@Composable
private fun RowScope.Tile(icon: Int, name: String, status: String, on: Boolean, action: androidx.glance.action.Action) {
    Column(
        GlanceModifier.defaultWeight().background(ImageProvider(if (on) R.drawable.widget_tile_on else R.drawable.widget_tile)).padding(12.dp).clickable(action),
    ) {
        Image(ImageProvider(icon), null, GlanceModifier.size(22.dp), colorFilter = ColorFilter.tint(ColorProvider(if (on) Ink else Cyan)))
        Spacer(GlanceModifier.height(8.dp))
        Text(name, maxLines = 1, style = TextStyle(color = ColorProvider(if (on) Ink else Fg), fontSize = 13.sp, fontWeight = FontWeight.Bold))
        Text(status, maxLines = 1, style = TextStyle(color = ColorProvider(if (on) Ink else Fg2), fontSize = 11.sp))
    }
}

private suspend fun after(context: Context, block: suspend () -> Unit) {
    runCatching { block() }
    ByteWidget.refresh(context)
}

class Refresh : ActionCallback {
    override suspend fun onAction(context: Context, glanceId: GlanceId, parameters: ActionParameters) =
        ByteWidget.refresh(context)
}

class ToggleLight : ActionCallback {
    override suspend fun onAction(context: Context, glanceId: GlanceId, parameters: ActionParameters) = after(context) {
        context.api.light(parameters[Name]!!, buildJsonObject { put("power", parameters[On] == true) })
    }
}

class ToggleClimate : ActionCallback {
    override suspend fun onAction(context: Context, glanceId: GlanceId, parameters: ActionParameters) = after(context) {
        context.api.climate(parameters[Name]!!, buildJsonObject { put("power", parameters[On] == true) })
    }
}

class ToggleMusic : ActionCallback {
    override suspend fun onAction(context: Context, glanceId: GlanceId, parameters: ActionParameters) = after(context) {
        if (parameters[On] == true) context.api.play(null)
        else context.api.control(buildJsonObject { put("paused", true) })
    }
}

class SkipMusic : ActionCallback {
    override suspend fun onAction(context: Context, glanceId: GlanceId, parameters: ActionParameters) = after(context) {
        context.api.control(buildJsonObject { put("skip", parameters[Skip] ?: "next") })
    }
}

class ByteWidgetReceiver : GlanceAppWidgetReceiver() {
    override val glanceAppWidget: GlanceAppWidget = ByteWidget()
}
