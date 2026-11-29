package com.momentum.app.ui

import com.momentum.app.data.ChatMessage
import com.momentum.app.data.MediaItem
import com.momentum.app.data.ReaderEnvelope
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test

/** Content reports (server/contentreports.py): what the app sends. */
class ContentReportTest {
    private val env = ReaderEnvelope(eph = "e", spk = "s", pv = "p", ct = "c")
    private fun photo(encrypted: Boolean) = MediaItem(1, "image", "/media/a", "/media/a_t", encrypted = encrypted, key = if (encrypted) "k" else null)

    @Test
    fun reasonsInTheSheetsOrder() {
        assertEquals(listOf("spam", "harassment", "sexual", "hate", "other"), REPORT_REASONS)
    }

    @Test
    fun aPostGoesWithItsIdAProfileWithItsName() {
        val post = contentReportBody(ReportTarget("post", 7), "spam", "  Werbung  ")
        assertEquals("post", post["kind"]!!.jsonPrimitive.content)
        assertEquals(7, post["id"]!!.jsonPrimitive.content.toInt())
        assertEquals("Werbung", post["text"]!!.jsonPrimitive.content)
        assertEquals("android", post["platform"]!!.jsonPrimitive.content)
        assertFalse("plain_text" in post)
        val user = contentReportBody(ReportTarget("user", username = "ann"), "hate", "x".repeat(2000))
        assertFalse("id" in user)
        assertEquals("ann", user["username"]!!.jsonPrimitive.content)
        assertEquals(REPORT_TEXT_MAX, user["text"]!!.jsonPrimitive.content.length)
    }

    @Test
    fun anEncryptedMessageBringsWhatThisPhoneOpened() {
        val m = ChatMessage(5, text = "Geheim", at = "", e2e = env, media = photo(true))
        val t = ReportTarget.message(m)
        assertEquals(true, t.e2e)
        assertEquals("Geheim", t.plainText)
        assertEquals(1, t.photo?.id)
        val body = contentReportBody(t, "sexual", "", openedPhotoId = 42)
        assertEquals("Geheim", body["plain_text"]!!.jsonPrimitive.content)
        assertEquals(JsonArray(listOf(JsonPrimitive(42))), body["media_ids"])
        // sealed here: nothing opened to send
        val sealed = ReportTarget.message(m.copy(sealed = true))
        assertNull(sealed.plainText)
        assertNull(sealed.photo)
        // a plain chat: the server has the message itself
        val plain = ReportTarget.message(ChatMessage(6, text = "Hallo", at = "", media = photo(false)))
        assertFalse(plain.e2e)
        val plainBody = contentReportBody(plain, "spam", "", openedPhotoId = 42)
        assertFalse("plain_text" in plainBody)
        assertFalse("media_ids" in plainBody)
    }

    @Test
    fun theOpenedPhotosType() {
        assertEquals("image/webp", imageType("RIFF0000WEBPVP8 ".toByteArray(Charsets.ISO_8859_1)))
        assertEquals("image/png", imageType(byteArrayOf(0x89.toByte(), 'P'.code.toByte(), 'N'.code.toByte(), 'G'.code.toByte(), 0)))
        assertEquals("image/jpeg", imageType(byteArrayOf(0xFF.toByte(), 0xD8.toByte(), 0xFF.toByte())))
    }
}
