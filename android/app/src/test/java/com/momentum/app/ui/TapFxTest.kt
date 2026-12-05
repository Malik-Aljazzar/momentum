package com.momentum.app.ui

import com.momentum.app.data.DailyLimit
import com.momentum.app.data.Rule
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The tap effects' math; the same cases as web/tests/unit/tapfx.test.ts. */
class TapFxTest {
    private val limit = DailyLimit(cap = 1000.0, gained = 0.0, remaining = 1000.0)
    private fun rule(kind: String) = Rule(1, kind, "Sport", "star", "constant", 100.0, 0.0, 0.0, 0, 100.0)

    @Test
    fun theBarsFractionIsTodaysGainOfTheLimitNoLimitCountsAsFull() {
        assertEquals(.25, TapFx.fraction(limit.copy(gained = 250.0)), 0.0)
        assertEquals(1.0, TapFx.fraction(limit.copy(gained = 1200.0)), 0.0)
        assertEquals(0.0, TapFx.fraction(limit.copy(gained = -5.0)), 0.0)
        assertEquals(1.0, TapFx.fraction(limit.copy(cap = 0.0)), 0.0)
    }

    @Test
    fun segmentsFillInQuartersNeverSmoothly() {
        // +100 of 1000 on 16 segments = 1.6 segments: one full, the next half (1.6 -> 1.5)
        assertEquals(listOf(1.0, .5, 0.0), TapFx.segmentFills(.1, 16).take(3))
        assertEquals(listOf(0.0, 0.0, 0.0, 0.0), TapFx.segmentFills(0.0, 4))
        assertEquals(listOf(1.0, 1.0, 1.0, 1.0), TapFx.segmentFills(1.0, 4))
        assertEquals(listOf(1.0, 0.0, 0.0, 0.0), TapFx.segmentFills(.3, 4))          // 1.2 segments: not yet a quarter more
        assertEquals(listOf(1.0, .25, 0.0, 0.0), TapFx.segmentFills(.32, 4))        // 1.28 segments -> 1 + one quarter
        assertEquals(listOf(1.0, 1.0, 0.0, 0.0), TapFx.segmentFills(.5 - 1e-12, 4)) // float noise under a boundary reaches it
        assertEquals(listOf(1.0, 1.0, 1.0, 1.0), TapFx.segmentFills(2.0, 4))
        assertEquals(listOf(1.0, 1.0), TapFx.segmentFills(.1, 20).filter { it > 0 })
        // the bar animates in floats: 0.1f still lands on the same steps
        assertEquals(TapFx.segmentFills(.1, 16), TapFx.segmentFills(.1f.toDouble(), 16))
    }

    @Test
    fun wholeSegmentsLitAndTheOneTheEdgeIsIn() {
        assertEquals(1, TapFx.fullSegments(.1, 16))
        assertEquals(2, TapFx.fullSegments(.125, 16))
        assertEquals(16, TapFx.fullSegments(1.0, 16))
        assertEquals(0, TapFx.fullSegments(-1.0, 16))
        assertEquals(1, TapFx.headSegment(TapFx.segmentFills(.1, 16)))
        assertEquals(1, TapFx.headSegment(TapFx.segmentFills(.125, 16)))
        assertEquals(-1, TapFx.headSegment(TapFx.segmentFills(0.0, 16)))
    }

    @Test
    fun theFillEasesOutAndEndsExactlyAtTheValue() {
        assertEquals(0f, TapFx.easeOut(0f), 0f)
        assertEquals(1f, TapFx.easeOut(1f), 0f)
        assertTrue(TapFx.easeOut(.5f) > .8f)
    }

    @Test
    fun whichTapReachesTheBarAcceleratorsInTheCompetition() {
        val after = limit.copy(gained = 950.0, remaining = 50.0)
        assertEquals(LimitKick(1, full = false), TapFx.kick(rule("acc"), true, after, 1))
        assertEquals(LimitKick(1, full = true), TapFx.kick(rule("acc"), true, limit.copy(gained = 1000.0, remaining = 0.0), 1))  // filled up
        assertEquals(LimitKick(1, full = true), TapFx.kick(rule("acc"), true, null, 1))                                       // refused
        assertNull(TapFx.kick(rule("dec"), true, after, 1))          // not on the bar's side
        assertNull(TapFx.kick(rule("acc"), false, after, 1))         // no daily limit
    }

    @Test
    fun theShakeStaysOnThePixelGridAndEndsStill() {
        assertEquals(0 to 0, TapFx.shake(TapFx.SHAKE_MS.toFloat(), false))
        assertEquals(0 to 0, TapFx.shake(-1f, true))
        assertEquals(2 to 0, TapFx.shake(0f, false))
        assertEquals(3 to 0, TapFx.shake(0f, true))
        assertEquals(-2 to 1, TapFx.shake(61f, false))
        assertEquals(TapFx.SHAKE.size, TapFx.SHAKE_FULL.size)
        assertEquals(0 to 0, TapFx.SHAKE.last())
        for (ms in 0 until TapFx.SHAKE_MS step 7) {
            val (x, y) = TapFx.shake(ms.toFloat(), true)
            assertTrue(kotlin.math.abs(x) <= 3 && kotlin.math.abs(y) <= 1)
            val (lx, ly) = TapFx.shake(ms.toFloat(), false)
            assertTrue(kotlin.math.abs(lx) <= 2 && kotlin.math.abs(ly) <= 1)
        }
    }

    @Test
    fun thePopPopsInBiggerThenStaysAtItsSize() {
        assertEquals(.6f, TapFx.popScale(0f), 1e-4f)
        assertEquals(1.2f, TapFx.popScale(.135f), 1e-4f)
        assertEquals(1f, TapFx.popScale(.3f), 1e-4f)
        assertEquals(1f, TapFx.popScale(1f), 0f)
    }
}
