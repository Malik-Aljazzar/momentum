package com.momentum.admin

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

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

/** A posted post's newest numbers per platform (server/promo_insights.py), on its screen (INFO tab). The makers read
 *  them too, with everything else about our posts, before they pick their next idea. */
@Composable
fun PromoNumbersSection(p: PromoPost) {
    if (p.posted_at == null) return
    SectionTitle(S.t("Zahlen", "Numbers"))
    if (p.numbers.isEmpty()) {
        Text(S.t("Noch keine - die ersten kommen einen Tag nach dem Posten.", "None yet - the first come a day after posting."),
            style = T.small)
        return
    }
    for ((platform, n) in p.numbers) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.Top) {
            Text(if (platform == "instagram") "IG" else "TT", style = T.label.copy(color = Px.Text))
            Text(numbersLine(n) + if (n.stage.isNotBlank() && n.status == "ok") "  (${n.stage})" else "",
                style = T.small.copy(color = if (n.status == "ok") Px.Text else Px.Muted), modifier = Modifier.weight(1f))
        }
    }
}
