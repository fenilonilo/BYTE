package dev.bytehome.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class FormatTest {
    @Test fun serverKeepsOnlyHttpsOrigins() {
        assertEquals("https://byte.tail1234.ts.net", normalizeServer(" https://Byte.tail1234.ts.net/api/v1/ "))
        assertEquals("https://byte.tail1234.ts.net", normalizeServer("byte.tail1234.ts.net"))
        assertEquals("https://100.64.0.5:8443", normalizeServer("https://100.64.0.5:8443"))
        assertNull(normalizeServer("http://byte.tail1234.ts.net"))
        assertNull(normalizeServer("https://user:pw@byte.ts.net"))
        assertNull(normalizeServer("https://byte.ts.net/other"))
        assertNull(normalizeServer("https://"))
    }

    @Test fun moneyIsBrazilian() {
        assertEquals("R$ 1.234,56", money(123456))
        assertEquals("R$ 0,05", money(5))
        assertEquals("-R$ 10,00", money(-1000))
    }

    @Test fun centsParseCommonForms() {
        assertEquals(1250L, parseCents("12,50"))
        assertEquals(1250L, parseCents("12.50"))
        assertEquals(123456L, parseCents("1.234,56"))
        assertEquals(1200L, parseCents("R$ 12"))
        assertEquals(150L, parseCents("1,5"))
        assertNull(parseCents("0"))
        assertNull(parseCents("abc"))
        assertNull(parseCents("-5"))
    }
}
