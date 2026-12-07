package dev.bytehome.app.ui

import android.annotation.SuppressLint
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.view.ViewGroup
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Description
import androidx.compose.material.icons.filled.PictureAsPdf
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.core.content.FileProvider
import dev.bytehome.app.ApiError
import dev.bytehome.app.DocumentItem
import dev.bytehome.app.statusWord
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

private fun statusColor(s: String): Color = when (s) {
    "ready" -> Mint
    "failed" -> Danger
    "working" -> Cyan
    else -> Fg3
}

@Composable
fun DocumentsScreen(onBack: () -> Unit, open: String? = null, onOpened: () -> Unit = {}) {
    val ui = LocalUi.current
    val context = LocalContext.current
    var viewing by remember { mutableStateOf<DocumentItem?>(null) }
    var deleting by remember { mutableStateOf<DocumentItem?>(null) }
    Row(verticalAlignment = Alignment.CenterVertically) {
        RoundButton(Icons.AutoMirrored.Filled.ArrowBack, "Voltar", Fg2, onClick = onBack)
        Text("Documentos", style = MaterialTheme.typography.titleLarge, color = Fg, modifier = Modifier.padding(start = 12.dp).weight(1f))
        RoundButton(Icons.Filled.Refresh, "Atualizar", Cyan) { ui.changed() }
    }
    LoadedCard("Documentos", load = { documents() }, onMissing = {
        Panel { Empty(Icons.Filled.Description, "Documentos não disponíveis neste servidor") }
    }) { d ->
        LaunchedEffect(d, open) {
            if (open == null) return@LaunchedEffect
            d.documents.firstOrNull { it.id == open && it.status == "ready" }?.let { viewing = it }
            onOpened()
        }
        if (d.documents.isEmpty()) Panel { Empty(Icons.Filled.Description, "Nenhum documento ainda") }
        else Panel(padding = 12.dp) {
            d.documents.forEach { doc ->
                val sub = listOf(statusWord(doc.status), doc.created.take(10), doc.reason).filter { it.isNotBlank() }.joinToString(" · ")
                ListRow(
                    Icons.Filled.Description, statusColor(doc.status), doc.title.ifBlank { doc.id }, sub,
                    onClick = if (doc.status == "ready") ({ viewing = doc }) else null,
                ) {
                    if (doc.status == "ready" && doc.hasPdf) RoundButton(Icons.Filled.PictureAsPdf, "Abrir PDF", Cyan, size = 40) { openPdf(ui, context, doc.id) }
                    if (doc.status != "working") RoundButton(Icons.Filled.Delete, "Apagar", Danger, size = 40) { deleting = doc }
                }
            }
        }
    }
    deleting?.let { doc ->
        AlertDialog(
            onDismissRequest = { deleting = null }, containerColor = Bg3,
            title = { Text("Apagar o documento?") },
            text = { Text(doc.title.ifBlank { doc.id }, color = Fg2) },
            confirmButton = {
                TextButton({
                    deleting = null
                    ui.scope.launch {
                        try { ui.api.deleteDocument(doc.id) } catch (e: ApiError) { ui.say(e.message ?: "Erro") }
                        ui.changed()
                    }
                }) { Text("Apagar", color = Danger) }
            },
            dismissButton = { TextButton({ deleting = null }) { Text("Cancelar") } },
        )
    }
    viewing?.let { DocumentViewer(it) { viewing = null } }
}

private fun openPdf(ui: Ui, context: Context, id: String) {
    ui.scope.launch {
        try {
            showPdf(ui, context, id, ui.api.documentPdf(id))
        } catch (e: ApiError) {
            ui.say(e.message ?: "Erro")
        } catch (e: java.io.IOException) {
            ui.say("Não foi possível salvar o PDF.")
        } catch (e: IllegalArgumentException) {
            ui.say("Não foi possível salvar o PDF.")
        }
    }
}

private suspend fun showPdf(ui: Ui, context: Context, id: String, bytes: ByteArray) {
    val file = withContext(Dispatchers.IO) {
        File(context.cacheDir, "docs").apply { mkdirs() }.resolve("$id.pdf").also { it.writeBytes(bytes) }
    }
    val uri = FileProvider.getUriForFile(context, "${context.packageName}.files", file)
    val intent = Intent(Intent.ACTION_VIEW).setDataAndType(uri, "application/pdf")
        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
    try { context.startActivity(intent) } catch (e: ActivityNotFoundException) { ui.say("Nenhum app abre PDF.") }
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
private fun DocumentViewer(doc: DocumentItem, onClose: () -> Unit) {
    val ui = LocalUi.current
    var html by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(doc.id) {
        try { html = ui.api.documentHtml(doc.id) } catch (e: ApiError) { ui.say(e.message ?: "Erro"); onClose() }
    }
    Dialog(onDismissRequest = onClose, properties = DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false)) {
        Box(Modifier.fillMaxSize().background(Bg)) {
            html?.let { page ->
                AndroidView(
                    factory = { ctx ->
                        WebView(ctx).apply {
                            layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
                            // The page is AI-written after reading the web: no network, no files, no bridge.
                            settings.javaScriptEnabled = true
                            settings.blockNetworkLoads = true
                            settings.allowFileAccess = false
                            settings.allowContentAccess = false
                            webViewClient = ExternalLinksClient
                            loadDataWithBaseURL(null, page, "text/html", "utf-8", null)
                        }
                    },
                    onRelease = { it.destroy() },
                    modifier = Modifier.fillMaxSize(),
                )
            }
            RoundButton(Icons.Filled.Close, "Fechar", Fg, size = 44, onClick = onClose)
        }
    }
}

private object ExternalLinksClient : WebViewClient() {
    override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
        val uri: Uri = request.url
        // only a tap opens the browser: a script redirect or a meta refresh is just dropped
        if (request.hasGesture() && (uri.scheme == "http" || uri.scheme == "https")) {
            try {
                view.context.startActivity(Intent(Intent.ACTION_VIEW, uri).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            } catch (_: ActivityNotFoundException) {}
        }
        return true
    }
}
