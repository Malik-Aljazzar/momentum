package com.momentum.app.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.time.Instant

/** When the daily limit starts over (0:00 Berlin for everyone); the same cases as web/tests/unit/chattime.test.ts. */
class LimitResetTest {
    private val resets = "2026-12-14T23:00:00Z"                   // midnight in Berlin (winter time)
    private val now = Instant.parse("2026-12-14T17:30:00Z")

    @Test fun midnightForBerlin() =
        assertEquals(LimitReset("00:00", tomorrow = false, midnight = true, hours = 5, minutes = 30), limitReset(resets, "Europe/Berlin", now))

    @Test fun theAfternoonInNewYork() =
        assertEquals(LimitReset("18:00", tomorrow = false, midnight = false, hours = 5, minutes = 30), limitReset(resets, "America/New_York", now))

    private val evening = Instant.parse("2026-12-14T10:00:00Z")      // 19:00 in Tokyo

    @Test fun tomorrowMorningInTokyoTheSameMorningAfterMidnight() {
        assertEquals(LimitReset("08:00", tomorrow = true, midnight = false, hours = 13, minutes = 0), limitReset(resets, "Asia/Tokyo", evening))
        assertEquals(false, limitReset(resets, "Asia/Tokyo", now)!!.tomorrow)          // 02:30 there
    }

    @Test fun needsATime() = assertNull(limitReset(null, "Europe/Berlin", now))

    @Test fun theSentenceNamesBerlinOnlyForOtherZones() {
        val de = stringsFor(Lang.DE)
        assertEquals("Neues Limit um Mitternacht – in 5 Std. 30 Min.", limitResetText(limitReset(resets, "Europe/Berlin", now)!!, de))
        assertEquals("Neues Limit für alle morgen um 08:00 Uhr deiner Zeit (Mitternacht in Berlin) – in 13 Std. 0 Min.",
            limitResetText(limitReset(resets, "Asia/Tokyo", evening)!!, de))
    }
}
