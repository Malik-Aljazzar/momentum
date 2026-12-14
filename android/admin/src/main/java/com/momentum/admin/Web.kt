package com.momentum.admin

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.serialization.json.jsonPrimitive

/*
 * The welcome page's visits and Google Play taps, each with where people came from (server/webstats.py): the bio
 * links /ig and /tt mark Instagram and TikTok; "/" takes the referrer / the in-app browser.
 */

private val SOURCE_ORDER = listOf("instagram", "tiktok", "direct", "google", "other")
private val SOURCE_COLORS = mapOf("instagram" to Color(0xFFEF7DB0), "tiktok" to Px.Cyan, "direct" to Px.Text,
    "google" to Px.Yellow, "other" to Px.Muted)

private fun sourceLabel(s: String) = when (s) {
    "instagram" -> "INSTAGRAM"; "tiktok" -> "TIKTOK"; "direct" -> S.t("DIREKT", "DIRECT"); "google" -> "GOOGLE"
    else -> S.t("ANDERE", "OTHER")
}

private fun pct(x: Double?) = x?.let { "%.1f".format(it).let { s -> if (S.lang == "de") s.replace('.', ',') else s } + " %" } ?: "–"

@Composable
fun WebScreen(api: Api, onBack: () -> Unit) {
    var stats by remember { mutableStateOf<WebStats?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var period by rememberSaveable { mutableStateOf("d7") }
    var reload by remember { mutableIntStateOf(0) }
    LaunchedEffect(reload) { try { stats = api.webStats(30); error = null } catch (e: ApiException) { error = e.message } }

    Column(Modifier.fillMaxSize()) {
        Header(S.t("WEBSEITE", "WEBSITE"), onBack = onBack) {
            Text(S.t("NEU LADEN", "RELOAD"), style = T.button.copy(color = Px.Yellow, fontSize = 11.sp),
                modifier = Modifier.clickable { reload++ }.padding(6.dp))
        }
        val st = stats
        if (st == null) {
            Message(error ?: "…", if (error != null) Px.Orange else Px.Muted)
            return@Column
        }
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp).padding(bottom = 24.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Segments(listOf("today" to S.t("HEUTE", "TODAY"), "d7" to S.t("7 TAGE", "7 DAYS"), "d30" to S.t("30 TAGE", "30 DAYS")),
                period) { period = it }
            val t = st.totals[period] ?: WebCounts()
            Tiles(listOf(
                S.t("Besuche", "Visits") to t.visits, S.t("Besucher", "Visitors") to t.visitors,
                S.t("Play-Klicks", "Play taps") to t.play, S.t("Klickten Play", "Tapped Play") to t.play_visitors,
            ), colors = listOf(Px.Text, Px.Text, Px.Lime, Px.Lime))
            Text(S.t("Klickrate: ", "Tap rate: ") + pct(t.rate) + S.t(" der Besucher", " of visitors"), style = T.small.copy(color = Px.Text))
            SectionTitle(S.t("Herkunft", "Where from"))
            PixelCard {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    val rows = SOURCE_ORDER.filter { (t.sources[it]?.visits ?: 0) + (t.sources[it]?.play ?: 0) > 0 }
                    if (rows.isEmpty()) Text(S.t("Noch nichts gezählt", "Nothing counted yet"), style = T.small)
                    for (s in rows) {
                        val c = t.sources.getValue(s)
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Swatch(SOURCE_COLORS[s] ?: Px.Muted)
                            Spacer(Modifier.width(8.dp))
                            Text(sourceLabel(s), style = T.label.copy(color = Px.Text), modifier = Modifier.width(96.dp))
                            Text(S.t("${c.visits} Besuche · ${c.visitors} Besucher · ${c.play} Play", "${c.visits} visits · ${c.visitors} visitors · ${c.play} Play")
                                + (if (c.visitors > 0) " (${pct(100.0 * c.play_visitors / c.visitors)})" else ""),
                                style = T.small.copy(color = Px.Text), modifier = Modifier.weight(1f))
                        }
                    }
                }
            }
            val days = st.days.reversed()
            SectionTitle(S.t("Besuche · 30 Tage", "Visits · 30 days"))
            SourceBars(days) { d, s -> d.sources[s]?.visits ?: 0 }
            SectionTitle(S.t("Play-Klicks · 30 Tage", "Play taps · 30 days"))
            SourceBars(days) { d, s -> d.sources[s]?.play ?: 0 }
            SectionTitle(S.t("Links für die Bio", "Links for the bios"))
            for ((name, url) in listOf("Instagram" to st.links["instagram"], "TikTok" to st.links["tiktok"])) {
                if (url != null) LinkRow(name, url)
            }
            InfoTip(S.t("Jeder Besuch und jeder Klick auf den Play-Button wird einzeln mit seiner Herkunft gespeichert: /ig = Instagram, /tt = TikTok; die normale Adresse nimmt die Herkunft aus der verweisenden Seite oder dem In-App-Browser. Ohne Cookies und ohne IP: ein Besucher zählt einmal pro Tag, ein Neuladen innerhalb von 30 Minuten nicht als neuer Besuch, Bots gar nicht. Der Play-Klick gibt die Herkunft auch an Google Play weiter (Play Console → Akquisition).",
                "Every visit and every tap on the Play button is stored on its own with where it came from: /ig = Instagram, /tt = TikTok; the plain address takes it from the referring page or the in-app browser. No cookies, no IP: a visitor counts once a day, a reload within 30 minutes isn't a new visit, bots not at all. The Play tap passes the source on to Google Play too (Play Console → acquisition)."))
            if (st.referrers.isNotEmpty()) {
                SectionTitle(S.t("Verweisende Seiten · 30 Tage", "Referring sites · 30 days"))
                for (r in st.referrers) {
                    val host = r.getOrNull(0)?.jsonPrimitive?.content ?: continue
                    val n = r.getOrNull(1)?.jsonPrimitive?.content ?: "0"
                    Text("$host · $n", style = T.small.copy(color = Px.Text))
                }
            }
        }
    }
}

@Composable
private fun LinkRow(name: String, url: String) {
    val ctx = LocalContext.current
    var copied by remember { mutableStateOf(false) }
    PixelCard {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Column(Modifier.weight(1f)) {
                Text(name.uppercase(), style = T.label)
                Text(url, style = T.body.copy(fontSize = 14.sp))
            }
            PixelButton(if (copied) S.t("KOPIERT", "COPIED") else S.t("KOPIEREN", "COPY"), color = Px.Yellow) {
                (ctx.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager).setPrimaryClip(ClipData.newPlainText(name, url))
                copied = true
            }
        }
    }
}

/** Per day a bar stacked by source (oldest left); a tap shows that day's numbers per source. */
@Composable
private fun SourceBars(days: List<WebCounts>, value: (WebCounts, String) -> Int) {
    if (days.isEmpty()) return
    var selected by remember(days) { mutableIntStateOf(days.lastIndex) }
    val total = { d: WebCounts -> SOURCE_ORDER.sumOf { value(d, it) } }
    val max = (days.maxOfOrNull(total) ?: 0).coerceAtLeast(1)
    PixelCard {
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            days.getOrNull(selected)?.let { d ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(count(total(d).toLong()), style = T.number)
                    Spacer(Modifier.width(10.dp))
                    Text(SOURCE_ORDER.filter { value(d, it) > 0 }.joinToString(" · ") { "${sourceLabel(it).take(4)} ${value(d, it)}" },
                        style = T.small, modifier = Modifier.weight(1f), maxLines = 1)
                    Text(d.day.substring(8, 10) + "." + d.day.substring(5, 7) + ".", style = T.label.copy(color = Px.Text))
                }
            }
            Canvas(
                Modifier.fillMaxWidth().height(84.dp).pointerInput(days) {
                    detectTapGestures { selected = (it.x / size.width * days.size).toInt().coerceIn(0, days.lastIndex) }
                },
            ) {
                val slot = size.width / days.size
                val gap = 2.dp.toPx()
                drawRect(Px.Line, Offset(0f, 0f), Size(size.width, 1.dp.toPx()))
                drawRect(Px.Line, Offset(0f, size.height - 1.dp.toPx()), Size(size.width, 1.dp.toPx()))
                days.forEachIndexed { i, d ->
                    var top = size.height
                    for (s in SOURCE_ORDER) {
                        val h = size.height * value(d, s) / max
                        if (h <= 0) continue
                        val c = (SOURCE_COLORS[s] ?: Px.Muted).let { if (i == selected) it else it.copy(alpha = 0.55f) }
                        drawRect(c, Offset(i * slot + gap / 2, top - h), Size(slot - gap, h))
                        top -= h
                    }
                }
            }
        }
    }
}
