package com.momentum.app.data

import com.google.android.play.core.install.model.InstallStatus
import com.google.android.play.core.install.model.UpdateAvailability
import com.momentum.app.data.PlayUpdate.Action
import org.junit.Assert.assertEquals
import org.junit.Test

/** What the app does with Play's answer about a newer version (data/PlayUpdate.kt; Android only). */
class PlayUpdateTest {
    private val day = 86_400_000L

    private fun decide(availability: Int = UpdateAvailability.UPDATE_AVAILABLE, status: Int = InstallStatus.UNKNOWN,
                       priority: Int = 0, flexible: Boolean = true, version: Int = 20, declined: Int = 0,
                       declinedAt: Long = 0, now: Long = 100 * day, asked: Boolean = false) =
        PlayUpdate.decide(availability, status, priority, flexible, version, declined, declinedAt, now, asked)

    @Test
    fun aNormalUpdateIsOfferedOncePerStart() {
        assertEquals(Action.FLEXIBLE, decide())
        assertEquals(Action.NONE, decide(asked = true))
        assertEquals(Action.NONE, decide(flexible = false))
        assertEquals(Action.NONE, decide(availability = UpdateAvailability.UPDATE_NOT_AVAILABLE))
        assertEquals(Action.NONE, decide(availability = UpdateAvailability.UNKNOWN))
    }

    @Test
    fun aDeclinedVersionWaitsSomeDaysANewerOneNot() {
        val now = 100 * day
        assertEquals(Action.NONE, decide(declined = 20, declinedAt = now - day, now = now))
        assertEquals(Action.FLEXIBLE, decide(declined = 20, declinedAt = now - PlayUpdate.ASK_AGAIN_DAYS * day, now = now))
        assertEquals(Action.FLEXIBLE, decide(declined = 19, declinedAt = now - day, now = now))
    }

    @Test
    fun aRunningDownloadIsLeftAloneAndADownloadedOneWaitsForTheRestart() {
        assertEquals(Action.NONE, decide(availability = UpdateAvailability.DEVELOPER_TRIGGERED_UPDATE_IN_PROGRESS,
            status = InstallStatus.DOWNLOADING))
        assertEquals(Action.READY, decide(availability = UpdateAvailability.DEVELOPER_TRIGGERED_UPDATE_IN_PROGRESS,
            status = InstallStatus.DOWNLOADED))
        assertEquals(Action.READY, decide(status = InstallStatus.DOWNLOADED, asked = true))
    }

    @Test
    fun aMandatoryUpdateIsAMustEvenWhenDeclinedOrRunning() {
        assertEquals(Action.MUST, decide(priority = PlayUpdate.MANDATORY))
        assertEquals(Action.MUST, decide(priority = 5, asked = true, declined = 20, declinedAt = 100 * day))
        assertEquals(Action.MUST, decide(priority = 5, flexible = false))
        assertEquals(Action.MUST, decide(priority = 5, availability = UpdateAvailability.DEVELOPER_TRIGGERED_UPDATE_IN_PROGRESS))
        assertEquals(Action.NONE, decide(priority = 5, availability = UpdateAvailability.UPDATE_NOT_AVAILABLE))
        assertEquals(Action.FLEXIBLE, decide(priority = PlayUpdate.MANDATORY - 1))
    }
}
