package com.momentum.app.widget

import android.content.Context
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import java.util.concurrent.TimeUnit

/**
 * A job that never comes due, so WorkManager always has unfinished work. Without one it switches its RescheduleReceiver
 * off after the last job, Android takes that PACKAGE_CHANGED as a reason to send every placed widget an update, their
 * refresh jobs switch it on again, and around it goes - every second or two, for good (seen 2026-12-19 with the app's
 * notifications off, i.e. without the periodic check; a tap on a widget then only opened the app).
 */
object KeepWork {
    private const val NAME = "momentum-keep"

    fun ensure(ctx: Context) {
        runCatching {
            WorkManager.getInstance(ctx).enqueueUniqueWork(NAME, ExistingWorkPolicy.KEEP,
                OneTimeWorkRequestBuilder<Idle>().setInitialDelay(3650, TimeUnit.DAYS).build())
        }
    }

    /** does nothing (the app's start enqueues the next one) */
    class Idle(ctx: Context, params: WorkerParameters) : Worker(ctx, params) {
        override fun doWork() = Result.success()
    }
}
