package com.momentum.admin

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter

/** Every player, newest account first, a heading per day (the stats' "users" tile): how they log in, whether they got
 *  past choosing a name, taps, posts, momentum and the last active day. Accounts without a name and without a tap
 *  right after a Play release are mostly Google's test devices. */
@Composable
fun UsersScreen(api: Api, onBack: () -> Unit, onAuthError: () -> Unit) {
    val users = remember { mutableStateListOf<AdminUser>() }
    var total by remember { mutableStateOf<Int?>(null) }
    var end by remember { mutableStateOf(false) }
    var loading by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var reload by remember { mutableIntStateOf(0) }
    val list = rememberLazyListState()

    suspend fun more() {
        if (loading || end) return
        loading = true
        try {
            val page = api.users(users.size)
            // a signup meanwhile shifts the pages by one: never the same player twice (the list's keys)
            users += page.users.filter { n -> users.none { it.id == n.id } }
            total = page.total
            end = page.users.isEmpty()
            error = null
        } catch (e: ApiException) {
            if (e.status == 401 || e.status == 403) onAuthError() else error = e.message
            end = true
        } finally {
            loading = false
        }
    }

    LaunchedEffect(reload) {
        users.clear()
        end = false
        loading = false
        more()
        list.scrollToItem(0)
    }
    val nearEnd by remember { derivedStateOf { list.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0 >= users.size - 5 } }
    LaunchedEffect(nearEnd, users.size) { if (nearEnd) more() }

    Column(Modifier.fillMaxSize()) {
        Header(S.t("NUTZER", "USERS") + (total?.let { " · " + count(it.toLong()) } ?: ""), onBack = onBack) {
            Text(S.t("NEU LADEN", "RELOAD"), style = T.button.copy(color = Px.Yellow, fontSize = 11.sp),
                modifier = Modifier.clickable { reload++ }.padding(6.dp))
        }
        LazyColumn(state = list, contentPadding = PaddingValues(16.dp, 0.dp, 16.dp, 24.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxSize()) {
            itemsIndexed(users, key = { _, u -> u.id }) { i, u ->
                val day = created(u)?.toLocalDate()
                Column {
                    if (i == 0 || day != created(users[i - 1])?.toLocalDate()) SectionTitle(dayLabel(day))
                    UserRow(u)
                }
            }
            item {
                when {
                    error != null -> Message(error!!, Px.Orange)
                    loading -> Message("…")
                    users.isEmpty() -> Message(S.t("Keine Nutzer", "No users"))
                }
            }
        }
    }
}

@Composable
private fun UserRow(u: AdminUser) {
    PixelCard {
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(if (u.named) "@${u.username}" else S.t("OHNE NAMEN", "NO NAME"),
                        style = T.body.copy(color = if (u.named) Px.Text else Px.Muted), maxLines = 1)
                    Text("${created(u)?.format(timeFmt) ?: "–"} · #${u.id}", style = T.label)
                }
                Spacer(Modifier.width(8.dp))
                Text(count(u.momentum), style = T.block.copy(fontSize = 15.sp, color = Px.Yellow))
            }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                if (u.google) Badge("GOOGLE", Px.Cyan)
                if (u.password) Badge(S.t("E-MAIL", "E-MAIL"), Px.Muted)
                if (u.password && !u.google && !u.confirmed) Badge(S.t("UNBESTÄTIGT", "UNCONFIRMED"), Px.Orange)
                if (u.admin) Badge("ADMIN", Px.Lime)
            }
            Text(S.t("Taps ", "Taps ") + count(u.taps.toLong()) + " · Posts " + count(u.posts.toLong()) + " · " +
                S.t("zuletzt aktiv ", "last active ") + (u.last_active?.let { shortDay(it) } ?: "–"), style = T.label)
        }
    }
}

private val timeFmt = DateTimeFormatter.ofPattern("HH:mm")
private val dayFmt = DateTimeFormatter.ofPattern("dd.MM.yy")

/** When the account was made, in the phone's time zone. */
private fun created(u: AdminUser): ZonedDateTime? =
    u.created_at?.let { runCatching { Instant.parse(it).atZone(ZoneId.systemDefault()) }.getOrNull() }

private fun dayLabel(day: LocalDate?): String {
    val today = LocalDate.now()
    return when (day) {
        null -> "–"
        today -> S.t("Heute", "Today")
        today.minusDays(1) -> S.t("Gestern", "Yesterday")
        else -> day.format(dayFmt)
    }
}

/** "2026-12-11" -> "11.12." */
private fun shortDay(day: String) = if (day.length >= 10) day.substring(8, 10) + "." + day.substring(5, 7) + "." else day
