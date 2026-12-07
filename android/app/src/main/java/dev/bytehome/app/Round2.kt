package dev.bytehome.app

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive

/** Models and pure helpers for the round-2 cards: Hoje, Dinheiro, Saúde, Sistema. All fields lenient. */

@Serializable
data class TodayItem(
    val time: String? = null,
    val kind: String = "",
    val title: String = "",
    val detail: String? = null,
    val status: String? = null,
    val id: String? = null,
)

@Serializable
data class Today(
    val date: String = "",
    val items: List<TodayItem> = emptyList(),
    val unavailable: List<String> = emptyList(),
)

@Serializable data class TextCard(val text: String = "")

@Serializable
data class FinanceTop(val category: String = "", val cents: Long = 0)

@Serializable
data class FinanceSummary(
    @SerialName("income_cents") val income: Long = 0,
    @SerialName("expense_cents") val expense: Long = 0,
    @SerialName("balance_cents") val balance: Long = 0,
    @SerialName("pending_count") val pending: Int = 0,
    val top: List<FinanceTop> = emptyList(),
)

@Serializable
data class Bill(
    val id: String,
    val description: String = "",
    @SerialName("amount_cents") val cents: Long = 0,
    val due: String? = null,
)

@Serializable data class Bills(val bills: List<Bill> = emptyList())

@Serializable
data class CardInfo(
    val name: String = "",
    @SerialName("invoice_cents") val invoice: Long = 0,
    val due: String? = null,
    @SerialName("used_pct") val usedPct: Double? = null,
)

@Serializable data class Cards(val cards: List<CardInfo> = emptyList())

@Serializable
data class ExamAlert(
    val name: String = "",
    val value: JsonElement? = null,
    val unit: String? = null,
    @SerialName("ref_min") val refMin: JsonElement? = null,
    @SerialName("ref_max") val refMax: JsonElement? = null,
    val day: String? = null,
    val flag: String = "",
)

@Serializable data class ExamAlerts(val items: List<ExamAlert> = emptyList())

@Serializable
data class ServerStatus(val ok: Boolean = true, val summary: String = "", val problems: List<String> = emptyList())

@Serializable
data class DiagItem(
    val key: String = "",
    val label: String = "",
    val area: String = "",
    val status: String = "ok",
    val reason: String = "",
    val hint: String = "",
)

@Serializable
data class Diagnostics(
    @SerialName("checked_at") val checkedAt: String = "",
    val ok: Boolean = true,
    val items: List<DiagItem> = emptyList(),
)

val TASK_STATUSES = listOf("Feita", "Mínima", "Furou")

/** Items with [id] set to [status]; the optimistic update of a task chip. */
fun withTaskStatus(items: List<TodayItem>, id: String, status: String?): List<TodayItem> =
    items.map { if (it.id == id && it.kind == "task") it.copy(status = status) else it }

/** Tapping the chip that is already set clears it back to "Planejada". */
fun nextTaskStatus(current: String?, tapped: String): String = if (current == tapped) "Planejada" else tapped

private val DIAG_ORDER = listOf("error", "degraded", "ok", "off")

/** Problems first, then ok, then off; stable inside each group. */
fun sortDiagnostics(items: List<DiagItem>): List<DiagItem> =
    items.sortedBy { DIAG_ORDER.indexOf(it.status).let { i -> if (i < 0) DIAG_ORDER.size else i } }

fun diagErrors(d: Diagnostics): Int = d.items.count { it.status == "error" }

fun diagStatusWord(status: String): String = when (status) {
    "ok" -> "Funcionando"
    "off" -> "Desligado"
    "degraded" -> "Parcial"
    "error" -> "Com erro"
    else -> status
}

/** "Sistema ok" or "2 problemas" for the header chip. */
fun diagSummary(d: Diagnostics): String {
    val n = d.items.count { it.status == "error" || it.status == "degraded" }
    return when (n) { 0 -> "Sistema ok"; 1 -> "1 problema"; else -> "$n problemas" }
}

/** 0..100 for a progress bar; null when the server does not know the limit. */
fun usedFraction(pct: Double?): Float? = pct?.takeIf { it.isFinite() }?.coerceIn(0.0, 100.0)?.let { (it / 100).toFloat() }

fun examFlagLabel(flag: String): String = when (flag) {
    "alto" -> "Alto"
    "baixo" -> "Baixo"
    else -> flag.replaceFirstChar { it.uppercase() }
}

private fun JsonElement?.text(): String? =
    (this as? JsonPrimitive)?.takeIf { this !is JsonNull }?.content?.takeIf { it.isNotBlank() }

fun examValue(e: ExamAlert): String =
    listOfNotNull(e.value.text(), e.unit?.takeIf { it.isNotBlank() }).joinToString(" ").ifEmpty { "—" }

/** "ref. 70–99", "ref. até 99", "ref. a partir de 70" or null. */
fun examRange(e: ExamAlert): String? {
    val lo = e.refMin.text()
    val hi = e.refMax.text()
    return when {
        lo != null && hi != null -> "ref. $lo–$hi"
        hi != null -> "ref. até $hi"
        lo != null -> "ref. a partir de $lo"
        else -> null
    }
}
