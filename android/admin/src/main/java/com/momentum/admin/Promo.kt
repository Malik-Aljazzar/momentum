package com.momentum.admin

import android.app.DatePickerDialog
import android.app.TimePickerDialog
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.VideoView
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.VerticalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.FileProvider
import coil3.compose.AsyncImage
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.io.File
import java.time.Instant
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

/*
 * Promo: the posts for the app's own Instagram / TikTok (server/promo.py). The promo worker (Claude on the server)
 * makes them every week; here they are watched (video with sound, slides swiped), approved for their slot or "now",
 * revised with feedback (every revision stays viewable), skipped or - while no channel is connected - shared by hand.
 */

/** Bumped when a promo post changes, so the lists reload. */
object PromoBus {
    var version by mutableIntStateOf(0)
}

private val GROUPS = listOf("review", "making", "planned", "posted")

private fun groupLabel(g: String) = when (g) {
    "review" -> S.t("PRÜFEN", "REVIEW"); "making" -> S.t("ARBEIT", "MAKING")
    "planned" -> S.t("PLAN", "PLANNED"); else -> S.t("ONLINE", "POSTED")
}

private val GROUP_COLORS = mapOf("review" to Px.Yellow, "making" to Px.Cyan, "planned" to Px.Lime, "posted" to Px.Text)

fun promoStatus(s: String) = when (s) {
    "making" -> S.t("IN ARBEIT", "MAKING"); "review" -> S.t("PRÜFEN", "REVIEW")
    "approved" -> S.t("FREIGEGEBEN", "APPROVED"); "publishing" -> S.t("WIRD GEPOSTET", "PUBLISHING")
    "posted" -> S.t("GEPOSTET", "POSTED"); "manual" -> S.t("VON HAND POSTEN", "POST BY HAND")
    "failed" -> S.t("FEHLER", "FAILED"); "skipped" -> S.t("ÜBERSPRUNGEN", "SKIPPED"); "deleted" -> S.t("GELÖSCHT", "DELETED"); else -> s.uppercase()
}

fun promoColor(s: String) = when (s) {
    "making", "publishing" -> Px.Cyan; "review" -> Px.Yellow; "approved", "posted" -> Px.Lime
    "manual" -> Px.Orange; "failed" -> Px.Red; else -> Px.Muted
}

private val slotFmt = DateTimeFormatter.ofPattern("EE dd.MM. HH:mm", if (S.lang == "de") Locale.GERMAN else Locale.ENGLISH)

/** "Di 08.12. 19:00" in the phone's time zone. */
fun slot(iso: String?): String = iso?.let {
    runCatching { Instant.parse(it).atZone(ZoneId.systemDefault()).format(slotFmt) }.getOrNull()
} ?: "–"

private val DAYS_DE = listOf("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")
private val DAYS_EN = listOf("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
private fun dayName(d: Int) = (if (S.lang == "de") DAYS_DE else DAYS_EN)[d.coerceIn(0, 6)]

@Composable
fun PromoKind(kind: String) =
    if (kind == "video") Badge("VIDEO", Px.Cyan) else Badge("2 SLIDES", Px.Yellow)

// ---------------------------------------------------------------- the tab

@Composable
fun PromoTab(api: Api, onOpen: (Int) -> Unit, onReview: () -> Unit, onSettings: () -> Unit, onLearn: () -> Unit,
             onAuthError: () -> Unit) {
    var group by rememberSaveable { mutableStateOf("review") }
    var learnOpen by remember { mutableIntStateOf(0) }
    LaunchedEffect(PromoBus.version) { runCatching { api.promoLearn() }.getOrNull()?.let { learnOpen = it.open } }
    val posts = remember { mutableStateListOf<PromoPost>() }
    val counts = remember { mutableStateMapOf<String, Int>() }
    var page by remember { mutableStateOf<PromoPage?>(null) }
    var end by remember { mutableStateOf(false) }
    var loading by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var reload by remember { mutableIntStateOf(0) }
    val list = rememberLazyListState()

    suspend fun more() {
        if (loading || end) return
        loading = true
        try {
            val p = api.promo(group, posts.size)
            posts += p.posts
            counts.putAll(p.counts)
            page = p
            end = p.posts.isEmpty()
            error = null
        } catch (e: ApiException) {
            if (e.status == 401 || e.status == 403) onAuthError() else error = e.message
            end = true
        } finally {
            loading = false
        }
    }

    LaunchedEffect(group, PromoBus.version, reload) {
        posts.clear()
        end = false
        loading = false
        more()
        list.scrollToItem(0)
    }
    // what's being made changes by itself (the worker's progress, new revisions): a quiet refresh now and then
    LaunchedEffect(group, PromoBus.version, reload) {
        while (true) {
            delay(15_000)
            if (loading) continue
            runCatching { api.promo(group, 0, posts.size.coerceIn(30, 100)) }.getOrNull()?.let { p ->
                posts.clear(); posts += p.posts; counts.putAll(p.counts); page = p
            }
        }
    }
    val nearEnd by remember { derivedStateOf { (list.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0) >= posts.size - 5 } }
    LaunchedEffect(nearEnd, posts.size) { if (nearEnd) more() }

    Column(Modifier.fillMaxSize()) {
        Header("PROMO") {
            Text(S.t("LERNEN", "LEARN") + if (learnOpen > 0) " $learnOpen" else "",
                style = T.button.copy(color = if (learnOpen > 0) Px.Lime else Px.Cyan, fontSize = 11.sp),
                modifier = Modifier.clickable(onClick = onLearn).padding(6.dp))
            Text(S.t("EINSTELLUNGEN", "SETTINGS"), style = T.button.copy(color = Px.Yellow, fontSize = 11.sp),
                modifier = Modifier.clickable(onClick = onSettings).padding(6.dp))
        }
        page?.let { PromoStatusLine(it.worker, it.settings, Modifier.padding(horizontal = 16.dp)) }
        Segments(GROUPS.map { it to "${groupLabel(it)} ${counts[it] ?: ""}".trim() }, group, GROUP_COLORS,
            Modifier.padding(horizontal = 16.dp, vertical = 10.dp)) { group = it }
        if (group == "review" && (counts["review"] ?: 0) > 0) {
            PixelButton(S.t("DURCHWINKEN (${counts["review"]})", "GO THROUGH (${counts["review"]})"),
                Modifier.fillMaxWidth().padding(horizontal = 16.dp), color = Px.Yellow, filled = true, onClick = onReview)
        }
        LazyColumn(state = list, contentPadding = PaddingValues(16.dp, 10.dp, 16.dp, 24.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxSize()) {
            items(posts, key = { it.id }) { p -> PromoRow(api, p) { onOpen(p.id) } }
            item {
                when {
                    error != null -> Message(error!!, Px.Orange)
                    loading -> Message("…")
                    posts.isEmpty() -> Message(when (group) {
                        "review" -> S.t("Nichts zu prüfen", "Nothing to review")
                        "making" -> S.t("Nichts in Arbeit", "Nothing being made")
                        "planned" -> S.t("Nichts geplant", "Nothing planned")
                        else -> S.t("Noch nichts gepostet", "Nothing posted yet")
                    })
                }
            }
        }
    }
}

/** One line: what Claude does right now (or why not) and the plan's usage; the details live in the settings. */
@Composable
fun PromoStatusLine(worker: PromoWorker, settings: PromoSettings, modifier: Modifier = Modifier) {
    val (text, ok) = when {
        !settings.work -> S.t("Claude aus (Schalter)", "Claude off (switch)") to false
        !worker.online -> S.t("Worker offline", "Worker offline") to false
        !worker.claude -> S.t("Claude nicht verbunden", "Claude not connected") to false
        worker.making.size > 1 -> S.t("Claude macht ${worker.making.size} Posts", "Claude is making ${worker.making.size} posts") to true
        worker.busy != null -> S.t("Claude arbeitet", "Claude is working") to true
        worker.paused == "limit_hit" -> S.t("Pause bis ", "Paused till ") + clock(worker.paused_until) to false
        worker.paused == "limit" -> S.t("Pause ab ${settings.limit} %", "Paused at ${settings.limit} %") to false
        !settings.on -> S.t("Automatik aus", "Automatic off") to false
        else -> S.t("Claude bereit", "Claude ready") to true
    }
    Row(modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        Dot(ok)
        Text(text, style = T.small.copy(color = if (ok) Px.Text else Px.Orange), maxLines = 1, modifier = Modifier.weight(1f))
        worker.usage?.let { u ->
            for ((label, x) in listOf("5 h" to u.session, S.t("Wo", "Wk") to u.weekly)) {
                if (x == null) continue
                Text("$label ${x.pct.toInt()} %", style = T.label.copy(color = if (x.pct >= settings.limit) Px.Orange else Px.Muted),
                    maxLines = 1)
            }
        }
    }
}

@Composable
private fun Dot(ok: Boolean) = Box(Modifier.size(8.dp).background(if (ok) Px.Lime else Px.Red))

private val clockFmt = DateTimeFormatter.ofPattern("EE HH:mm", if (S.lang == "de") Locale.GERMAN else Locale.ENGLISH)

/** "Mo 22:50" in the phone's zone (Claude's reset times come with an offset). */
fun clock(iso: String?): String = iso?.takeIf { it.isNotBlank() }?.let {
    runCatching { java.time.OffsetDateTime.parse(it).atZoneSameInstant(ZoneId.systemDefault()).format(clockFmt) }.getOrNull()
        ?: runCatching { Instant.parse(it).atZone(ZoneId.systemDefault()).format(clockFmt) }.getOrNull()
} ?: "–"

/** What the worker's error says, in short: its first sentence (the full text is on the post's screen). */
fun shortError(error: String): String = error.trim().let { e ->
    val cut = Regex("""[.:](\s|$)""").find(e)?.range?.first
    if (cut != null && cut in 20..160) e.substring(0, cut) else e
}

@Composable
private fun PromoRow(api: Api, p: PromoPost, onClick: () -> Unit) {
    val shown = p.current
    PixelCard(onClick = onClick) {
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            val thumb = shown?.media?.firstOrNull()?.thumb
            Box(Modifier.size(64.dp, 96.dp).background(Px.Card2).border(2.dp, Px.Line), contentAlignment = Alignment.Center) {
                if (thumb != null) AsyncImage(api.url(thumb), null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                else Text(if (p.status == "making") "…" else "?", style = T.block.copy(color = Px.Muted))
            }
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    PromoKind(p.kind)
                    Badge(promoStatus(p.status), promoColor(p.status))
                    if (p.winner) Badge("★", Px.Yellow)
                    shown?.review?.open?.size?.takeIf { it > 0 }?.let { Badge(S.t("$it OFFEN", "$it OPEN"), Px.Orange) }
                }
                Text(slot(p.slot_at), style = T.label.copy(color = Px.Text))
                Text(p.topic.ifBlank { S.t("Thema kommt vom Worker", "Topic comes from the worker") }, style = T.body, maxLines = 2)
                p.working?.let { w ->
                    Text((if (w.status == "queued") S.t("In der Warteschlange", "Queued") else "Claude: " + w.progress.ifBlank { "…" }) +
                        if (w.number > 1) " · Rev ${w.number}" else "", style = T.small.copy(color = Px.Cyan), maxLines = 2)
                }
                if (p.failed.isNotBlank() && p.working == null)
                    Text(S.t("Fehler: ", "Failed: ") + shortError(p.failed), style = T.small.copy(color = Px.Orange), maxLines = 2)
                if (p.publish_error.isNotBlank())
                    Text(S.t("Veröffentlichen fehlgeschlagen: ", "Publishing failed: ") + shortError(p.publish_error),
                        style = T.small.copy(color = Px.Red), maxLines = 2)
                if (p.revisions_count > 1) Text("${p.revisions_count} " + S.t("Revisionen", "revisions"), style = T.label)
            }
        }
    }
}

// ---------------------------------------------------------------- media: the video with sound, the slides

@Composable
fun PromoMediaView(api: Api, media: List<PromoMedia>, active: Boolean, modifier: Modifier = Modifier, fitHeight: Boolean = false) {
    if (media.isEmpty()) {
        Box(modifier.fillMaxWidth().aspectRatio(4f / 5f).background(Px.Card2), contentAlignment = Alignment.Center) {
            Text(S.t("Noch keine Dateien", "No files yet"), style = T.small)
        }
        return
    }
    val first = media.first()
    if (first.kind == "video") {
        PromoVideo(api, first, active, modifier, fitHeight)
        return
    }
    val pager = rememberPagerState { media.size }
    val ratio = media.first().let { if (it.width > 0 && it.height > 0) it.width.toFloat() / it.height else 4f / 5f }
    Column(modifier, horizontalAlignment = Alignment.CenterHorizontally) {
        Box(if (fitHeight) Modifier.weight(1f, fill = false) else Modifier) {
            HorizontalPager(pager, Modifier.then(sized(ratio, fitHeight)).background(Px.Card2).border(2.dp, Px.Line)) { i ->
                AsyncImage(api.url(media[i].url), null, Modifier.fillMaxSize(), contentScale = ContentScale.Fit)
            }
        }
        Row(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            repeat(media.size) { i -> Box(Modifier.size(if (i == pager.currentPage) 18.dp else 8.dp, 8.dp)
                .background(if (i == pager.currentPage) Px.Yellow else Px.Line)) }
        }
    }
}

private fun sized(ratio: Float, fitHeight: Boolean): Modifier =
    if (fitHeight) Modifier.fillMaxHeight().aspectRatio(ratio, matchHeightConstraintsFirst = true)
    else Modifier.fillMaxWidth().aspectRatio(ratio)

/** The video from the admin API (session header, the server answers ranges), with its sound; tap = pause / play,
 *  tap on the bar = jump there. Plays only while [active] (one at a time). */
@Composable
fun PromoVideo(api: Api, m: PromoMedia, active: Boolean, modifier: Modifier = Modifier, fitHeight: Boolean = false) {
    var view by remember { mutableStateOf<VideoView?>(null) }
    var prepared by remember(m.url) { mutableStateOf(false) }
    var paused by remember(m.url) { mutableStateOf(false) }
    var progress by remember { mutableFloatStateOf(0f) }
    var started by remember(m.url) { mutableStateOf(false) }
    val ratio = if (m.width > 0 && m.height > 0) m.width.toFloat() / m.height else 9f / 16f
    Box(modifier, contentAlignment = Alignment.Center) {
        Box(Modifier.then(sized(ratio, fitHeight)).background(Color.Black)
            .pointerInput(m.url) { detectTapGestures { paused = !paused } }) {
            AndroidView(
                factory = { ctx ->
                    VideoView(ctx).apply {
                        val headers = api.token?.let { mapOf("Authorization" to "Bearer $it") } ?: emptyMap()
                        setVideoURI(Uri.parse(api.url(m.url)), headers)
                        setOnPreparedListener { mp -> mp.isLooping = true; prepared = true }
                        view = this
                    }
                },
                modifier = Modifier.fillMaxSize(),
                onRelease = { it.stopPlayback() },
            )
            // the still until the first frames are there
            if (!started && m.thumb.isNotBlank()) {
                AsyncImage(api.url(m.thumb), null, Modifier.fillMaxSize(), contentScale = ContentScale.Fit)
            }
            if (paused || !prepared) {
                Box(Modifier.align(Alignment.Center).background(Color(0x99000000)).padding(horizontal = 18.dp, vertical = 10.dp)) {
                    Text(if (!prepared) "…" else "▶", style = T.block.copy(fontSize = 22.sp))
                }
            }
            Box(Modifier.align(Alignment.BottomCenter).fillMaxWidth().height(22.dp)
                .pointerInput(m.url) {
                    detectTapGestures { o ->
                        val v = view ?: return@detectTapGestures
                        if (prepared && v.duration > 0) v.seekTo((o.x / size.width * v.duration).toInt())
                    }
                }, contentAlignment = Alignment.BottomStart) {
                Box(Modifier.fillMaxWidth().height(4.dp).background(Color(0x55FFFFFF)))
                Box(Modifier.fillMaxWidth(progress).height(4.dp).background(Px.Yellow))
            }
        }
    }
    LaunchedEffect(active, prepared, paused) {
        val v = view ?: return@LaunchedEffect
        if (active && prepared && !paused) {
            v.start()
            started = true
            while (true) {
                if (v.duration > 0) progress = v.currentPosition.toFloat() / v.duration
                delay(200)
            }
        } else if (prepared) {
            v.pause()
        }
    }
}

// ---------------------------------------------------------------- actions (detail screen and "go through")

@Composable
fun PromoActions(api: Api, p: PromoPost, onChanged: (PromoPost) -> Unit, modifier: Modifier = Modifier) {
    var busy by remember(p.id) { mutableStateOf(false) }
    var error by remember(p.id) { mutableStateOf<String?>(null) }
    var feedback by remember(p.id) { mutableStateOf("") }
    var revising by remember(p.id) { mutableStateOf(false) }
    var confirmNow by remember(p.id) { mutableStateOf(false) }
    var confirmDelete by remember(p.id) { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val ctx = LocalContext.current
    fun act(block: suspend () -> PromoPost) {
        busy = true
        error = null
        scope.launch {
            try {
                onChanged(block())
                PromoBus.version++
                revising = false
                feedback = ""
            } catch (e: ApiException) {
                error = e.message
            } finally {
                busy = false
                confirmNow = false
                confirmDelete = false
            }
        }
    }
    LaunchedEffect(confirmNow) { if (confirmNow) { delay(3500); confirmNow = false } }
    LaunchedEffect(confirmDelete) { if (confirmDelete) { delay(3500); confirmDelete = false } }
    val ready = p.current != null
    Column(modifier, verticalArrangement = Arrangement.spacedBy(8.dp)) {
        when {
            p.status in listOf("review", "failed") && ready -> {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    PixelButton(S.t("FREIGEBEN", "APPROVE"), Modifier.weight(1f), color = Px.Lime, filled = true, enabled = !busy) {
                        act { api.approvePromo(p.id, now = false) }
                    }
                    NowButton(confirmNow, busy, Modifier.weight(1f)) {
                        if (confirmNow) act { api.approvePromo(p.id, now = true) } else confirmNow = true
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    PixelButton(S.t("REVISION", "REVISE"), Modifier.weight(1f), color = Px.Cyan, enabled = !busy) { revising = !revising }
                    PixelButton(S.t("ÜBERSPRINGEN", "SKIP"), Modifier.weight(1f), color = Px.Muted, enabled = !busy) {
                        act { api.skipPromo(p.id) }
                    }
                }
                // report #75: what the reviewers still see after the last fix round, as the next revision's text
                p.current?.review?.takeIf { it.open.isNotEmpty() }?.let { r ->
                    PixelButton(S.t("VORSCHLAG DER PRÜFER ÜBERNEHMEN", "TAKE THE REVIEWERS' SUGGESTION"), Modifier.fillMaxWidth(),
                        color = Px.Orange, enabled = !busy) {
                        feedback = r.open.joinToString("\n")
                        revising = true
                    }
                }
                // the latest change failed (outage, Claude's limit): the same change once more, without typing it again
                if (p.failed.isNotBlank() && p.working == null)
                    PixelButton(S.t("ÄNDERUNG NOCHMAL VERSUCHEN", "TRY THE CHANGE AGAIN"), Modifier.fillMaxWidth(), color = Px.Orange,
                        enabled = !busy) { act { api.retryPromo(p.id) } }
            }
            p.status == "approved" -> Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                NowButton(confirmNow, busy, Modifier.weight(1f)) {
                    if (confirmNow) act { api.approvePromo(p.id, now = true) } else confirmNow = true
                }
                PixelButton(S.t("ZURÜCKNEHMEN", "UNAPPROVE"), Modifier.weight(1f), color = Px.Muted, enabled = !busy) {
                    act { api.unapprovePromo(p.id) }
                }
            }
            p.status == "manual" -> {
                InfoTip(S.t("Kein Kanal verbunden: Teilen öffnet Instagram / TikTok mit den Dateien, die Caption liegt in der Zwischenablage.",
                    "No channel connected: share opens Instagram / TikTok with the files, the caption is on the clipboard."),
                    label = S.t("Von Hand posten", "Post by hand"))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    PixelButton(S.t("TEILEN", "SHARE"), Modifier.weight(1f), color = Px.Yellow, filled = true, enabled = !busy) {
                        busy = true
                        scope.launch {
                            try { sharePromo(ctx, api, p) } catch (e: ApiException) { error = e.message } finally { busy = false }
                        }
                    }
                    PixelButton(S.t("GEPOSTET", "POSTED"), Modifier.weight(1f), color = Px.Lime, enabled = !busy) {
                        act { api.postedPromo(p.id) }
                    }
                }
            }
            p.status == "failed" && !ready && p.working == null ->
                PixelButton(S.t("NOCHMAL VERSUCHEN", "TRY AGAIN"), Modifier.fillMaxWidth(), color = Px.Cyan, enabled = !busy) {
                    act { api.retryPromo(p.id) }
                }
            p.status == "making" -> PixelButton(S.t("ÜBERSPRINGEN", "SKIP"), Modifier.fillMaxWidth(), color = Px.Muted, enabled = !busy) {
                act { api.skipPromo(p.id) }
            }
            p.status == "posted" -> {
                PixelButton(if (p.winner) S.t("★ GEWINNER", "★ WINNER") else S.t("☆ ALS GEWINNER MARKIEREN", "☆ MARK AS WINNER"),
                    Modifier.fillMaxWidth(), color = Px.Yellow, filled = p.winner, enabled = !busy) {
                    act { api.winnerPromo(p.id, !p.winner) }
                }
                InfoTip(S.t("Gewinner = lief deutlich besser als die anderen (z. B. 3× die übliche Reichweite). Claude baut höchstens einmal pro Woche eine neue Variante seines Hooks.",
                    "Winner = did clearly better than the others (e.g. 3x the usual reach). Claude makes a new variant of its hook at most once a week."),
                    label = S.t("Was ist ein Gewinner?", "What is a winner?"))
                PixelButton(if (confirmDelete) S.t("SICHER? ALS GELÖSCHT MARKIEREN", "SURE? MARK AS DELETED")
                    else S.t("ALS GELÖSCHT MARKIEREN", "MARK AS DELETED"), Modifier.fillMaxWidth(), color = Px.Red,
                    filled = confirmDelete, enabled = !busy) {
                    if (confirmDelete) act { api.deletedPromo(p.id) } else confirmDelete = true
                }
                InfoTip(S.t("Hast du den Post selbst auf Instagram / TikTok gelöscht (die Schnittstellen können das nicht), nimm ihn hier aus der Übersicht. Er verschwindet aus allen Listen.",
                    "If you deleted the post on Instagram / TikTok yourself (the APIs can't), take it out of the overview here. It leaves every list."),
                    label = S.t("Extern gelöscht?", "Deleted elsewhere?"))
            }
        }
        if (revising) {
            PixelField(feedback, { feedback = it }, S.t("Was soll anders werden?", "What should change?"), singleLine = false, minLines = 3)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                PixelButton(S.t("ÄNDERN LASSEN", "SEND"), Modifier.weight(1f), color = Px.Cyan, filled = true,
                    enabled = !busy && feedback.isNotBlank()) { act { api.revisePromo(p.id, feedback.trim()) } }
                PixelButton(S.t("GANZ NEU", "ALL NEW"), Modifier.weight(1f), color = Px.Orange, enabled = !busy) {
                    act { api.revisePromo(p.id, feedback.trim(), fresh = true) }
                }
            }
            InfoTip(S.t("„Ganz neu“ = anderes Thema und anderer Look. Die bisherige Version bleibt ansehbar.",
                "\"All new\" = another topic and look. The current version stays viewable."),
                label = S.t("Was heißt „Ganz neu“?", "What is \"All new\"?"))
        }
        error?.let { Text(it, style = T.body.copy(color = Px.Orange)) }
    }
}

@Composable
private fun NowButton(confirm: Boolean, busy: Boolean, modifier: Modifier, onClick: () -> Unit) =
    PixelButton(if (confirm) S.t("SICHER? JETZT", "SURE? NOW") else S.t("JETZT POSTEN", "POST NOW"), modifier,
        color = Px.Yellow, filled = confirm, enabled = !busy, onClick = onClick)

/** Downloads the current files and opens the share sheet (Instagram / TikTok); the caption goes to the clipboard. */
private suspend fun sharePromo(ctx: Context, api: Api, p: PromoPost) {
    val rev = p.current ?: return
    val dir = File(ctx.cacheDir, "promo").apply { deleteRecursively(); mkdirs() }
    val files = rev.media.mapIndexed { i, m ->
        File(dir, "momentum_${p.id}_$i." + if (m.kind == "video") "mp4" else "jpg").also { api.download(m.url, it) }
    }
    val caption = listOf(rev.caption, rev.hashtags).filter { it.isNotBlank() }.joinToString("\n\n")
    (ctx.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager).setPrimaryClip(ClipData.newPlainText("caption", caption))
    val uris = files.map { FileProvider.getUriForFile(ctx, ctx.packageName + ".files", it) }
    val intent = if (uris.size == 1) Intent(Intent.ACTION_SEND).putExtra(Intent.EXTRA_STREAM, uris[0])
    else Intent(Intent.ACTION_SEND_MULTIPLE).putParcelableArrayListExtra(Intent.EXTRA_STREAM, ArrayList(uris))
    intent.type = if (p.kind == "video") "video/mp4" else "image/*"
    intent.putExtra(Intent.EXTRA_TEXT, caption)
    intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    ctx.startActivity(Intent.createChooser(intent, null))
}

// ---------------------------------------------------------------- one post

@Composable
fun PromoPostScreen(api: Api, id: Int, onBack: () -> Unit) {
    var post by remember { mutableStateOf<PromoPost?>(null) }
    var shownNumber by remember { mutableStateOf<Int?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var caption by remember { mutableStateOf("") }
    var hashtags by remember { mutableStateOf("") }
    var saving by remember { mutableStateOf(false) }
    var tab by rememberSaveable { mutableStateOf("info") }
    val scope = rememberCoroutineScope()
    val ctx = LocalContext.current

    fun take(p: PromoPost) {
        post = p
        caption = p.current?.caption ?: ""
        hashtags = p.current?.hashtags ?: ""
        shownNumber = null
    }
    LaunchedEffect(id, PromoBus.version) {
        try { take(api.promoPost(id)) } catch (e: ApiException) { error = e.message }
    }
    // while it's being made: the worker's progress
    LaunchedEffect(id, post?.working?.id) {
        while (post?.working != null) {
            delay(8_000)
            runCatching { api.promoPost(id) }.getOrNull()?.let { fresh ->
                val p = post
                if (p == null || fresh.current?.id != p.current?.id || fresh.working?.id != p.working?.id) take(fresh) else post = fresh
            }
        }
    }

    Column(Modifier.fillMaxSize()) {
        val p = post
        Header(if (p == null) "PROMO #$id" else (if (p.kind == "video") "VIDEO" else "POST") + " · " + slot(p.slot_at), onBack = onBack)
        if (p == null) {
            Message(error ?: "…", if (error != null) Px.Orange else Px.Muted)
            return@Column
        }
        val ready = p.revisions.filter { it.status == "ready" }
        val shown = ready.firstOrNull { it.number == shownNumber } ?: p.current ?: ready.firstOrNull()
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp).padding(bottom = 32.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                PromoKind(p.kind)
                Badge(promoStatus(p.status), promoColor(p.status))
                if (shown != null && shown.number != p.current?.number) Badge(S.t("ALTE VERSION", "OLD VERSION") + " ${shown.number}", Px.Orange)
            }
            Spacer(Modifier.height(10.dp))
            if (shown != null) {
                androidx.compose.runtime.key(shown.id) { PromoMediaView(api, shown.media, active = true) }
            } else {
                PromoMediaView(api, emptyList(), active = false)
            }
            p.working?.let { w ->
                PixelCard(Modifier.padding(top = 10.dp), border = Px.Cyan) {
                    Column {
                        Text(if (w.status == "queued") S.t("Rev ${w.number} in der Warteschlange", "Rev ${w.number} queued")
                        else S.t("Claude macht Rev ${w.number}", "Claude is making rev ${w.number}"), style = T.bodyStrong.copy(color = Px.Cyan))
                        if (w.progress.isNotBlank()) Text(w.progress, style = T.small)
                        if (w.feedback.isNotBlank()) Text("„${w.feedback}“", style = T.small)
                    }
                }
            }
            if (p.failed.isNotBlank() && p.working == null) Text(S.t("Fehler: ", "Failed: ") + p.failed,
                style = T.small.copy(color = Px.Orange), modifier = Modifier.padding(top = 8.dp))
            if (p.publish_error.isNotBlank()) {
                Text(S.t("Veröffentlichen fehlgeschlagen: ", "Publishing failed: ") + p.publish_error,
                    style = T.small.copy(color = Px.Red), modifier = Modifier.padding(top = 8.dp))
                InfoTip(S.t("Nochmal: FREIGEBEN (neue Zeit vorher einstellen) oder JETZT.", "Again: APPROVE (set a new time first) or NOW."),
                    Modifier.padding(top = 6.dp), label = S.t("Wie nochmal versuchen?", "How to try again?"))
            }
            shown?.review?.let { ReviewCard(it, Modifier.padding(top = 10.dp)) }
            shown?.sound?.let { SoundCard(it, Modifier.padding(top = 10.dp)) }

            SectionTitle(S.t("Aktionen", "Actions"))
            PromoActions(api, p, onChanged = ::take)

            Spacer(Modifier.height(16.dp))
            Segments(listOf("info" to "INFO", "caption" to "CAPTION", "slot" to S.t("TERMIN", "SLOT"),
                "revs" to "REV. ${p.revisions.size}"), tab) { tab = it }
            val locked = p.status in listOf("posted", "publishing", "deleted")
            when (tab) {
                "info" -> {
                    SectionTitle(S.t("Thema, Hook & Look", "Topic, hook & look"))
                    Text(shown?.topic?.ifBlank { null } ?: p.topic.ifBlank { "–" }, style = T.body)
                    (shown?.hook?.ifBlank { null } ?: p.hook.ifBlank { null })?.let { Text("Hook: $it", style = T.small.copy(color = Px.Text)) }
                    Text(shown?.look?.ifBlank { null } ?: p.look.ifBlank { "–" }, style = T.small)
                    if (shown?.notes?.isNotBlank() == true) {
                        SectionTitle(S.t("Notiz von Claude", "Claude's note"))
                        Text(shown.notes, style = T.small)
                    }
                    PromoNumbersSection(api, p) { scope.launch { runCatching { api.promoPost(id) }.getOrNull()?.let(::take) } }
                    UsageSection(p, shown)
                }
                "caption" -> {
                    val editable = p.current != null && !locked && p.status != "skipped"
                    SectionTitle("Caption")
                    if (editable) {
                        PixelField(caption, { caption = it }, "Caption", singleLine = false, minLines = 4)
                        Spacer(Modifier.height(8.dp))
                        PixelField(hashtags, { hashtags = it }, "#momentum #habittracker")
                        Row(Modifier.padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                            PixelButton(S.t("SPEICHERN", "SAVE"), color = Px.Yellow,
                                enabled = !saving && (caption != p.current?.caption || hashtags != p.current?.hashtags)) {
                                saving = true
                                scope.launch {
                                    try { take(api.editPromo(p.id, caption = caption, hashtags = hashtags)); PromoBus.version++ }
                                    catch (e: ApiException) { error = e.message } finally { saving = false }
                                }
                            }
                        }
                    } else {
                        PixelCard { SelectionContainer { Text(listOf(shown?.caption ?: "", shown?.hashtags ?: "").filter { it.isNotBlank() }.joinToString("\n\n").ifBlank { "–" }, style = T.body) } }
                    }
                }
                "slot" -> {
                    SectionTitle(S.t("Termin & Plattformen", "Slot & platforms"))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text(slot(p.slot_at), style = T.body, modifier = Modifier.weight(1f))
                        if (!locked) PixelButton(S.t("ÄNDERN", "CHANGE"), color = Px.Yellow) {
                            pickSlot(ctx, p.slot_at) { iso ->
                                scope.launch {
                                    try { take(api.editPromo(p.id, slotAt = iso)); PromoBus.version++ } catch (e: ApiException) { error = e.message }
                                }
                            }
                        }
                    }
                    Row(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        for (name in listOf("instagram", "tiktok")) {
                            val on = name in p.platforms
                            PixelButton((if (on) "✓ " else "") + if (name == "instagram") "INSTAGRAM" else "TIKTOK", Modifier.weight(1f),
                                color = if (on) Px.Lime else Px.Muted, enabled = !locked) {
                                val next = if (on) p.platforms - name else p.platforms + name
                                if (next.isNotEmpty()) scope.launch {
                                    try { take(api.editPromo(p.id, platforms = next)); PromoBus.version++ } catch (e: ApiException) { error = e.message }
                                }
                            }
                        }
                    }
                    if (p.result != null && p.result.isNotEmpty()) {
                        SectionTitle(S.t("Ergebnis", "Result"))
                        PixelCard { SelectionContainer { Text(p.result.entries.joinToString("\n") { (k, v) -> "$k: $v" }, style = T.small) } }
                    }
                }
                else -> {
                    SectionTitle(S.t("Revisionen", "Revisions") + " (${p.revisions.size})")
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        for (r in p.revisions) RevisionRow(r, current = r.number == p.current?.number, shown = r.number == shown?.number) {
                            if (r.status == "ready") shownNumber = r.number
                        }
                    }
                }
            }
            error?.let { Text(it, style = T.body.copy(color = Px.Orange), modifier = Modifier.padding(top = 8.dp)) }
        }
    }
}

/** "1,2 Mio. Tokens · ≈ 3 % Wochenlimit": tokens exact, the share an estimate (null = unknown, left out). */
private fun usageLine(tokens: Long, share: Double?): String {
    val de = S.lang == "de"
    fun num(x: Double, digits: Int) = "%.${digits}f".format(java.util.Locale.ROOT, x).let { if (de) it.replace('.', ',') else it }
    val n = when {
        tokens >= 1_000_000 -> num(tokens / 1e6, 1) + (if (de) " Mio." else "M")
        tokens >= 1_000 -> "${tokens / 1_000}" + (if (de) " Tsd." else "k")
        else -> tokens.toString()
    }
    val pct = share?.let { " · ≈ " + num(it, if (it < 10) 1 else 0) + " % " + S.t("Wochenlimit", "weekly limit") }
    return "$n Tokens" + (pct ?: "")
}

/** What the post cost in Claude's plan: the total, the revision shown (per model / step - where the tokens go). */
@Composable
private fun UsageSection(p: PromoPost, shown: PromoRevision?) {
    val total = p.usage
    if (total == null || total.tokens <= 0) return
    SectionTitle(S.t("Verbrauch", "Usage"))
    PixelCard {
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(usageLine(total.tokens, total.week_pct), style = T.bodyStrong.copy(color = Px.Cyan))
            InfoTip(S.t("Tokens sind exakt, der Anteil am Wochenlimit nur eine Schätzung (parallele Jobs und deine eigene Nutzung zählen mit).",
                "Tokens are exact, the weekly-limit share is only an estimate (parallel jobs and your own use count in it)."))
            val u = shown?.usage?.takeIf { it.tokens > 0 }
            if (u != null) {
                Text("REV ${shown.number}: " + usageLine(u.tokens, u.share), style = T.label.copy(color = Px.Text))
                for ((model, m) in u.models.entries.sortedByDescending { it.value.run { input + output + cache_read + cache_write } }) {
                    Text("$model: out ${m.output} · in ${m.input} · cache read ${m.cache_read} · cache write ${m.cache_write}", style = T.small)
                }
                if (u.steps.isNotEmpty()) Text(S.t("Schritte: ", "Steps: ") + u.steps.entries.sortedByDescending { it.value }.take(6)
                    .joinToString(" · ") { "${it.key} ${it.value / 1000}k" }, style = T.small)
            }
        }
    }
}

/** The Instagram sound the maker picked (with its page and the maker's research) - only Instagram gets it. */
@Composable
private fun SoundCard(s: PromoSound, modifier: Modifier = Modifier) {
    val uri = LocalUriHandler.current
    PixelCard(modifier, border = Px.Cyan) {
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(S.t("INSTAGRAM-SOUND", "INSTAGRAM SOUND"), style = T.label.copy(color = Px.Cyan))
            Text(s.title.ifBlank { s.audio_id } + if (s.artist.isNotBlank()) " / ${s.artist}" else "",
                style = T.bodyStrong.copy(color = Px.Text))
            Text((if (s.type == "original_sound") S.t("Original-Sound", "Original sound") else S.t("Musik", "Music")) +
                S.t(" · Lautstärke ${s.audio_volume} unter der Stimme", " · volume ${s.audio_volume} under the voice"), style = T.small)
            if (s.why.isNotBlank()) Text(s.why, style = T.small.copy(color = Px.Text))
            if (s.link.isNotBlank()) PixelButton(S.t("SOUND ANHÖREN", "LISTEN TO THE SOUND"), Modifier.fillMaxWidth(), color = Px.Cyan) {
                uri.openUri(s.link)
            }
            for (src in s.sources) Text(src, style = T.small.copy(color = Px.Muted), maxLines = 1,
                modifier = Modifier.fillMaxWidth().clickable { uri.openUri(src) })
            InfoTip(S.t("Instagram legt diesen Sound beim Posten über das Video ohne unsere Musik (Stimme + Effekte). " +
                "Der Player oben spielt die TikTok-Fassung mit unserer Musik.",
                "Instagram puts this sound over the video without our music (voice + effects) when it goes out. " +
                "The player above plays the TikTok version with our music."))
        }
    }
}

/** The reviewers' last word: open points (the suggested revision) and smaller notes; nothing when it was clean. */
@Composable
private fun ReviewCard(r: PromoReview, modifier: Modifier = Modifier) {
    if (r.open.isEmpty() && r.minor.isEmpty()) return
    PixelCard(modifier, border = if (r.open.isNotEmpty()) Px.Orange else Px.Line) {
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            if (r.open.isNotEmpty()) {
                Text(S.t("Nach ${r.rounds} Fix-Runden noch offen", "Still open after ${r.rounds} fix rounds"),
                    style = T.bodyStrong.copy(color = Px.Orange))
                for (x in r.open) Text("• $x", style = T.small.copy(color = Px.Text))
                InfoTip(S.t("Vorschlag der Prüfer: als Revision übernehmen (Knopf bei den Aktionen) oder so freigeben.",
                    "The reviewers suggest a revision (button in the actions) - or approve it as it is."))
            }
            if (r.minor.isNotEmpty()) {
                var minorOpen by rememberSaveable { mutableStateOf(false) }
                Row(Modifier.fillMaxWidth().clickable { minorOpen = !minorOpen }, verticalAlignment = Alignment.CenterVertically) {
                    Text(S.t("Kleinere Hinweise", "Smaller points") + " (${r.minor.size})", style = T.label.copy(color = Px.Text),
                        modifier = Modifier.weight(1f))
                    Text(if (minorOpen) "▲" else "▼", style = T.label)
                }
                if (minorOpen) for (x in r.minor) Text("• $x", style = T.small)
            }
        }
    }
}

@Composable
private fun RevisionRow(r: PromoRevision, current: Boolean, shown: Boolean, onClick: () -> Unit) {
    PixelCard(border = if (shown) Px.Yellow else Px.Line, onClick = onClick) {
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                Text("REV ${r.number}", style = T.label.copy(color = Px.Text))
                Badge(when (r.status) {
                    "ready" -> S.t("FERTIG", "READY"); "queued" -> S.t("WARTET", "QUEUED")
                    "making" -> S.t("IN ARBEIT", "MAKING"); else -> S.t("FEHLER", "FAILED")
                }, when (r.status) { "ready" -> Px.Lime; "failed" -> Px.Red; else -> Px.Cyan })
                if (current) Badge(S.t("AKTUELL", "CURRENT"), Px.Yellow)
                Spacer(Modifier.weight(1f))
                Text(date(r.finished_at ?: r.created_at), style = T.label)
            }
            if (r.feedback.isNotBlank()) Text("„${r.feedback}“", style = T.small.copy(color = Px.Text))
            if (r.topic.isNotBlank()) Text(r.topic, style = T.small)
            r.usage?.takeIf { it.tokens > 0 }?.let { Text(usageLine(it.tokens, it.share), style = T.label) }
            if (r.error.isNotBlank()) Text(r.error, style = T.small.copy(color = Px.Orange), maxLines = 3)
        }
    }
}

/** Date, then time (the phone's zone) -> ISO UTC. */
private fun pickSlot(ctx: Context, current: String?, onPicked: (String) -> Unit) {
    val zone = ZoneId.systemDefault()
    val now = current?.let { runCatching { Instant.parse(it).atZone(zone).toLocalDateTime() }.getOrNull() } ?: LocalDateTime.now()
    DatePickerDialog(ctx, { _, y, mo, d ->
        TimePickerDialog(ctx, { _, h, mi ->
            onPicked(LocalDateTime.of(y, mo + 1, d, h, mi).atZone(zone).toInstant().toString())
        }, now.hour, now.minute, true).show()
    }, now.year, now.monthValue - 1, now.dayOfMonth).show()
}

// ---------------------------------------------------------------- go through: one post after the other

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun PromoReviewScreen(api: Api, onBack: () -> Unit) {
    val posts = remember { mutableStateListOf<PromoPost>() }
    var loaded by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(Unit) {
        try { posts += api.promo("review", 0, 100).posts } catch (e: ApiException) { error = e.message }
        loaded = true
    }
    Column(Modifier.fillMaxSize()) {
        Header(S.t("DURCHWINKEN", "GO THROUGH") + if (posts.isNotEmpty()) " · ${posts.size}" else "", onBack = onBack)
        if (posts.isEmpty()) {
            Message(error ?: if (loaded) S.t("Alles erledigt", "All done") else "…", if (error != null) Px.Orange else Px.Muted)
            return@Column
        }
        val pager = rememberPagerState { posts.size }
        VerticalPager(pager, Modifier.fillMaxSize(), key = { posts.getOrNull(it)?.id ?: it }) { i ->
            val p = posts.getOrNull(i) ?: return@VerticalPager
            ReviewPage(api, p, active = pager.currentPage == i, index = i, total = posts.size) { changed ->
                if (changed.status == "review") posts[i] = changed else posts.removeAt(i)
            }
        }
    }
}

@Composable
private fun ReviewPage(api: Api, p: PromoPost, active: Boolean, index: Int, total: Int, onChanged: (PromoPost) -> Unit) {
    var expanded by remember(p.id) { mutableStateOf(false) }
    Column(Modifier.fillMaxSize().padding(horizontal = 16.dp).padding(bottom = 12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            PromoKind(p.kind)
            Text(slot(p.slot_at), style = T.label.copy(color = Px.Text))
            Spacer(Modifier.weight(1f))
            Text("${index + 1}/$total", style = T.label)
        }
        Box(Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.Center) {
            androidx.compose.runtime.key(p.current?.id) {
                PromoMediaView(api, p.current?.media ?: emptyList(), active = active, modifier = Modifier.fillMaxSize(), fitHeight = true)
            }
        }
        Text(p.topic, style = T.bodyStrong, maxLines = 1)
        p.current?.review?.open?.size?.takeIf { it > 0 }?.let { n ->
            Text(S.t("$n Punkt(e) der Prüfer offen - Vorschlag unten", "$n reviewer point(s) open - suggestion below"),
                style = T.small.copy(color = Px.Orange), maxLines = 1)
        }
        p.current?.let { c ->
            Text(listOf(c.caption, c.hashtags).filter { it.isNotBlank() }.joinToString("  "), style = T.small,
                maxLines = if (expanded) 12 else 2, modifier = Modifier.clickable { expanded = !expanded })
        }
        PromoActions(api, p, onChanged)
        if (index < total - 1) Text(S.t("↑ wischen: nächster Post", "↑ swipe: next post"), style = T.label,
            modifier = Modifier.align(Alignment.CenterHorizontally))
    }
}

// ---------------------------------------------------------------- settings

@Composable
fun PromoSettingsScreen(api: Api, onBack: () -> Unit) {
    var cfg by remember { mutableStateOf<PromoConfig?>(null) }
    var on by remember { mutableStateOf(false) }
    var lang by remember { mutableStateOf("en") }
    var limit by remember { mutableStateOf("80") }
    var work by remember { mutableStateOf(true) }
    var batchDay by remember { mutableIntStateOf(6) }
    var batchTime by remember { mutableStateOf("01:00") }
    val slots = remember { mutableStateListOf<PromoSlot>() }
    var error by remember { mutableStateOf<String?>(null) }
    var info by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()

    fun take(c: PromoConfig) {
        cfg = c
        on = c.settings.on; work = c.settings.work; lang = c.settings.lang; limit = c.settings.limit.toString()
        batchDay = c.settings.batch.day; batchTime = c.settings.batch.time
        slots.clear(); slots += c.settings.slots
    }
    LaunchedEffect(Unit) { try { take(api.promoConfig()) } catch (e: ApiException) { error = e.message } }
    fun run(block: suspend () -> Unit) {
        busy = true; error = null; info = null
        scope.launch {
            try { block() } catch (e: ApiException) { error = e.message } finally { busy = false }
        }
    }

    Column(Modifier.fillMaxSize()) {
        Header(S.t("PROMO-EINSTELLUNGEN", "PROMO SETTINGS"), onBack = onBack)
        val c = cfg
        if (c == null) {
            Message(error ?: "…", if (error != null) Px.Orange else Px.Muted)
            return@Column
        }
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp).padding(bottom = 32.dp)) {
            PixelCard {
                Column {
                    KeyValue("Worker", if (c.worker.online) S.t("online", "online") else S.t("offline", "offline") +
                        (c.worker.seen?.let { " · " + date(it) } ?: ""))
                    KeyValue("Claude", if (c.worker.claude) S.t("verbunden", "connected") else S.t("nicht verbunden", "not connected"))
                    for ((name, ch) in c.channels) KeyValue(if (name == "instagram") "Instagram" else "TikTok",
                        if (ch.connected) S.t("verbunden", "connected") else S.t("nicht verbunden (von Hand posten)", "not connected (post by hand)"))
                }
            }
            InfoTitle(S.t("Claude arbeitet", "Claude works"),
                S.t("Aus: der Worker nimmt nichts Neues an, ein laufender Post hält beim nächsten Schritt an und macht später dort weiter, wo er stand.",
                    "Off: the worker takes nothing new, a running post stops at its next step and goes on later where it stopped."))
            Segments(listOf("on" to S.t("AN", "ON"), "off" to S.t("AUS", "OFF")), if (work) "on" else "off",
                mapOf("on" to Px.Lime, "off" to Px.Orange)) { v ->
                work = v == "on"
                run { take(api.savePromoConfig(work = work)); PromoBus.version++ }
            }
            InfoTitle(S.t("Claude-Limit (dein Abo)", "Claude limit (your plan)"),
                S.t("Der Worker nutzt dasselbe Claude-Konto wie du. Ab dieser Grenze (5 Stunden oder Woche) hält er vor dem nächsten Schritt an; der Post wartet in der Warteschlange und macht später dort weiter, wo er stand.",
                    "The worker uses the same Claude account as you. From this threshold (5 hours or week) it stops before its next step; the post waits in the queue and later goes on where it stopped."))
            PixelCard {
                Column {
                    val u = c.worker.usage
                    if (u == null) Text(S.t("Noch keine Angabe vom Worker.", "No numbers from the worker yet."), style = T.small)
                    u?.session?.let { KeyValue(S.t("5-Stunden-Fenster", "5-hour window"), "${it.pct.toInt()} % · Reset ${clock(it.resets_at)}") }
                    u?.weekly?.let { KeyValue(S.t("Woche", "Week"), "${it.pct.toInt()} % · Reset ${clock(it.resets_at)}") }
                    when (c.worker.paused) {
                        "limit" -> Text(S.t("Pausiert: das Limit ist über deiner Grenze.", "Paused: the limit is above your threshold."), style = T.small.copy(color = Px.Orange))
                        "limit_hit" -> Text(S.t("Pausiert: Claude hat das Limit erreicht, weiter ab ", "Paused: Claude hit the limit, goes on from ") + clock(c.worker.paused_until), style = T.small.copy(color = Px.Orange))
                    }
                }
            }
            Row(Modifier.padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(S.t("Pause ab", "Pause from"), style = T.body)
                PixelField(limit, { v -> limit = v.filter { it.isDigit() }.take(3) }, "80", Modifier.width(90.dp), number = true)
                Text("%", style = T.body)
            }
            InfoTitle(S.t("Automatik", "Automatic"),
                S.t("An: jede Woche zum Wochenlauf macht Claude die Posts der nächsten Woche.",
                    "On: every week at the batch time Claude makes the next week's posts."))
            Segments(listOf("on" to S.t("AN", "ON"), "off" to S.t("AUS", "OFF")), if (on) "on" else "off",
                mapOf("on" to Px.Lime, "off" to Px.Orange)) { on = it == "on" }
            SectionTitle(S.t("Sprache der Posts", "Language of the posts"))
            Segments(listOf("en" to "ENGLISH", "de" to "DEUTSCH"), lang) { lang = it }
            SectionTitle(S.t("Wochenlauf (nachts)", "Weekly batch (at night)"))
            DayPicker(batchDay) { batchDay = it }
            Spacer(Modifier.height(8.dp))
            PixelField(batchTime, { batchTime = it.take(5) }, "01:00", Modifier.width(110.dp))

            SectionTitle(S.t("Termine pro Woche", "Slots a week") + " (${slots.count { it.kind == "video" }} Videos, " +
                "${slots.count { it.kind != "video" }} Posts)")
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                slots.forEachIndexed { i, s ->
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        PixelButton(dayName(s.day), Modifier.width(76.dp), color = Px.Text) { slots[i] = s.copy(day = (s.day + 1) % 7) }
                        PixelField(s.time, { slots[i] = s.copy(time = it.take(5)) }, "18:00", Modifier.width(96.dp))
                        PixelButton(if (s.kind == "video") "VIDEO" else "POST", Modifier.weight(1f),
                            color = if (s.kind == "video") Px.Cyan else Px.Yellow) {
                            slots[i] = s.copy(kind = if (s.kind == "video") "carousel" else "video")
                        }
                        PixelButton("✕", color = Px.Muted) { slots.removeAt(i) }
                    }
                }
                PixelButton(S.t("+ TERMIN", "+ SLOT"), Modifier.fillMaxWidth(), color = Px.Muted) { slots += PromoSlot(0, "18:00", "carousel") }
                InfoTip(S.t("Tag antippen = nächster Tag. Zeiten in Berliner Zeit.", "Tap the day = next day. Times in Berlin time."))
            }
            Spacer(Modifier.height(12.dp))
            PixelButton(if (busy) "…" else S.t("SPEICHERN", "SAVE"), Modifier.fillMaxWidth(), color = Px.Yellow, filled = true, enabled = !busy) {
                run {
                    take(api.savePromoConfig(on, lang, PromoBatch(batchDay, batchTime), slots.toList(), limit.toIntOrNull()))
                    info = S.t("Gespeichert", "Saved")
                    PromoBus.version++
                }
            }
            InfoTitle(S.t("Sofort erstellen", "Make now"),
                S.t("Legt die Posts der Woche für alle noch kommenden Termine an und gibt sie Claude.",
                    "Creates the week's posts for all slots still ahead and hands them to Claude."))
            Row(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                PixelButton(S.t("DIESE WOCHE", "THIS WEEK"), Modifier.weight(1f), color = Px.Cyan, enabled = !busy) {
                    run { val n = api.promoBatch("current"); info = S.t("$n Posts angelegt", "$n posts created"); PromoBus.version++ }
                }
                PixelButton(S.t("NÄCHSTE WOCHE", "NEXT WEEK"), Modifier.weight(1f), color = Px.Cyan, enabled = !busy) {
                    run { val n = api.promoBatch("next"); info = S.t("$n Posts angelegt", "$n posts created"); PromoBus.version++ }
                }
            }
            info?.let { Text(it, style = T.body.copy(color = Px.Lime), modifier = Modifier.padding(top = 8.dp)) }
            error?.let { Text(it, style = T.body.copy(color = Px.Orange), modifier = Modifier.padding(top = 8.dp)) }
            PromoIdeasSection(api)
        }
    }
}

/** The ideas Claude picks from (one per line, best with the pillar first: "LIFE: ..."); used ones stay listed dimmed. */
@Composable
private fun PromoIdeasSection(api: Api) {
    val ideas = remember { mutableStateListOf<PromoIdea>() }
    var text by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()
    fun run(block: suspend () -> List<PromoIdea>) {
        busy = true; error = null
        scope.launch {
            try { val list = block(); ideas.clear(); ideas += list } catch (e: ApiException) { error = e.message } finally { busy = false }
        }
    }
    LaunchedEffect(Unit) { run { api.promoIdeas() } }
    val open = ideas.filter { it.used_post_id == null }
    val used = ideas.filter { it.used_post_id != null }
    InfoTitle(S.t("Ideen", "Ideas") + " (${open.size} " + S.t("offen", "open") + ")",
        S.t("Claude nimmt eine Idee, die zur Säule des Tages passt, und hakt sie ab. Eine Idee pro Zeile, am besten mit Säule vorne: LIFE, FEATURE, IDEAS, GAME, FRIENDS, REAL LIFE, CRAFT.",
            "Claude takes an idea that fits the day's pillar and ticks it off. One idea per line, best with the pillar first: LIFE, FEATURE, IDEAS, GAME, FRIENDS, REAL LIFE, CRAFT."))
    Spacer(Modifier.height(8.dp))
    PixelField(text, { text = it }, "LIFE: …", singleLine = false, minLines = 2)
    PixelButton(S.t("HINZUFÜGEN", "ADD"), Modifier.fillMaxWidth().padding(top = 8.dp), color = Px.Cyan, enabled = !busy && text.isNotBlank()) {
        run { api.addPromoIdeas(text).also { text = "" } }
    }
    error?.let { Text(it, style = T.body.copy(color = Px.Orange), modifier = Modifier.padding(top = 8.dp)) }
    Column(Modifier.padding(top = 10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        for (idea in open) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(idea.text, style = T.body.copy(fontSize = 14.sp), modifier = Modifier.weight(1f))
                Text("✕", style = T.button.copy(color = Px.Muted), modifier = Modifier.clickable(enabled = !busy) {
                    run { api.deletePromoIdea(idea.id) }
                }.padding(8.dp))
            }
        }
        for (idea in used) {
            Text("✓ ${idea.text}  → #${idea.used_post_id}", style = T.small)
        }
    }
}

@Composable
private fun ColumnScope.DayPicker(day: Int, onPick: (Int) -> Unit) {
    Segments((0..6).map { it.toString() to dayName(it).uppercase() }, day.toString()) { onPick(it.toInt()) }
}
