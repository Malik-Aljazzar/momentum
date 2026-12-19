package com.momentum.app.widget

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Rect
import android.graphics.RectF
import android.graphics.Typeface
import android.os.Bundle
import android.view.View
import android.widget.RemoteViews
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.OutOfQuotaPolicy
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import com.momentum.app.MainActivity
import com.momentum.app.R
import com.momentum.app.data.Api
import com.momentum.app.data.ApiException
import com.momentum.app.data.AppState
import com.momentum.app.data.LocalStore
import com.momentum.app.data.Prefs
import com.momentum.app.data.StateResponse
import com.momentum.app.ui.Emoji
import com.momentum.app.ui.Fonts
import com.momentum.app.ui.Lang
import com.momentum.app.ui.stringsFor
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.longOrNull
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.temporal.ChronoUnit
import java.util.UUID
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.roundToInt

/*
 * "Momentum · To-do" (4x2, resizable): today's tasks of the to-do extension (server/shipped_extensions/todo), ticked off
 * right from the home screen - the open ones first, then what's done today. A tap on an open task does what a tap on its
 * card in the page does: one more tap of several, or done - then its rules are tapped for the player (TodoTickWorker, the
 * taps with op ids like the quick widget's, so a retry counts nothing twice) and the day is written in the extension's
 * own format. A tap on the head (or on anything else) opens the app on the to-do tab.
 * The tasks and the days come from the extension's data on the server (/api/extensions/todo/data/...), cached (works
 * offline) and fetched again when old (10 min), from another day, or after the page changed something (JsBridge).
 * TodoLogic = the page's rules (index.html <script id="todo-logic">), both checked with web/tests/unit/todo-vector.json.
 */

private val json = Json { ignoreUnknownKeys = true; explicitNulls = false }

private const val STALE_MS = 10 * 60 * 1000L
private const val RETRY_MS = 60 * 1000L
private const val PENDING_MS = 2 * 60 * 1000L
private const val CACHE = "todo_widget"
private val ROWS = intArrayOf(R.id.todo_row_1, R.id.todo_row_2, R.id.todo_row_3, R.id.todo_row_4, R.id.todo_row_5, R.id.todo_row_6)

private val YELLOW = 0xFFFFCD75.toInt()
private val LIME = 0xFFA7F070.toInt()
private val ORANGE = 0xFFEF7D57.toInt()
private val TEXT = 0xFFF4F4F4.toInt()
private val MUTED = 0x8CF4F4F4.toInt()
private val INK = 0xFF1A1C2C.toInt()

/** The to-do list's rules (= TodoLogic in the page). Days are ISO strings ("2026-12-16"), the phone's own, like the page's. */
internal object TodoLogic {
    data class Task(
        val id: String, val name: String = "", val icon: String? = null, val type: String = "days", val every: Int = 1,
        val days: List<Int> = emptyList(), val day: Int? = null, val date: String? = null, val start: String? = null,
        val times: Int = 1, val taps: List<Pair<Int, Int>> = emptyList(), val done: String? = null, val created: String = "",
        /** its own momentum when done (gain.add in the page; POST /extensions/todo/gain here) */
        val momentum: Int = 0,
    )
    data class Entry(val n: Int = 0, val done: String? = null, val gain: Double = 0.0, val name: String? = null, val ev: List<Int> = emptyList())

    private fun JsonObject.str(k: String) = (this[k] as? JsonPrimitive)?.takeIf { it.isString }?.content?.takeIf { it.isNotEmpty() }
    private fun JsonObject.int(k: String) = (this[k] as? JsonPrimitive)?.intOrNull

    fun task(id: String, v: JsonObject): Task {
        val r = v["repeat"] as? JsonObject ?: JsonObject(emptyMap())
        return Task(
            id, v.str("name").orEmpty(), v.str("icon"), r.str("type") ?: "days", r.int("every") ?: 1,
            (r["days"] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.intOrNull }.orEmpty(), r.int("day"), r.str("date"),
            v.str("start"), v.int("times") ?: 1,
            (v["taps"] as? JsonArray)?.mapNotNull { l -> (l as? JsonObject)?.let { o -> o.int("rule")?.let { it to (o.int("n") ?: 1) } } }.orEmpty(),
            v.str("done"), v.str("created").orEmpty(), maxOf(0, v.int("momentum") ?: 0),
        )
    }

    /** the list's order (= the page's sort when it loads the tasks): recurring before one-off ones, then the oldest first */
    fun ordered(tasks: List<Task>) = tasks.sortedWith(compareBy({ it.type == "once" }, { it.created }))

    fun entry(o: JsonObject) = Entry(o.int("n") ?: 0, o.str("done"), (o["gain"] as? JsonPrimitive)?.content?.toDoubleOrNull() ?: 0.0,
        o.str("name"), (o["ev"] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.intOrNull }.orEmpty())

    /** a day's document {t: {<task id>: entry}} */
    fun day(v: JsonObject?): Map<String, Entry> =
        (v?.get("t") as? JsonObject)?.mapNotNull { (id, e) -> (e as? JsonObject)?.let { id to entry(it) } }?.toMap().orEmpty()

    private fun d(k: String) = LocalDate.parse(k)
    fun addDays(k: String, n: Long) = d(k).plusDays(n).toString()
    fun weekday(k: String) = d(k).dayOfWeek.value                       // Monday 1 .. Sunday 7

    private fun periodStart(t: Task, today: String) = when (t.type) {
        "week" -> addDays(today, 1L - weekday(today))
        "month" -> today.substring(0, 8) + "01"
        "once" -> t.date?.takeIf { it < today } ?: today
        else -> today
    }

    private fun inPeriod(t: Task, days: Map<String, Map<String, Entry>>, today: String): List<Entry> {
        val from = periodStart(t, today)
        return days.filterKeys { it >= from && it <= today }.values.mapNotNull { it[t.id] }
    }

    /** due on [day] (done or not) */
    fun dueOn(t: Task, day: String): Boolean {
        if (t.type != "once" && t.start != null && day < t.start) return false
        return when (t.type) {
            "days" -> ChronoUnit.DAYS.between(d(t.start ?: day), d(day)) % max(1, t.every) == 0L
            "weekdays" -> weekday(day) in t.days
            "week", "month" -> true
            "monthday" -> {
                val last = d(day).lengthOfMonth()
                val want = if (t.day == 0 || (t.day ?: 0) > last) last else t.day
                d(day).dayOfMonth == want
            }
            "once" -> t.date != null && t.date <= day
            else -> false
        }
    }

    fun doneNow(t: Task, days: Map<String, Map<String, Entry>>, today: String) =
        if (t.type == "once") t.done != null else inPeriod(t, days, today).any { it.done != null }

    /** taps made towards it in its period (a task that needs several) */
    fun clicks(t: Task, days: Map<String, Map<String, Entry>>, today: String) =
        inPeriod(t, days, today).filter { it.done == null }.sumOf { it.n }

    fun isOpen(t: Task, days: Map<String, Map<String, Entry>>, today: String) = dueOn(t, today) && !doneNow(t, days, today)

    /** the ids done today, the latest first */
    fun doneToday(days: Map<String, Map<String, Entry>>, today: String): List<String> =
        days[today].orEmpty().filter { it.value.done != null }.toList().sortedByDescending { it.second.done }.map { it.first }

    /** the next day after today it's due again (null: never - a one-off that's done) */
    fun nextDue(t: Task, today: String): String? = when (t.type) {
        "once" -> if (t.done != null) null else t.date?.takeIf { it > today }
        "week" -> addDays(today, 8L - weekday(today))
        "month" -> d(today).withDayOfMonth(1).plusMonths(1).toString()
        else -> (1L..400L).map { addDays(today, it) }.firstOrNull { dueOn(t, it) }
    }

    /** one tap of a rule: whole numbers, accelerators round up, decelerators down (= applied() in Format.kt) */
    fun ruleGain(kind: String, value: Double): Int {
        val v = Math.round(value * 1e6) / 1e6
        return if (kind == "dec") -floor(v).toInt() else ceil(v).toInt()
    }

    /** what its taps bring (rules: id -> kind to value; gone ones count nothing) */
    /** what it brings: its own momentum and its rules' taps (gone rules count nothing) */
    fun gainOf(t: Task, rules: Map<Int, Pair<String, Double>>) =
        t.momentum + t.taps.sumOf { (rule, n) -> rules[rule]?.let { ruleGain(it.first, it.second) * n } ?: 0 }
}

// ---------------------------------------------------------------- the cache

/** What the widget shows: the tasks and the last days, as fetched last (installed false: the player hasn't got it). */
internal class TodoSnapshot(val installed: Boolean, val tasks: List<TodoLogic.Task>, val days: Map<String, Map<String, TodoLogic.Entry>>, val at: Long)

internal object TodoCache {
    const val EXT = "todo"
    private fun sp(ctx: Context) = ctx.getSharedPreferences("widgets", Context.MODE_PRIVATE)

    fun read(ctx: Context): TodoSnapshot? {
        val o = LocalStore(ctx, json).read(CACHE)?.let { runCatching { json.parseToJsonElement(it).jsonObject }.getOrNull() } ?: return null
        val tasks = (o["tasks"] as? JsonArray)?.mapNotNull { d ->
            (d as? JsonObject)?.let { doc -> (doc["key"] as? JsonPrimitive)?.content?.let { k -> (doc["value"] as? JsonObject)?.let { TodoLogic.task(k, it) } } }
        }.orEmpty().let(TodoLogic::ordered)
        val days = (o["days"] as? JsonArray)?.mapNotNull { d ->
            (d as? JsonObject)?.let { doc -> (doc["key"] as? JsonPrimitive)?.content?.let { it to TodoLogic.day(doc["value"] as? JsonObject) } }
        }?.toMap().orEmpty()
        return TodoSnapshot((o["installed"] as? JsonPrimitive)?.content == "true", tasks, days,
            (o["at"] as? JsonPrimitive)?.longOrNull ?: 0L)
    }

    fun write(ctx: Context, installed: Boolean, tasks: List<JsonElement>, days: JsonElement?) =
        LocalStore(ctx, json).write(CACHE, buildJsonObject {
            put("installed", installed)
            put("at", System.currentTimeMillis())
            putJsonArray("tasks") { tasks.forEach { add(it) } }
            put("days", days ?: JsonArray(emptyList()))
        }.toString())

    /** tasks tapped in the widget whose taps are still on their way (shown yellow meanwhile) */
    fun pending(ctx: Context): Set<String> {
        val now = System.currentTimeMillis()
        return sp(ctx).getStringSet("todo_pending", emptySet()).orEmpty()
            .mapNotNull { s -> s.split("|").takeIf { it.size == 2 && now - (it[1].toLongOrNull() ?: 0L) < PENDING_MS }?.get(0) }.toSet()
    }

    fun setPending(ctx: Context, id: String, on: Boolean) {
        val now = System.currentTimeMillis()
        val keep = sp(ctx).getStringSet("todo_pending", emptySet()).orEmpty().filter { !it.startsWith("$id|") }.toMutableSet()
        if (on) keep += "$id|$now"
        sp(ctx).edit().putStringSet("todo_pending", keep).apply()
    }

    fun triedAt(ctx: Context) = sp(ctx).getLong("todo_tried", 0L)
    fun setTriedAt(ctx: Context, at: Long) = sp(ctx).edit().putLong("todo_tried", at).apply()
}

private fun todoIds(ctx: Context, mgr: AppWidgetManager = AppWidgetManager.getInstance(ctx)): IntArray =
    mgr.getAppWidgetIds(ComponentName(ctx, TodoWidget::class.java))

private fun today() = LocalDate.now().toString()

/** Fetches the to-do data in the background when it's old, from another day or [now] (at most once a minute else). */
internal fun refreshTodoIfStale(ctx: Context, ids: IntArray = todoIds(ctx), now: Boolean = false) {
    if (ids.isEmpty() || Prefs(ctx).token == null) return
    val t = System.currentTimeMillis()
    if (!now && t - TodoCache.triedAt(ctx) < RETRY_MS) return
    val snap = TodoCache.read(ctx)
    val stale = snap == null || t - snap.at > STALE_MS || LocalDate.now().toString() != java.time.Instant.ofEpochMilli(snap.at)
        .atZone(java.time.ZoneId.systemDefault()).toLocalDate().toString()
    if (!now && !stale) return
    TodoCache.setTriedAt(ctx, t)
    TodoRefreshWorker.now(ctx)
}

/** Redraws the placed to-do widgets from the cache (and fetches if it's old) - Widgets.updateAll. */
internal fun updateTodoWidgets(ctx: Context, mgr: AppWidgetManager, data: WidgetData) {
    val ids = todoIds(ctx, mgr)
    if (ids.isEmpty()) return
    ids.forEach { drawTodo(ctx, mgr, it, data) }
    refreshTodoIfStale(ctx, ids)
}

private suspend fun fetchAll(api: Api, path: String): List<JsonElement> {
    val out = mutableListOf<JsonElement>()
    while (true) {
        val r = json.parseToJsonElement(api.raw("GET", "$path&offset=${out.size}&limit=100")).jsonObject
        val docs = r["docs"]?.jsonArray.orEmpty()
        out += docs
        val total = (r["total"] as? JsonPrimitive)?.intOrNull ?: 0
        if (docs.isEmpty() || out.size >= total || out.size >= 500) return out
    }
}

/** Fetches the tasks and the last 40 days, then redraws. Not downloaded / extensions off: says so. */
internal suspend fun refreshTodo(ctx: Context) {
    val prefs = Prefs(ctx)
    val token = prefs.token ?: return
    val api = Api(prefs.serverUrl, token, prefs.language)
    try {
        val tasks = fetchAll(api, "/extensions/${TodoCache.EXT}/data/tasks?order=key")
        val days = json.parseToJsonElement(api.raw("GET", "/extensions/${TodoCache.EXT}/data/days?order=-key&limit=40")).jsonObject["docs"]
        TodoCache.write(ctx, true, tasks, days)
    } catch (e: ApiException) {
        if (e.status == 404 || e.status == 409) TodoCache.write(ctx, false, emptyList(), null)     // not there (any more)
    }
    val mgr = AppWidgetManager.getInstance(ctx)
    val data = load(ctx)
    todoIds(ctx, mgr).forEach { drawTodo(ctx, mgr, it, data) }
}

class TodoRefreshWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result {
        refreshTodo(applicationContext)
        return Result.success()
    }

    companion object {
        fun now(ctx: Context, delayMs: Long = 0) = WorkManager.getInstance(ctx).enqueueUniqueWork("momentum-todo", ExistingWorkPolicy.REPLACE,
            OneTimeWorkRequestBuilder<TodoRefreshWorker>().setInitialDelay(delayMs, java.util.concurrent.TimeUnit.MILLISECONDS)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()).build())
    }
}

/**
 * A task ticked in the widget: like a tap on its card in the page - read fresh, one more tap of several, or done: its
 * rules tapped for the player (each tap with an op id, so a retry after a lost connection counts nothing twice and still
 * learns the event), the day written with the events (the page takes them back on undo), a one-off marked done.
 */
class TodoTickWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result {
        val ctx = applicationContext
        val prefs = Prefs(ctx)
        val token = prefs.token ?: return Result.success()
        val id = inputData.getString(TodoWidget.EXTRA_TASK) ?: return Result.success()
        val day = inputData.getString("day") ?: today()
        val op = inputData.getString("op") ?: UUID.randomUUID().toString().take(12)
        val api = Api(prefs.serverUrl, token, prefs.language)
        val base = "/extensions/${TodoCache.EXT}/data"
        return try {
            val value = json.parseToJsonElement(api.raw("GET", "$base/tasks/$id")).jsonObject["doc"]?.jsonObject?.get("value")
                ?.jsonObject ?: return done(ctx, id)
            val task = TodoLogic.task(id, value)
            val fresh = try {
                json.parseToJsonElement(api.raw("GET", "$base/days/$day")).jsonObject["doc"]?.jsonObject?.get("value")?.jsonObject
            } catch (e: ApiException) {
                if (e.status == 404) null else throw e
            }
            val days = TodoCache.read(ctx)?.days.orEmpty() + (day to TodoLogic.day(fresh))
            if (!TodoLogic.isOpen(task, days, day)) return done(ctx, id)
            val t = (fresh?.get("t") as? JsonObject).orEmpty().toMutableMap()
            val mine = (t[id] as? JsonObject).orEmpty()
            val n = ((mine["n"] as? JsonPrimitive)?.intOrNull ?: 0) + 1
            if (TodoLogic.clicks(task, days, day) + 1 < task.times) {
                t[id] = buildJsonObject { put("n", n); put("name", task.name) }                  // one more of several
            } else {
                val rules = load(ctx).state?.rules.orEmpty().filter { it.tappable }.associateBy { it.id }
                val ev = mutableListOf<Int>()
                var gain = 0.0
                var last: AppState? = null
                var k = 0
                var refused = false               // a tap refused (the daily limit): done all the same, with the taps so far (= the page)
                if (task.momentum > 0) {          // its own momentum first (= the page's complete)
                    val body = buildJsonObject {
                        put("amount", task.momentum); put("label", task.name); task.icon?.let { put("icon", it) }; put("op_id", "$op-g")
                    }
                    try {
                        val r = json.parseToJsonElement(api.raw("POST", "/extensions/${TodoCache.EXT}/gain", body)).jsonObject
                        (r["event_id"] as? JsonPrimitive)?.intOrNull?.let { ev += it }
                        gain += (r["delta"] as? JsonPrimitive)?.content?.toDoubleOrNull() ?: 0.0
                        last = runCatching { json.decodeFromJsonElement(StateResponse.serializer(), r).state }.getOrNull() ?: last
                    } catch (e: ApiException) {
                        if (e.status == 0) throw e
                        refused = true
                    }
                }
                for ((rule, times) in task.taps) {
                    if (rule !in rules) continue
                    for (i in 0 until times) {
                        if (refused) break
                        val body = buildJsonObject { put("at", inputData.getString("at") ?: OffsetDateTime.now().toString()); put("op_id", "$op-${k++}") }
                        val r = try {
                            json.parseToJsonElement(api.raw("POST", "/rules/$rule/trigger", body)).jsonObject
                        } catch (e: ApiException) {
                            if (e.status == 0) throw e
                            refused = true
                            continue
                        }
                        (r["event_id"] as? JsonPrimitive)?.intOrNull?.let { ev += it }
                        gain += (r["delta"] as? JsonPrimitive)?.content?.toDoubleOrNull() ?: 0.0
                        last = runCatching { json.decodeFromJsonElement(StateResponse.serializer(), r).state }.getOrNull() ?: last
                    }
                }
                t[id] = buildJsonObject {
                    put("n", n); put("done", java.time.Instant.now().toString()); put("name", task.name); put("gain", gain)
                    putJsonArray("ev") { ev.forEach { add(JsonPrimitive(it)) } }
                }
                last?.let { LocalStore(ctx, json).write("state", json.encodeToString(AppState.serializer(), it)) }
                if (task.type == "once") {
                    val v = value.toMutableMap().apply { put("done", JsonPrimitive(day)) }
                    api.raw("PUT", "$base/tasks/$id", buildJsonObject { put("value", JsonObject(v)) })
                }
            }
            api.raw("PUT", "$base/days/$day", buildJsonObject { put("value", buildJsonObject { put("t", JsonObject(t)) }) })
            done(ctx, id)
        } catch (e: ApiException) {
            if (e.status == 0) Result.retry() else {                  // offline: again later (the op ids keep it single)
                TodoCache.setPending(ctx, id, false)
                refreshTodo(ctx)
                Result.success()
            }
        }
    }

    private suspend fun done(ctx: Context, id: String): Result {
        TodoCache.setPending(ctx, id, false)
        refreshTodo(ctx)
        Widgets.updateAll(ctx)
        return Result.success()
    }

    override suspend fun getForegroundInfo() = androidx.work.ForegroundInfo(4243,
        androidx.core.app.NotificationCompat.Builder(applicationContext, com.momentum.app.data.Notifier.CHANNEL_ACTIVITY)
            .setSmallIcon(R.drawable.ic_stat_momentum).setContentTitle("Momentum").build())
}

class TodoWidget : AppWidgetProvider() {
    override fun onUpdate(ctx: Context, mgr: AppWidgetManager, ids: IntArray) {
        val d = load(ctx)
        ids.forEach { drawTodo(ctx, mgr, it, d) }
        refreshTodoIfStale(ctx, ids)
    }

    override fun onAppWidgetOptionsChanged(ctx: Context, mgr: AppWidgetManager, id: Int, o: Bundle) = drawTodo(ctx, mgr, id, load(ctx))

    override fun onReceive(ctx: Context, intent: Intent) {
        super.onReceive(ctx, intent)
        if (intent.action != ACTION_TICK) return
        val task = intent.getStringExtra(EXTRA_TASK) ?: return
        if (task in TodoCache.pending(ctx)) return                   // already on its way
        TodoCache.setPending(ctx, task, true)
        val mgr = AppWidgetManager.getInstance(ctx)
        val d = load(ctx)
        todoIds(ctx, mgr).forEach { drawTodo(ctx, mgr, it, d) }      // yellow at once
        WorkManager.getInstance(ctx).enqueue(OneTimeWorkRequestBuilder<TodoTickWorker>()
            .setExpedited(OutOfQuotaPolicy.RUN_AS_NON_EXPEDITED_WORK_REQUEST)
            // fixed now: the day it was ticked on, the taps' time and op ids (a retry is deduplicated)
            .setInputData(workDataOf(EXTRA_TASK to task, "day" to today(), "at" to OffsetDateTime.now().toString(),
                "op" to UUID.randomUUID().toString().take(12))).build())
    }

    companion object {
        const val ACTION_TICK = "com.momentum.app.TODO_TICK"
        const val EXTRA_TASK = "task"
        /** MainActivity opens the to-do tab for it. */
        const val ACTION_OPEN_TODO = "com.momentum.app.OPEN_TODO"

        /** The page changed the to-do data (JsBridge): fetch it again soon (several changes in a row: once). */
        fun changed(ctx: Context) {
            if (todoIds(ctx).isNotEmpty()) TodoRefreshWorker.now(ctx, delayMs = 1500)
        }
    }
}

// ---------------------------------------------------------------- drawing

private class TodoFaces(ctx: Context) {
    val block: Typeface = Fonts.typeface(ctx, R.font.silkscreen_bold) ?: Typeface.MONOSPACE
    val label: Typeface = Fonts.typeface(ctx, R.font.silkscreen_regular) ?: Typeface.MONOSPACE
    val body: Typeface = Fonts.typeface(ctx, R.font.pixelify_medium) ?: Typeface.DEFAULT
}

private fun paint(face: Typeface, size: Float, color: Int) = Paint(Paint.ANTI_ALIAS_FLAG).apply { typeface = face; textSize = size; this.color = color }

/** Silkscreen is drawn on a grid of 8: whole multiples of 8 px keep its pixels square. */
private fun crisp(px: Float) = max(8, (px / 8f).roundToInt() * 8).toFloat()

private val NEAREST = Paint().apply { isFilterBitmap = false; isAntiAlias = false }
private val sprites = HashMap<String, Bitmap?>()

private fun sprite(ctx: Context, name: String): Bitmap? = sprites.getOrPut(name) {
    runCatching { ctx.assets.open("sprites/icons/$name.png").use { BitmapFactory.decodeStream(it) } }.getOrNull()
}

private fun ellipsize(text: String, p: Paint, room: Float): String {
    if (p.measureText(text) <= room) return text
    var s = text
    while (s.isNotEmpty() && p.measureText("$s…") > room) s = s.dropLast(1)
    return "$s…"
}

/** A pixel box (11x11 art pixels): empty, waiting (yellow) or done (lime with a tick) - = checkbox() in the page. */
private fun Canvas.box(x: Float, y: Float, cell: Float, state: Int) {
    val fill = when (state) { 2 -> LIME; 1 -> YELLOW; else -> 0xFF2A2E40.toInt() }
    val p = Paint()
    fun r(cx: Int, cy: Int, w: Int, h: Int, c: Int) { p.color = c; drawRect(x + cx * cell, y + cy * cell, x + (cx + w) * cell, y + (cy + h) * cell, p) }
    r(1, 0, 9, 1, INK); r(1, 10, 9, 1, INK); r(0, 1, 1, 9, INK); r(10, 1, 1, 9, INK)
    r(1, 1, 9, 9, fill)
    if (state == 2) listOf(2 to 5, 3 to 6, 4 to 7, 5 to 6, 6 to 5, 7 to 4, 8 to 3).forEach { (cx, cy) -> r(cx, cy, 1, 2, INK) }
    else if (state == 0) r(1, 1, 9, 1, 0xFF3A3F56.toInt())
}

private fun openTodo(ctx: Context) = PendingIntent.getActivity(ctx, 47_000,
    Intent(ctx, MainActivity::class.java).setAction(TodoWidget.ACTION_OPEN_TODO)
        .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP),
    PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

internal fun drawTodo(ctx: Context, mgr: AppWidgetManager, id: Int, data: WidgetData) {
    val (wDp, hDp) = size(mgr, id, 320, 160)
    val views = RemoteViews(ctx.packageName, R.layout.widget_todo)
    val f = TodoFaces(ctx)
    val S = stringsFor(if (Prefs(ctx).language == "de") Lang.DE else Lang.EN)
    val today = today()
    val snap = TodoCache.read(ctx)
    val pending = TodoCache.pending(ctx)
    val rules = data.state?.rules.orEmpty().filter { it.tappable }.associate { it.id to (it.kind to it.value) }
    val open = snap?.tasks.orEmpty().filter { TodoLogic.isOpen(it, snap!!.days, today) }
    val doneIds = snap?.let { TodoLogic.doneToday(it.days, today) }.orEmpty()
    val byId = snap?.tasks.orEmpty().associateBy { it.id }
    val total = open.size + doneIds.size
    val rowsFit = ((hDp - 12 - 36) / 36).coerceIn(1, ROWS.size)            // widget_todo.xml: head 36 dp, rows 34 + 2
    val w = wDp - 12

    // the head: TO-DO, how many are done, a bar of them
    run {
        val (bmp, d) = bitmapFor(ctx, w, 36)
        val c = Canvas(bmp)
        val head = paint(f.block, crisp(11 * d), YELLOW)
        c.drawText(S.widgetTodoTitle.uppercase(), (8 * d).roundToInt().toFloat(), (18 * d).roundToInt().toFloat(), head)
        if (total > 0) {
            val p = paint(f.body, 13 * d, MUTED)
            val t = S.widgetTodoProgress(doneIds.size, total)
            c.drawText(t, c.width - 8 * d - p.measureText(t), 17 * d, p)
            val segs = total.coerceAtMost(12)
            val gap = 2 * d
            val sw = (c.width - 16 * d - gap * (segs - 1)) / segs
            val filled = doneIds.size.toFloat() / total * segs
            val bar = Paint()
            for (i in 0 until segs) {
                bar.color = if (i + 1 <= filled + .001f) LIME else 0x29FFFFFF
                val x = 8 * d + i * (sw + gap)
                c.drawRect(x, 25 * d, x + sw, 30 * d, bar)
            }
        }
        views.setImageViewBitmap(R.id.todo_head, bmp)
        views.setOnClickPendingIntent(R.id.todo_head, openTodo(ctx))
    }

    // the rows: open tasks (a tap ticks one off), then today's done ones; a word when there's nothing
    data class Row(val task: TodoLogic.Task?, val name: String, val state: Int, val gain: Int, val note: String?, val message: String? = null,
                   val messageColor: Int = MUTED)
    val rows = mutableListOf<Row>()
    when {
        Prefs(ctx).token == null -> rows += Row(null, "", 0, 0, null, S.widgetHistoryLogin)
        snap == null -> rows += Row(null, "", 0, 0, null, "…")                       // not fetched yet
        !snap.installed -> rows += Row(null, "", 0, 0, null, S.widgetTodoGet, YELLOW)
        else -> {
            open.forEach { t ->
                val n = snap?.let { TodoLogic.clicks(t, it.days, today) } ?: 0
                rows += Row(t, t.name, if (t.id in pending) 1 else 0, TodoLogic.gainOf(t, rules), if (t.times > 1) "$n/${t.times}" else null)
            }
            if (open.isEmpty()) rows += Row(null, "", 0, 0, null, if (doneIds.isNotEmpty()) S.widgetTodoAllDone else S.widgetTodoEmpty,
                if (doneIds.isNotEmpty()) LIME else MUTED)
            doneIds.forEach { did ->
                val t = byId[did]
                val e = snap!!.days[today]?.get(did)
                rows += Row(t ?: TodoLogic.Task(did, e?.name ?: "?"), t?.name ?: e?.name ?: "?", 2, (e?.gain ?: 0.0).roundToInt(), null)
            }
        }
    }
    val shown = if (rows.size > rowsFit) rows.take(rowsFit - 1) + Row(null, "", 0, 0, null, S.widgetTodoMore(rows.size - rowsFit + 1)) else rows
    ROWS.forEachIndexed { i, slot ->
        val r = shown.getOrNull(i)
        if (i >= rowsFit || r == null) { views.setViewVisibility(slot, View.GONE); return@forEachIndexed }
        views.setViewVisibility(slot, View.VISIBLE)
        val (bmp, d) = bitmapFor(ctx, w, 34)
        val c = Canvas(bmp)
        if (r.message != null) {
            val p = paint(f.body, 13 * d, r.messageColor)
            c.drawText(ellipsize(r.message, p, c.width - 16 * d), 8 * d, 22 * d, p)
            views.setOnClickPendingIntent(slot, openTodo(ctx))
        } else {
            val t = r.task!!
            val bg = when { r.gain > 0 -> 0xFF1B3532.toInt(); r.gain < 0 -> 0xFF3A1A2A.toInt(); else -> 0xFF1E2233.toInt() }
            val fade = if (r.state == 2) 0x99 else 0xFF
            c.drawRoundRect(RectF(0f, 0f, c.width.toFloat(), c.height.toFloat()), 14 * d, 14 * d,
                Paint(Paint.ANTI_ALIAS_FLAG).apply { color = bg; alpha = fade })
            val cell = (16 * d / 11f)
            c.box(10 * d, (c.height - 11 * cell) / 2, cell, r.state)
            val ix = 34 * d
            val isz = 20 * d
            if (t.icon != null && Emoji.isEmojiIcon(t.icon)) {
                val p = paint(f.body, isz / 1.125f, TEXT).apply { textAlign = Paint.Align.CENTER; alpha = fade }
                c.drawText(t.icon, ix + isz / 2, (c.height - isz) / 2 + p.textSize * .875f, p)
            } else sprite(ctx, t.icon ?: "check")?.let {
                val p = Paint(NEAREST).apply { alpha = if (t.icon == null) 0x55 else fade }
                c.drawBitmap(it, Rect(0, 0, it.width, it.height), RectF(ix, (c.height - isz) / 2, ix + isz, (c.height + isz) / 2), p)
            }
            var right = c.width - 10 * d
            if (r.gain != 0) {
                val g = (if (r.gain > 0) "+" else "−") + com.momentum.app.fmt(kotlin.math.abs(r.gain).toDouble())
                val p = paint(f.block, crisp(11 * d), if (r.gain > 0) LIME else ORANGE).apply { alpha = fade }
                right -= p.measureText(g)
                c.drawText(g, right, 22 * d, p)
                right -= 8 * d
            }
            if (r.note != null) {
                val p = paint(f.label, crisp(9 * d), MUTED)
                right -= p.measureText(r.note)
                c.drawText(r.note, right, 21 * d, p)
                right -= 8 * d
            }
            val np = paint(f.body, 14 * d, TEXT).apply { alpha = fade; isStrikeThruText = r.state == 2 }
            c.drawText(ellipsize(r.name, np, right - 64 * d), 64 * d, 22 * d, np)
            if (r.state == 0) {
                val tick = Intent(ctx, TodoWidget::class.java).setAction(TodoWidget.ACTION_TICK).putExtra(TodoWidget.EXTRA_TASK, t.id)
                views.setOnClickPendingIntent(slot, PendingIntent.getBroadcast(ctx, 48_000 + (t.id.hashCode() and 0xFFFF),
                    tick, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
            } else views.setOnClickPendingIntent(slot, openTodo(ctx))
        }
        views.setImageViewBitmap(slot, bmp)
        views.setContentDescription(slot, r.message ?: r.name)
    }
    mgr.updateAppWidget(id, views)
}

private fun JsonObject?.orEmpty(): JsonObject = this ?: JsonObject(emptyMap())
