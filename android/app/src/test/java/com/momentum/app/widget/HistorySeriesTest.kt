package com.momentum.app.widget

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate

/** The history widget's pure parts: ranges, the server's series (server/series.py), fitting it into pixel columns. */
class HistorySeriesTest {
    private val week = """{"range": "week", "days": 7, "from": "2026-11-22", "to": "2026-11-29", "timezone": "Europe/Berlin",
        "values": [0, 0, 200, 200, 50, 50, 50, 150], "current": 150, "change": 150, "ranked": true, "extra": 1}"""

    @Test
    fun rangesAndUnknownKeys() {
        assertEquals(listOf("week" to 7, "month" to 30, "year" to 365), HistoryRange.entries.map { it.key to it.days })
        assertEquals(HistoryRange.Year, HistoryRange.of("year"))
        assertEquals(HistoryRange.Week, HistoryRange.of(null))
        assertEquals(HistoryRange.Week, HistoryRange.of("decade"))
    }

    @Test
    fun parsesTheServersSeriesAndRefusesBrokenOnes() {
        val s = HistorySeries.parse(week)
        assertNotNull(s)
        s!!
        assertEquals(8, s.values.size)
        assertEquals(150.0, s.change, 0.0)
        assertTrue(s.ranked)
        assertNull(HistorySeries.parse(null))
        assertNull(HistorySeries.parse("not json"))
        assertNull(HistorySeries.parse("""{"error": "Unknown range"}"""))
        // one value per day from `from` to `to`, or it's no series
        assertNull(HistorySeries.parse(week.replace("\"from\": \"2026-11-22\"", "\"from\": \"2026-11-21\"")))
        assertNull(HistorySeries.parse(week.replace("\"to\": \"2026-11-29\"", "\"to\": \"someday\"")))
        assertNull(HistorySeries.parse(week.replace("[0, 0, 200, 200, 50, 50, 50, 150]", "[]")))
        // free score: ranked false
        assertFalse(HistorySeries.parse(week.replace("\"ranked\": true", "\"ranked\": false"))!!.ranked)
    }

    @Test
    fun todaysPointIsTheCurrentValueAndDaysMoveOn() {
        val s = HistorySeries.parse(week)!!
        // a tap since the fetch: the last point follows the state, the change with it
        val tapped = HistorySeries.withCurrent(s, 250.0, LocalDate.parse("2026-11-29"))
        assertEquals(listOf(0.0, 0.0, 200.0, 200.0, 50.0, 50.0, 50.0, 250.0), tapped.values)
        assertEquals(250.0, tapped.change, 0.0)
        assertEquals("2026-11-22", tapped.from)
        // no state: as fetched
        assertEquals(s.values, HistorySeries.withCurrent(s, null, LocalDate.parse("2026-11-29")).values)
        // two days later, still offline: the range moves on, the days in between keep the last known value
        val later = HistorySeries.withCurrent(s, 120.0, LocalDate.parse("2026-12-01"))
        assertEquals("2026-11-24" to "2026-12-01", later.from to later.to)
        assertEquals(listOf(200.0, 200.0, 50.0, 50.0, 50.0, 150.0, 150.0, 120.0), later.values)
        assertEquals(-80.0, later.change, 0.0)
        // a long time later: flat until today
        val much = HistorySeries.withCurrent(s, 90.0, LocalDate.parse("2027-02-01"))
        assertEquals(List(7) { 150.0 } + 90.0, much.values)
        assertEquals("2027-01-25", much.from)
    }

    @Test
    fun aYearSqueezedIntoColumnsKeepsItsPeaks() {
        val year = List(366) { if (it == 100) 5000.0 else it.toDouble() }
        val cols = HistorySeries.columns(year, 150)
        assertEquals(150, cols.size)
        assertEquals(5000.0, cols.maxOf { it.high }, 0.0)              // a one-day spike survives
        assertEquals(0.0, cols.first().low, 0.0)
        assertEquals(365.0, cols.last().high, 0.0)                     // ends at today's value
        // neighbouring columns touch: no gaps in the line
        for (i in 1 until cols.size) assertTrue(cols[i].low <= cols[i - 1].high && cols[i].high >= cols[i - 1].low)
    }

    @Test
    fun aWeekStretchedOverColumnsIsAStraightLineBetweenDays() {
        val cols = HistorySeries.columns(listOf(0.0, 100.0), 4)
        assertEquals(listOf(0.0 to 25.0, 25.0 to 50.0, 50.0 to 75.0, 75.0 to 100.0), cols.map { it.low to it.high })
        assertEquals(List(5) { Column(7.0, 7.0) }, HistorySeries.columns(listOf(7.0), 5))
        assertEquals(emptyList<Column>(), HistorySeries.columns(emptyList(), 5))
        assertEquals(emptyList<Column>(), HistorySeries.columns(listOf(1.0, 2.0), 0))
        // more columns than days and fewer: every column within the values
        for (n in listOf(3, 7, 8, 9, 31, 200)) {
            val c = HistorySeries.columns(listOf(10.0, 30.0, 20.0, 50.0, 40.0, 40.0, 0.0, 60.0), n)
            assertEquals(n, c.size)
            assertTrue(c.all { it.low >= 0.0 && it.high <= 60.0 && it.low <= it.high })
        }
    }

    @Test
    fun boundsAndRows() {
        // a new player: a flat 0 on the bottom
        val zero = HistorySeries.bounds(List(8) { 0.0 })
        assertEquals(0.0 to 1.0, zero)
        assertEquals(0, HistorySeries.row(0.0, zero, 40))
        // flat elsewhere: in the middle
        val flat = HistorySeries.bounds(List(8) { 500.0 })
        assertEquals(20, HistorySeries.row(500.0, flat, 41))
        // a range: room above and below, never under 0
        val b = HistorySeries.bounds(listOf(100.0, 200.0))
        assertTrue(b.first < 100.0 && b.first >= 0.0 && b.second > 200.0)
        assertEquals(0.0, HistorySeries.bounds(listOf(0.0, 1000.0)).first, 0.0)
        assertTrue(HistorySeries.row(100.0, b, 40) in 1..10)
        assertTrue(HistorySeries.row(200.0, b, 40) in 30..38)
        assertEquals(39, HistorySeries.row(1e9, b, 40))
        assertEquals(0, HistorySeries.row(-5.0, b, 40))
        // the next milestone widens the range
        assertTrue(HistorySeries.bounds(listOf(100.0, 200.0), 240.0).second > 240.0)
    }

    @Test
    fun theNextMilestoneOnlyWhenItsClose() {
        assertTrue(HistorySeries.showMark(listOf(100.0, 200.0), 240.0))
        assertTrue(HistorySeries.showMark(listOf(100.0, 300.0), 150.0))      // within: passed it before
        assertFalse(HistorySeries.showMark(listOf(100.0, 200.0), 1000.0))
        assertFalse(HistorySeries.showMark(listOf(100.0, 100.0), 120.0))     // flat: no scale for it
        assertFalse(HistorySeries.showMark(listOf(100.0, 200.0), null))
    }

    @Test
    fun ticksPerRange() {
        val s = HistorySeries.parse(week)!!
        assertEquals((1..6).map { it / 7.0 }, HistorySeries.ticks(s))
        val month = s.copy(range = "month", days = 30, from = "2026-10-30", values = List(31) { 0.0 })
        assertEquals(listOf(2, 9, 16, 23).map { it.toDouble() / 30 }, HistorySeries.ticks(month))      // weeks back from today
        val year = s.copy(range = "year", days = 365, from = "2025-11-29", values = List(366) { 0.0 })
        val ticks = HistorySeries.ticks(year)
        assertEquals(12, ticks.size)                                             // Dec 1st .. Nov 1st
        assertEquals(2 / 365.0, ticks.first(), 1e-12)                            // 2025-12-01
    }
}
