package com.momentum.app.ui

import com.momentum.app.data.CommentItem
import com.momentum.app.data.UserCard
import com.momentum.app.ui.CommentLogic.Move
import com.momentum.app.ui.CommentLogic.Tap
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** The feed's comment sheet and double tap: the same cases as web/tests/unit/comments.test.ts. */
class CommentsTest {
    private val user = UserCard(username = "ann", displayName = "ann")
    private fun c(id: Int, parent: Int? = null) = CommentItem(id, "#$id", "", user, parentId = parent)

    @Test
    fun commentsBecomeThreadsInTheServersOrder() {
        val t = CommentLogic.threads(listOf(c(1), c(2), c(3, 1), c(4, 2), c(5, 1), c(6, 99)))
        assertEquals(listOf(1, 2), t.map { it.top.id })
        assertEquals(listOf(3, 5), t[0].replies.map { it.id })
        assertEquals(listOf(4), t[1].replies.map { it.id })
        assertEquals(emptyList<CommentLogic.Thread>(), CommentLogic.threads(emptyList()))
    }

    @Test
    fun aDoubleTapIsTheSecondTapWithin300msCloseToTheFirst() {
        val first = Tap(1000, 100f, 100f)
        assertFalse(CommentLogic.isDoubleTap(null, first))
        assertTrue(CommentLogic.isDoubleTap(first, Tap(1250, 110f, 95f)))
        assertFalse(CommentLogic.isDoubleTap(first, Tap(1300, 100f, 100f)))     // too slow
        assertFalse(CommentLogic.isDoubleTap(first, Tap(1100, 200f, 100f)))     // somewhere else
    }

    @Test
    fun theSheetIsAboutThreeQuartersHighAndDragsCloseOrExpandIt() {
        assertTrue(CommentLogic.SHEET_FRACTION in 0.7f..0.75f)
        assertEquals(Move.Close, CommentLogic.sheetMove(200f, 600f, 0f, false))       // past a quarter
        assertEquals(Move.Stay, CommentLogic.sheetMove(100f, 600f, 0f, false))
        assertEquals(Move.Close, CommentLogic.sheetMove(40f, 600f, 1.2f, false))      // a flick
        assertEquals(Move.Expand, CommentLogic.sheetMove(-80f, 600f, 0f, false))
        assertEquals(Move.Expand, CommentLogic.sheetMove(-20f, 600f, -1f, false))     // a flick up
        assertEquals(Move.Stay, CommentLogic.sheetMove(-20f, 600f, -.2f, false))
        assertEquals(Move.Stay, CommentLogic.sheetMove(-200f, 800f, 0f, true))        // already the whole height
        assertEquals(Move.Collapse, CommentLogic.sheetMove(250f, 800f, 0f, true))     // from the whole height: back to its size
        assertEquals(Move.Close, CommentLogic.sheetMove(500f, 800f, 0f, true))        // far: away
    }

    @Test
    fun anActivityAboutACommentOpensThePostWithItsComments() {
        assertTrue(CommentLogic.opensComments("stark!"))
        assertFalse(CommentLogic.opensComments(null))
    }
}
