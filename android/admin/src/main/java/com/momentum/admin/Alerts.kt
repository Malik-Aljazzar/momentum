package com.momentum.admin

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import kotlinx.serialization.Serializable
import java.util.concurrent.TimeUnit

/*
 * Notifications for admins (owner's wish 2026-12-08: errors must not just sit there unseen): every 15 minutes
 * WorkManager asks /api/admin/alerts (server/adminapi.py collect_alerts) what changed since the last time - a promo
 * post ready to review or failed for good, the promo worker silent, new bug reports, content reports, covered
 * pictures, storage running full - and shows each once; a tap opens its tab. No Firebase project knows this app,
 * so it polls (15 minutes is WorkManager's shortest period).
 */

/** One thing an admin should know: [tab] = reports | promo | content | review | storage. */
@Serializable
data class Alert(val id: String, val kind: String, val tab: String, val at: String? = null, val title: String, val text: String = "")

@Serializable
data class AlertPage(val alerts: List<Alert>, val now: String)

object Alerts {
    private const val WORK = "alerts"
    private const val SINCE = "alerts_since"
    private const val SHOWN = "alerts_shown"
    private const val UPDATE_SHOWN = "alerts_update_shown"
    private const val KEEP_IDS = 300
    private const val MAX_AT_ONCE = 8
    const val EXTRA_TAB = "tab"

    /** kind -> channel (each can be switched off in the phone's settings) */
    private fun channel(kind: String) = when (kind) {
        "promo" -> "promo"; "reports" -> "reports"; "storage" -> "storage"; else -> "moderation"
    }

    fun tabIndex(tab: String?) = when (tab) {
        "reports" -> 0; "promo" -> 1; "content" -> 2; "review" -> 3; "storage" -> 4; else -> null
    }

    fun setup(ctx: Context) {
        val nm = ctx.getSystemService(NotificationManager::class.java)
        for ((id, name) in listOf(
            "promo" to S.t("Promo-Posts", "Promo posts"), "reports" to S.t("Reports", "Reports"),
            "moderation" to S.t("Meldungen & Prüfen", "Content reports & review"), "storage" to S.t("Speicher", "Storage"),
        )) nm.createNotificationChannel(NotificationChannel(id, name, NotificationManager.IMPORTANCE_DEFAULT))
        val work = PeriodicWorkRequestBuilder<AlertWorker>(15, TimeUnit.MINUTES)
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()).build()
        WorkManager.getInstance(ctx).enqueueUniquePeriodicWork(WORK, ExistingPeriodicWorkPolicy.KEEP, work)
    }

    /** Right away (the app came to the front): what happened while it was closed shows without waiting 15 minutes. */
    fun checkSoon(ctx: Context) {
        WorkManager.getInstance(ctx).enqueue(OneTimeWorkRequestBuilder<AlertWorker>()
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()).build())
    }

    /** One round: new alerts -> notifications (each id once), then the server's `now` is the next round's start. */
    suspend fun check(ctx: Context) {
        val prefs = ctx.getSharedPreferences("admin", Context.MODE_PRIVATE)
        val token = prefs.getString("token", null) ?: return
        val api = Api(prefs.getString("server", null) ?: BuildConfig.DEFAULT_SERVER, token)
        val page = try {
            api.alerts(prefs.getString(SINCE, null))
        } catch (e: ApiException) {
            if (e.status == 401) prefs.edit().remove(SINCE).apply()      // logged out: the next login starts fresh
            // a newer admin app is served (UpdateGate, Update.kt): the server answers nothing else until it's installed
            if (e.status == 426 && !prefs.getBoolean(UPDATE_SHOWN, false) && allowed(ctx)) {
                try {
                    NotificationManagerCompat.from(ctx).notify(UPDATE_SHOWN.hashCode(), notification(ctx,
                        S.t("Admin-App aktualisieren", "Update the admin app"),
                        S.t("Eine neue Version ist da - ohne Update keine Hinweise mehr.",
                            "A new version is out - no alerts until it's installed."), "moderation", null))
                    prefs.edit().putBoolean(UPDATE_SHOWN, true).apply()
                } catch (_: SecurityException) {
                }
            }
            return
        }
        prefs.edit().remove(UPDATE_SHOWN).apply()
        val shown = prefs.getString(SHOWN, "").orEmpty().split("\n").filter { it.isNotBlank() }.toMutableList()
        val fresh = page.alerts.filter { it.id !in shown }
        if (fresh.isNotEmpty() && allowed(ctx)) {
            val nm = NotificationManagerCompat.from(ctx)
            for (a in fresh.take(MAX_AT_ONCE)) {
                try {
                    nm.notify(a.id.hashCode(), notification(ctx, a.title, a.text, channel(a.kind), a.tab))
                } catch (_: SecurityException) {
                    return
                }
            }
            if (fresh.size > MAX_AT_ONCE) {
                val more = fresh.size - MAX_AT_ONCE
                nm.notify("more".hashCode(), notification(ctx, S.t("$more weitere Hinweise", "$more more alerts"),
                    S.t("Öffne die Admin-App.", "Open the admin app."), "moderation", null))
            }
        }
        shown += fresh.map { it.id }
        prefs.edit().putString(SINCE, page.now).putString(SHOWN, shown.takeLast(KEEP_IDS).joinToString("\n")).apply()
    }

    private fun allowed(ctx: Context) = Build.VERSION.SDK_INT < 33 ||
        ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

    private fun notification(ctx: Context, title: String, text: String, channel: String, tab: String?) =
        NotificationCompat.Builder(ctx, channel)
            .setSmallIcon(R.drawable.ic_notify)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setAutoCancel(true)
            .setContentIntent(PendingIntent.getActivity(ctx, (tab ?: "").hashCode(),
                Intent(ctx, MainActivity::class.java).putExtra(EXTRA_TAB, tab)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE))
            .build()
}

class AlertWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result {
        runCatching { Alerts.check(applicationContext) }
        return Result.success()
    }
}
