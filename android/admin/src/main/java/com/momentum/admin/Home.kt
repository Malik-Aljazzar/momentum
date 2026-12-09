package com.momentum.admin

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shadow
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Back from a tab's first screen to the home screen (Header uses it when a screen has no back of its own). */
val LocalHomeBack = compositionLocalOf<(() -> Unit)?> { null }

/** The home screen's tiles; [index] is the tab's place in AdminApp / Alerts.tabIndex. */
private class Tile(val index: Int, val title: String, val sub: String, val sprite: List<String>, val scene: Scene)

private class Scene(val top: Color, val bottom: Color, val decor: DrawScope.(Float) -> Unit)

private val BUG = listOf("..#...#..", "...#.#...", "..#####..", ".#######.", "##.###.##", ".#######.", "##.###.##", "..#####..", "...#.#...")
private val PLAY = listOf("#........", "###......", "#####....", "#######..", "#########", "#######..", "#####....", "###......", "#........")
private val FLAG = listOf("#######..", "########.", "#######..", "########.", "#######..", "#........", "#........", "#........", "#........")
private val EYE = listOf(".........", "...###...", ".##...##.", "#..###..#", "#..###..#", ".##...##.", "...###...", ".........", ".........")
private val DISK = listOf(".#######.", "#########", ".#######.", "#.......#", "#.......#", ".#######.", "#.......#", "#.......#", ".#######.")
private val BARS = listOf("......###", "......###", "...##.###", "...##.###", "##.##.###", "##.##.###", "##.##.###", "##.##.###", "#########")

/** Scenes are drawn on a 20 x 22 grid, cell [c] px: hard pixel steps, no smoothing. */
private const val GW = 20
private const val GH = 22

private fun DrawScope.cell(c: Float, x: Int, y: Int, w: Int, h: Int, color: Color) {
    drawRect(color, Offset(x * c, y * c), Size(w * c, h * c))
}

private fun DrawScope.disc(c: Float, cx: Int, cy: Int, r: Int, color: Color) {
    for (dy in -r..r) for (dx in -r..r) if (dx * dx + dy * dy <= r * r + r / 2) cell(c, cx + dx, cy + dy, 1, 1, color)
}

private fun DrawScope.cloud(c: Float, x: Int, y: Int, color: Color) {
    cell(c, x + 1, y, 4, 1, color); cell(c, x, y + 1, 7, 1, color); cell(c, x + 2, y - 1, 3, 1, color)
}

private fun DrawScope.hills(c: Float, color: Color, base: Int, seed: Int) {
    for (x in 0 until GW) {
        val h = 2 + ((x * 7 + seed * 5) % 5) / 2 + if ((x + seed) % 6 < 3) 1 else 0
        cell(c, x, base - h, 1, GH - base + h, color)
    }
}

private fun DrawScope.stars(c: Float, vararg p: Int) {
    for (i in p.indices step 2) cell(c, p[i], p[i + 1], 1, 1, Color(0xCCFFFFFF))
}

private val SceneReports = Scene(Color(0xFF241D4F), Color(0xFF9A3F5E)) { c ->
    stars(c, 2, 2, 7, 4, 16, 1, 12, 7, 4, 8)
    disc(c, 15, 5, 3, Color(0xFFFFE9B0))
    disc(c, 16, 4, 2, Color(0xFFFFF6DA))
    hills(c, Color(0xFF1B1536), 18, 1)
    hills(c, Color(0xFF0E0B20), 21, 4)
}

private val ScenePromo = Scene(Color(0xFF3B2A5C), Color(0xFFEF7D57)) { c ->
    disc(c, 14, 14, 4, Color(0xFFFFCD75))
    disc(c, 14, 14, 3, Color(0xFFFFE6A3))
    cloud(c, 2, 5, Color(0x55FFFFFF)); cloud(c, 11, 8, Color(0x40FFFFFF))
    hills(c, Color(0xFF7A3A47), 17, 2)
    hills(c, Color(0xFF3A2748), 20, 5)
}

private val SceneContent = Scene(Color(0xFF1B242C), Color(0xFF506068)) { c ->
    cloud(c, 1, 3, Color(0xFF2F3B44)); cloud(c, 9, 2, Color(0xFF3A4852)); cloud(c, 5, 6, Color(0xFF26323A))
    // lightning
    val bolt = Color(0xFFFFE05A)
    cell(c, 14, 8, 2, 2, bolt); cell(c, 13, 10, 2, 2, bolt); cell(c, 14, 12, 2, 1, bolt); cell(c, 12, 13, 2, 2, bolt)
    for (i in 0 until 12) cell(c, (i * 7) % GW, 8 + (i * 5) % 13, 1, 2, Color(0x44A8C8E0))
}

private val SceneReview = Scene(Color(0xFF080D2B), Color(0xFF1E3E78)) { c ->
    stars(c, 1, 1, 5, 5, 9, 2, 3, 9, 17, 3, 12, 6, 18, 8, 7, 11)
    disc(c, 14, 14, 4, Color(0xFF3D5C99))
    disc(c, 13, 13, 3, Color(0xFF6486C4))
    hills(c, Color(0xFF0B1636), 20, 3)
}

private val SceneStorage = Scene(Color(0xFF29476F), Color(0xFF8FB4D8)) { c ->
    for (i in 0 until 14) cell(c, (i * 7 + 2) % GW, (i * 5) % 16, 1, 1, Color(0xDDFFFFFF))
    hills(c, Color(0xFFDCEAF5), 19, 2)
    hills(c, Color(0xFFB4CCE2), 21, 6)
    // snowy stacks
    cell(c, 3, 14, 4, 2, Color(0xFF3D5A80)); cell(c, 3, 12, 4, 2, Color(0xFF52729C)); cell(c, 3, 11, 4, 1, Color(0xFFEAF3FA))
}

private val SceneStats = Scene(Color(0xFF05121A), Color(0xFF0E4140)) { c ->
    stars(c, 2, 1, 15, 2, 8, 3, 18, 6)
    for (x in 0 until GW) {
        val y = 3 + ((x * 3) % 5) / 2
        cell(c, x, y, 1, 4, Color(0x5539D98A)); cell(c, x, y + 4, 1, 3, Color(0x3339D98A))
    }
    val hs = intArrayOf(3, 5, 4, 7, 6, 9)
    for (i in hs.indices) cell(c, 2 + i * 3, GH - hs[i] - 1, 2, hs[i] + 1, Color(0xFF1C6B57))
}

private fun tiles() = listOf(
    Tile(0, "REPORTS", S.t("Fehler & Wünsche", "Bugs & requests"), BUG, SceneReports),
    Tile(1, "PROMO", S.t("Posts für Social Media", "Social media posts"), PLAY, ScenePromo),
    Tile(2, S.t("MELDUNGEN", "CONTENT"), S.t("Gemeldete Inhalte", "Reported content"), FLAG, SceneContent),
    Tile(3, S.t("PRÜFEN", "REVIEW"), S.t("Verdeckte Bilder", "Covered pictures"), EYE, SceneReview),
    Tile(4, S.t("SPEICHER", "STORAGE"), S.t("Platz & Limit", "Space & limit"), DISK, SceneStorage),
    Tile(5, "STATS", S.t("Zahlen & Konto", "Numbers & account"), BARS, SceneStats),
)

@Composable
fun HomeScreen(onTile: (Int) -> Unit) {
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 20.dp)) {
        Text("MOMENTUM", style = T.block.copy(fontSize = 26.sp))
        Text("ADMIN", style = T.block.copy(fontSize = 26.sp, color = Px.Red))
        Spacer(Modifier.height(18.dp))
        for (row in tiles().chunked(2)) {
            Row(Modifier.fillMaxWidth().padding(bottom = 12.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                for (t in row) HomeTile(t, Modifier.weight(1f)) { onTile(t.index) }
            }
        }
    }
}

@Composable
private fun HomeTile(t: Tile, modifier: Modifier, onClick: () -> Unit) {
    val shape = RoundedCornerShape(14.dp)
    val shadow = Shadow(Color(0xCC000000), Offset(2f, 2f), 0f)
    Box(modifier.aspectRatio(GW / GH.toFloat()).clip(shape).border(2.dp, Px.Line, shape).clickable(onClick = onClick)) {
        Canvas(Modifier.fillMaxSize()) {
            val c = size.width / GW
            // sky in hard bands
            val bands = 10
            for (i in 0 until bands) {
                val f = i / (bands - 1f)
                val col = Color(
                    t.scene.top.red + (t.scene.bottom.red - t.scene.top.red) * f,
                    t.scene.top.green + (t.scene.bottom.green - t.scene.top.green) * f,
                    t.scene.top.blue + (t.scene.bottom.blue - t.scene.top.blue) * f,
                )
                drawRect(col, Offset(0f, size.height * i / bands), Size(size.width, size.height / bands + 1f))
            }
            t.scene.decor(this, c)
            // the tile's pixel icon, white, top left
            val s = c * 0.55f
            for ((y, line) in t.sprite.withIndex()) for ((x, ch) in line.withIndex())
                if (ch == '#') {
                    drawRect(Color(0xFF000000).copy(alpha = 0.35f), Offset(c * 1.2f + x * s + 2f, c * 1.2f + y * s + 2f), Size(s, s))
                    drawRect(Color.White, Offset(c * 1.2f + x * s, c * 1.2f + y * s), Size(s, s))
                }
        }
        Column(Modifier.align(Alignment.BottomStart).padding(12.dp)) {
            Text(t.title, style = T.block.copy(fontSize = 17.sp, shadow = shadow), maxLines = 1)
            Spacer(Modifier.height(2.dp))
            Text(t.sub, style = T.body.copy(fontSize = 12.sp, lineHeight = 15.sp, color = Color(0xE6FFFFFF), shadow = shadow), maxLines = 2)
        }
    }
}
