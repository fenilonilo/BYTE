package dev.bytehome.app.ui

import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Logout
import androidx.compose.material.icons.filled.CalendarMonth
import androidx.compose.material.icons.filled.Fingerprint
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.MonitorHeart
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Payments
import androidx.compose.material.icons.filled.Sensors
import androidx.compose.material.icons.outlined.CalendarMonth
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Payments
import androidx.compose.material.icons.outlined.Sensors
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import android.Manifest
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import dev.bytehome.app.ApiError
import dev.bytehome.app.Push
import dev.bytehome.app.Where
import dev.bytehome.app.api
import dev.bytehome.app.normalizeServer
import kotlinx.coroutines.launch
import java.time.LocalDate
import java.time.LocalTime
import java.time.format.DateTimeFormatter

@Composable
private fun Brand(orb: Int, subtitle: String) {
    Atom(Modifier.size(orb.dp))
    Spacer(Modifier.height(20.dp))
    Text("BYTE", style = MaterialTheme.typography.headlineMedium.copy(letterSpacing = MaterialTheme.typography.labelSmall.letterSpacing * 4), color = Fg)
    Spacer(Modifier.height(6.dp))
    Text(subtitle, color = Fg2, style = MaterialTheme.typography.bodyMedium)
}

@Composable
fun SetupScreen() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var server by rememberSaveable { mutableStateOf(dev.bytehome.app.BuildConfig.SERVER.ifEmpty { "https://" }) }
    var token by remember { mutableStateOf("") }
    var error by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    Column(
        Modifier.fillMaxSize().background(Backdrop).verticalScroll(rememberScrollState()).imePadding().statusBarsPadding().padding(24.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Spacer(Modifier.height(40.dp))
        Brand(150, "Conecte pela VPN do Tailscale")
        Spacer(Modifier.height(36.dp))
        Panel {
            OutlinedTextField(
                server, { server = it }, Modifier.fillMaxWidth(), singleLine = true,
                label = { Text("Servidor") },
                placeholder = { Text("https://byte.seu-tailnet.ts.net") },
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
            )
            Spacer(Modifier.height(12.dp))
            OutlinedTextField(
                token, { token = it }, Modifier.fillMaxWidth(), singleLine = true,
                label = { Text("BYTE_API_TOKEN") },
                visualTransformation = PasswordVisualTransformation(),
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, autoCorrectEnabled = false),
            )
            Text(
                "Usado uma vez para criar a sessão deste aparelho. Não fica salvo.",
                color = Fg3, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 10.dp),
            )
            error?.let { Text(it, color = Danger, modifier = Modifier.padding(top = 12.dp)) }
            Spacer(Modifier.height(20.dp))
            Button(
                onClick = {
                    val origin = normalizeServer(server)
                    if (origin == null) {
                        error = "Use um endereço https, ex.: https://byte.seu-tailnet.ts.net"
                        return@Button
                    }
                    busy = true
                    error = null
                    scope.launch {
                        try {
                            context.api.login(origin, token.trim())
                        } catch (e: ApiError) {
                            error = if (e.code == 401) "Token recusado." else e.message
                        } finally {
                            token = ""
                            busy = false
                        }
                    }
                },
                enabled = !busy && token.length >= 32,
                modifier = Modifier.fillMaxWidth().height(52.dp),
                shape = PillShape,
                colors = ButtonDefaults.buttonColors(containerColor = Cyan, contentColor = CyanInk),
            ) { if (busy) Spinner(color = CyanInk) else Text("Conectar", style = MaterialTheme.typography.titleMedium) }
        }
    }
}

@Composable
fun LockScreen(onUnlock: () -> Unit) {
    Column(
        Modifier.fillMaxSize().background(Backdrop).clickable(onClick = onUnlock).padding(24.dp),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Brand(190, "Bloqueado")
        Spacer(Modifier.height(48.dp))
        RoundButton(Icons.Filled.Fingerprint, "Desbloquear", size = 64, onClick = onUnlock)
        Spacer(Modifier.height(12.dp))
        Text("Toque para desbloquear", color = Fg3, style = MaterialTheme.typography.bodySmall)
    }
}

enum class Tab(val label: String, val icon: ImageVector, val selectedIcon: ImageVector) {
    Home("Início", Icons.Outlined.Home, Icons.Filled.Home),
    House("Casa", Icons.Outlined.Sensors, Icons.Filled.Sensors),
    Agenda("Agenda", Icons.Outlined.CalendarMonth, Icons.Filled.CalendarMonth),
    Money("Gastos", Icons.Outlined.Payments, Icons.Filled.Payments),
}

private fun greeting(): String = when (LocalTime.now().hour) {
    in 5..11 -> "Bom dia"
    in 12..17 -> "Boa tarde"
    else -> "Boa noite"
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun MainScreen(link: String? = null, onLink: () -> Unit = {}) {
    val context = LocalContext.current
    val snack = remember { SnackbarHostState() }
    val ui = rememberUi(snack)
    var tab by rememberSaveable { mutableStateOf(Tab.Home) }
    var talking by rememberSaveable { mutableStateOf(false) }
    var leaving by remember { mutableStateOf(false) }
    var system by rememberSaveable { mutableStateOf(false) }
    var docs by rememberSaveable { mutableStateOf(false) }
    var pulling by remember { mutableStateOf(false) }
    var openDoc by rememberSaveable { mutableStateOf<String?>(null) }
    // The app holds no /ws/panel: it rereads the live camera view on every resume (Spec 11).
    androidx.lifecycle.compose.LifecycleResumeEffect(ui) {
        ui.syncLive()
        onPauseOrDispose {}
    }
    LaunchedEffect(ui.loading) { if (ui.loading == 0) pulling = false }
    val ask = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        Where.report(context, ui.scope)
    }
    LaunchedEffect(Unit) {
        // already granted: returns at once
        ask.launch(arrayOf(
            Manifest.permission.POST_NOTIFICATIONS,
            Manifest.permission.ACCESS_FINE_LOCATION,
            Manifest.permission.ACCESS_COARSE_LOCATION,
        ))
        Push.register(context, ui.scope)
    }
    LaunchedEffect(link) {
        val target = link ?: return@LaunchedEffect
        system = false
        docs = false
        when {
            target.startsWith("document:") -> { openDoc = target.removePrefix("document:"); docs = true }
            target == "agenda" -> tab = Tab.Agenda
            target == "system" -> system = true
            else -> tab = Tab.Home
        }
        onLink()
    }
    androidx.activity.compose.BackHandler(system || docs) { system = false; docs = false }
    CompositionLocalProvider(LocalUi provides ui) {
        Scaffold(
            containerColor = Bg,
            snackbarHost = { SnackbarHost(snack) },
            bottomBar = { NavBar(tab, { tab = it; system = false; docs = false }, onTalk = { talking = true }) },
        ) { pad ->
            PullToRefreshBox(
                isRefreshing = pulling,
                onRefresh = { pulling = true; ui.changed() },
                modifier = Modifier.fillMaxSize().background(Backdrop).padding(pad),
            ) {
                Column(
                    Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    SystemBadgeLoader()
                    Header(tab, onLeave = { leaving = true }, onSystem = { system = true })
                    if (docs) Column(verticalArrangement = Arrangement.spacedBy(12.dp)) { DocumentsScreen(onBack = { docs = false }, open = openDoc, onOpened = { openDoc = null }) }
                    else if (system) Column(verticalArrangement = Arrangement.spacedBy(12.dp)) { SystemScreen(onBack = { system = false }) }
                    else AnimatedContent(tab, transitionSpec = { fadeIn() togetherWith fadeOut() }, label = "tab") { shown ->
                        Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                            when (shown) {
                                Tab.Home -> HomeTab(go = { tab = it }, onSystem = { system = true }, onDocs = { docs = true })
                                Tab.House -> HouseTab()
                                Tab.Agenda -> AgendaTab()
                                Tab.Money -> MoneyTab()
                            }
                        }
                    }
                    Spacer(Modifier.height(24.dp))
                }
            }
        }
        PendingDialog(ui)
        ui.live?.let { CameraLiveDialog(it) }
        if (leaving) AlertDialog(
            onDismissRequest = { leaving = false }, containerColor = Bg3,
            title = { Text("Sair deste aparelho?") },
            text = { Text("A sessão é revogada no servidor. Para voltar, gere um APK novo ou cole o token.", color = Fg2) },
            confirmButton = { TextButton({ leaving = false; ui.scope.launch { context.api.logout() } }) { Text("Sair", color = Danger) } },
            dismissButton = { TextButton({ leaving = false }) { Text("Ficar") } },
        )
        if (talking) {
            ModalBottomSheet({ talking = false }, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true), containerColor = Bg2) {
                ByteSheet()
            }
        }
    }
}

@Composable
private fun Header(tab: Tab, onLeave: () -> Unit, onSystem: () -> Unit) {
    val ui = LocalUi.current
    var menu by remember { mutableStateOf(false) }
    Row(Modifier.fillMaxWidth().padding(top = 12.dp, bottom = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f).padding(start = 4.dp)) {
            val today = LocalDate.now().format(DateTimeFormatter.ofPattern("EEEE, d 'de' MMMM", PtBr)).replaceFirstChar { it.uppercase() }
            Text(today.uppercase(), style = MaterialTheme.typography.labelSmall, color = Fg3)
            Spacer(Modifier.height(4.dp))
            Text(if (tab == Tab.Home) greeting() else tab.label, style = MaterialTheme.typography.headlineMedium, color = Fg)
        }
        if (ui.loading > 0) Spinner(16, Fg3)
        IconButton({ ui.changed() }) { Icon(Icons.Filled.Refresh, "Atualizar", tint = Fg2) }
        Box {
            IconButton({ menu = true }) {
                BadgedBox({ if (ui.sysErrors > 0) androidx.compose.material3.Badge(containerColor = Danger) { Text("${ui.sysErrors}") } }) {
                    Icon(Icons.Filled.MoreVert, if (ui.sysErrors > 0) "Mais, ${ui.sysErrors} erros no sistema" else "Mais", tint = Fg2)
                }
            }
            DropdownMenu(menu, { menu = false }, containerColor = Bg3) {
                DropdownMenuItem(
                    text = { Text(if (ui.sysErrors > 0) "Sistema (${ui.sysErrors} com erro)" else "Sistema") },
                    leadingIcon = { Icon(Icons.Filled.MonitorHeart, null, tint = if (ui.sysErrors > 0) Danger else Cyan) },
                    onClick = { menu = false; onSystem() },
                )
                DropdownMenuItem(
                    text = { Text("Sair deste aparelho") },
                    leadingIcon = { Icon(Icons.AutoMirrored.Filled.Logout, null, tint = Danger) },
                    onClick = { menu = false; onLeave() },
                )
            }
        }
    }
}

/** Two tabs, the atom that opens the conversation, two tabs. */
@Composable
private fun NavBar(tab: Tab, onPick: (Tab) -> Unit, onTalk: () -> Unit) {
    Box(Modifier.fillMaxWidth()) {
        Row(
            Modifier.fillMaxWidth().background(Bg2).navigationBarsPadding().height(68.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Tab.entries.forEachIndexed { i, t ->
                if (i == 2) Spacer(Modifier.size(84.dp))
                val on = t == tab
                Column(
                    Modifier.weight(1f).clip(PillShape).clickable { onPick(t) }.padding(vertical = 6.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Box(Modifier.clip(PillShape).background(if (on) Cyan.copy(alpha = 0.16f) else Bg2).padding(horizontal = 18.dp, vertical = 4.dp)) {
                        Icon(if (on) t.selectedIcon else t.icon, null, tint = if (on) Cyan else Fg3)
                    }
                    Text(t.label, style = MaterialTheme.typography.labelMedium, color = if (on) Fg else Fg3)
                }
            }
        }
        Box(Modifier.fillMaxWidth().height(1.dp).background(Line))
        Box(
            Modifier.align(Alignment.TopCenter).offset(y = (-22).dp).size(72.dp).clip(CircleShape)
                .background(Brush.radialGradient(listOf(Bg3, Bg)))
                .border(1.dp, Cyan.copy(alpha = 0.4f), CircleShape)
                .clickable(onClick = onTalk),
            Alignment.Center,
        ) { Atom(Modifier.size(60.dp)) }
    }
}
