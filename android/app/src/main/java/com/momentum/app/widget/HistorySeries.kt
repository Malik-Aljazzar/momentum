package com.momentum.app.widget

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.time.LocalDate
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/*
 * The history widget's pure parts (no Android): its ranges, the server's series and how it's fitted into the
 * widget's pixel columns. Drawn by HistoryWidget.kt; tested by HistorySeriesTest.
 */

/** The widget's ranges = server/series.py RANGES. */
enum class HistoryRange(val key: String, val days: Int) {
    Week("week", 7), Month("month", 30), Year("year", 365);

    companion object {
        fun of(key: String?): HistoryRange = entries.firstOrNull { it.key == key } ?: Week
    }
}

/**
 * GET /api/momentum/series: the value the player plays with at the end of each day from [from] to [to] (today, in the
 * player's time zone) - the range's days plus the day before them as the baseline; the last value is the current one.
 */
@Serializable
data class MomentumSeries(
    val range: String,
    val days: Int,
    val from: String,
    val to: String,
    val values: List<Double>,
    val current: Double,
    val change: Double,
    val ranked: Boolean = true,
)

/** One pixel column of the graph: the lowest and highest value of the line over its stretch of time. */
data class Column(val low: Double, val high: Double)

object HistorySeries {
    private val json = Json { ignoreUnknownKeys = true; explicitNulls = false }

    /** The server's answer, or null when it isn't a usable series (one value per day from `from` to `to`). */
    fun parse(text: String?): MomentumSeries? {
        val s = runCatching { json.decodeFromString(MomentumSeries.serializer(), text ?: return null) }.getOrNull()
            ?: return null
        val from = runCatching { LocalDate.parse(s.from) }.getOrNull() ?: return null
        val to = runCatching { LocalDate.parse(s.to) }.getOrNull() ?: return null
        if (s.values.isEmpty() || s.values.size.toLong() != to.toEpochDay() - from.toEpochDay() + 1) return null
        return s
    }

    /**
     * The cached series brought up to now without the network: today's point is the state's current value (a tap
     * shows at once), and when days went by since it was fetched, it moves on - the days in between keep its last
     * value (until the next fetch brings the real ones, e.g. the nightly decay).
     */
    fun withCurrent(s: MomentumSeries, current: Double?, today: LocalDate): MomentumSeries {
        val to = LocalDate.parse(s.to)
        val shift = (today.toEpochDay() - to.toEpochDay()).toInt()
        val last = s.values.last()
        val values = when {
            shift <= 0 -> s.values
            shift >= s.values.size -> List(s.values.size) { last }
            else -> s.values.drop(shift) + List(shift) { last }
        }.toMutableList()
        if (current != null) values[values.lastIndex] = current
        val from = if (shift > 0) LocalDate.parse(s.from).plusDays(shift.toLong()).toString() else s.from
        return s.copy(from = from, to = if (shift > 0) today.toString() else s.to, values = values,
            current = values.last(), change = values.last() - values.first())
    }

    /**
     * The line squeezed (a year into the widget's width) or stretched (a week over it) into [n] columns. The days are
     * joined by straight lines; each column gets the lowest and highest value of that line over its stretch, so no
     * peak gets lost and neighbouring columns always touch (a crisp, unbroken pixel line).
     */
    fun columns(values: List<Double>, n: Int): List<Column> {
        if (n <= 0 || values.isEmpty()) return emptyList()
        if (values.size == 1) return List(n) { Column(values[0], values[0]) }
        val segments = values.size - 1
        fun at(t: Double): Double {
            val i = floor(t).toInt().coerceIn(0, segments - 1)
            val f = (t - i).coerceIn(0.0, 1.0)
            return values[i] + (values[i + 1] - values[i]) * f
        }
        return List(n) { c ->
            val t0 = c * segments.toDouble() / n
            val t1 = (c + 1) * segments.toDouble() / n
            var lo = min(at(t0), at(t1))
            var hi = max(at(t0), at(t1))
            for (i in ceil(t0).toInt()..floor(t1).toInt()) {
                if (i in values.indices) { lo = min(lo, values[i]); hi = max(hi, values[i]) }
            }
            Column(lo, hi)
        }
    }

    /**
     * The values the graph's bottom and top stand for: the series (and [mark], the next milestone, when it's shown)
     * with some room above and below - never under 0; a flat line sits in the middle, a flat 0 on the bottom.
     */
    fun bounds(values: List<Double>, mark: Double? = null): Pair<Double, Double> {
        val all = if (mark != null) values + mark else values
        var lo = all.minOrNull() ?: 0.0
        var hi = all.maxOrNull() ?: 0.0
        if (hi - lo < 1e-9) {
            if (hi <= 0.0) return 0.0 to 1.0
            val pad = max(1.0, hi * .1)
            return max(0.0, lo - pad) to hi + pad
        }
        val span = hi - lo
        hi += span * .1
        lo = max(0.0, lo - span * .12)
        return lo to hi
    }

    /** Which pixel row (0 = bottom .. rows - 1 = top) a value falls on. */
    fun row(v: Double, bounds: Pair<Double, Double>, rows: Int): Int {
        val (lo, hi) = bounds
        if (rows <= 1 || hi <= lo) return 0
        return ((v - lo) / (hi - lo) * (rows - 1)).roundToInt().coerceIn(0, rows - 1)
    }

    /**
     * Is the next milestone close enough to show as a line? When it lies within the series, or not more than half the
     * series' height above it (and the series isn't flat - then there's no scale to put it on).
     */
    fun showMark(values: List<Double>, next: Double?): Boolean {
        if (next == null || values.isEmpty()) return false
        val lo = values.min()
        val hi = values.max()
        if (hi - lo < 1e-9) return false
        return next <= hi + (hi - lo) * .5
    }

    /** Where the dotted separators go, as fractions of the graph's width: days (week), weeks back from today
     *  (month), the first of each month (year). */
    fun ticks(s: MomentumSeries): List<Double> {
        val from = LocalDate.parse(s.from)
        val segments = s.values.size - 1
        if (segments <= 0) return emptyList()
        val days = when (HistoryRange.of(s.range)) {
            HistoryRange.Week -> (1 until segments).toList()
            HistoryRange.Month -> (segments - 7 downTo 1 step 7).toList()
            HistoryRange.Year -> (1 until segments).filter { from.plusDays(it.toLong()).dayOfMonth == 1 }
        }
        return days.map { it.toDouble() / segments }.sorted()
    }
}
