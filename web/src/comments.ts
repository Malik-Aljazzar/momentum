// The feed like Instagram's (= android/.../ui/Comments.kt CommentLogic): a tap on a post opens nothing, a double tap
// likes it, the comment icon opens the comments as a sheet from the bottom. The pure parts, tested in comments.test.ts
// (the same cases as CommentsTest.kt).
import type { CommentItem } from "./model"

/** A top-level comment with its replies (threads are one level deep, server/posts.py). */
export interface Thread { top: CommentItem; replies: CommentItem[] }

/** The comments as threads, in the server's order; a reply whose comment is gone isn't shown. */
export function threads(list: readonly CommentItem[]): Thread[] {
  const byTop = new Map<number, Thread>()
  const out: Thread[] = []
  for (const c of list) if (c.parent_id == null) { const t = { top: c, replies: [] }; byTop.set(c.id, t); out.push(t) }
  for (const c of list) if (c.parent_id != null) byTop.get(c.parent_id)?.replies.push(c)
  return out
}

/** Two taps within this time (and close together) are a double tap. */
export const DOUBLE_TAP_MS = 300
export const DOUBLE_TAP_NEAR = 40

export interface Tap { at: number; x: number; y: number }

/** Is the tap at [now] the second one of a double tap after [last]? */
export function isDoubleTap(last: Tap | null, now: Tap, near = DOUBLE_TAP_NEAR): boolean {
  return last != null && now.at - last.at < DOUBLE_TAP_MS && Math.hypot(now.x - last.x, now.y - last.y) < near
}

/** The sheet's height while it isn't dragged up: about three quarters of the screen, like Instagram's. */
export const COMMENT_SHEET_FRACTION = .72

export type SheetMove = "close" | "expand" | "collapse" | "stay"

/** Where the sheet goes when a drag ends: [dy] px moved (down > 0) on a sheet [height] px high, the last speed in px/ms
 *  (down > 0). Up: the whole height; down: back to its size from the whole height, else away. */
export function sheetMove(dy: number, height: number, pxPerMs: number, expanded: boolean): SheetMove {
  if (dy < 0) return !expanded && (dy < -60 || pxPerMs < -.6) ? "expand" : "stay"
  if (dy > height * .25 || (dy > 24 && pxPerMs > .6)) return expanded && dy < height * .45 ? "collapse" : "close"
  return "stay"
}

/** An activity about a comment (comment, reply, liked comment, mention in a comment) opens the post with its comments. */
export const opensComments = (n: { comment?: string | null }) => n.comment != null
