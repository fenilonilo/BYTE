package dev.bytehome.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.ReceiptLong
import androidx.compose.material.icons.filled.Alarm
import androidx.compose.material.icons.filled.ArrowDownward
import androidx.compose.material.icons.filled.ArrowUpward
import androidx.compose.material.icons.filled.Campaign
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.CloudOff
import androidx.compose.material.icons.filled.CreditCard
import androidx.compose.material.icons.filled.Error
import androidx.compose.material.icons.filled.Event
import androidx.compose.material.icons.filled.FlashOn
import androidx.compose.material.icons.filled.MonitorHeart
import androidx.compose.material.icons.filled.NotificationsActive
import androidx.compose.material.icons.filled.PowerSettingsNew
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.TaskAlt
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import dev.bytehome.app.Api
import dev.bytehome.app.ApiError
import dev.bytehome.app.Bill
import dev.bytehome.app.CardInfo
import dev.bytehome.app.DiagItem
import dev.bytehome.app.Diagnostics
import dev.bytehome.app.ExamAlert
import dev.bytehome.app.TASK_STATUSES
import dev.bytehome.app.Today
import dev.bytehome.app.TodayItem
import dev.bytehome.app.diagErrors
import dev.bytehome.app.diagStatusWord
import dev.bytehome.app.diagSummary
import dev.bytehome.app.examFlagLabel
import dev.bytehome.app.examRange
import dev.bytehome.app.examValue
import dev.bytehome.app.money
import dev.bytehome.app.nextTaskStatus
import dev.bytehome.app.sortDiagnostics
import dev.bytehome.app.usedFraction
import kotlinx.coroutines.launch
import dev.bytehome.app.withTaskStatus
import java.time.LocalDate
import java.time.YearMonth
import kotlin.math.roundToInt

/**
 * A card that lives on its own: 404 hides it ([onMissing]), any other failure shows an inline
 * "indisponível" line with a retry that reloads only this card. Reloads on every [Ui.revision].
 */
@Composable
fun <T> LoadedCard(
    title: String, key: Any? = null, load: suspend Api.() -> T,
    onMissing: @Composable () -> Unit = {}, content: @Composable (T) -> Unit,
) {
    val ui = LocalUi.current
    var data by remember(key) { mutableStateOf<Result<T>?>(null) }
    var retry by remember { mutableIntStateOf(0) }
    LaunchedEffect(key, ui.revision, retry) {
        ui.loading++
        try { data = runCatching { ui.api.load() } } finally { ui.loading-- }
    }
    val current = data ?: return
    if (current.isSuccess) return content(current.getOrThrow())
    if ((current.exceptionOrNull() as? ApiError)?.code == 404) return onMissing()
    Panel(glow = Danger, padding = 14.dp, onClick = { retry++ }) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Filled.CloudOff, null, tint = Danger)
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text("$title indisponível agora", color = Fg)
                Text("Toque para tentar de novo", color = Fg3, style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}

// ---- Hoje -------------------------------------------------------------------------------

private fun kindIcon(kind: String): ImageVector = when (kind) {
    "event" -> Icons.Filled.Event
    "task" -> Icons.Filled.TaskAlt
    "reminder" -> Icons.Filled.NotificationsActive
    "alarm" -> Icons.Filled.Alarm
    "action" -> Icons.Filled.FlashOn
    "alert" -> Icons.Filled.Campaign
    "bill" -> Icons.AutoMirrored.Filled.ReceiptLong
    else -> Icons.Filled.Event
}

private fun kindTint(kind: String): Color = when (kind) {
    "event" -> Cyan
    "task" -> Mint
    "reminder" -> Violet
    "alarm", "alert" -> Amber
    "bill" -> Danger
    else -> Fg2
}

/** "Hoje" timeline; [fallback] draws when the server has no /today (404). */
@Composable
fun TodayTimeline(fallback: @Composable () -> Unit) {
    LoadedCard("Hoje", load = { today() }, onMissing = fallback) { t -> TodayPanel(t) }
}

@Composable
private fun TodayPanel(t: Today) {
    val ui = LocalUi.current
    var items by remember(t) { mutableStateOf(t.items) }
    var sheet by remember { mutableStateOf<String?>(null) }
    Panel {
        if (items.isEmpty()) Empty(Icons.Filled.Event, "Nada para hoje")
        items.forEach { item ->
            val tint = kindTint(item.kind)
            ListRow(kindIcon(item.kind), tint, item.title, item.detail,
                trailing = { Text(item.time ?: "", color = Cyan, style = MaterialTheme.typography.titleSmall) })
            if (item.kind == "task" && item.id != null) {
                Pills(TASK_STATUSES.map { it to it }, item.status, Mint) { tapped ->
                    val id = item.id
                    val before = items
                    val next = nextTaskStatus(item.status, tapped)
                    items = withTaskStatus(items, id, next)
                    launchStatus(ui, id, next) { items = before }
                }
                Spacer(Modifier.height(4.dp))
            }
        }
        if (t.unavailable.isNotEmpty()) {
            Text("Sem resposta: ${t.unavailable.joinToString()}", color = Amber, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 8.dp))
        }
        Spacer(Modifier.height(12.dp))
        Pills(listOf("go" to "Card Go", "corrida" to "Card corrida", "week" to "Semana"), null) { sheet = it }
    }
    sheet?.let { which ->
        when (which) {
            "week" -> TextSheet("Semana", { weeklyReport().text }) { sheet = null }
            else -> TextSheet(if (which == "go") "Card Go" else "Card corrida", { todayCard(which).text }) { sheet = null }
        }
    }
}

private fun launchStatus(ui: Ui, id: String, status: String, rollback: () -> Unit) {
    ui.scope.launch {
        try { ui.api.taskStatus(id, status) } catch (e: ApiError) {
            rollback()
            ui.say(e.message ?: "Não consegui marcar a tarefa")
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun TextSheet(title: String, load: suspend Api.() -> String, onClose: () -> Unit) {
    val ui = LocalUi.current
    var retry by remember { mutableIntStateOf(0) }
    var result by remember { mutableStateOf<Result<String>?>(null) }
    LaunchedEffect(retry) { result = null; result = runCatching { ui.api.load() } }
    ModalBottomSheet(onClose, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = false), containerColor = Bg2) {
        Column(Modifier.padding(horizontal = 24.dp).padding(bottom = 32.dp).verticalScroll(rememberScrollState())) {
            Text(title, style = MaterialTheme.typography.titleLarge, color = Fg)
            Spacer(Modifier.height(12.dp))
            val r = result
            when {
                r == null -> Spinner()
                r.isSuccess -> Text(r.getOrThrow(), color = Fg, style = MaterialTheme.typography.bodyLarge)
                else -> {
                    Text("Indisponível agora.", color = Danger)
                    TextButton({ retry++ }) { Text("Tentar de novo") }
                }
            }
        }
    }
}

// ---- Dinheiro ---------------------------------------------------------------------------

@Composable
fun FinanceSummaryCard(ym: YearMonth) = LoadedCard("Resumo do mês", key = ym, load = { financeSummary(ym.year, ym.monthValue) }) { s ->
    Panel(glow = if (s.balance < 0) Danger else Mint) {
        Text("SALDO DO MÊS", style = MaterialTheme.typography.labelSmall, color = Fg2)
        Text(money(s.balance), style = MaterialTheme.typography.displaySmall, color = if (s.balance < 0) Danger else Fg)
        Spacer(Modifier.height(10.dp))
        Row {
            Column(Modifier.weight(1f)) {
                Text("Entradas", color = Fg3, style = MaterialTheme.typography.labelMedium)
                Text(money(s.income), color = Mint)
            }
            Column(Modifier.weight(1f)) {
                Text("Saídas", color = Fg3, style = MaterialTheme.typography.labelMedium)
                Text(money(s.expense), color = Fg)
            }
        }
        if (s.pending > 0) Text("${s.pending} pendentes", color = Amber, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 8.dp))
        s.top.take(3).forEach {
            Row(Modifier.padding(top = 6.dp)) {
                Text(it.category, color = Fg2, modifier = Modifier.weight(1f))
                Text(money(it.cents), color = Fg)
            }
        }
    }
}

@Composable
fun BillsCard(ym: YearMonth) = LoadedCard("Contas a pagar", key = ym, load = { bills(ym.year, ym.monthValue) }) { b ->
    val ui = LocalUi.current
    Section("Contas a pagar")
    Panel(padding = 12.dp) {
        if (b.bills.isEmpty()) Empty(Icons.Filled.CheckCircle, "Nenhuma conta em aberto")
        b.bills.forEach { bill -> BillRow(bill, "bill:${bill.id}" in ui.busy) { ui.run("bill:${bill.id}") { payBill(bill.id) } } }
    }
}

@Composable
private fun BillRow(bill: Bill, busy: Boolean, onPay: () -> Unit) {
    val due = bill.due?.let { runCatching { LocalDate.parse(it) }.getOrNull() }
    ListRow(Icons.AutoMirrored.Filled.ReceiptLong, Amber, bill.description, due?.let { "Vence ${dayLabel(it).lowercase()}" } ?: bill.due) {
        Text(money(bill.cents), color = Fg, style = MaterialTheme.typography.titleSmall)
        if (busy) Spinner(16) else TextButton(onPay) { Text("Pagar") }
    }
}

@Composable
fun CardsCard(ym: YearMonth) = LoadedCard("Cartões", key = ym, load = { cards(ym.year, ym.monthValue) }) { c ->
    if (c.cards.isEmpty()) return@LoadedCard
    Section("Cartões")
    Panel { c.cards.forEach { CardRow(it) } }
}

@Composable
private fun CardRow(card: CardInfo) {
    val f = usedFraction(card.usedPct)
    val tint = when { f == null -> Fg3; f >= 0.9f -> Danger; f >= 0.7f -> Amber; else -> Mint }
    val due = card.due?.let { runCatching { LocalDate.parse(it) }.getOrNull() }
    Column(Modifier.padding(vertical = 8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Filled.CreditCard, null, tint = tint)
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(card.name, color = Fg)
                due?.let { Text("Fatura vence ${dayLabel(it).lowercase()}", color = Fg3, style = MaterialTheme.typography.bodySmall) }
            }
            Text(money(card.invoice), color = Fg, style = MaterialTheme.typography.titleSmall)
        }
        if (f != null) {
            Spacer(Modifier.height(8.dp))
            val label = "${(f * 100).roundToInt()}% do limite usado"
            Box(Modifier.fillMaxWidth().height(8.dp).clip(PillShape).background(Bg3).semantics { contentDescription = label }) {
                Box(Modifier.fillMaxWidth(f).height(8.dp).clip(PillShape).background(tint))
            }
            Text(label, color = tint, style = MaterialTheme.typography.labelMedium, modifier = Modifier.padding(top = 4.dp))
        }
    }
}

// ---- Saúde ------------------------------------------------------------------------------

@Composable
fun HealthCard() = LoadedCard("Saúde", load = { examAlerts() }) { a ->
    if (a.items.isEmpty()) return@LoadedCard
    Section("Saúde · exames fora da faixa")
    Panel(padding = 12.dp) { a.items.forEach { ExamRow(it) } }
}

@Composable
private fun ExamRow(e: ExamAlert) {
    val high = e.flag == "alto"
    val word = examFlagLabel(e.flag)
    ListRow(if (high) Icons.Filled.ArrowUpward else Icons.Filled.ArrowDownward, Danger, e.name,
        listOfNotNull(examRange(e), e.day).joinToString(" · ")) {
        Column(horizontalAlignment = Alignment.End) {
            Text(examValue(e), color = Fg, style = MaterialTheme.typography.titleSmall)
            Text(word, color = Danger, style = MaterialTheme.typography.labelMedium)
        }
    }
}

// ---- Sistema ----------------------------------------------------------------------------

/** Keeps [Ui.sysErrors] fresh (cached read, no refresh) for the badge; silent when it fails or 404s. */
@Composable
fun SystemBadgeLoader() {
    val ui = LocalUi.current
    LaunchedEffect(ui.revision) {
        ui.sysErrors = runCatching { diagErrors(ui.api.diagnostics(false)) }.getOrDefault(0)
    }
}

private fun statusIcon(s: String): ImageVector = when (s) {
    "ok" -> Icons.Filled.CheckCircle
    "off" -> Icons.Filled.PowerSettingsNew
    "degraded" -> Icons.Filled.Warning
    else -> Icons.Filled.Error
}

private fun statusTint(s: String): Color = when (s) {
    "ok" -> Mint
    "off" -> Fg3
    "degraded" -> Amber
    else -> Danger
}

/** Inline notice for Início when something is in error; null-safe and silent otherwise. */
@Composable
fun SystemNotice(onOpen: () -> Unit) {
    val n = LocalUi.current.sysErrors
    if (n <= 0) return
    Panel(glow = Danger, padding = 14.dp, onClick = onOpen) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Filled.Error, null, tint = Danger)
            Spacer(Modifier.width(12.dp))
            Text(if (n == 1) "1 integração com erro" else "$n integrações com erro", color = Fg, modifier = Modifier.weight(1f))
            Text("Ver", color = Cyan, style = MaterialTheme.typography.labelLarge)
        }
    }
}

@Composable
fun SystemScreen(onBack: () -> Unit) {
    var showOff by rememberSaveable { mutableStateOf(false) }
    Row(verticalAlignment = Alignment.CenterVertically) {
        RoundButton(Icons.AutoMirrored.Filled.ArrowBack, "Voltar", Fg2, onClick = onBack)
        Text("Sistema", style = MaterialTheme.typography.titleLarge, color = Fg, modifier = Modifier.padding(start = 12.dp).weight(1f))
        val ui = LocalUi.current
        RoundButton(Icons.Filled.Refresh, "Verificar de novo", Cyan) { ui.changed() }
    }
    LoadedCard("Servidor", load = { serverStatus() }) { s ->
        Panel(glow = if (s.ok) Mint else Danger, padding = 16.dp) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(if (s.ok) Icons.Filled.MonitorHeart else Icons.Filled.Warning, null, tint = if (s.ok) Mint else Danger)
                Spacer(Modifier.width(12.dp))
                Column {
                    Text(if (s.ok) "Servidor ok" else "Servidor com problema", color = Fg, style = MaterialTheme.typography.titleSmall)
                    if (s.summary.isNotBlank()) Text(s.summary, color = Fg2, style = MaterialTheme.typography.bodySmall)
                }
            }
            s.problems.forEach { Text("• $it", color = Danger, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 4.dp)) }
        }
    }
    LoadedCard("Diagnóstico", load = { diagnostics(true) }, onMissing = {
        Panel { Empty(Icons.Filled.MonitorHeart, "Diagnóstico não disponível neste servidor") }
    }) { d -> DiagnosticsList(d, showOff) { showOff = !showOff } }
}

@Composable
private fun DiagnosticsList(d: Diagnostics, showOff: Boolean, toggleOff: () -> Unit) {
    val (off, active) = sortDiagnostics(d.items).partition { it.status == "off" }
    Text(diagSummary(d), color = Fg, style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(start = 4.dp))
    Panel(padding = 12.dp) {
        if (active.isEmpty()) Empty(Icons.Filled.CheckCircle, "Nada para mostrar")
        active.forEach { DiagRow(it) }
    }
    if (off.isNotEmpty()) {
        Text(
            if (showOff) "Ocultar desligados (${off.size})" else "Desligados (${off.size})",
            color = Cyan, style = MaterialTheme.typography.labelLarge,
            modifier = Modifier.clip(PillShape).clickable(onClick = toggleOff).padding(horizontal = 10.dp, vertical = 8.dp),
        )
        if (showOff) Panel(padding = 12.dp) { off.forEach { DiagRow(it) } }
    }
}

@Composable
private fun DiagRow(i: DiagItem) {
    val tint = statusTint(i.status)
    val word = diagStatusWord(i.status)
    Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), verticalAlignment = Alignment.Top) {
        Icon(statusIcon(i.status), word, tint = tint)
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Row {
                Text(i.label.ifBlank { i.key }, color = Fg, modifier = Modifier.weight(1f))
                Text(word, color = tint, style = MaterialTheme.typography.labelMedium)
            }
            if (i.reason.isNotBlank()) Text(i.reason, color = Fg2, style = MaterialTheme.typography.bodySmall)
            if (i.hint.isNotBlank()) Text(i.hint, color = Fg3, style = MaterialTheme.typography.bodySmall, fontFamily = FontFamily.Monospace)
        }
    }
}
