package com.momentum.app.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.DataInputStream
import java.io.File

/** One of the Nine: nine titles with colours, creature sheets and texts in both languages (= web/tests/unit/nine.test.ts). */
class NineTest {
    private fun pngSize(f: File): Pair<Int, Int> = DataInputStream(f.inputStream()).use {
        it.skipBytes(16)
        it.readInt() to it.readInt()
    }

    @Test
    fun nineTitlesWithColoursThemesAndSheets() {
        assertEquals(listOf("goat", "larper", "hermes", "yapper", "charmeur", "gamemaster", "veteran", "clown", "supercharged"), NINE_KEYS)
        for (k in NINE_KEYS) {
            assertTrue(k, NINE_COLORS.containsKey(k))
            assertTrue(k, isBanner("nine_$k"))
            assertFalse(k, "nine_$k" in BANNERS)                  // never in the picker
            assertEquals(k, NINE_PX * NINE_FRAMES to NINE_PX, pngSize(File("../../pixelart/out/nine_$k/sheet.png")))
        }
    }

    @Test
    fun textsInBothLanguages() {
        for (L in listOf(De, En)) for (k in NINE_KEYS) {
            assertTrue(k, L.nineName(k).length > 2)
            assertTrue(k, L.nineLore(k).length > 40)
            assertTrue(k, L.nineHow(k).length > 15)
            assertTrue(k, "7" in L.nineUnit(k, 7.0))
            assertTrue(k, "1" in L.nineUnit(k, 1.0))
        }
        assertEquals("GOAT", De.nineName("goat"))
        assertEquals("3 comments", En.nineUnit("yapper", 3.0))
        assertEquals("Du: 12 Posts · Platz 4 weltweit", De.nineMine("12 Posts", 4))
        assertEquals("3 of 10 votes needed", En.electionVotes(3, 10))
    }

    @Test
    fun oneDayNotOneDays() {
        assertEquals("1 day", En.nineUnit("veteran", 1.0))
        assertEquals("2 days", En.nineUnit("veteran", 2.0))
        assertEquals("1 Tag", De.nineUnit("veteran", 1.0))
        assertEquals("5 Tage", De.nineUnit("veteran", 5.0))
        val one = mapOf(
            "larper" to ("1 Stimme" to "1 vote"), "hermes" to ("1 Meldung" to "1 report"), "yapper" to ("1 Kommentar" to "1 comment"),
            "charmeur" to ("1 Like" to "1 like"), "gamemaster" to ("1 Abonnent" to "1 subscriber"), "clown" to ("1 Post" to "1 post"),
            "goat" to ("1 Momentum" to "1 momentum"), "supercharged" to ("+1 in 30 Tagen" to "+1 in 30 days"),
        )
        for ((k, texts) in one) {
            assertEquals(texts.first, De.nineUnit(k, 1.0))
            assertEquals(texts.second, En.nineUnit(k, 1.0))
        }
        // big numbers in the text's own language
        assertEquals("128,200 momentum", En.nineUnit("goat", 128200.0))
        assertEquals("128.200 Momentum", De.nineUnit("goat", 128200.0))
        assertEquals("+12,800 in 30 days", En.nineUnit("supercharged", 12800.0))
    }
}
