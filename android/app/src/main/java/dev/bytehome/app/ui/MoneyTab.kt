package dev.bytehome.app.ui

import androidx.compose.foundation.background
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
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ReceiptLong
import androidx.compose.material.icons.filled.CalendarMonth
import androidx.compose.material.icons.filled.ChevronLeft
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import dev.bytehome.app.Expense
import dev.bytehome.app.money
import dev.bytehome.app.parseCents
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.time.LocalDate
import java.time.YearMonth
import java.time.format.DateTimeFormatter

/** Categories with their totals, largest first. Their order fixes each category's colour. */
fun categoryTotals(expenses: List<Expense>): List<Pair<String, Long>> =
    expenses.groupBy { it.category }.map { (cat, l) -> cat to l.sumOf { it.cents } }.sortedByDescending { it.second }

/** One bar split into the shares of [values], coloured by [Series]. */
@Composable
fun ShareBar(values: List<Long>) {
    val total = values.sum().coerceAtLeast(1)
    Row(Modifier.fillMaxWidth().height(10.dp).clip(PillShape).background(Bg3), horizontalArrangement = Arrangement.spacedBy(2.dp)) {
        values.forEachIndexed { i, v ->
            if (v > 0) Box(Modifier.weight(v.toFloat() / total).height(10.dp).background(Series[i % Series.size]))
        }
    }
}

@Composable
fun MoneyTab() {
    val ui = LocalUi.current
    var month by rememberSaveable { mutableStateOf(YearMonth.now().toString()) }
    var adding by remember { mutableStateOf(false) }
    var known by remember { mutableStateOf(emptyList<String>()) }
    val ym = YearMonth.parse(month)
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        RoundButton(Icons.Filled.ChevronLeft, "Mês anterior", Fg2) { month = ym.minusMonths(1).toString() }
        Text(
            ym.format(DateTimeFormatter.ofPattern("MMMM yyyy", PtBr)).replaceFirstChar { it.uppercase() },
            style = MaterialTheme.typography.titleMedium, color = Fg, textAlign = TextAlign.Center, modifier = Modifier.weight(1f),
        )
        RoundButton(Icons.Filled.ChevronRight, "Próximo mês", Fg2) { month = ym.plusMonths(1).toString() }
    }
    FinanceSummaryCard(ym)
    BillsCard(ym)
    CardsCard(ym)
    Loaded(key = month, load = { expenses(ym.year, ym.monthValue) }) { e ->
        val cats = categoryTotals(e.expenses)
        androidx.compose.runtime.SideEffect { known = cats.map { it.first } }
        val color = cats.mapIndexed { i, (cat, _) -> cat to Series[i % Series.size] }.toMap()
        Panel(glow = Cyan) {
            Text("TOTAL DO MÊS", style = MaterialTheme.typography.labelSmall, color = Fg2)
            Text(money(e.totalCents), style = MaterialTheme.typography.displaySmall, color = Fg)
            Text("${e.expenses.size} lançamentos", color = Fg3, style = MaterialTheme.typography.bodySmall)
            if (cats.isNotEmpty()) {
                Spacer(Modifier.height(16.dp))
                ShareBar(cats.map { it.second })
                Spacer(Modifier.height(12.dp))
                cats.forEach { (cat, cents) ->
                    Row(Modifier.padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                        Box(Modifier.size(10.dp).clip(CircleShape).background(color.getValue(cat)))
                        Spacer(Modifier.width(10.dp))
                        Text(cat, color = Fg, modifier = Modifier.weight(1f))
                        Text("${cents * 100 / e.totalCents.coerceAtLeast(1)}%", color = Fg3, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(end = 12.dp))
                        Text(money(cents), color = Fg)
                    }
                }
            }
        }
        Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            Text("Lançamentos", style = MaterialTheme.typography.titleMedium, color = Fg, modifier = Modifier.weight(1f).padding(start = 4.dp))
            AddButton("Gasto") { adding = true }
        }
        Panel(padding = 12.dp) {
            if (e.expenses.isEmpty()) Empty(Icons.AutoMirrored.Filled.ReceiptLong, "Nada lançado neste mês")
            e.expenses.groupBy { it.date }.toSortedMap(compareByDescending { it }).forEach { (date, items) ->
                val day = runCatching { LocalDate.parse(date) }.getOrNull()
                Text((day?.let(::dayLabel) ?: date).uppercase(), style = MaterialTheme.typography.labelSmall, color = Fg3, modifier = Modifier.padding(start = 4.dp, top = 10.dp, bottom = 2.dp))
                items.forEach { x ->
                    ListRow(Icons.AutoMirrored.Filled.ReceiptLong, color[x.category] ?: Cyan, x.description, x.category) {
                        Text(money(x.cents), color = Fg, style = MaterialTheme.typography.titleSmall)
                    }
                }
            }
        }
    }
    if (adding) ExpenseDialog(known, onClose = { adding = false }) { cents, category, description, date ->
        ui.run {
            addExpense(buildJsonObject {
                put("amount_cents", cents); put("category", category); put("description", description); put("date", date.toString())
            })
        }
    }
}

@Composable
private fun ExpenseDialog(categories: List<String>, onClose: () -> Unit, onSave: (Long, String, String, LocalDate) -> Unit) {
    var amount by remember { mutableStateOf("") }
    var category by remember { mutableStateOf("") }
    var description by remember { mutableStateOf("") }
    var date by remember { mutableStateOf(LocalDate.now()) }
    var picking by remember { mutableStateOf(false) }
    val cents = parseCents(amount)
    AlertDialog(
        onDismissRequest = onClose, containerColor = Bg2, title = { Text("Novo gasto") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                OutlinedTextField(
                    amount, { amount = it.take(16) }, Modifier.fillMaxWidth(), singleLine = true,
                    label = { Text("Valor") }, prefix = { Text("R$ ") }, textStyle = MaterialTheme.typography.headlineSmall,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                    isError = amount.isNotBlank() && cents == null,
                )
                OutlinedTextField(description, { description = it.take(200) }, Modifier.fillMaxWidth(), label = { Text("Descrição") }, singleLine = true)
                OutlinedTextField(category, { category = it.take(60) }, Modifier.fillMaxWidth(), label = { Text("Categoria") }, singleLine = true)
                if (categories.isNotEmpty()) Pills(categories.map { it to it }, category) { category = it }
                FieldButton(Icons.Filled.CalendarMonth, dayLabel(date), Modifier.fillMaxWidth()) { picking = true }
                Text("O Byte pede confirmação antes de lançar.", color = Fg3, style = MaterialTheme.typography.bodySmall)
            }
        },
        confirmButton = {
            TextButton({ onSave(cents!!, category.trim(), description.trim(), date); onClose() },
                enabled = cents != null && category.isNotBlank() && description.isNotBlank()) { Text("Lançar") }
        },
        dismissButton = { TextButton(onClose) { Text("Cancelar", color = Fg2) } },
    )
    if (picking) PickDate(date, { picking = false }) { date = it }
}
