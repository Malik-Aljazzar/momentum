package com.momentum.app.data

import android.app.Activity
import android.content.Context
import androidx.activity.result.ActivityResultLauncher
import androidx.activity.result.IntentSenderRequest
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.google.android.play.core.appupdate.AppUpdateInfo
import com.google.android.play.core.appupdate.AppUpdateManager
import com.google.android.play.core.appupdate.AppUpdateManagerFactory
import com.google.android.play.core.appupdate.AppUpdateOptions
import com.google.android.play.core.install.InstallStateUpdatedListener
import com.google.android.play.core.install.model.AppUpdateType
import com.google.android.play.core.install.model.InstallStatus
import com.google.android.play.core.install.model.UpdateAvailability

/** Updates from Google Play inside the app (Play's in-app updates; Play builds only, MainActivity). Whenever the app
 *  comes to the foreground it asks Play for a newer version:
 *  - a release with in-app update priority >= [MANDATORY] (play-release.yml, input "mandatory") is a must: Play's own
 *    update screen opens at once (once per app start); cancelled, [mandatory] blocks the app (App.kt UpdateScreen)
 *    with a button that opens it again;
 *  - any other: Play asks whether to download it (declined: again after [ASK_AGAIN_DAYS] days), it downloads in the
 *    background, then [ready] shows the bar "restart" ([restart] installs it and starts the app anew).
 *  Not installed from Play (debug builds, sideloads): Play answers "no update" or fails - nothing happens. */
object PlayUpdate {
    const val MANDATORY = 4
    const val ASK_AGAIN_DAYS = 3

    enum class Action { NONE, MUST, FLEXIBLE, READY }

    /** Play's answer -> what to do (pure: PlayUpdateTest). [declined] / [declinedAt]: the version whose download the
     *  player turned down and when; [asked]: Play asked already since the app started. */
    fun decide(availability: Int, installStatus: Int, priority: Int, flexibleAllowed: Boolean, version: Int,
               declined: Int, declinedAt: Long, now: Long, asked: Boolean): Action = when {
        installStatus == InstallStatus.DOWNLOADED -> Action.READY
        priority >= MANDATORY && (availability == UpdateAvailability.UPDATE_AVAILABLE ||
            availability == UpdateAvailability.DEVELOPER_TRIGGERED_UPDATE_IN_PROGRESS) -> Action.MUST
        availability != UpdateAvailability.UPDATE_AVAILABLE -> Action.NONE      // none, or a download is running
        !flexibleAllowed || asked -> Action.NONE
        version == declined && now - declinedAt < ASK_AGAIN_DAYS * 86_400_000L -> Action.NONE
        else -> Action.FLEXIBLE
    }

    /** Downloaded: the bar "restart" (App.kt UpdateReadyBar). */
    var ready by mutableStateOf(false)
    /** A must-update isn't installed: the app is blocked (App.kt UpdateScreen). */
    var mandatory by mutableStateOf(false)

    private var manager: AppUpdateManager? = null
    private var launcher: ActivityResultLauncher<IntentSenderRequest>? = null
    private var prefs: Prefs? = null
    private var asked = false               // Play asked about a download since the app started
    private var opened = false              // Play's must-update screen opened by itself since the app started
    private var later = false               // "later" on the bar: not again until the next start
    private var flow = 0 to 0               // the flow Play shows now: type to version

    private val listener = InstallStateUpdatedListener { st ->
        if (st.installStatus() == InstallStatus.DOWNLOADED) ready = !later
    }

    private fun manager(context: Context): AppUpdateManager = manager ?: AppUpdateManagerFactory
        .create(context.applicationContext).also { manager = it; it.registerListener(listener) }

    /** MainActivity.onResume: ask Play (the launcher shows Play's screens for this activity). */
    fun check(activity: Activity, launcher: ActivityResultLauncher<IntentSenderRequest>) {
        this.launcher = launcher
        val p = prefs ?: Prefs(activity).also { prefs = it }
        val m = manager(activity)
        runCatching {
            m.appUpdateInfo.addOnSuccessListener { info ->
                val action = decide(info.updateAvailability(), info.installStatus(), info.updatePriority(),
                    info.isUpdateTypeAllowed(AppUpdateType.FLEXIBLE), info.availableVersionCode(),
                    p.updateDeclined, p.updateDeclinedAt, System.currentTimeMillis(), asked)
                when (action) {
                    Action.READY -> ready = !later
                    Action.MUST -> {
                        mandatory = true
                        if (!opened && info.isUpdateTypeAllowed(AppUpdateType.IMMEDIATE)) { opened = true; start(info, AppUpdateType.IMMEDIATE) }
                    }
                    Action.FLEXIBLE -> { asked = true; start(info, AppUpdateType.FLEXIBLE) }
                    Action.NONE -> if (info.updateAvailability() == UpdateAvailability.UPDATE_NOT_AVAILABLE) mandatory = false
                }
            }
        }
    }

    /** MainActivity.onDestroy: the launcher belongs to that activity. */
    fun detach(launcher: ActivityResultLauncher<IntentSenderRequest>) {
        if (this.launcher === launcher) this.launcher = null
    }

    private fun start(info: AppUpdateInfo, type: Int) {
        val l = launcher ?: return
        flow = type to info.availableVersionCode()
        runCatching { manager?.startUpdateFlowForResult(info, l, AppUpdateOptions.newBuilder(type).build()) }
    }

    /** Play's screen closed: a download turned down is remembered (asked again after ASK_AGAIN_DAYS). */
    fun onResult(resultCode: Int) {
        val (type, version) = flow
        if (type == AppUpdateType.FLEXIBLE && resultCode != Activity.RESULT_OK) prefs?.let {
            it.updateDeclined = version
            it.updateDeclinedAt = System.currentTimeMillis()
        }
    }

    /** The must-update screen's button: Play's update screen again; Play can't show it -> [fallback] (the Play page). */
    fun updateNow(fallback: () -> Unit) {
        val m = manager ?: return fallback()
        runCatching {
            m.appUpdateInfo.addOnSuccessListener { info ->
                if (info.isUpdateTypeAllowed(AppUpdateType.IMMEDIATE)) start(info, AppUpdateType.IMMEDIATE) else fallback()
            }.addOnFailureListener { fallback() }
        }.onFailure { fallback() }
    }

    /** The bar's "restart": installs the downloaded version, the app starts anew. */
    fun restart() {
        runCatching { manager?.completeUpdate() }
    }

    /** The bar's "later": away until the next start. */
    fun later() {
        later = true
        ready = false
    }
}
