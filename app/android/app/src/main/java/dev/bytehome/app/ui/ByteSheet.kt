package dev.bytehome.app.ui

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextField
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import dev.bytehome.app.ApiError
import dev.bytehome.app.Live
import dev.bytehome.app.LiveState
import dev.bytehome.app.Where
import kotlinx.coroutines.launch

private data class ChatLine(val role: String, val text: String)

// shortcut: the chat log lives in memory for this app run; the server keeps the conversation itself
private val log = mutableStateListOf<ChatLine>()

private val Suggestions = listOf(
    "Apaga todas as luzes",
    "O que tenho hoje?",
    "Vai chover amanhã?",
    "Quanto gastei este mês?",
    "Toca algo para relaxar",
    "Me lembra de beber água em 1 hora",
)

/** Talk to Byte: type, or tap the sphere or the mic for a spoken conversation (WS /live). */
@Composable
fun ByteSheet() {
    val ui = LocalUi.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var state by remember { mutableStateOf(LiveState.Off) }
    var input by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    val list = rememberLazyListState()
    val live = remember {
        Live(ui.api, scope,
            onState = {
                // a spoken turn may have opened or closed the live camera
                if (it == LiveState.Listening && state != LiveState.Off) ui.syncLive()
                state = it
            },
            onTranscript = { role, text -> if (text.isNotBlank()) scope.launch { log.add(ChatLine(role, text)) } },
            onEnd = { reason -> scope.launch { reason?.let { ui.say(it) }; ui.changed() } })
    }
    DisposableEffect(Unit) { onDispose { live.stop() } }
    LaunchedEffect(log.size, busy) { if (log.isNotEmpty()) list.animateScrollToItem(list.layoutInfo.totalItemsCount.coerceAtLeast(1) - 1) }

    fun startVoice() = scope.launch {
        Where.report(context, ui.scope)
        try { live.start() } catch (e: ApiError) { ui.say(e.message ?: "Erro") }
    }
    val askMic = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) startVoice() else ui.say("Sem permissão de microfone.")
    }
    fun toggleVoice() = when {
        state != LiveState.Off -> live.stop()
        ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED -> { startVoice(); Unit }
        else -> askMic.launch(Manifest.permission.RECORD_AUDIO)
    }

    fun send(raw: String = input) {
        val text = raw.trim().take(4000)
        if (text.isEmpty() || busy) return
        input = ""
        busy = true
        Where.report(context, ui.scope)
        log.add(ChatLine("user", text))
        scope.launch {
            try {
                val reply = ui.api.message(text)
                log.add(ChatLine("assistant", reply.content))
                reply.pending?.let { log.add(ChatLine("system", "Aguardando confirmação: ${it.summary}. Responda \"sim\" ou \"não\".")) }
                ui.changed()
            } catch (e: ApiError) {
                log.add(ChatLine("system", e.message ?: "Erro"))
            } finally {
                busy = false
            }
        }
    }

    val voice = state != LiveState.Off
    Column(Modifier.fillMaxWidth().fillMaxHeight(0.94f).imePadding().padding(horizontal = 16.dp)) {
        Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
            Atom(
                Modifier.size(if (log.isEmpty() || voice) 170.dp else 96.dp).clip(RoundedCornerShape(50)).clickable { toggleVoice() },
                state = when (state) {
                    LiveState.Off -> if (busy) "thinking" else "idle"
                    LiveState.Connecting, LiveState.Listening -> "listening"
                    LiveState.Speaking -> "speaking"
                },
            )
            val status = when (state) {
                LiveState.Off -> if (busy) "Pensando…" else "Toque no átomo para falar"
                LiveState.Connecting -> "Conectando…"
                LiveState.Listening -> "Ouvindo… toque para encerrar"
                LiveState.Speaking -> "Byte falando"
            }
            Text(
                status, color = if (voice) Cyan else Fg2, style = MaterialTheme.typography.labelLarge,
                modifier = Modifier.padding(vertical = 10.dp).clip(PillShape).background(if (voice) Cyan.copy(alpha = 0.12f) else Color.Transparent).padding(horizontal = 14.dp, vertical = 6.dp),
            )
        }
        Box(Modifier.weight(1f)) {
            if (log.isEmpty()) Column(Modifier.fillMaxWidth().padding(top = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("EXPERIMENTE", style = MaterialTheme.typography.labelSmall, color = Fg3, modifier = Modifier.padding(start = 4.dp))
                Suggestions.chunked(2).forEach { row ->
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        row.forEach { s ->
                            Text(
                                s, color = Fg, style = MaterialTheme.typography.bodyMedium,
                                modifier = Modifier.weight(1f).clip(RoundedCornerShape(16.dp)).background(Bg3).border(1.dp, Line, RoundedCornerShape(16.dp))
                                    .clickable { send(s) }.padding(14.dp),
                            )
                        }
                    }
                }
            } else LazyColumn(Modifier.fillMaxWidth(), state = list, verticalArrangement = Arrangement.spacedBy(8.dp)) {
                items(log) { Bubble(it) }
                if (busy) item { Bubble(ChatLine("assistant", "…")) }
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(vertical = 12.dp)) {
            TextField(
                input, { input = it }, Modifier.weight(1f),
                placeholder = { Text("Fale com o Byte") }, maxLines = 4, shape = RoundedCornerShape(26.dp),
                colors = TextFieldDefaults.colors(
                    focusedContainerColor = Bg3, unfocusedContainerColor = Bg3,
                    focusedIndicatorColor = Color.Transparent, unfocusedIndicatorColor = Color.Transparent,
                ),
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                keyboardActions = KeyboardActions(onSend = { send() }),
            )
            Spacer(Modifier.width(8.dp))
            if (input.isNotBlank()) RoundButton(Icons.AutoMirrored.Filled.Send, "Enviar", filled = true, size = 52) { send() }
            else RoundButton(if (voice) Icons.Filled.Stop else Icons.Filled.Mic, if (voice) "Encerrar voz" else "Falar", if (voice) Danger else Cyan, filled = true, size = 52) { toggleVoice() }
        }
    }
}

@Composable
private fun Bubble(line: ChatLine) {
    val mine = line.role == "user"
    Row(Modifier.fillMaxWidth(), horizontalArrangement = if (mine) Arrangement.End else Arrangement.Start) {
        val shape = if (mine) RoundedCornerShape(20.dp, 20.dp, 6.dp, 20.dp) else RoundedCornerShape(20.dp, 20.dp, 20.dp, 6.dp)
        Text(
            line.text,
            color = when (line.role) { "user" -> CyanInk; "system" -> Danger; else -> Fg },
            style = MaterialTheme.typography.bodyLarge,
            modifier = Modifier.widthIn(max = 300.dp).clip(shape)
                .background(if (mine) Brush.linearGradient(listOf(Cyan, Color(0xFF4FC3FF))) else Brush.linearGradient(listOf(Bg3, Bg3)))
                .then(if (line.role == "system") Modifier.border(1.dp, Danger.copy(alpha = 0.4f), shape) else Modifier)
                .padding(horizontal = 16.dp, vertical = 11.dp),
        )
    }
}
