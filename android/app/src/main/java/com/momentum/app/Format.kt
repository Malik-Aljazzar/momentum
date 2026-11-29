package com.momentum.app

import com.momentum.app.ui.Lang
import java.time.Duration
import java.time.OffsetDateTime
import kotlin.math.abs
import kotlin.math.pow
import kotlin.math.roundToLong

/**
 * The app language's way of writing numbers: German 128.200 / 12,5K, English 128,200 / 12.5K (= numberLang in
 * web/src/format.ts). Follows the language setting: MomentumApplication sets it at start (widgets, notifications),
 * AppViewModel.setLanguage on a change.
 */
@Volatile var numberLang: Lang = Lang.DE

/** Digits in groups of three: 128.200 (German) / 128,200 (English). */
private fun grouped(v: Long, lang: Lang): String {
    val digits = if (v == Long.MIN_VALUE) "9223372036854775808" else abs(v).toString()
    val sep = if (lang == Lang.DE) '.' else ','
    val out = StringBuilder(if (v < 0) "-" else "")
    digits.forEachIndexed { i, c ->
        if (i > 0 && (digits.length - i) % 3 == 0) out.append(sep)
        out.append(c)
    }
    return out.toString()
}

/** Momentum totals: whole numbers, grouped the app language's way. */
fun fmt(n: Double, lang: Lang = numberLang): String = grouped(n.roundToLong(), lang)

/** Whole numbers only: accelerators round up, decelerators round down (same as the server). */
fun applied(kind: String, value: Double): Double {
    val v = Math.round(value * 1e6) / 1e6          // float noise is not a fraction
    return if (kind == "acc") kotlin.math.ceil(v) else kotlin.math.floor(v)
}

/** Rule values are whole numbers (already rounded by the server or via [applied]). */
fun fmtVal(n: Double, lang: Lang = numberLang): String = fmt(n, lang)

fun signed(n: Double, f: (Double) -> String = ::fmtVal) = (if (n >= 0) "+" else "−") + f(abs(n))

/** Seconds since an ISO timestamp from the server (null if unparsable). */
fun secondsSince(iso: String): Long? = try {
    Duration.between(OffsetDateTime.parse(iso), OffsetDateTime.now()).seconds
} catch (e: Exception) {
    null
}

/** Same formulas as server/momentum.py, for the editor previews. */
fun catalyst(mode: String, a: Double, b: Double, streak: Int): Double = when {
    streak <= 0 || mode == "none" -> 0.0
    mode == "linear" -> a * streak
    mode == "exponential" -> a * b.pow(streak - 1)
    else -> a * (1 - b.pow(streak))
}

fun nextValue(mode: String, value: Double, param: Double, min: Double): Double = when (mode) {
    "linear" -> maxOf(min, value - param)
    "exponential" -> maxOf(min, value * param)
    else -> value
}

fun parseNum(s: String): Double? = s.replace(',', '.').toDoubleOrNull()

/** A number in an editor field: 12 · 0,9 (German) / 0.9 (English); [parseNum] reads both. */
fun fieldText(v: Double, lang: Lang = numberLang): String =
    if (v % 1.0 == 0.0) v.toLong().toString() else v.toString().let { if (lang == Lang.DE) it.replace('.', ',') else it }


/** Big numbers shortened: 950 · 12,3K · 1,2M in German, 12.3K · 1.2M in English (whole numbers below 10,000 stay as they are). */
fun fmtShort(n: Double, lang: Lang = numberLang): String {
    val a = kotlin.math.abs(n)
    // at most one decimal, none for a whole number
    fun one(v: Double): String {
        val tenths = Math.round(abs(v) * 10)
        val sign = if (v < 0 && tenths > 0) "-" else ""
        return sign + grouped(tenths / 10, lang) + if (tenths % 10 != 0L) (if (lang == Lang.DE) "," else ".") + tenths % 10 else ""
    }
    return when {
        a >= 1e9 -> one(n / 1e9) + "B"
        a >= 1e6 -> one(n / 1e6) + "M"
        a >= 1e4 -> one(n / 1e3) + "K"
        else -> fmt(n, lang)
    }
}
