package dev.bytehome.app.ui

import android.annotation.SuppressLint
import android.graphics.BitmapFactory
import android.view.ViewGroup
import android.webkit.JavascriptInterface
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowLeft
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.KeyboardArrowUp
import androidx.compose.material.icons.filled.ZoomIn
import androidx.compose.material.icons.filled.ZoomOut
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import dev.bytehome.app.ApiError
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject

/** Home cameras: the last snapshot of each, a snapshot button and the live view (Spec 11). */
@Composable
fun CamerasPart() {
    Loaded(load = { cameras() }) { c ->
        if (c.cameras.isEmpty()) Panel { Text("Nenhuma câmera configurada (BYTE_CAMERAS no servidor).", color = Fg3) }
        c.cameras.forEach { CameraCard(it) }
    }
}

@Composable
private fun CameraCard(name: String) {
    val ui = LocalUi.current
    Panel(padding = 12.dp) {
        Box(Modifier.fillMaxWidth().aspectRatio(16f / 9f).clip(RoundedCornerShape(14.dp)).background(Bg3), Alignment.Center) {
            Loaded(key = name, load = { cameraImage(name)?.let { BitmapFactory.decodeByteArray(it, 0, it.size)?.asImageBitmap() } }) { img ->
                if (img == null) Text("Sem foto ainda", color = Fg3, style = MaterialTheme.typography.bodySmall)
                else Image(img, "Última foto da câmera $name", Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
            }
        }
        Row(Modifier.fillMaxWidth().padding(top = 10.dp, start = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(name, color = Fg, style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
            TextButton({
                ui.scope.launch {
                    try {
                        ui.say(ui.api.snapshotCamera(name).message.ifBlank { "Foto tirada." })
                        ui.changed()
                    } catch (e: ApiError) {
                        ui.say(e.message ?: "Erro")
                    }
                }
            }) { Text("Foto", color = Fg2) }
            Button(
                { ui.live = LiveView(name, "sd", fromServer = false) },
                shape = PillShape, colors = ButtonDefaults.buttonColors(containerColor = Cyan, contentColor = CyanInk),
            ) { Text("Ao vivo") }
        }
    }
}

// The phone has no WebRTC of its own: a WebView plays the stream. The page only makes the offer;
// Kotlin posts it with the bearer token and hands back the answer, so no token reaches the page.
private val PLAYER = """
<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<style>html,body{margin:0;height:100%;background:#000}video{width:100%;height:100%;object-fit:contain}</style>
<video id="v" autoplay muted playsinline></video>
<script>
const pc = new RTCPeerConnection();
pc.addTransceiver('video', { direction: 'recvonly' });
pc.ontrack = (e) => { v.srcObject = e.streams[0] || new MediaStream([e.track]); };
pc.onconnectionstatechange = () => Byte.state(pc.connectionState);
function answer(sdp) { pc.setRemoteDescription({ type: 'answer', sdp }); }
const hevc = (RTCRtpReceiver.getCapabilities('video')?.codecs || []).some((c) => c.mimeType === 'video/H265');
(async () => {
  await pc.setLocalDescription(await pc.createOffer());
  await new Promise((r) => {
    if (pc.iceGatheringState === 'complete') r();
    pc.onicegatheringstatechange = () => pc.iceGatheringState === 'complete' && r();
    setTimeout(r, 2000);
  });
  Byte.offer(pc.localDescription.sdp, hevc);
})();
</script>
""".trimIndent()

private class Bridge(private val web: WebView, private val ui: Ui, private val view: LiveView, private val status: (String) -> Unit) {
    @JavascriptInterface
    fun offer(sdp: String, hevc: Boolean) {
        ui.scope.launch {
            try {
                val answer = ui.api.cameraWebrtc(view.camera, sdp, view.quality)
                web.evaluateJavascript("answer(${JSONObject.quote(answer)})", null)
            } catch (e: ApiError) {
                status(when (e.code) { 404 -> "Vídeo ao vivo desligado no servidor."; 503 -> if (hevc) "Câmera fora do ar." else "Sem imagem: a câmera envia H.265 e este aparelho não decodifica. Mude a câmera para H.264."; else -> e.message ?: "Erro" })
            }
        }
    }

    @JavascriptInterface
    fun state(s: String) {
        ui.scope.launch {
            when (s) {
                "connected" -> status("")
                "failed" -> status("Sem vídeo: a conexão com a câmera caiu.")
            }
        }
    }
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
fun CameraLiveDialog(view: LiveView) {
    val ui = LocalUi.current
    var status by remember(view) { mutableStateOf("Conectando…") }
    Dialog(ui::closeLive, DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false)) {
        Box(Modifier.fillMaxSize().background(Color.Black)) {
            key(view) {
                AndroidView(
                    factory = { ctx ->
                        WebView(ctx).apply {
                            layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
                            setBackgroundColor(android.graphics.Color.BLACK)
                            settings.javaScriptEnabled = true
                            settings.mediaPlaybackRequiresUserGesture = false
                            webViewClient = WebViewClient()
                            addJavascriptInterface(Bridge(this, ui, view) { status = it }, "Byte")
                            // an https base gives the page a secure context; it loads nothing from the network
                            loadDataWithBaseURL("https://camera.byte/", PLAYER, "text/html", "utf-8", null)
                        }
                    },
                    onRelease = { it.destroy() },
                    modifier = Modifier.fillMaxSize(),
                )
            }
            Row(
                Modifier.fillMaxWidth().statusBarsPadding().padding(8.dp).align(Alignment.TopStart),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Box(Modifier.padding(start = 12.dp, end = 10.dp).size(8.dp).clip(CircleShape).background(Danger))
                Column(Modifier.weight(1f)) {
                    Text(view.camera, color = Color.White, style = MaterialTheme.typography.titleMedium)
                    if (status.isNotEmpty()) Text(status, color = Color.White.copy(alpha = 0.7f), style = MaterialTheme.typography.bodySmall)
                }
                IconButton(ui::closeLive) { Icon(Icons.Filled.Close, "Fechar ao vivo", tint = Color.White) }
            }
            MovePad(view.camera, Modifier.align(Alignment.BottomEnd).navigationBarsPadding().padding(16.dp))
        }
    }
}

@Composable
private fun MovePad(camera: String, modifier: Modifier) {
    Row(modifier, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) {
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            MoveButton(Icons.Filled.KeyboardArrowUp, "Para cima", camera, tilt = 1)
            Row {
                MoveButton(Icons.AutoMirrored.Filled.KeyboardArrowLeft, "Para a esquerda", camera, pan = -1)
                Spacer(Modifier.size(48.dp))
                MoveButton(Icons.AutoMirrored.Filled.KeyboardArrowRight, "Para a direita", camera, pan = 1)
            }
            MoveButton(Icons.Filled.KeyboardArrowDown, "Para baixo", camera, tilt = -1)
        }
        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            MoveButton(Icons.Filled.ZoomIn, "Aproximar", camera, zoom = 1)
            MoveButton(Icons.Filled.ZoomOut, "Afastar", camera, zoom = -1)
        }
    }
}

/** Moves while held: the camera stops a move by itself after ~1 s, so it is resent every 500 ms. */
@Composable
private fun MoveButton(icon: ImageVector, label: String, camera: String, pan: Int = 0, tilt: Int = 0, zoom: Int = 0) {
    val ui = LocalUi.current
    Box(
        Modifier.size(48.dp).clip(CircleShape).background(Color(0xB3040A1A)).pointerInput(camera) {
            detectTapGestures(onPress = {
                val moving = ui.scope.launch {
                    while (true) {
                        try { ui.api.moveCamera(camera, pan, tilt, zoom) } catch (e: ApiError) { ui.say(e.message ?: "Erro"); break }
                        delay(500)
                    }
                }
                tryAwaitRelease()
                moving.cancel()
                ui.scope.launch { runCatching { ui.api.stopCamera(camera) } }
            })
        },
        Alignment.Center,
    ) { Icon(icon, label, tint = Color.White) }
}
