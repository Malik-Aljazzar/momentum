package com.momentum.app.widget

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Rect
import android.graphics.Typeface
import android.os.Bundle
import android.widget.RemoteViews
import androidx.work.CoroutineWorker
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.momentum.app.MainActivity
import com.momentum.app.R
import com.momentum.app.data.Api
import com.momentum.app.data.AppState
import com.momentum.app.data.LocalStore
import com.momentum.app.data.Prefs
import com.momentum.app.fmt
import com.momentum.app.fmtShort
import com.momentum.app.signed
import com.momentum.app.ui.Fonts
import com.momentum.app.ui.Lang
import com.momentum.app.ui.stringsFor
import kotlinx.serialization.json.Json
import java.time.LocalDate
import java.time.ZoneId
import kotlin.math.max
import kotlin.math.roundToInt

/*
 * "Momentum · Verlauf": the own momentum as a pixel graph over the last week, month or year (4x2, resizable).
 * The series comes from GET /api/momentum/series (server/series.py) and is cached per range (works offline); the
 * state the app caches puts today's value on it right away (a tap shows at once). It's fetched again in the
 * background when the cache is older than 10 minutes, from another day or of the other mode (with / without the
 * daily limit) - checked whenever the widgets are redrawn (Widgets.updateAll: app state, background checks, pushes).
 * The pills W · M · J switch the range of that widget (kept per appWidgetId) without opening the app; a tap on the
 * graph opens the own profile's history.
 */

private val json = Json { ignoreUnknownKeys = true; explicitNulls = false }

private const val STALE_MS = 10 * 60 * 1000L
private const val RETRY_MS = 60 * 1000L

private val YELLOW = 0xFFFFCD75.toInt()
private val LIME = 0xFFA7F070.toInt()
private val ORANGE = 0xFFEF7D57.toInt()
private val TEXT = 0xFFF4F4F4.toInt()

/** Which range each history widget shows, and when each range was fetched. */
internal object HistoryPrefs {
    private fun sp(ctx: Context) = ctx.getSharedPreferences("widgets", Context.MODE_PRIVATE)
    fun range(ctx: Context, id: Int) = HistoryRange.of(sp(ctx).getString("history_range_$id", null))
    fun setRange(ctx: Context, id: Int, r: HistoryRange) = sp(ctx).edit().putString("history_range_$id", r.key).apply()
    fun forget(ctx: Context, id: Int) = sp(ctx).edit().remove("history_range_$id").apply()
    fun fetchedAt(ctx: Context, r: HistoryRange) = sp(ctx).getLong("history_at_${r.key}", 0L)
    fun setFetchedAt(ctx: Context, r: HistoryRange, at: Long) = sp(ctx).edit().putLong("history_at_${r.key}", at).apply()
    fun triedAt(ctx: Context) = sp(ctx).getLong("history_tried", 0L)
    fun setTriedAt(ctx: Context, at: Long) = sp(ctx).edit().putLong("history_tried", at).apply()
}

private fun seriesKey(r: HistoryRange) = "momentum_series_${r.key}"

private fun cachedSeries(ctx: Context, r: HistoryRange): MomentumSeries? =
    HistorySeries.parse(LocalStore(ctx, json).read(seriesKey(r)))

/** Today in the player's time zone (the server's days), the phone's when there's no state yet. */
private fun today(st: AppState?): LocalDate {
    val zone = st?.settings?.timezone?.let { runCatching { ZoneId.of(it) }.getOrNull() } ?: ZoneId.systemDefault()
    return LocalDate.now(zone)
}

private fun historyIds(ctx: Context, mgr: AppWidgetManager = AppWidgetManager.getInstance(ctx)): IntArray =
    mgr.getAppWidgetIds(ComponentName(ctx, HistoryWidget::class.java))

private fun stale(ctx: Context, r: HistoryRange, st: AppState?, now: Long): Boolean {
    val s = cachedSeries(ctx, r) ?: return true
    return now - HistoryPrefs.fetchedAt(ctx, r) > STALE_MS || s.to != today(st).toString() ||
        (st != null && s.ranked != st.settings.dailyLimit)
}

/** Fetches in the background what the placed history widgets show, if it's old (at most once a minute; [now] for a
 *  range just switched to: at once). */
internal fun refreshHistoryIfStale(ctx: Context, st: AppState?, ids: IntArray = historyIds(ctx), now: Boolean = false) {
    if (ids.isEmpty() || Prefs(ctx).token == null) return
    val t = System.currentTimeMillis()
    if (!now && t - HistoryPrefs.triedAt(ctx) < RETRY_MS) return
    if (ids.map { HistoryPrefs.range(ctx, it) }.distinct().none { stale(ctx, it, st, t) }) return
    HistoryPrefs.setTriedAt(ctx, t)
    HistoryWorker.now(ctx)
}

/** Fetches the series of every range a placed history widget shows, then redraws them. */
internal suspend fun refreshHistory(ctx: Context) {
    val prefs = Prefs(ctx)
    val token = prefs.token ?: return
    val api = Api(prefs.serverUrl, token, prefs.language)
    val mgr = AppWidgetManager.getInstance(ctx)
    val ids = historyIds(ctx, mgr)
    val store = LocalStore(ctx, json)
    for (r in ids.map { HistoryPrefs.range(ctx, it) }.distinct()) {
        runCatching {
            val text = api.raw("GET", "/momentum/series?range=${r.key}")
            if (HistorySeries.parse(text) != null) {
                store.write(seriesKey(r), text)
                HistoryPrefs.setFetchedAt(ctx, r, System.currentTimeMillis())
            }
        }
    }
    val data = load(ctx)
    ids.forEach { drawHistory(ctx, mgr, it, data) }
}

class HistoryWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result {
        refreshHistory(applicationContext)
        return Result.success()
    }

    companion object {
        fun now(ctx: Context) = WorkManager.getInstance(ctx).enqueueUniqueWork("momentum-history",
            androidx.work.ExistingWorkPolicy.REPLACE,
            OneTimeWorkRequestBuilder<HistoryWorker>().setConstraints(
                androidx.work.Constraints.Builder().setRequiredNetworkType(androidx.work.NetworkType.CONNECTED).build()).build())
    }
}

class HistoryWidget : AppWidgetProvider() {
    override fun onUpdate(ctx: Context, mgr: AppWidgetManager, ids: IntArray) {
        val d = load(ctx)
        ids.forEach { drawHistory(ctx, mgr, it, d) }
        refreshHistoryIfStale(ctx, d.state, ids, now = true)
    }

    override fun onAppWidgetOptionsChanged(ctx: Context, mgr: AppWidgetManager, id: Int, o: Bundle) =
        drawHistory(ctx, mgr, id, load(ctx))

    override fun onDeleted(ctx: Context, ids: IntArray) = ids.forEach { HistoryPrefs.forget(ctx, it) }

    override fun onReceive(ctx: Context, intent: Intent) {
        super.onReceive(ctx, intent)
        if (intent.action != ACTION_RANGE) return
        val id = intent.getIntExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, AppWidgetManager.INVALID_APPWIDGET_ID)
        if (id == AppWidgetManager.INVALID_APPWIDGET_ID) return
        HistoryPrefs.setRange(ctx, id, HistoryRange.of(intent.getStringExtra(EXTRA_RANGE)))
        val d = load(ctx)
        drawHistory(ctx, AppWidgetManager.getInstance(ctx), id, d)
        refreshHistoryIfStale(ctx, d.state, intArrayOf(id), now = true)
    }

    companion object {
        const val ACTION_RANGE = "com.momentum.app.HISTORY_RANGE"
        const val EXTRA_RANGE = "range"
        /** MainActivity opens the own profile's history for it. */
        const val ACTION_OPEN_HISTORY = "com.momentum.app.OPEN_HISTORY"
    }
}

// ---------------------------------------------------------------- drawing

private val PILLS = intArrayOf(R.id.history_week, R.id.history_month, R.id.history_year)

private class Faces(ctx: Context) {
    val block: Typeface = Fonts.typeface(ctx, R.font.silkscreen_bold) ?: Typeface.MONOSPACE
    val label: Typeface = Fonts.typeface(ctx, R.font.silkscreen_regular) ?: Typeface.MONOSPACE
    val body: Typeface = Fonts.typeface(ctx, R.font.pixelify_medium) ?: Typeface.DEFAULT
}

private fun paint(face: Typeface, size: Float, color: Int) = Paint(Paint.ANTI_ALIAS_FLAG).apply {
    typeface = face; textSize = size; this.color = color
}

private fun alpha(color: Int, a: Int) = (color and 0x00FFFFFF) or (a.coerceIn(0, 255) shl 24)

private fun capHeight(p: Paint): Float = Rect().also { p.getTextBounds("0", 0, 1, it) }.height().toFloat()

/** Silkscreen is drawn on a grid of 8: sizes of whole multiples of 8 px (and whole-pixel positions) keep its pixels
 *  square and crisp. */
private fun crisp(px: Float) = max(8, (px / 8f).roundToInt() * 8).toFloat()

private fun Canvas.text(s: String, x: Float, y: Float, p: Paint) = drawText(s, x.roundToInt().toFloat(), y.roundToInt().toFloat(), p)

internal fun drawHistory(ctx: Context, mgr: AppWidgetManager, id: Int, data: WidgetData) {
    val (wDp, hDp) = size(mgr, id, 320, 160)
    val (bmp, d) = bitmapFor(ctx, wDp, hDp)
    val c = Canvas(bmp)
    val f = Faces(ctx)
    val S = stringsFor(if (Prefs(ctx).language == "de") Lang.DE else Lang.EN)
    val st = data.state
    val range = HistoryPrefs.range(ctx, id)
    val series = cachedSeries(ctx, range)?.let { HistorySeries.withCurrent(it, st?.momentum, today(st)) }
    val current = st?.momentum ?: series?.current ?: 0.0
    val change = series?.change ?: 0.0
    val trend = when { series == null || change == 0.0 -> YELLOW; change > 0 -> LIME; else -> ORANGE }
    val pad = 14 * d
    val pillsW = (6 + 3 * 34 + 4) * d                  // the pills' row in the layout (widget_history.xml)

    // the head: MOMENTUM (or the free one) over the number, the change on the right under the pills
    val ranked = st?.settings?.dailyLimit ?: series?.ranked ?: true
    val head = paint(f.label, crisp(9 * d), YELLOW)
    var label = if (ranked) "MOMENTUM" else S.freeMomentum.uppercase()
    while (head.measureText(label) > c.width - pad - pillsW && label.length > 4) label = label.dropLast(2) + "…"
    c.text(label, pad, 25 * d, head)
    val changeText = signed(change, ::fmt).let { if (paint(f.block, crisp(12 * d), 0).measureText(it) > c.width * .4f) signed(change, ::fmtShort) else it }
    val cp = paint(f.block, crisp(12 * d), if (series == null) alpha(TEXT, 0x60) else if (change == 0.0) alpha(TEXT, 0x8C) else trend)
    var num = fmt(current)
    val np = paint(f.block, crisp(24 * d), Color.WHITE)
    val room = c.width - 2 * pad - cp.measureText(changeText) - 10 * d
    while (np.measureText(num) > room && np.textSize > 16f) np.textSize -= 8f
    if (np.measureText(num) > room) num = fmtShort(current)
    val base = 33 * d + capHeight(np)
    c.text(num, pad, base, np)
    c.text(changeText, c.width - pad - cp.measureText(changeText), base, cp)

    // the graph: a crisp pixel line on art pixels of 2 dp, a dithered glow under it, a faint grid
    val ap = max(1, (2 * d).roundToInt())
    val gx = 10 * d
    val gTop = base + 10 * d
    val gBottom = c.height - 10 * d
    val cols = ((c.width - 2 * gx) / ap).toInt()
    val rows = ((gBottom - gTop) / ap).toInt()
    if (cols > 8 && rows > 4) {
        val x0 = ((c.width - cols * ap) / 2f).roundToInt()
        val y0 = (gTop + (gBottom - gTop - rows * ap) / 2f).roundToInt()
        val fill = Paint()
        /** One art pixel; row 0 = the bottom. */
        fun px(col: Int, row: Int, color: Int) {
            fill.color = color
            val x = x0 + col * ap
            val y = y0 + (rows - 1 - row) * ap
            c.drawRect(x.toFloat(), y.toFloat(), (x + ap).toFloat(), (y + ap).toFloat(), fill)
        }
        for (i in 0 until cols) px(i, 0, alpha(TEXT, 0x22))                                  // baseline
        for (k in 1..2) { val r = rows * k / 3; for (i in 0 until cols step 2) px(i, r, alpha(TEXT, 0x12)) }
        val values = series?.values
        if (values == null) {
            val p = paint(f.body, 11 * d, alpha(TEXT, 0x8C))
            val text = if (Prefs(ctx).token == null) S.widgetHistoryLogin else S.widgetLoading
            c.text(text, (c.width - p.measureText(text)) / 2, y0 + rows * ap / 2f + capHeight(p) / 2, p)
        } else {
            val n = cols - 1                                     // the last column: the dot for today
            for (t in HistorySeries.ticks(series)) {
                val col = (t * n).roundToInt().coerceIn(0, n - 1)
                for (r in 2 until rows step 3) px(col, r, alpha(TEXT, 0x10))
            }
            val next = st?.vehicle?.nextAt
            val mark = next?.takeIf { HistorySeries.showMark(values, it) }
            val bounds = HistorySeries.bounds(values, mark)
            val line = HistorySeries.columns(values, n)
            line.forEachIndexed { i, col ->
                val lo = HistorySeries.row(col.low, bounds, rows)
                val hi = HistorySeries.row(col.high, bounds, rows)
                for (r in 0 until lo) {                          // the glow: denser right under the line
                    val g = (r + 1f) / lo
                    px(i, r, alpha(trend, if ((i + r) % 2 == 0) (14 + 56 * g).roundToInt() else (4 + 22 * g).roundToInt()))
                }
                for (r in lo..hi) px(i, r, trend)
            }
            if (mark != null) {                                   // the next milestone, dashed, with its number
                val r = HistorySeries.row(mark, bounds, rows)
                for (i in 0 until n) if (i / 2 % 2 == 0) px(i, r, alpha(YELLOW, 0x8C))
                val p = paint(f.label, crisp(7 * d), alpha(YELLOW, 0xB0))
                val ty = y0 + (rows - 1 - r) * ap
                val y = if (r > rows - 6) ty + ap + 2 * d + capHeight(p) else ty - 2 * d
                c.text(fmtShort(mark), x0.toFloat(), y, p)
            }
            val end = HistorySeries.row(values.last(), bounds, rows).coerceIn(0, rows - 2)
            for (dc in 0..1) for (dr in 0..1) px(n - 1 + dc, end + dr, Color.WHITE)          // now
        }
    }

    val views = RemoteViews(ctx.packageName, R.layout.widget_history)
    views.setImageViewBitmap(R.id.history_graph, bmp)
    views.setContentDescription(R.id.history_graph,
        S.widgetHistorySays(fmt(current), signed(change, ::fmt), S.widgetHistoryRanges[range.ordinal]))
    views.setOnClickPendingIntent(R.id.history_graph, PendingIntent.getActivity(ctx, 44_000,
        Intent(ctx, MainActivity::class.java).setAction(HistoryWidget.ACTION_OPEN_HISTORY)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
    HistoryRange.entries.forEachIndexed { i, r ->
        views.setImageViewBitmap(PILLS[i], pill(ctx, f, S.widgetHistoryPills[i], r == range))
        views.setContentDescription(PILLS[i], S.widgetHistoryRanges[i])
        views.setOnClickPendingIntent(PILLS[i], PendingIntent.getBroadcast(ctx, 46_000 + id * 3 + i,
            Intent(ctx, HistoryWidget::class.java).setAction(HistoryWidget.ACTION_RANGE)
                .putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, id).putExtra(HistoryWidget.EXTRA_RANGE, r.key),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
    }
    mgr.updateAppWidget(id, views)
}

/** One range pill (34 x 32 dp to tap, 28 x 18 dp to see): the active one yellow like the app's selected chips,
 *  corners cut by an art pixel. */
private fun pill(ctx: Context, f: Faces, text: String, on: Boolean): Bitmap {
    val (bmp, d) = bitmapFor(ctx, 34, 32)
    val c = Canvas(bmp)
    val ap = max(1, (2 * d).roundToInt()).toFloat()
    val w = (28 * d).roundToInt().toFloat()
    val h = (18 * d).roundToInt().toFloat()
    val x = ((c.width - w) / 2).roundToInt().toFloat()
    val y = ((c.height - h) / 2).roundToInt().toFloat()
    val bg = Paint().apply { color = if (on) YELLOW else alpha(TEXT, 0x1A) }
    c.drawRect(x + ap, y, x + w - ap, y + h, bg)
    c.drawRect(x, y + ap, x + ap, y + h - ap, bg)
    c.drawRect(x + w - ap, y + ap, x + w, y + h - ap, bg)
    val p = paint(f.label, crisp(9 * d), if (on) Color.BLACK else alpha(TEXT, 0xC0))      // (the bold W is a blob)
    c.text(text, x + (w - p.measureText(text)) / 2, y + (h + capHeight(p)) / 2, p)
    return bmp
}

/** Redraws the placed history widgets (Widgets.updateAll) and fetches their series again when it's old. */
internal fun updateHistoryWidgets(ctx: Context, mgr: AppWidgetManager, data: WidgetData) {
    val ids = historyIds(ctx, mgr)
    ids.forEach { drawHistory(ctx, mgr, it, data) }
    refreshHistoryIfStale(ctx, data.state, ids)
}
