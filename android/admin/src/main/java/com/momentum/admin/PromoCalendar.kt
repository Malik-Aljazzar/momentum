package com.momentum.admin

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import java.time.Instant
import java.time.LocalDate
import java.time.YearMonth
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

/*
 * Promo calendar: a month of promo posts (server/promo.py `/api/admin/promo/calendar`). Every post is a square in its
 * status colour; a slot the plan makes a post for only later (posts are made PLAN_AHEAD = 2 days before they go out)
 * is an outlined square, so days further ahead don't look empty. A tap on a day lists it below, a post opens its screen.
 */

/** The month, the day and the last answer: kept while a post's screen is open on top (only the top screen is composed). */
private object CalendarPlace {
    var month by mutableStateOf(YearMonth.now())
    var day by mutableStateOf(LocalDate.now())
    var data by mutableStateOf<Pair<YearMonth, PromoCalendar>?>(null)
}

private val locale = if (S.lang == "de") Locale.GERMAN else Locale.ENGLISH
private val monthFmt = DateTimeFormatter.ofPattern("MMMM yyyy", locale)
private val dayFmt = DateTimeFormatter.ofPattern("EEEE dd.MM.", locale)
private val timeFmt = DateTimeFormatter.ofPattern("HH:mm")

/** One line of a day: a post or a slot still to come. */
private sealed interface Entry {
    val at: Instant
    data class Post(val post: PromoPost, override val at: Instant) : Entry
    data class Later(val slot: PromoLater, override val at: Instant) : Entry
}

/** A square's colour: like the lists, but a post that went out is white (approved stays lime). */
private fun squareColor(status: String) = when (status) {
    "posted" -> Px.Text
    else -> promoColor(status)
}

@Composable
fun PromoCalendarScreen(api: Api, onOpen: (Int) -> Unit, onBack: () -> Unit) {
    val zone = ZoneId.systemDefault()
    val month = CalendarPlace.month
    val first = month.atDay(1).let { it.minusDays(it.dayOfWeek.value - 1L) }        // the Monday the grid starts with
    var error by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(month, PromoBus.version) {
        while (true) {
            try {
                CalendarPlace.data = month to api.promoCalendar(first.atStartOfDay(zone).toInstant().toString(),
                    first.plusDays(42).atStartOfDay(zone).toInstant().toString())
                error = null
            } catch (e: ApiException) {
                error = e.message
            }
            delay(30_000)                         // the worker's progress and new posts come by themselves
        }
    }
    val data = CalendarPlace.data?.takeIf { it.first == month }?.second
    val days = remember(data) {
        val entries = data?.let { d ->
            d.posts.mapNotNull { p -> p.slot_at?.let { runCatching { Entry.Post(p, Instant.parse(it)) }.getOrNull() } } +
                d.slots.mapNotNull { s -> runCatching { Entry.Later(s, Instant.parse(s.slot_at)) }.getOrNull() }
        }.orEmpty()
        entries.sortedBy { it.at }.groupBy { it.at.atZone(zone).toLocalDate() }
    }
    val today = LocalDate.now(zone)
    val selected = CalendarPlace.day
    val shown = days[selected].orEmpty()

    Column(Modifier.fillMaxSize()) {
        Header(S.t("KALENDER", "CALENDAR"), onBack = onBack) {
            if (month != YearMonth.from(today) || selected != today)
                Text(S.t("HEUTE", "TODAY"), style = T.button.copy(color = Px.Yellow, fontSize = 11.sp),
                    modifier = Modifier.clickable { CalendarPlace.month = YearMonth.from(today); CalendarPlace.day = today }
                        .padding(6.dp))
        }
        LazyColumn(contentPadding = PaddingValues(16.dp, 0.dp, 16.dp, 24.dp), verticalArrangement = Arrangement.spacedBy(10.dp),
            modifier = Modifier.fillMaxSize()) {
            item {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Text("<", style = T.block.copy(fontSize = 22.sp),
                        modifier = Modifier.clickable { CalendarPlace.month = month.minusMonths(1) }.padding(horizontal = 14.dp, vertical = 6.dp))
                    Text(month.format(monthFmt).uppercase(), style = T.block.copy(fontSize = 15.sp), maxLines = 1,
                        modifier = Modifier.weight(1f), textAlign = TextAlign.Center)
                    Text(">", style = T.block.copy(fontSize = 22.sp),
                        modifier = Modifier.clickable { CalendarPlace.month = month.plusMonths(1) }.padding(horizontal = 14.dp, vertical = 6.dp))
                }
            }
            item {
                MonthGrid(first, month, today, selected, days) { d ->
                    CalendarPlace.day = d
                    if (YearMonth.from(d) != month) CalendarPlace.month = YearMonth.from(d)
                }
            }
            item { Legend() }
            item {
                SectionTitle(selected.format(dayFmt) + when {
                    shown.isEmpty() -> ""
                    else -> " · " + shown.count { it is Entry.Post } + " " + S.t("Posts", "posts") +
                        shown.count { it is Entry.Later }.takeIf { it > 0 }?.let { " + $it " + S.t("kommen noch", "to come") }.orEmpty()
                })
            }
            items(shown, key = { e -> if (e is Entry.Post) "p${e.post.id}" else "s${e.at}" }) { e ->
                when (e) {
                    is Entry.Post -> PromoRow(api, e.post) { onOpen(e.post.id) }
                    is Entry.Later -> LaterRow(e.slot, zone)
                }
            }
            item {
                when {
                    error != null -> Message(error!!, Px.Orange)
                    data == null -> Message("…")
                    shown.isEmpty() -> Message(S.t("Nichts geplant", "Nothing planned"))
                }
            }
        }
    }
}

@Composable
private fun MonthGrid(first: LocalDate, month: YearMonth, today: LocalDate, selected: LocalDate,
                      days: Map<LocalDate, List<Entry>>, onPick: (LocalDate) -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            for (d in 0..6) Text(dayName(d).uppercase(), style = T.label.copy(fontSize = 10.sp), maxLines = 1,
                modifier = Modifier.weight(1f), textAlign = TextAlign.Center)
        }
        for (week in 0 until 6) {
            Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                for (d in 0..6) {
                    val date = first.plusDays(week * 7L + d)
                    DayCell(date, YearMonth.from(date) == month, date == today, date == selected, days[date].orEmpty(),
                        Modifier.weight(1f)) { onPick(date) }
                }
            }
        }
    }
}

@Composable
private fun DayCell(date: LocalDate, inMonth: Boolean, today: Boolean, selected: Boolean, entries: List<Entry>,
                    modifier: Modifier, onClick: () -> Unit) {
    Box(
        modifier
            .aspectRatio(0.82f)
            .background(if (inMonth) Px.Card else Px.Bg)
            .border(2.dp, when { selected -> Px.Yellow; today -> Px.Text; else -> Px.Line })
            .clickable(onClick = onClick)
            .padding(4.dp),
    ) {
        Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
            Text("${date.dayOfMonth}", style = T.label.copy(fontSize = 11.sp,
                color = when { today -> Px.Yellow; inMonth -> Px.Text; else -> Px.Muted }), maxLines = 1)
            // a square per entry, 3 a row (a day has 3 slots); more than 6 end in "+"
            for (row in entries.take(6).chunked(3)) {
                Row(horizontalArrangement = Arrangement.spacedBy(3.dp)) {
                    for (e in row) Square(e)
                }
            }
            if (entries.size > 6) Text("+${entries.size - 6}", style = T.label.copy(fontSize = 9.sp), maxLines = 1)
        }
    }
}

@Composable
private fun Square(e: Entry) = when (e) {
    is Entry.Post -> Box(Modifier.size(8.dp).background(squareColor(e.post.status).let {
        if (e.post.status == "skipped") it.copy(alpha = 0.5f) else it
    }))
    is Entry.Later -> Box(Modifier.size(8.dp).border(2.dp, Px.Muted))
}

@Composable
private fun Legend() {
    val parts = listOf(
        squareColor("posted") to S.t("Online", "Posted"), squareColor("approved") to S.t("Freigegeben", "Approved"),
        squareColor("review") to S.t("Prüfen", "Review"), squareColor("making") to S.t("In Arbeit", "Making"),
        squareColor("manual") to S.t("Von Hand", "By hand"), squareColor("failed") to S.t("Fehler", "Failed"),
        null to S.t("Kommt noch", "To come"),
    )
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        for (row in parts.chunked(4)) {
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                for ((color, label) in row) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                        if (color != null) Box(Modifier.size(8.dp).background(color)) else Box(Modifier.size(8.dp).border(2.dp, Px.Muted))
                        Text(label, style = T.label.copy(fontSize = 10.sp), maxLines = 1)
                    }
                }
            }
        }
    }
}

/** A slot the plan fills later: its time and when it is made. */
@Composable
private fun LaterRow(s: PromoLater, zone: ZoneId) {
    val at = runCatching { Instant.parse(s.slot_at).atZone(zone).format(timeFmt) }.getOrDefault("–")
    PixelCard(border = Px.Faint) {
        Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(at, style = T.block.copy(fontSize = 15.sp, color = Px.Muted))
                PromoKind(s.kind)
                Badge(S.t("KOMMT NOCH", "TO COME"), Px.Muted)
            }
            Text(S.t("Claude macht den Post ab ", "Claude makes this post from ") + slot(s.plans_at) +
                S.t(".", " on."), style = T.small)
        }
    }
}
