package dev.bytehome.app

import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class Round2Test {
    private val json = Json { ignoreUnknownKeys = true; explicitNulls = false }

    @Test fun todayDecodesLeniently() {
        val t = json.decodeFromString<Today>(
            """{"date":"2026-12-04","extra":1,"items":[{"time":null,"kind":"task","title":"Correr","status":"Feita","id":"p1","x":2},
            {"time":"09:00","kind":"event","title":"Dentista","detail":null}],"unavailable":["notion"]}""",
        )
        assertEquals(2, t.items.size)
        assertNull(t.items[0].time)
        assertEquals("p1", t.items[0].id)
        assertEquals(listOf("notion"), t.unavailable)
        assertEquals(emptyList<TodayItem>(), json.decodeFromString<Today>("{}").items)
    }

    @Test fun taskStatusIsOptimisticAndToggles() {
        val items = listOf(TodayItem(kind = "task", id = "a", status = "Planejada"), TodayItem(kind = "event", id = "a"))
        val out = withTaskStatus(items, "a", "Feita")
        assertEquals("Feita", out[0].status)
        assertNull(out[1].status)
        assertEquals("Planejada", nextTaskStatus("Feita", "Feita"))
        assertEquals("Furou", nextTaskStatus("Feita", "Furou"))
    }

    @Test fun financeDecodes() {
        val s = json.decodeFromString<FinanceSummary>(
            """{"income_cents":500000,"expense_cents":120050,"balance_cents":379950,"pending_count":2,"top":[{"category":"Mercado","cents":9000}]}""",
        )
        assertEquals(379950L, s.balance)
        assertEquals("Mercado", s.top[0].category)
        val b = json.decodeFromString<Bills>("""{"bills":[{"id":"b1","description":"Luz","amount_cents":15000,"due":"2026-12-10"}]}""")
        assertEquals("b1", b.bills[0].id)
        val c = json.decodeFromString<Cards>("""{"cards":[{"name":"Nu","invoice_cents":100,"due":null,"used_pct":null}]}""")
        assertNull(c.cards[0].usedPct)
    }

    @Test fun usedFractionClamps() {
        assertNull(usedFraction(null))
        assertEquals(0.42f, usedFraction(42.0)!!, 0.001f)
        assertEquals(1f, usedFraction(180.0)!!, 0.001f)
        assertEquals(0f, usedFraction(-3.0)!!, 0.001f)
        assertNull(usedFraction(Double.NaN))
    }

    @Test fun examsRenderNumbersOrStrings() {
        val a = json.decodeFromString<ExamAlerts>(
            """{"items":[{"name":"Glicose","value":110,"unit":"mg/dL","ref_min":70,"ref_max":99,"day":"2026-11-02","flag":"alto"},
            {"name":"Ferritina","value":"8,5","unit":null,"ref_min":null,"ref_max":"20","flag":"baixo"}]}""",
        ).items
        assertEquals("110 mg/dL", examValue(a[0]))
        assertEquals("ref. 70–99", examRange(a[0]))
        assertEquals("8,5", examValue(a[1]))
        assertEquals("ref. até 20", examRange(a[1]))
        assertEquals("Alto", examFlagLabel("alto"))
    }

    @Test fun diagnosticsSortAndCount() {
        val d = json.decodeFromString<Diagnostics>(
            """{"checked_at":"x","ok":false,"unknown":1,"items":[{"key":"a","label":"A","status":"off"},{"key":"b","status":"ok"},
            {"key":"c","status":"degraded","reason":"1 de 2"},{"key":"d","status":"error","reason":"401","hint":"BYTE_X"},{"key":"e","status":"weird"}]}""",
        )
        assertEquals(listOf("d", "c", "b", "a", "e"), sortDiagnostics(d.items).map { it.key })
        assertEquals(1, diagErrors(d))
        assertEquals("2 problemas", diagSummary(d))
        assertEquals("Sistema ok", diagSummary(Diagnostics()))
        assertEquals("Com erro", diagStatusWord("error"))
        assertEquals("", d.items[0].reason)
    }

    @Test fun serverStatusDecodes() {
        val s = json.decodeFromString<ServerStatus>("""{"ok":false,"summary":"disco cheio","problems":["/ 95%"]}""")
        assertEquals(listOf("/ 95%"), s.problems)
    }
}
