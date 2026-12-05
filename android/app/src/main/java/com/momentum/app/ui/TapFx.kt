package com.momentum.app.ui

import android.os.Build
import android.view.HapticFeedbackConstants
import android.view.View
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.tween
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.clipRect
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import com.momentum.app.data.DailyLimit
import com.momentum.app.data.Rule
import kotlin.math.abs
import kotlin.math.floor

/** A tap that reached the daily-limit bar: it shakes (harder when nothing more fits today). */
data class LimitKick(val nonce: Long, val full: Boolean)

/**
 * What a tap on a rule does on screen besides the numbers (= web/src/tapfx.ts): the daily-limit bar fills live in
 * pixel steps (a segment in quarters, the segment being filled glints), shakes a little on the pixel grid and ticks a
 * segment at a time; nothing (more) fits today = a harder shake in orange. Only a real tap shakes and buzzes - a new
 * value from the server just settles there.
 */
object TapFx {
    /** the banner's bar has 16 segments (the limit sheet 20); each fills in quarters */
    const val LIMIT_SEGMENTS = 16
    const val FILL_STEPS = 4
    /** how long the bar takes to fill up to a tap's value (system animations off: at once, Compose's duration scale) */
    const val FILL_MS = 560
    /** the segment being filled while the bar fills (a light lime) */
    val HEAD = Color(0xFFE2FFC6)

    /** the shake's frames in dp (x, y), 60 ms each (= .limit-shake / .limit-shake.full in web/src/ui/theme.css) */
    const val SHAKE_FRAME_MS = 60
    val SHAKE = listOf(2 to 0, -2 to 1, 2 to -1, -2 to 0, 1 to 1, -1 to -1, 1 to 0, 0 to 0)
    val SHAKE_FULL = listOf(3 to 0, -3 to 1, 3 to -1, -3 to 0, 2 to 1, -2 to -1, 1 to 0, 0 to 0)
    val SHAKE_MS = SHAKE.size * SHAKE_FRAME_MS

    /** Today's share of the limit, 0..1 (no limit = full). */
    fun fraction(l: DailyLimit): Double = if (l.cap > 0) (l.gained / l.cap).coerceIn(0.0, 1.0) else 1.0

    /** Whole segments lit at a fraction (a hair under a boundary still counts as reached: float noise). */
    fun fullSegments(fraction: Double, segments: Int): Int = floor(fraction * segments + 1e-9).toInt().coerceIn(0, segments)

    /** Each segment's fill, 0..1 in steps of 1/steps (the bar fills in pixel steps, never smoothly). */
    fun segmentFills(fraction: Double, segments: Int, steps: Int = FILL_STEPS): List<Double> {
        val units = floor(fraction * segments * steps + 1e-9).toInt().coerceIn(0, segments * steps)
        return List(segments) { i -> (units - i * steps).coerceIn(0, steps).toDouble() / steps }
    }

    /** The segment the fill's edge is in (-1 = empty): it glints while the bar fills. */
    fun headSegment(fills: List<Double>): Int = fills.indexOfLast { it > 0 }

    /** Fast at first, then slowing down (the momentum counter's curve). */
    fun easeOut(k: Float): Float = 1f - (1f - k) * (1f - k) * (1f - k)

    /** What the limit bar does for a tap on [rule]: null = nothing (a decelerator, playing without the limit); `full` =
     *  nothing (more) fits today. [after] = the limit after the tap, null = refused (the limit was used up). */
    fun kick(rule: Rule, ranked: Boolean, after: DailyLimit?, nonce: Long): LimitKick? {
        if (!rule.isAcc || !ranked) return null
        return LimitKick(nonce, full = after == null || after.remaining < 1)
    }

    /** The shake's offset in dp [ms] into it (0, 0 before and after). */
    fun shake(ms: Float, full: Boolean): Pair<Int, Int> {
        val frames = if (full) SHAKE_FULL else SHAKE
        val i = floor(ms / SHAKE_FRAME_MS).toInt()
        return if (ms < 0 || i >= frames.size) 0 to 0 else frames[i]
    }

    /** The "+100" over a tapped card pops in a bit bigger, then rises at its size (= .pop's pop-in in theme.css:
     *  the first 30 % of its 900 ms). [p] = 0..1 through the float. */
    fun popScale(p: Float): Float = when {
        p < .135f -> .6f + .6f * (p / .135f)
        p < .3f -> 1.2f - .2f * ((p - .135f) / .165f)
        else -> 1f
    }

    /** Nothing (more) fits: a short refusing buzz (REJECT from Android 11, a long press's buzz before). */
    fun buzzFull(view: View) {
        view.performHapticFeedback(if (Build.VERSION.SDK_INT >= 30) HapticFeedbackConstants.REJECT else HapticFeedbackConstants.LONG_PRESS)
    }
}

private class Seen(var nonce: Long?)

/**
 * The daily-limit bar (rules banner, limit sheet; = LimitBar in web/src/screens/Rules.tsx): a tap that adds to it
 * ([kick]) fills it live in pixel steps (the segment being filled glints), shakes it a little and ticks a segment at a
 * time ([haptics]); nothing (more) fits = orange and a harder shake. Only a tap made while it's on screen shakes - a new
 * value from the server, an undo or coming back to the tab just settles there.
 */
@Composable
fun LimitBar(limit: DailyLimit, kick: LimitKick?, haptics: Boolean, modifier: Modifier = Modifier, segments: Int = TapFx.LIMIT_SEGMENTS) {
    val target = TapFx.fraction(limit).toFloat()
    val view = LocalView.current
    val mounted = remember { Seen(kick?.nonce) }         // a tap from before this bar was on screen isn't replayed
    val live = kick?.takeIf { it.nonce != mounted.nonce }
    val handled = remember { Seen(null) }                // the tap whose ticks were given
    val shown = remember { Animatable(target) }
    val shake = remember { Animatable(TapFx.SHAKE_MS.toFloat()) }    // ms into the shake (at the end: still)
    LaunchedEffect(live?.nonce) {
        if (live == null) return@LaunchedEffect
        shake.snapTo(0f)
        shake.animateTo(TapFx.SHAKE_MS.toFloat(), tween(TapFx.SHAKE_MS, easing = LinearEasing))
    }
    LaunchedEffect(target, live?.nonce) {
        val fresh = live?.takeIf { it.nonce != handled.nonce }
        if (fresh != null) handled.nonce = fresh.nonce
        if (abs(shown.value - target) < 1e-6f) {             // nothing to fill (+0, refused): just the "full" buzz
            if (fresh?.full == true && haptics) TapFx.buzzFull(view)
            return@LaunchedEffect
        }
        var lit = TapFx.fullSegments(shown.value.toDouble(), segments)
        shown.animateTo(target, tween(TapFx.FILL_MS, easing = { TapFx.easeOut(it) })) {
            val now = TapFx.fullSegments(value.toDouble(), segments)
            if (fresh != null && haptics && now > lit) view.performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
            lit = now
        }
        if (fresh?.full == true && haptics) TapFx.buzzFull(view)
    }
    val full = live?.full == true
    val remaining = limit.remaining
    Box(
        modifier
            // shaken on the pixel grid: an offset, never a change of size (nothing around it moves)
            .offset { TapFx.shake(shake.value, full).let { (x, y) -> IntOffset(x.dp.roundToPx(), y.dp.roundToPx()) } }
            .fillMaxWidth()
            .height(10.dp)
            .drawBehind {
                val v = shown.value
                val fills = TapFx.segmentFills(v.toDouble(), segments)
                val filling = v < target - 1e-6f
                val head = if (filling) TapFx.headSegment(fills) else -1
                val color = if (remaining < 1 && !filling) Px.Orange else Px.Lime
                val gap = 3.dp.toPx()
                val radius = CornerRadius(2.dp.toPx())
                val w = (size.width - gap * (segments - 1)) / segments
                for (i in 0 until segments) {
                    val x = i * (w + gap)
                    drawRoundRect(Px.Faint, Offset(x, 0f), Size(w, size.height), radius)
                    val f = fills[i].toFloat()
                    if (f > 0f) clipRect(x, 0f, x + w * f, size.height) {
                        drawRoundRect(if (i == head) TapFx.HEAD else color, Offset(x, 0f), Size(w, size.height), radius)
                    }
                }
            },
    )
}
