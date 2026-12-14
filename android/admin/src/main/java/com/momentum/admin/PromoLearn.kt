package com.momentum.admin

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch

/*
 * Learning from posted promo posts (server/promo_insights.py): Fable analyzes each post ~3 days after it went out and
 * proposes changes to the playbook; the admin approves (in their own words, if they like) or rejects them here. The
 * playbook's active rules go into every following worker job.
 */

private fun kindLabel(kind: String) = if (kind == "experiment") S.t("EXPERIMENT", "EXPERIMENT") else S.t("REGEL", "RULE")
private fun opLabel(op: String) = when (op) {
    "change" -> S.t("ÄNDERN", "CHANGE"); "remove" -> S.t("ENTFERNEN", "REMOVE"); else -> S.t("NEU", "NEW")
}

/** "Views 135 · Reach 112 · Skip 56 % · Ø 5,6 s" - the numbers that matter most, per platform. */
fun numbersLine(n: PromoNumbers): String {
    if (n.status != "ok") return when (n.status) {
        "private" -> S.t("privat (nur unser Konto sieht ihn)", "private (only our account sees it)")
        "unavailable" -> S.t("keine Zahlen: ", "no numbers: ") + n.error
        else -> S.t("Fehler: ", "error: ") + n.error
    }
    val m = n.metrics
    fun whole(k: String) = m[k]?.let { count(it.toLong()) }
    val parts = listOfNotNull(
        (whole("views") ?: whole("view_count"))?.let { "Views $it" },
        whole("reach")?.let { "Reach $it" },
        m["reels_skip_rate"]?.let { "Skip ${it.toInt()} %" },
        m["ig_reels_avg_watch_time"]?.let { "Ø " + "%.1f".format(it / 1000).let { s -> if (S.lang == "de") s.replace('.', ',') else s } + " s" },
        (whole("likes") ?: whole("like_count"))?.let { "Likes $it" },
        (whole("shares") ?: whole("share_count"))?.let { "Shares $it" },
        whole("saved")?.let { S.t("Gespeichert $it", "Saved $it") },
        (whole("comments") ?: whole("comment_count"))?.let { S.t("Kommentare $it", "Comments $it") },
    )
    return parts.joinToString(" · ").ifBlank { "–" }
}

@Composable
private fun NumbersBlock(numbers: Map<String, PromoNumbers>) {
    for ((platform, n) in numbers) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.Top) {
            Text(if (platform == "instagram") "IG" else "TT", style = T.label.copy(color = Px.Text))
            Text(numbersLine(n) + if (n.stage.isNotBlank() && n.status == "ok") "  (${n.stage})" else "",
                style = T.small.copy(color = if (n.status == "ok") Px.Text else Px.Muted), modifier = Modifier.weight(1f))
        }
    }
}

@Composable
private fun Links(urls: List<String>) {
    val ctx = LocalContext.current
    for (u in urls) {
        Text("↗ " + u.removePrefix("https://").removePrefix("http://").take(70), style = T.small.copy(color = Px.Cyan),
            modifier = Modifier.clickable {
                runCatching { ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(u))) }
            }.padding(vertical = 2.dp))
    }
}

/** A posted post's numbers on its screen (INFO tab) and the button for an analysis now. */
@Composable
fun PromoNumbersSection(api: Api, p: PromoPost, onChanged: () -> Unit) {
    if (p.posted_at == null) return
    var busy by remember { mutableStateOf(false) }
    var info by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()
    SectionTitle(S.t("Zahlen", "Numbers"))
    if (p.numbers.isEmpty()) Text(S.t("Noch keine - die ersten kommen einen Tag nach dem Posten.",
        "None yet - the first come a day after posting."), style = T.small)
    else NumbersBlock(p.numbers)
    val running = p.analysis?.status in listOf("queued", "making")
    Row(Modifier.padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        PixelButton(if (running) S.t("FABLE ANALYSIERT…", "FABLE IS ANALYZING…") else S.t("FABLE ANALYSIEREN", "ANALYZE WITH FABLE"),
            color = Px.Cyan, enabled = !busy && !running) {
            busy = true
            scope.launch {
                try { api.analyzePromo(p.id); info = S.t("In der Warteschlange.", "Queued."); onChanged() }
                catch (e: ApiException) { info = e.message } finally { busy = false }
            }
        }
        if (p.analysis?.status == "done") Text(S.t("Analyse unter LERNEN", "Analysis under LEARN"), style = T.small)
    }
    info?.let { Text(it, style = T.small, modifier = Modifier.padding(top = 4.dp)) }
    InfoTip(S.t("Fable schaut sich jeden Post ~3 Tage nach dem Posten von selbst an. Der Knopf holt frische Zahlen und startet eine Analyse sofort.",
        "Fable looks at every post ~3 days after posting by itself. The button takes fresh numbers and starts an analysis now."),
        Modifier.padding(top = 6.dp))
}

@Composable
fun PromoLearnScreen(api: Api, onBack: () -> Unit, onOpenPost: (Int) -> Unit) {
    var tab by rememberSaveable { mutableStateOf("proposals") }
    var learn by remember { mutableStateOf<PromoLearn?>(null) }
    val older = remember { mutableStateListOf<PromoAnalysis>() }
    var end by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()

    suspend fun load() {
        try { learn = api.promoLearn(); older.clear(); end = false; error = null } catch (e: ApiException) { error = e.message }
    }
    LaunchedEffect(Unit) { load() }
    fun run(block: suspend () -> Unit) {
        busy = true; error = null
        scope.launch { try { block() } catch (e: ApiException) { error = e.message } finally { busy = false } }
    }

    Column(Modifier.fillMaxSize()) {
        Header(S.t("LERNEN", "LEARN"), onBack = onBack)
        val l = learn
        if (l == null) {
            Message(error ?: "…", if (error != null) Px.Orange else Px.Muted)
            return@Column
        }
        Segments(listOf("proposals" to S.t("VORSCHLÄGE", "PROPOSALS") + " ${l.open}", "rules" to "PLAYBOOK ${l.rules.size}",
            "analyses" to S.t("ANALYSEN", "ANALYSES")), tab,
            mapOf("proposals" to Px.Yellow, "rules" to Px.Lime, "analyses" to Px.Cyan),
            Modifier.padding(horizontal = 16.dp, vertical = 6.dp)) { tab = it }
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp).padding(top = 6.dp, bottom = 32.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)) {
            error?.let { Text(it, style = T.body.copy(color = Px.Orange)) }
            when (tab) {
                "proposals" -> {
                    InfoTip(S.t("Fable schlägt nach jeder Analyse Änderungen am Playbook vor - jeder Vorschlag mit unseren Zahlen oder Quellen. Freigegebene Regeln bekommt jeder folgende Post; den Text kannst du vorher anpassen.",
                        "After every analysis Fable proposes playbook changes - each with our numbers or sources. Approved rules go into every following post; you can change the wording first."))
                    if (l.proposals.isEmpty()) Message(S.t("Keine offenen Vorschläge", "No open proposals"))
                    for (p in l.proposals) androidx.compose.runtime.key(p.id) {
                        ProposalCard(p, busy, onOpenPost) { approve, text ->
                            run {
                                api.decideProposal(p.id, approve, text)
                                load()
                            }
                        }
                    }
                }
                "rules" -> {
                    InfoTip(S.t("Diese Regeln stehen in jedem Auftrag an Claude (\"What our numbers showed\"). Experimente laufen, bis du sie entfernst oder Fable es vorschlägt.",
                        "These rules are in every job for Claude (\"What our numbers showed\"). Experiments run until you remove them or Fable proposes it."))
                    if (l.rules.isEmpty()) Message(S.t("Noch keine Regeln", "No rules yet"))
                    for (r in l.rules) androidx.compose.runtime.key(r.id) {
                        RuleCard(r, busy) { run { api.deletePromoRule(r.id); load() } }
                    }
                }
                else -> {
                    val all = l.analyses + older
                    if (all.isEmpty()) Message(S.t("Noch keine Analysen - die erste kommt ~3 Tage nach einem Post.",
                        "No analyses yet - the first comes ~3 days after a post."))
                    for (a in all) androidx.compose.runtime.key(a.id) { AnalysisCard(a, onOpenPost) }
                    if (all.size >= 20 && !end) PixelButton(S.t("ÄLTERE", "OLDER"), Modifier.fillMaxWidth(), enabled = !busy) {
                        run {
                            val more = api.promoLearn(before = all.last().id).analyses
                            older += more
                            end = more.isEmpty()
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun ProposalCard(p: PromoProposal, busy: Boolean, onOpenPost: (Int) -> Unit, onDecide: (Boolean, String?) -> Unit) {
    var editing by remember { mutableStateOf(false) }
    var text by remember { mutableStateOf(p.text) }
    PixelCard(border = Px.Yellow) {
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                Badge(opLabel(p.op), if (p.op == "remove") Px.Orange else Px.Yellow)
                Badge(kindLabel(p.kind), if (p.kind == "experiment") Px.Cyan else Px.Lime)
                p.post?.let { post ->
                    Text("#${post.id} ${post.topic}", style = T.small, maxLines = 1,
                        modifier = Modifier.weight(1f).clickable { onOpenPost(post.id) })
                }
            }
            if (p.op != "add" && p.rule_text.isNotBlank()) Text(S.t("Bisher: ", "Now: ") + p.rule_text, style = T.small)
            if (p.op != "remove") {
                if (editing) PixelField(text, { text = it }, "Rule", singleLine = false, minLines = 3)
                else Text(text, style = T.bodyStrong)
            }
            if (p.why.isNotBlank()) Text(p.why, style = T.body.copy(fontSize = 14.sp))
            if (p.evidence.isNotEmpty()) {
                Text(S.t("BELEGE", "EVIDENCE"), style = T.label)
                for (e in p.evidence) Text("• $e", style = T.small.copy(color = Px.Text))
            }
            if (p.sources.isNotEmpty()) {
                Text(S.t("QUELLEN", "SOURCES"), style = T.label)
                Links(p.sources)
            }
            Row(Modifier.padding(top = 4.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                PixelButton(S.t("FREIGEBEN", "APPROVE"), Modifier.weight(1f), color = Px.Lime, filled = true,
                    enabled = !busy && text.isNotBlank()) { onDecide(true, text.takeIf { it != p.text }) }
                if (p.op != "remove") PixelButton(if (editing) "OK" else S.t("TEXT", "EDIT"), color = Px.Yellow, enabled = !busy) {
                    editing = !editing
                }
                PixelButton(S.t("ABLEHNEN", "REJECT"), color = Px.Orange, enabled = !busy) { onDecide(false, null) }
            }
        }
    }
}

@Composable
private fun RuleCard(r: PromoRule, busy: Boolean, onRemove: () -> Unit) {
    var confirm by remember { mutableStateOf(false) }
    PixelCard(border = if (r.kind == "experiment") Px.Cyan else Px.Lime) {
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Badge(kindLabel(r.kind), if (r.kind == "experiment") Px.Cyan else Px.Lime)
                Spacer(Modifier.weight(1f))
                Text(date(r.updated_at ?: r.created_at), style = T.small)
            }
            Text(r.text, style = T.bodyStrong)
            if (r.why.isNotBlank()) Text(r.why, style = T.small)
            Links(r.sources)
            PixelButton(if (confirm) S.t("WIRKLICH ENTFERNEN?", "REALLY REMOVE?") else S.t("ENTFERNEN", "REMOVE"),
                color = Px.Orange, filled = confirm, enabled = !busy) { if (confirm) onRemove() else confirm = true }
        }
    }
}

@Composable
private fun AnalysisCard(a: PromoAnalysis, onOpenPost: (Int) -> Unit) {
    var open by rememberSaveable { mutableStateOf(false) }
    val color = when (a.status) { "done" -> Px.Cyan; "failed" -> Px.Orange; else -> Px.Muted }
    PixelCard(border = color) {
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Badge(when (a.status) {
                    "done" -> S.t("FERTIG", "DONE"); "failed" -> S.t("FEHLER", "FAILED")
                    "making" -> S.t("LÄUFT", "RUNNING"); else -> S.t("WARTET", "QUEUED")
                }, color)
                Text("#${a.post.id} ${a.post.topic}", style = T.bodyStrong.copy(fontSize = 14.sp), maxLines = 1,
                    modifier = Modifier.weight(1f).clickable { onOpenPost(a.post.id) })
            }
            Text(date(a.finished_at ?: a.created_at), style = T.small)
            NumbersBlock(a.numbers)
            if (a.status == "making" && a.progress.isNotBlank()) Text(a.progress, style = T.small.copy(color = Px.Cyan))
            if (a.status == "failed" && a.error.isNotBlank()) Text(a.error, style = T.small.copy(color = Px.Orange))
            if (a.report.isNotBlank()) {
                if (open) SelectionContainer { Text(a.report.replace(Regex("(?m)^#+\\s*"), "").replace("**", ""), style = T.body.copy(fontSize = 14.sp)) }
                else Text(a.report.replace(Regex("(?m)^#+\\s*"), "").replace("**", "").take(220) + "…", style = T.small.copy(color = Px.Text))
                Text(if (open) S.t("WENIGER", "LESS") else S.t("GANZER BERICHT", "WHOLE REPORT"), style = T.button.copy(color = Px.Cyan, fontSize = 11.sp),
                    modifier = Modifier.clickable { open = !open }.padding(vertical = 4.dp))
            }
            if (a.proposals.isNotEmpty()) {
                for (p in a.proposals) Text("${when (p.status) { "approved" -> "✓"; "rejected" -> "✕"; "stale" -> "–"; else -> "?" }} ${opLabel(p.op)} · ${p.text.take(90)}",
                    style = T.small)
            }
            a.usage?.takeIf { it.tokens > 0 }?.let { Text(count(it.tokens) + " Tokens", style = T.small) }
        }
    }
}
