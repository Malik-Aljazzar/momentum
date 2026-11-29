package com.momentum.admin

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import coil3.compose.AsyncImage
import kotlinx.coroutines.launch

private val CR_STATUSES = listOf("open", "removed", "ok", "done")
private val CrColors = mapOf("open" to Px.Yellow, "removed" to Px.Red, "ok" to Px.Lime, "done" to Px.Cyan)

private fun crStatus(s: String) = when (s) {
    "open" -> S.t("OFFEN", "OPEN"); "removed" -> S.t("ENTFERNT", "REMOVED"); "ok" -> "OK"; else -> S.t("ERLEDIGT", "DONE")
}

private fun kindLabel(k: String) = when (k) {
    "post" -> "POST"; "comment" -> S.t("KOMMENTAR", "COMMENT"); "story" -> "STORY"
    "message" -> S.t("NACHRICHT", "MESSAGE"); "user" -> S.t("PROFIL", "PROFILE"); "group" -> S.t("GRUPPE", "GROUP")
    else -> k.uppercase()
}

private fun reasonLabel(r: String) = when (r) {
    "spam" -> "SPAM"; "harassment" -> S.t("BELÄSTIGUNG", "HARASSMENT"); "sexual" -> S.t("NACKTHEIT/SEX", "NUDITY/SEX")
    "hate" -> S.t("HASS/GEWALT", "HATE/VIOLENCE"); else -> S.t("SONSTIGES", "OTHER")
}

private fun mediaLabel(k: String?) = when (k) {
    "image" -> S.t("Foto", "Photo"); "video" -> "Video"; "audio" -> S.t("Sprachnachricht", "Voice message"); else -> null
}

/** Where the reported thing was: chat, group, profile, post details. */
private fun context(r: ContentReport): String {
    val s = r.snapshot
    return when (r.kind) {
        "message" -> (if (s.chat_kind == "group") S.t("Gruppe", "Group") + " „${s.chat}“" else S.t("Direktnachricht", "Direct message")) +
            (if (s.share.isNotEmpty()) " · " + S.t("geteilt: ", "shared: ") + s.share else "")
        "group" -> "„${s.group}“ · " + S.t("${s.members ?: 0} Mitglieder", "${s.members ?: 0} members") + " · " +
            (if (s.public == true) S.t("öffentlich", "public") else S.t("privat", "private"))
        "user" -> "@" + s.username.ifEmpty { r.owner }
        "comment" -> "Post #${s.post_id ?: "?"}"
        "post" -> listOfNotNull(
            when (s.post_kind) { "rule" -> S.t("Regel: ", "Rule: ") + s.rule; "milestone" -> S.t("Meilenstein: ", "Milestone: ") + s.vehicle; else -> null },
            s.location.takeIf { it.isNotEmpty() }?.let { "⌖ $it" }, s.sound.takeIf { it.isNotEmpty() }?.let { "♪ $it" },
        ).joinToString(" · ")
        "story" -> s.sound.takeIf { it.isNotEmpty() }?.let { "♪ $it" }.orEmpty()
        else -> ""
    }
}

/** The players' content reports (server/contentreports.py): someone else's post / comment / story / message /
 *  profile / group. Open ones oldest first (a queue). Remove = deleted for everyone; OK = nothing wrong; profiles and
 *  groups are marked done (dealt with by hand). Every open report of the same content gets the same answer. */
@Composable
fun ContentReportsTab(api: Api, onOpen: (Item) -> Unit, onAuthError: () -> Unit) {
    var status by rememberSaveable { mutableStateOf("open") }
    val reports = remember { mutableStateListOf<ContentReport>() }
    val counts = remember { mutableStateMapOf<String, Int>() }
    var end by remember { mutableStateOf(false) }
    var loading by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var reload by remember { mutableIntStateOf(0) }
    val scope = rememberCoroutineScope()
    val list = rememberLazyListState()

    suspend fun more() {
        if (loading || end) return
        loading = true
        try {
            val page = api.contentReports(status, reports.size)
            reports += page.reports.filter { n -> reports.none { it.id == n.id } }
            counts.putAll(page.counts)
            end = page.reports.isEmpty()
            error = null
        } catch (e: ApiException) {
            if (e.status == 401 || e.status == 403) onAuthError() else error = e.message
            end = true
        } finally {
            loading = false
        }
    }

    LaunchedEffect(status, reload) {
        reports.clear()
        end = false
        loading = false
        more()
        list.scrollToItem(0)
    }
    val nearEnd by remember { derivedStateOf { list.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0 >= reports.size - 5 } }
    LaunchedEffect(nearEnd, reports.size) { if (nearEnd) more() }

    fun act(r: ContentReport, action: String) {
        scope.launch {
            try {
                api.handleContentReport(r.id, action)
                // the same answer went to every open report of that content: they leave this list too
                if (action == "open") reports.removeAll { it.id == r.id }
                else reports.removeAll { it.id == r.id || (status == "open" && it.kind == r.kind && it.target_id == r.target_id) }
                runCatching { counts.putAll(api.contentReports(status, 0, 1).counts) }
                error = null
            } catch (e: ApiException) {
                if (e.status == 401 || e.status == 403) onAuthError() else error = e.message
            }
        }
    }

    Column(Modifier.fillMaxSize()) {
        Header(S.t("MELDUNGEN", "CONTENT REPORTS")) {
            Text(S.t("NEU LADEN", "RELOAD"), style = T.button.copy(color = Px.Yellow, fontSize = 11.sp),
                modifier = Modifier.clickable { reload++ }.padding(6.dp))
        }
        Segments(CR_STATUSES.map { it to "${crStatus(it)} ${counts[it] ?: ""}".trim() }, status, CrColors,
            Modifier.padding(horizontal = 16.dp)) { status = it }
        if (status == "open") {
            Text(S.t("Von Spielern gemeldete Inhalte anderer. Entfernen löscht es für alle; In Ordnung lässt es stehen.",
                "Content players reported. Remove deletes it for everyone; OK leaves it as it is."),
                style = T.small, modifier = Modifier.padding(horizontal = 16.dp, vertical = 10.dp))
        }
        LazyColumn(state = list, contentPadding = PaddingValues(16.dp, 8.dp, 16.dp, 24.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxSize()) {
            items(reports, key = { it.id }) { r -> ContentReportCard(api, r, onOpen, onAction = { act(r, it) }) }
            item {
                when {
                    error != null -> Message(error!!, Px.Orange)
                    loading -> Message("…")
                    reports.isEmpty() -> Message(S.t("Keine Meldungen", "No reports"))
                }
            }
        }
    }
}

@Composable
private fun ContentReportCard(api: Api, r: ContentReport, onOpen: (Item) -> Unit, onAction: (String) -> Unit) {
    var confirm by remember(r.id) { mutableStateOf(false) }       // removing takes a second tap
    val s = r.snapshot
    PixelCard(border = if (r.status == "open") Px.Line else (CrColors[r.status] ?: Px.Line)) {
        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Badge(kindLabel(r.kind), Px.Cyan)
                Badge(reasonLabel(r.reason), if (r.reason == "sexual" || r.reason == "hate") Px.Orange else Px.Yellow)
                Text("#${r.id}", style = T.label.copy(color = Px.Text))
                Spacer1()
                Text(date(r.created_at), style = T.label)
            }
            Text("@${r.reporter.ifEmpty { "?" }} → " + (if (r.owner.isNotEmpty()) "@${r.owner}" else "„${s.group}“"), style = T.body)
            context(r).takeIf { it.isNotEmpty() }?.let { Text(it, style = T.small) }
            if (s.e2e) Text("🔒 " + S.t("Verschlüsselter Chat – Text vom Melder entschlüsselt und mitgeschickt",
                "Encrypted chat – text opened and sent by the reporter"), style = T.small.copy(color = Px.Yellow))
            // what was reported, as it was then
            val shown = s.text.ifEmpty { mediaLabel(s.media_kind)?.let { "[$it]" } ?: "" }
            if (shown.isNotEmpty()) Box(Modifier.fillMaxWidth().background(Px.Card2).border(2.dp, Px.Line).padding(10.dp)) {
                SelectionContainer { Text(shown, style = T.body) }
            }
            if (s.media.isNotEmpty()) Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                for (m in s.media) {
                    if (m.kind == "audio") Box(Modifier.size(96.dp).background(Px.Card2).border(2.dp, Px.Line), contentAlignment = Alignment.Center) {
                        Text("♪", style = T.hero.copy(color = Px.Muted))
                    } else AsyncImage(api.blob(m.url), null, contentScale = ContentScale.Crop,
                        modifier = Modifier.size(96.dp).background(Px.Card2).border(2.dp, Px.Line)
                            .clickable { onOpen(Item(key = m.url.trimStart('/'), url = m.url, thumb = m.url, size = 0, kind = "image",
                                username = r.owner, created_at = r.created_at)) })
                }
            }
            if (r.text.isNotBlank()) Text(S.t("Melder: ", "Reporter: ") + "„${r.text}“", style = T.small.copy(color = Px.Cyan))
            if (r.exists == false) Text(S.t("Inhalt ist schon weg (gelöscht oder entfernt).", "The content is gone already (deleted or removed)."),
                style = T.small.copy(color = Px.Orange))
            if (r.others > 0) Text(S.t("+${r.others} weitere offene Meldung(en) dazu", "+${r.others} more open report(s) of it"),
                style = T.small.copy(color = Px.Yellow))
            if (r.status != "open") Text(crStatus(r.status) + (r.handled_by.takeIf { it.isNotEmpty() }?.let { " · @$it" } ?: "") +
                (r.handled_at?.let { " · " + date(it) } ?: ""), style = T.label.copy(color = CrColors[r.status] ?: Px.Muted))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (r.status == "open") {
                    if (r.removable && r.exists != false) PixelButton(if (confirm) S.t("SICHER?", "SURE?") else S.t("ENTFERNEN", "REMOVE"),
                        Modifier.weight(1f), color = Px.Red, filled = confirm) { if (confirm) onAction("remove") else confirm = true }
                    // profiles / groups: dealt with by hand; content already gone: counts as removed
                    if (!r.removable || r.exists == false) PixelButton(S.t("ERLEDIGT", "DONE"), Modifier.weight(1f), color = Px.Cyan) {
                        onAction(if (r.removable) "remove" else "done")
                    }
                    PixelButton(S.t("IN ORDNUNG", "OK"), Modifier.weight(1f), color = Px.Lime) { onAction("ok") }
                } else PixelButton(S.t("WIEDER ÖFFNEN", "REOPEN"), Modifier.fillMaxWidth(), color = Px.Yellow) { onAction("open") }
            }
        }
    }
}
