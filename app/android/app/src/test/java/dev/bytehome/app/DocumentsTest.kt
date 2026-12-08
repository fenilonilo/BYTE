package dev.bytehome.app

import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class DocumentsTest {
    private val json = Json { ignoreUnknownKeys = true; explicitNulls = false }

    @Test fun statusWordsMatchThePanel() {
        assertEquals("na fila", statusWord("queued"))
        assertEquals("escrevendo", statusWord("working"))
        assertEquals("pronto", statusWord("ready"))
        assertEquals("falhou", statusWord("failed"))
        assertEquals("?", statusWord("other"))
    }

    @Test fun documentsDecode() {
        val d = json.decodeFromString<Documents>(
            """{"documents":[{"id":"0123456789ab","title":"t","status":"ready","created":"2026-12-05T10:00:00-03:00","reason":"","has_pdf":true}]}""",
        )
        assertEquals("0123456789ab", d.documents[0].id)
        assertTrue(d.documents[0].hasPdf)
        assertEquals("ready", d.documents[0].status)
    }
}
