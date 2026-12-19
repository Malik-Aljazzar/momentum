package com.momentum.app.ui

import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.TextStyle
import java.time.temporal.ChronoUnit
import java.util.Locale

// Chat times in the player's time zone (report #49): the time on every message and day separators like
// WhatsApp (today, yesterday, a weekday within the last week, else the date); the countdown under a chat
// photo until only its small copy is left (report #48). Same rules as web/src/chattime.ts.

private fun zoneOf(tz: String): ZoneId = runCatching { ZoneId.of(tz) }.getOrDefault(ZoneId.of("Europe/Berlin"))

private fun instant(iso: String): Instant? = runCatching { OffsetDateTime.parse(iso).toInstant() }.getOrNull()

/** The calendar day of a message in the time zone. */
fun chatDay(iso: String, tz: String): LocalDate? = instant(iso)?.atZone(zoneOf(tz))?.toLocalDate()

/** "14:05" in the time zone. */
fun chatClock(iso: String, tz: String): String =
    instant(iso)?.atZone(zoneOf(tz))?.format(DateTimeFormatter.ofPattern("HH:mm")) ?: ""

/** When the daily limit starts over (0:00 Berlin for everyone, owner's call 2026-12-14) as the player sees it: the time in
 *  their zone, whether that's tomorrow there, whether it's their own midnight anyway, and hours / minutes left.
 *  Same as limitReset in web/src/chattime.ts. */
data class LimitReset(val time: String, val tomorrow: Boolean, val midnight: Boolean, val hours: Int, val minutes: Int)

fun limitReset(resetsAt: String?, tz: String, now: Instant = Instant.now()): LimitReset? {
    val at = resetsAt?.let(::instant) ?: return null
    val left = maxOf(0L, (Duration.between(now, at).seconds + 59) / 60)
    val time = chatClock(resetsAt, tz)
    val zone = zoneOf(tz)
    val later = at.atZone(zone).toLocalDate().isAfter(now.atZone(zone).toLocalDate())
    return LimitReset(time, later && time != "00:00", time == "00:00", (left / 60).toInt(), (left % 60).toInt())
}

/** The sentence for the limit sheet. */
fun limitResetText(r: LimitReset, S: Strings): String {
    val left = S.hoursMinutes(r.hours, r.minutes)
    return when {
        r.midnight -> S.limitResetMidnight(left)
        r.tomorrow -> S.limitResetTomorrowAt(r.time, left)
        else -> S.limitResetAt(r.time, left)
    }
}

/** The minute a message was sent in the time zone. */
fun chatMinute(iso: String, tz: String): String = "${chatDay(iso, tz)} ${chatClock(iso, tz)}"

/** The separator above a day's first message. */
fun chatDayLabel(day: LocalDate, tz: String, S: Strings): String {
    val today = LocalDate.now(zoneOf(tz))
    val ago = ChronoUnit.DAYS.between(day, today)
    val locale = if (S.lang == Lang.DE) Locale.GERMAN else Locale.ENGLISH
    return when {
        ago == 0L -> S.today
        ago == 1L -> S.yesterday
        ago in 2..6 -> day.dayOfWeek.getDisplayName(TextStyle.FULL, locale)
        else -> {
            val pattern = when {
                S.lang == Lang.DE -> if (day.year == today.year) "d. MMMM" else "d. MMMM yyyy"
                else -> if (day.year == today.year) "MMMM d" else "MMMM d, yyyy"
            }
            day.format(DateTimeFormatter.ofPattern(pattern, locale))
        }
    }
}

/** Time left until [expiresAt]: whole days and "hh:mm" (null when it's over). */
fun photoCountdown(expiresAt: String): Pair<Int, String>? {
    val end = instant(expiresAt) ?: return null
    val left = Duration.between(Instant.now(), end).toMinutes()
    if (left <= 0) return null
    return (left / 1440).toInt() to "%02d:%02d".format((left / 60) % 24, left % 60)
}
