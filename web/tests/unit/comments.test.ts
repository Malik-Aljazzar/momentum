import { describe, expect, it } from "vitest"
import { COMMENT_SHEET_FRACTION, isDoubleTap, opensComments, sheetMove, threads } from "../../src/comments"
import type { CommentItem } from "../../src/model"

const user = { username: "ann", display_name: "ann" }
const c = (id: number, parent_id: number | null = null): CommentItem => ({ id, text: `#${id}`, at: "", user, parent_id }) as CommentItem

describe("the feed's comment sheet and double tap (= Comments.kt, the same cases as CommentsTest.kt)", () => {
  it("comments become threads in the server's order, a reply under its comment; one whose comment is gone isn't shown", () => {
    const t = threads([c(1), c(2), c(3, 1), c(4, 2), c(5, 1), c(6, 99)])
    expect(t.map((x) => x.top.id)).toEqual([1, 2])
    expect(t[0].replies.map((x) => x.id)).toEqual([3, 5])
    expect(t[1].replies.map((x) => x.id)).toEqual([4])
    expect(threads([])).toEqual([])
  })

  it("a double tap: the second tap within 300 ms, close to the first", () => {
    const first = { at: 1000, x: 100, y: 100 }
    expect(isDoubleTap(null, first)).toBe(false)
    expect(isDoubleTap(first, { at: 1250, x: 110, y: 95 })).toBe(true)
    expect(isDoubleTap(first, { at: 1300, x: 100, y: 100 })).toBe(false)     // too slow
    expect(isDoubleTap(first, { at: 1100, x: 200, y: 100 })).toBe(false)     // somewhere else
  })

  it("the sheet: about three quarters high; a drag down closes it, its top dragged up makes it the whole height", () => {
    expect(COMMENT_SHEET_FRACTION).toBeGreaterThanOrEqual(.7)
    expect(COMMENT_SHEET_FRACTION).toBeLessThanOrEqual(.75)
    expect(sheetMove(200, 600, 0, false)).toBe("close")         // past a quarter
    expect(sheetMove(100, 600, 0, false)).toBe("stay")
    expect(sheetMove(40, 600, 1.2, false)).toBe("close")        // a flick
    expect(sheetMove(-80, 600, 0, false)).toBe("expand")
    expect(sheetMove(-20, 600, -1, false)).toBe("expand")       // a flick up
    expect(sheetMove(-20, 600, -.2, false)).toBe("stay")
    expect(sheetMove(-200, 800, 0, true)).toBe("stay")          // already the whole height
    expect(sheetMove(250, 800, 0, true)).toBe("collapse")       // from the whole height: back to its size
    expect(sheetMove(500, 800, 0, true)).toBe("close")          // far: away
  })

  it("an activity about a comment opens the post with its comments", () => {
    expect(opensComments({ comment: "stark!" })).toBe(true)
    expect(opensComments({ comment: null })).toBe(false)
    expect(opensComments({})).toBe(false)
  })
})
