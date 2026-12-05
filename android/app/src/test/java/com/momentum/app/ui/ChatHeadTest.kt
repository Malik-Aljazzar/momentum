package com.momentum.app.ui

import com.momentum.app.data.Conversation
import org.junit.Assert.assertEquals
import org.junit.Test

/** A chat's top bar; the same cases as web/tests/unit/chathead.test.ts. */
class ChatHeadTest {
    @Test
    fun aGroupShowsOnlyTheCallsItsNameOpensTheOverviewWhereMuteLives() {
        assertEquals(listOf("video", "voice"), chatHeadButtons(Conversation(id = 1, kind = "group", member = true)))
    }

    @Test
    fun aPublicGroupSeenFromOutsideShowsNothing() {
        assertEquals(emptyList<String>(), chatHeadButtons(Conversation(id = 1, kind = "group", member = false)))
    }

    @Test
    fun aDirectChatKeepsMuteAndItsInfo() {
        assertEquals(listOf("video", "voice", "mute", "info"), chatHeadButtons(Conversation(id = 1, kind = "direct")))
    }
}
