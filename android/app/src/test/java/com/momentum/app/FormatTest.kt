package com.momentum.app

import com.momentum.app.ui.De
import com.momentum.app.ui.En
import com.momentum.app.ui.Lang
import com.momentum.app.data.Rule
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Test

/** Numbers the app language's way: 128.200 / 128,200 (= the format tests in web/tests/unit/logic.test.ts). */
class FormatTest {
    @After
    fun reset() {
        numberLang = Lang.DE
    }

    @Test
    fun germanGrouping() {
        assertEquals("1.234.567", fmt(1234567.0, Lang.DE))
        assertEquals("128.200", fmt(128200.4, Lang.DE))
        assertEquals("-1.500", fmt(-1500.0, Lang.DE))
        assertEquals("999", fmt(999.0, Lang.DE))
        assertEquals("950", fmtShort(950.0, Lang.DE))
        assertEquals("9.999", fmtShort(9999.0, Lang.DE))
        assertEquals("12,3K", fmtShort(12_345.0, Lang.DE))
        assertEquals("4M", fmtShort(4_000_000.0, Lang.DE))
        assertEquals("1,3B", fmtShort(1_250_000_000.0, Lang.DE))
        assertEquals("0,9", fieldText(0.9, Lang.DE))
        assertEquals("12", fieldText(12.0, Lang.DE))
    }

    @Test
    fun englishGrouping() {
        assertEquals("128,200", fmt(128200.0, Lang.EN))
        assertEquals("1,234,567", fmt(1234567.0, Lang.EN))
        assertEquals("-1,500", fmt(-1500.0, Lang.EN))
        assertEquals("9,999", fmtShort(9999.0, Lang.EN))
        assertEquals("12.3K", fmtShort(12_345.0, Lang.EN))
        assertEquals("-12.3K", fmtShort(-12_345.0, Lang.EN))
        assertEquals("4M", fmtShort(4_000_000.0, Lang.EN))
        assertEquals("0.9", fieldText(0.9, Lang.EN))
        assertEquals(0.9, parseNum(fieldText(0.9, Lang.EN))!!, 1e-9)
        assertEquals(0.9, parseNum(fieldText(0.9, Lang.DE))!!, 1e-9)
    }

    @Test
    fun followsTheAppLanguage() {
        numberLang = Lang.EN
        assertEquals("12,800", fmt(12800.0))
        assertEquals("2,500", fmtVal(2500.0))
        assertEquals("−1,500", signed(-1500.0))
        assertEquals("12.3K", fmtShort(12_345.0))
        assertEquals("800 of 12,800 momentum left today", En.limitLeft(fmt(800.0), fmt(12800.0)))
        numberLang = Lang.DE
        assertEquals("12.800", fmt(12800.0))
        assertEquals("12,3K", fmtShort(12_345.0))
        assertEquals("Heute noch 1.700 von 12.800 Momentum möglich", De.limitLeft(fmt(1700.0), fmt(12800.0)))
        // a text with a number in it uses its own language, whatever the app shows
        numberLang = Lang.EN
        val linear = Rule(id = 1, kind = "acc", name = "Sport", icon = "star", mode = "linear", base = 100.0, param = 1500.0,
            minValue = 0.0, resetDays = 0, value = 100.0)
        assertEquals("linear · −1.500 pro Klick", De.modeHint(linear))
        assertEquals("linear · −1,500 per tap", En.modeHint(linear))
    }
}
