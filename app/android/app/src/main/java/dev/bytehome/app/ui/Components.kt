package dev.bytehome.app.ui

import android.annotation.SuppressLint
import android.view.ViewGroup
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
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
import androidx.compose.material.icons.filled.Bedtime
import androidx.compose.material.icons.filled.Cloud
import androidx.compose.material.icons.filled.CloudOff
import androidx.compose.material.icons.filled.Dehaze
import androidx.compose.material.icons.filled.FilterDrama
import androidx.compose.material.icons.filled.Grain
import androidx.compose.material.icons.filled.Thunderstorm
import androidx.compose.material.icons.filled.Umbrella
import androidx.compose.material.icons.filled.WbSunny
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DatePicker
import androidx.compose.material3.DatePickerDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TimePicker
import androidx.compose.material3.TimePickerDefaults
import androidx.compose.material3.rememberDatePickerState
import androidx.compose.material3.rememberTimePickerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.MutableState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.unit.dp
import dev.bytehome.app.Action
import dev.bytehome.app.Api
import dev.bytehome.app.ApiError
import dev.bytehome.app.api
import dev.bytehome.app.widget.ByteWidget
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneOffset

private const val ATOM_HOST = "appassets.androidplatform.net"

/** Serves assets/atom to the atom page and refuses every other request: the face never touches the network. */
private object AtomClient : WebViewClient() {
    override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse {
        val path = request.url.path.orEmpty().removePrefix("/")
        if (request.url.host != ATOM_HOST || ".." in path) return refuse(403, "Forbidden")
        val mime = if (path.endsWith(".html")) "text/html" else "text/javascript"
        // The WebView asks for things that are not there (favicon.ico): a 404, never a crash.
        return runCatching { WebResourceResponse(mime, "utf-8", view.context.assets.open("atom/$path")) }
            .getOrElse { refuse(404, "Not Found") }
    }

    private fun refuse(code: Int, reason: String) = WebResourceResponse("text/plain", "utf-8", code, reason, emptyMap(), null)

    // Module scripts have run by now, so a state set before the page was ready is not lost.
    override fun onPageFinished(view: WebView, url: String) = view.evaluateJavascript("window.setAtomState?.('${view.tag}')", null)
}

/** Byte's face: the web panel's Fe-56 iron atom (three.js in a WebView). [state]: idle, listening, thinking or speaking. */
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun Atom(modifier: Modifier = Modifier, state: String = "idle") {
    Box(modifier) {
        AndroidView(
            factory = { ctx ->
                WebView(ctx).apply {
                    // AndroidView defaults to WRAP_CONTENT, which gives the page a 0 px tall viewport.
                    layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
                    setBackgroundColor(android.graphics.Color.TRANSPARENT)
                    settings.javaScriptEnabled = true
                    settings.allowFileAccess = false
                    settings.allowContentAccess = false
                    webViewClient = AtomClient
                    tag = state
                    loadUrl("https://$ATOM_HOST/index.html")
                }
            },
            update = { it.tag = state; it.evaluateJavascript("window.setAtomState?.('$state')", null) },
            onRelease = { it.destroy() },
            modifier = Modifier.matchParentSize(),
        )
        // The atom is a face, not a control: this cover keeps taps from the WebView, so they reach whatever holds it.
        Box(Modifier.matchParentSize().pointerInput(Unit) { awaitPointerEventScope { while (true) awaitPointerEvent() } })
    }
}

/** Shared feedback for actions: a snackbar line, the server-side confirmation, which controls are busy. */
class Ui(val api: Api, val scope: CoroutineScope, val snack: SnackbarHostState) {
    val pending: MutableState<String?> = mutableStateOf(null)
    /** Bumped after any change, so screens reload what they show. */
    var revision by mutableIntStateOf(0)
    /** Requests in flight from [Loaded]; drives the pull-to-refresh spinner. */
    var loading by mutableIntStateOf(0)
    /** Keys of the controls whose action is still running. */
    val busy = mutableStateListOf<String>()
    /** Count of `error` diagnostics, for the badge on the menu; 0 when unknown. */
    var sysErrors by mutableIntStateOf(0)
    var onChanged: () -> Unit = {}

    fun say(text: String) = scope.launch { snack.showSnackbar(text) }

    fun run(key: String? = null, block: suspend Api.() -> Action) = scope.launch {
        if (key != null) { if (key in busy) return@launch; busy.add(key) }
        try {
            val result = api.block()
            when (result.status) {
                "pending_confirmation" -> pending.value = result.pending?.summary ?: result.message
                else -> if (result.message.isNotBlank()) say(result.message)
            }
            changed()
        } catch (e: ApiError) {
            say(e.message ?: "Erro")
            if (e.code == 504) changed()
        } finally {
            if (key != null) busy.remove(key)
        }
    }

    fun changed() {
        revision++
        onChanged()
        syncLive()
    }

    /** The live camera on screen (Spec 11); null = none. */
    var live by mutableStateOf<LiveView?>(null)

    /** Follows the live view the owner asked Byte for; one opened from a card stays until closed. */
    fun syncLive() = scope.launch {
        val view = runCatching { api.cameraLive().live }.getOrElse { return@launch }
        when {
            view != null && live?.camera != view.camera -> live = LiveView(view.camera, if (view.quality == "hd") "hd" else "sd", true)
            view == null && live?.fromServer == true -> live = null
        }
    }

    fun closeLive() {
        val shown = live ?: return
        live = null
        if (shown.fromServer) scope.launch { runCatching { api.closeCameraLive() } }
    }
}

data class LiveView(val camera: String, val quality: String, val fromServer: Boolean)

val LocalUi = staticCompositionLocalOf<Ui> { error("no Ui") }

@Composable
fun rememberUi(snack: SnackbarHostState): Ui {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    return remember {
        Ui(context.api, scope, snack).apply {
            onChanged = { scope.launch { ByteWidget.refresh(context) } }
        }
    }
}

@Composable
fun PendingDialog(ui: Ui) {
    val summary = ui.pending.value ?: return
    AlertDialog(
        onDismissRequest = {},
        containerColor = Bg3,
        title = { Text("Confirmar?") },
        text = { Text(summary, color = Fg2) },
        confirmButton = {
            TextButton({ ui.pending.value = null; ui.run { confirm(true) } }) { Text("Confirmar") }
        },
        dismissButton = {
            TextButton({ ui.pending.value = null; ui.run { confirm(false) } }) { Text("Cancelar", color = Fg2) }
        },
    )
}

/** Loads [load] on first show and on every [Ui.revision]; shows a placeholder or the error with a retry. */
@Composable
fun <T> Loaded(key: Any? = null, load: suspend Api.() -> T, content: @Composable (T) -> Unit) {
    val ui = LocalUi.current
    var data by remember(key) { mutableStateOf<Result<T>?>(null) }
    LaunchedEffect(key, ui.revision) {
        ui.loading++
        try { data = runCatching { ui.api.load() } } finally { ui.loading-- }
    }
    val current = data
    when {
        current == null -> Placeholder()
        current.isSuccess -> content(current.getOrThrow())
        else -> Panel(glow = Danger, onClick = { ui.changed() }) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Filled.CloudOff, null, tint = Danger)
                Spacer(Modifier.width(12.dp))
                Column(Modifier.weight(1f)) {
                    Text(current.exceptionOrNull()?.message ?: "Erro", color = Fg)
                    Text("Toque para tentar de novo", color = Fg3, style = MaterialTheme.typography.bodySmall)
                }
            }
        }
    }
}

@Composable
private fun Placeholder() {
    val t = rememberInfiniteTransition(label = "skeleton")
    val a by t.animateFloat(0.35f, 0.7f, infiniteRepeatable(tween(900), RepeatMode.Reverse), label = "a")
    Box(Modifier.fillMaxWidth().height(96.dp).clip(CardShape).background(Bg2.copy(alpha = a)))
}

/** A small uppercase caption over a section, with an optional action on the right. */
@Composable
fun Section(title: String, action: String? = null, onAction: () -> Unit = {}) {
    Row(Modifier.fillMaxWidth().padding(top = 8.dp, start = 4.dp, end = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(title.uppercase(), style = MaterialTheme.typography.labelSmall, color = Fg3, modifier = Modifier.weight(1f))
        if (action != null) Text(action, color = Cyan, style = MaterialTheme.typography.labelLarge, modifier = Modifier.clip(PillShape).clickable(onClick = onAction).padding(horizontal = 10.dp, vertical = 6.dp))
    }
}

/** An icon in a tinted rounded square: the leading mark of list rows and tiles. */
@Composable
fun Badge(icon: ImageVector, tint: Color, size: Int = 40, filled: Boolean = false) {
    val bg by animateColorAsState(if (filled) tint else tint.copy(alpha = 0.14f), label = "badge")
    Box(Modifier.size(size.dp).clip(RoundedCornerShape((size / 3).dp)).background(bg), Alignment.Center) {
        Icon(icon, null, tint = if (filled) CyanInk else tint, modifier = Modifier.size((size * 0.55f).dp))
    }
}

/** A list row: badge, two lines of text, trailing content. */
@Composable
fun ListRow(
    icon: ImageVector, tint: Color, title: String, subtitle: String? = null,
    onClick: (() -> Unit)? = null, trailing: @Composable RowScope.() -> Unit = {},
) {
    Row(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp))
            .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier)
            .padding(vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Badge(icon, tint)
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Text(title, color = Fg, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyLarge)
            if (!subtitle.isNullOrBlank()) Text(subtitle, color = Fg2, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall)
        }
        trailing()
    }
}

@Composable
fun Empty(icon: ImageVector, text: String) {
    Column(Modifier.fillMaxWidth().padding(vertical = 18.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Icon(icon, null, tint = Fg3, modifier = Modifier.size(32.dp))
        Spacer(Modifier.height(8.dp))
        Text(text, color = Fg3, style = MaterialTheme.typography.bodyMedium)
    }
}

/** Single-choice pills that scroll sideways. */
@Composable
fun Pills(options: List<Pair<String, String>>, selected: String?, accent: Color = Cyan, onPick: (String) -> Unit) {
    Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        options.forEach { (value, label) ->
            val on = value == selected
            Text(
                label,
                color = if (on) CyanInk else Fg2,
                style = MaterialTheme.typography.labelLarge,
                modifier = Modifier.clip(PillShape)
                    .background(if (on) accent else Bg3)
                    .border(1.dp, if (on) accent else Line, PillShape)
                    .clickable { onPick(value) }
                    .padding(horizontal = 16.dp, vertical = 9.dp),
            )
        }
    }
}

/** A round icon button with a filled or tinted background. */
@Composable
fun RoundButton(icon: ImageVector, label: String, tint: Color = Cyan, filled: Boolean = false, size: Int = 44, onClick: () -> Unit) {
    Box(
        Modifier.size(size.dp).clip(CircleShape).background(if (filled) tint else tint.copy(alpha = 0.12f)).clickable(onClick = onClick),
        Alignment.Center,
    ) { Icon(icon, label, tint = if (filled) CyanInk else tint, modifier = Modifier.size((size * 0.5f).dp)) }
}

@Composable
fun Spinner(size: Int = 18, color: Color = Cyan) = CircularProgressIndicator(Modifier.size(size.dp), color = color, strokeWidth = 2.dp)

val switchColors @Composable get() = SwitchDefaults.colors(checkedTrackColor = Cyan, checkedThumbColor = CyanInk, uncheckedTrackColor = Bg3, uncheckedBorderColor = Line, uncheckedThumbColor = Fg3)
val sliderColors @Composable get() = SliderDefaults.colors(thumbColor = Cyan, activeTrackColor = Cyan, inactiveTrackColor = Bg3, activeTickColor = Color.Transparent, inactiveTickColor = Color.Transparent)

fun weatherIcon(condition: String, isDay: Boolean = true): ImageVector = when (condition) {
    "clear" -> if (isDay) Icons.Filled.WbSunny else Icons.Filled.Bedtime
    "partly_cloudy" -> Icons.Filled.FilterDrama
    "cloudy" -> Icons.Filled.Cloud
    "fog" -> Icons.Filled.Dehaze
    "drizzle" -> Icons.Filled.Grain
    "rain" -> Icons.Filled.Umbrella
    "storm" -> Icons.Filled.Thunderstorm
    else -> Icons.Filled.Cloud
}

fun weatherTint(condition: String, isDay: Boolean = true): Color = when (condition) {
    "clear" -> if (isDay) Amber else Violet
    "partly_cloudy" -> Amber
    "storm" -> Violet
    else -> Cyan
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PickDate(initial: LocalDate, onClose: () -> Unit, onPick: (LocalDate) -> Unit) {
    val state = rememberDatePickerState(initialSelectedDateMillis = initial.atStartOfDay().toInstant(ZoneOffset.UTC).toEpochMilli())
    DatePickerDialog(
        onDismissRequest = onClose,
        confirmButton = {
            TextButton({
                state.selectedDateMillis?.let { onPick(Instant.ofEpochMilli(it).atZone(ZoneOffset.UTC).toLocalDate()) }
                onClose()
            }) { Text("OK") }
        },
        dismissButton = { TextButton(onClose) { Text("Cancelar", color = Fg2) } },
    ) { DatePicker(state, showModeToggle = false) }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PickTime(initial: LocalTime, onClose: () -> Unit, onPick: (LocalTime) -> Unit) {
    val state = rememberTimePickerState(initial.hour, initial.minute, is24Hour = true)
    AlertDialog(
        onDismissRequest = onClose, containerColor = Bg2,
        text = {
            TimePicker(state, colors = TimePickerDefaults.colors(
                clockDialColor = Bg3, selectorColor = Cyan, timeSelectorSelectedContainerColor = Cyan.copy(alpha = 0.2f),
                timeSelectorSelectedContentColor = Cyan, timeSelectorUnselectedContainerColor = Bg3,
            ))
        },
        confirmButton = { TextButton({ onPick(LocalTime.of(state.hour, state.minute)); onClose() }) { Text("OK") } },
        dismissButton = { TextButton(onClose) { Text("Cancelar", color = Fg2) } },
    )
}

/** A slim slider: a rounded track (filled by [accent], or painted by [track]) and a white knob. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ThinSlider(
    value: Float, onChange: (Float) -> Unit, range: ClosedFloatingPointRange<Float>, onDone: () -> Unit,
    modifier: Modifier = Modifier, accent: Color = Cyan, track: Brush? = null,
) {
    val fraction = ((value - range.start) / (range.endInclusive - range.start)).coerceIn(0f, 1f)
    Box(modifier.fillMaxWidth(), contentAlignment = Alignment.CenterStart) {
        Box(Modifier.fillMaxWidth().height(8.dp).clip(PillShape).background(track ?: Brush.linearGradient(listOf(Bg3, Bg3)))) {
            if (track == null) Box(Modifier.fillMaxWidth(fraction).height(8.dp).clip(PillShape).background(accent))
        }
        androidx.compose.material3.Slider(
            value, onChange, Modifier.fillMaxWidth(), valueRange = range, onValueChangeFinished = onDone,
            thumb = { Box(Modifier.size(22.dp).clip(CircleShape).background(Fg).border(3.dp, if (track == null) accent else Bg, CircleShape)) },
            track = { Box(Modifier.fillMaxWidth().height(8.dp)) },
        )
    }
}
