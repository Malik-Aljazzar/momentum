package com.momentum.admin

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit

class ApiException(message: String, val status: Int) : Exception(message)

@Serializable
data class Report(
    val id: Int, val kind: String, val text: String, val note: String = "", val status: String,
    val username: String = "", val platform: String = "", val device: String = "", val app_version: String = "",
    val created_at: String? = null, val status_at: String? = null, val images: List<String> = emptyList(),
)

@Serializable
data class ReportPage(val reports: List<Report>, val counts: Map<String, Int>)

@Serializable
data class Category(val key: String, val group: String, val type: String, val bytes: Long, val count: Long)

@Serializable
data class Storage(
    val used: Long, val db_bytes: Long, val blob_bytes: Long, val limit: Long, val limit_set: Boolean,
    val disk_total: Long, val disk_free: Long, val categories: List<Category>,
)

@Serializable
data class Item(
    val key: String, val url: String, val thumb: String, val size: Long, val kind: String, val username: String = "",
    val media_id: Int? = null, val post_id: Int? = null, val story_id: Int? = null,
    val width: Int = 0, val height: Int = 0, val duration: Double = 0.0, val created_at: String? = null,
)

@Serializable
data class Table(val table: String, val category: String, val rows: Long, val bytes: Long)

@Serializable
data class CategoryPage(val items: List<Item>, val tables: List<Table>, val total: Int)

/** A posted photo / video the content filter found doubtful (server/moderation.py); [thumb] / [url] are the real ones. */
@Serializable
data class FlaggedMedia(
    val media_id: Int, val kind: String, val score: Double, val review: String, val url: String, val thumb: String,
    val cover: String = "", val username: String = "", val post_id: Int? = null, val story_id: Int? = null,
    val created_at: String? = null,
)

@Serializable
data class FlaggedPage(val items: List<FlaggedMedia>, val counts: Map<String, Int>)

/** A file kept with a content report (its picture's small version, a voice message): an admin blob path. */
@Serializable
data class SnapshotMedia(val kind: String = "image", val url: String)

/** What was reported, as it was then (server/contentreports.py): the text and copies of the pictures, plus where. */
@Serializable
data class Snapshot(
    val text: String = "", val media: List<SnapshotMedia> = emptyList(),
    /** an encrypted chat's message: the text (and picture) the reporter's app opened and sent along */
    val e2e: Boolean = false, val from_reporter: Boolean = false, val media_kind: String? = null,
    val chat: String = "", val chat_kind: String = "", val conversation_id: Int? = null, val share: String = "",
    val group: String = "", val public: Boolean? = null, val members: Int? = null,
    val username: String = "", val post_id: Int? = null,
    val post_kind: String = "", val rule: String = "", val vehicle: String = "", val location: String = "", val sound: String = "",
)

/** A player's report of someone else's post / comment / story / message / profile / group. */
@Serializable
data class ContentReport(
    val id: Int, val kind: String, val target_id: Int = 0, val reason: String, val text: String = "", val status: String,
    val reporter: String = "", val owner: String = "", val snapshot: Snapshot = Snapshot(), val platform: String = "",
    val created_at: String? = null, val handled_at: String? = null, val handled_by: String = "",
    /** false: the content is gone already (deleted by its author or removed) */
    val exists: Boolean? = null,
    /** other open reports of the same content (they get the same answer) */
    val others: Int = 0,
    /** posts, comments, stories, messages; profiles / groups are only marked done */
    val removable: Boolean = false,
)

@Serializable
data class ContentReportPage(val reports: List<ContentReport>, val counts: Map<String, Int>)

@Serializable
data class Day(val day: String, val active: Int, val signups: Int, val posts: Int, val messages: Int)

/** A promo post's file (server/promo.py): [url] / [thumb] are admin API paths (the video player reads ranges);
 *  [preview] = a video with an Instagram track: what Instagram will play (our video without its music + the track). */
@Serializable
data class PromoMedia(
    val kind: String, val width: Int = 0, val height: Int = 0, val duration: Double = 0.0, val url: String,
    val thumb: String = "", val preview: String? = null,
)

/** One version of a promo post: queued | making | ready | failed. */
@Serializable
data class PromoRevision(
    val id: Int, val number: Int, val status: String, val feedback: String = "", val progress: String = "",
    val caption: String = "", val hashtags: String = "", val topic: String = "", val look: String = "",
    val hook: String = "", val notes: String = "", val error: String = "", val media: List<PromoMedia> = emptyList(),
    val created_at: String? = null, val finished_at: String? = null, val review: PromoReview = PromoReview(),
    /** what making it cost so far (the worker's count) */
    val usage: PromoCost? = null,
    /** an Instagram sound Instagram puts on the Reel when it goes out (null = our own music everywhere) */
    val sound: PromoSound? = null,
)

/** The sound the maker picked for Instagram: [type] music (Instagram's library) | original_sound (another creator's);
 *  [link] = its page on Instagram, [sources] = the maker's research, [audio_volume] = how loud under our voice (1-100).
 *  Instagram gets the video without our music + this sound, TikTok the video as it plays here. */
@Serializable
data class PromoSound(
    val audio_id: String, val type: String = "music", val title: String = "", val artist: String = "",
    val link: String = "", val why: String = "", val sources: List<String> = emptyList(),
    val audio_volume: Int = 20, val video_volume: Int = 100,
)

/** One revision's cost: [tokens] are exact (all models, cache included); the share of the weekly limit is only
 *  [week_pct] minus [week_start_pct] (an estimate: parallel jobs and the owner's own Claude count in it). */
@Serializable
data class PromoCost(
    val tokens: Long = 0, val models: Map<String, PromoModelUsage> = emptyMap(), val steps: Map<String, Long> = emptyMap(),
    val week_start_pct: Double? = null, val week_pct: Double? = null,
) {
    /** the estimated share of the weekly limit, null when unknown (no start / the week reset meanwhile) */
    val share: Double? get() = if (week_start_pct != null && week_pct != null && week_pct >= week_start_pct) week_pct - week_start_pct else null
}

@Serializable
data class PromoModelUsage(val input: Long = 0, val output: Long = 0, val cache_read: Long = 0, val cache_write: Long = 0)

/** All revisions of a post added up. */
@Serializable
data class PromoPostUsage(val tokens: Long = 0, val week_pct: Double? = null)

/** The reviewers' last word on a revision: [open] = still wrong after [rounds] fix rounds (the suggested revision),
 *  [minor] = smaller points that never went back to Claude. */
@Serializable
data class PromoReview(val open: List<String> = emptyList(), val minor: List<String> = emptyList(), val rounds: Int = 0)

/** A post for the app's own Instagram / TikTok: making | review | approved | publishing | posted | manual | failed | skipped. */
@Serializable
data class PromoPost(
    val id: Int, val kind: String, val slot_at: String? = null, val week: String = "", val status: String,
    val topic: String = "", val look: String = "", val hook: String = "",
    /** starred by the admin: it did well, the worker varies its hook */
    val winner: Boolean = false, val platforms: List<String> = emptyList(),
    val approved_at: String? = null, val approved_by: String = "", val posted_at: String? = null,
    val result: JsonObject? = null, val revisions_count: Int = 0,
    /** the ready revision shown / approved */
    val current: PromoRevision? = null,
    /** a revision queued or being made right now */
    val working: PromoRevision? = null,
    val failed: String = "", val revisions: List<PromoRevision> = emptyList(),
    /** publishing failed (status failed with a ready revision): what the platforms said; approve again / new time = retry */
    val publish_error: String = "",
    val usage: PromoPostUsage? = null,
    /** a posted post's newest numbers per platform (server/promo_insights.py) */
    val numbers: Map<String, PromoNumbers> = emptyMap(),
)

/** A platform's numbers of a posted post: [status] ok | private (only our account sees it) | unavailable | error;
 *  [stage] = when they were taken ("1d", "3d", "7d", "now"). */
@Serializable
data class PromoNumbers(
    val status: String = "", val error: String = "", val stage: String = "", val taken_at: String? = null,
    val metrics: Map<String, Double> = emptyMap(), val account: Map<String, Double> = emptyMap(),
)

@Serializable
data class PromoPostRef(val id: Int, val topic: String = "", val kind: String = "", val hook: String = "", val posted_at: String? = null)

/** The website's counts of one source (server/webstats.py): visits, unique visitors, Play taps (and by how many). */
@Serializable
data class WebSourceCounts(val visits: Int = 0, val visitors: Int = 0, val play: Int = 0, val play_visitors: Int = 0)

/** A day's / a period's counts; [rate] = % of visitors who tapped Play, [sources] = instagram | tiktok | google | other | direct. */
@Serializable
data class WebCounts(
    val day: String = "", val visits: Int = 0, val visitors: Int = 0, val play: Int = 0, val play_visitors: Int = 0,
    val rate: Double? = null, val sources: Map<String, WebSourceCounts> = emptyMap(),
)

@Serializable
data class WebStats(
    val days: List<WebCounts> = emptyList(), val totals: Map<String, WebCounts> = emptyMap(),
    val referrers: List<JsonArray> = emptyList(), val links: Map<String, String> = emptyMap(),
)

/** A weekly slot (Berlin time); [kind] video | carousel | any (the maker picks). */
@Serializable
data class PromoSlot(val day: Int, val time: String, val kind: String)

/** [on] = the posts of the next 2 days are planned by themselves, [work] = Claude works at all. */
@Serializable
data class PromoSettings(val on: Boolean, val work: Boolean = true, val lang: String, val slots: List<PromoSlot>)

/** One window of the owner's Claude plan: how much is used and when it resets. */
@Serializable
data class PromoLimit(val pct: Double, val resets_at: String = "")

@Serializable
data class PromoUsage(val session: PromoLimit? = null, val weekly: PromoLimit? = null)

/** [paused]: "limit" (at the admin's limit) | "limit_hit" (Claude stopped, until [paused_until]) | null. */
@Serializable
data class PromoWorker(
    val online: Boolean = false, val seen: String? = null, val claude: Boolean = false, val busy: Int? = null,
    val usage: PromoUsage? = null, val paused: String? = null, val paused_until: String? = null,
    /** the revisions being made right now (the worker can make several posts at once) */
    val making: List<Int> = emptyList(),
)

@Serializable
data class PromoChannel(val connected: Boolean = false)

@Serializable
data class PromoPage(
    val posts: List<PromoPost>, val counts: Map<String, Int>, val worker: PromoWorker,
    val channels: Map<String, PromoChannel>, val settings: PromoSettings,
)

@Serializable
data class PromoConfig(val settings: PromoSettings, val worker: PromoWorker, val channels: Map<String, PromoChannel>)

/** A slot the plan makes a post for later: at [plans_at] (PLAN_AHEAD before [slot_at]). */
@Serializable
data class PromoLater(val slot_at: String, val kind: String, val plans_at: String? = null)

/** The calendar's range: its posts (all but the deleted ones) and the slots still to come. */
@Serializable
data class PromoCalendar(val posts: List<PromoPost>, val slots: List<PromoLater> = emptyList())

@Serializable
data class Stats(val totals: Map<String, Int>, val days: List<Day>)

/** A player (Users.kt): how they log in, whether they chose a name ([named]), what they did; [last_active] is a day. */
@Serializable
data class AdminUser(
    val id: Int, val username: String, val named: Boolean = true, val created_at: String? = null,
    val google: Boolean = false, val password: Boolean = false, val confirmed: Boolean = false, val admin: Boolean = false,
    val momentum: Long = 0, val posts: Int = 0, val taps: Int = 0, val last_active: String? = null,
)

@Serializable
data class UserPage(val users: List<AdminUser>, val total: Int)

/** Client for the admin endpoints under /api/admin (and the login). */
class Api(var baseUrl: String, var token: String?) {
    val client: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS)          // the storage overview lists the whole blob store
        .build()
    val json = Json { ignoreUnknownKeys = true; explicitNulls = false }

    fun url(path: String) = baseUrl.trimEnd('/') + path

    /** A stored file ("/media/…", "/reports/…", "/avatars/…"), served only with the admin session. */
    fun blob(path: String) = url("/api/admin/blob/" + path.trimStart('/'))

    /** Same client with the session attached: for images (Coil). Only ever sent to our own server. */
    val imageClient: OkHttpClient by lazy {
        client.newBuilder().addInterceptor { chain ->
            val req = chain.request()
            val own = req.url.toString().startsWith(baseUrl.trimEnd('/') + "/")
            chain.proceed(if (own && token != null) req.newBuilder().header("Authorization", "Bearer $token").build() else req)
        }.build()
    }

    private suspend fun call(method: String, path: String, body: JsonElement? = null): String = withContext(Dispatchers.IO) {
        val payload = body?.toString() ?: if (method == "PUT" || method == "POST") "{}" else null
        val request = Request.Builder()
            .url(url("/api$path"))
            .method(method, payload?.toRequestBody("application/json".toMediaType()))
            .header("Accept-Language", S.lang)
            // older than the APK on the server: 426 on every call, the app shows only its update screen (Update.kt)
            .header("X-Admin-Version", BuildConfig.VERSION_CODE.toString())
            .apply { token?.let { header("Authorization", "Bearer $it") } }
            .build()
        try {
            client.newCall(request).execute().use { res ->
                val text = res.body?.string().orEmpty()
                if (!res.isSuccessful) {
                    val err = runCatching { json.parseToJsonElement(text).jsonObject }.getOrNull()
                    val msg = err?.get("error")?.jsonPrimitive?.content
                    if (res.code == 426) UpdateGate.block(err?.get("update")?.jsonPrimitive?.content)
                    throw ApiException(msg ?: "HTTP ${res.code}", res.code)
                }
                text
            }
        } catch (e: IOException) {
            throw ApiException(S.t("Server nicht erreichbar", "Server unreachable"), 0)
        }
    }

    /** Admin login: password + the code from the authenticator app; returns an admin-only session. */
    suspend fun login(login: String, password: String, code: String): String {
        val body = buildJsonObject { put("login", login); put("password", password); put("code", code) }
        return json.parseToJsonElement(call("POST", "/admin/login", body)).jsonObject["token"]!!.jsonPrimitive.content
    }

    suspend fun me(): String = json.parseToJsonElement(call("GET", "/admin/me")).jsonObject["username"]!!.jsonPrimitive.content

    suspend fun logout() {
        runCatching { call("POST", "/admin/logout") }
    }

    suspend fun reports(status: String, offset: Int, limit: Int = 30): ReportPage =
        json.decodeFromString(call("GET", "/admin/reports?status=$status&offset=$offset&limit=$limit"))

    suspend fun report(id: Int): Report =
        json.decodeFromJsonElement(Report.serializer(), json.parseToJsonElement(call("GET", "/admin/reports/$id")).jsonObject["report"]!!)

    suspend fun updateReport(id: Int, status: String? = null, note: String? = null): Report {
        val body = buildJsonObject {
            status?.let { put("status", it) }
            note?.let { put("note", it) }
        }
        return json.decodeFromJsonElement(Report.serializer(),
            json.parseToJsonElement(call("PUT", "/admin/reports/$id", body)).jsonObject["report"]!!)
    }

    suspend fun stats(): Stats = json.decodeFromString(call("GET", "/admin/stats"))

    /** The welcome page's visits and Play taps per day and source, the totals and the bio links. */
    suspend fun webStats(days: Int = 30): WebStats = json.decodeFromString(call("GET", "/admin/web?days=$days"))

    /** every player, newest account first */
    suspend fun users(offset: Int, limit: Int = 30): UserPage =
        json.decodeFromString(call("GET", "/admin/users?offset=$offset&limit=$limit"))

    /** review: waiting | ok | keep */
    suspend fun flagged(review: String, offset: Int, limit: Int = 30): FlaggedPage =
        json.decodeFromString(call("GET", "/admin/flagged?review=$review&offset=$offset&limit=$limit"))

    /** action: ok (shown normally) | keep (stays covered) | remove (its post / story is deleted) */
    suspend fun reviewFlagged(mediaId: Int, action: String) {
        call("PUT", "/admin/flagged/$mediaId", buildJsonObject { put("action", action) })
    }

    /** status: open | removed | ok | done */
    suspend fun contentReports(status: String, offset: Int, limit: Int = 30): ContentReportPage =
        json.decodeFromString(call("GET", "/admin/content-reports?status=$status&offset=$offset&limit=$limit"))

    /** action: remove (deleted for everyone) | ok (nothing wrong) | done (profiles / groups) | open (back to the queue) */
    suspend fun handleContentReport(id: Int, action: String): ContentReport =
        json.decodeFromJsonElement(ContentReport.serializer(), json.parseToJsonElement(
            call("PUT", "/admin/content-reports/$id", buildJsonObject { put("action", action) })).jsonObject["report"]!!)

    suspend fun storage(refresh: Boolean = false): Storage =
        json.decodeFromString(call("GET", "/admin/storage" + if (refresh) "?refresh=1" else ""))

    suspend fun category(key: String, offset: Int, limit: Int = 40): CategoryPage =
        json.decodeFromString(call("GET", "/admin/storage/$key?offset=$offset&limit=$limit"))

    /** null = the whole disk */
    suspend fun setLimit(bytes: Long?): Storage {
        val body = buildJsonObject { put("limit", bytes?.let { JsonPrimitive(it) } ?: JsonNull) }
        return json.decodeFromString(call("PUT", "/admin/storage/limit", body))
    }

    // ---- promo posts (server/promo.py)

    /** group: review | making | planned | posted */
    suspend fun promo(group: String, offset: Int, limit: Int = 30): PromoPage =
        json.decodeFromString(call("GET", "/admin/promo?group=$group&offset=$offset&limit=$limit"))

    /** Every post with a slot in [from, to) (ISO instants) and the slots the plan still makes a post for. */
    suspend fun promoCalendar(from: String, to: String): PromoCalendar =
        json.decodeFromString(call("GET", "/admin/promo/calendar?from=$from&to=$to"))

    private fun promoPostOf(text: String): PromoPost =
        json.decodeFromJsonElement(PromoPost.serializer(), json.parseToJsonElement(text).jsonObject["post"]!!)

    suspend fun promoPost(id: Int): PromoPost = promoPostOf(call("GET", "/admin/promo/$id"))

    /** now = published at once, else at its slot */
    suspend fun approvePromo(id: Int, now: Boolean): PromoPost =
        promoPostOf(call("POST", "/admin/promo/$id/approve", buildJsonObject { put("now", now) }))

    suspend fun unapprovePromo(id: Int): PromoPost = promoPostOf(call("POST", "/admin/promo/$id/unapprove"))

    /** fresh = something entirely different (another topic and look) */
    suspend fun revisePromo(id: Int, feedback: String, fresh: Boolean = false): PromoPost =
        promoPostOf(call("POST", "/admin/promo/$id/revise", buildJsonObject { put("feedback", feedback); put("fresh", fresh) }))

    suspend fun editPromo(id: Int, caption: String? = null, hashtags: String? = null, slotAt: String? = null,
                          platforms: List<String>? = null): PromoPost {
        val body = buildJsonObject {
            caption?.let { put("caption", it) }
            hashtags?.let { put("hashtags", it) }
            slotAt?.let { put("slot_at", it) }
            platforms?.let { ps -> put("platforms", buildJsonArray { ps.forEach { add(JsonPrimitive(it)) } }) }
        }
        return promoPostOf(call("PUT", "/admin/promo/$id", body))
    }

    suspend fun postedPromo(id: Int): PromoPost = promoPostOf(call("POST", "/admin/promo/$id/posted"))

    suspend fun winnerPromo(id: Int, winner: Boolean): PromoPost =
        promoPostOf(call("POST", "/admin/promo/$id/winner", buildJsonObject { put("winner", winner) }))

    suspend fun skipPromo(id: Int): PromoPost = promoPostOf(call("POST", "/admin/promo/$id/skip"))

    /** A posted post deleted by hand on Instagram / TikTok: it leaves the lists. */
    suspend fun deletedPromo(id: Int): PromoPost = promoPostOf(call("POST", "/admin/promo/$id/deleted"))

    /** The latest revision failed: the same job again, with its feedback. */
    suspend fun retryPromo(id: Int): PromoPost = promoPostOf(call("POST", "/admin/promo/$id/retry"))

    suspend fun promoConfig(): PromoConfig = json.decodeFromString(call("GET", "/admin/promo/settings"))

    suspend fun savePromoConfig(on: Boolean? = null, lang: String? = null, slots: List<PromoSlot>? = null,
                                work: Boolean? = null): PromoConfig {
        val body = buildJsonObject {
            on?.let { put("on", it) }
            lang?.let { put("lang", it) }
            work?.let { put("work", it) }
            slots?.let { list ->
                put("slots", buildJsonArray {
                    list.forEach { x -> add(buildJsonObject { put("day", x.day); put("time", x.time); put("kind", x.kind) }) }
                })
            }
        }
        return json.decodeFromString(call("PUT", "/admin/promo/settings", body))
    }

    /** The posts of the next [days] days now (slots without a post yet), also while the automation is off. */
    suspend fun promoPlan(days: Int): Int =
        json.parseToJsonElement(call("POST", "/admin/promo/batch", buildJsonObject { put("days", days) }))
            .jsonObject["made"]!!.jsonPrimitive.content.toInt()

    /** What changed since [since] (the last answer's `now`; null = the last day) - Alerts.kt turns it into notifications. */
    suspend fun alerts(since: String?): AlertPage =
        json.decodeFromString(call("GET", "/admin/alerts" + (since?.let { "?since=" + java.net.URLEncoder.encode(it, "UTF-8") } ?: "")))

    /** A promo file into [dest] (to share it to Instagram / TikTok by hand). */
    suspend fun download(path: String, dest: File) = withContext(Dispatchers.IO) {
        val request = Request.Builder().url(url(path)).apply { token?.let { header("Authorization", "Bearer $it") } }.build()
        try {
            client.newCall(request).execute().use { res ->
                if (!res.isSuccessful) throw ApiException("HTTP ${res.code}", res.code)
                dest.parentFile?.mkdirs()
                dest.outputStream().use { out -> res.body!!.byteStream().copyTo(out) }
            }
        } catch (e: IOException) {
            throw ApiException(S.t("Server nicht erreichbar", "Server unreachable"), 0)
        }
    }
}
