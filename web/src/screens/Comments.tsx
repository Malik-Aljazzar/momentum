// A post's comments as a sheet from the bottom over the feed, like Instagram's (android/.../ui/Comments.kt): the post
// stays where it is (dimmed), the comments in threads, and at the bottom my own picture, the field and "send". Opened by
// the comment icon (openComments); drag down / tap the dim part / Escape closes it, dragging its top up makes it the
// whole height. It hides no medium completely, so it isn't a cover layer: a feed video behind it goes on (Instagram).
import { signal } from "@preact/signals"
import { Fragment } from "preact"
import { useEffect, useRef, useState } from "preact/hooks"
import { COMMENT_SHEET_FRACTION, sheetMove, threads } from "../comments"
import { secondsSince } from "../format"
import type { CommentItem, Post } from "../model"
import { nav, stack, tab } from "../nav"
import { online, req, state } from "../store"
import { S } from "../strings"
import { Avatar, EmptyHint, IconBtn, MentionSuggestions, MentionText, OfflineState, PxTextField, usePress } from "../ui/components"
import { ContentReportSheet } from "./ContentReport"
import { LikeHeart, LikersSheet } from "./Feed"
import { SharePicker } from "./shared"

/** The open comment sheet: the post, who wants to hear about changes (the card's comment count), and where it was
 *  opened (going anywhere else - a profile from the sheet, the tab bar - closes it). */
const open = signal<{ postId: number; onPost?: (p: Post) => void; stack: unknown; tab: string; n: number } | null>(null)
let opened = 0

export function openComments(postId: number, onPost?: (p: Post) => void) {
  open.value = { postId, onPost, stack: stack.value, tab: tab.value, n: ++opened }
}

/** Rendered once at the app's root (inside #app: it follows the iPhone's keyboard like the screens). */
export function CommentHost() {
  const o = open.value
  const here = o != null && o.stack === stack.value && o.tab === tab.value
  useEffect(() => { if (o && !here) open.value = null }, [o, here])
  if (!o || !here) return null
  return <CommentSheet key={o.n} postId={o.postId} onPost={o.onPost} onClose={() => { if (open.value?.n === o.n) open.value = null }} />
}

function CommentSheet({ postId, onPost, onClose }: { postId: number; onPost?: (p: Post) => void; onClose: () => void }) {
  const s = S.value
  const me = state.value?.user
  const [post, setPost] = useState<Post | null>(null)
  const [failed, setFailed] = useState(false)
  const [comment, setComment] = useState("")
  const [likers, setLikers] = useState<string | null>(null)
  const [selected, setSelected] = useState<number | null>(null)     // long-pressed comment: delete / report
  const [reporting, setReporting] = useState<CommentItem | null>(null)
  const [replyTo, setReplyTo] = useState<CommentItem | null>(null)  // the comment being answered
  const [expanded, setExpanded] = useState<Set<number>>(new Set())  // threads with their replies shown
  const [sharing, setSharing] = useState(false)
  const [full, setFull] = useState(false)                            // dragged up / typing: the whole height
  const sheet = useRef<HTMLDivElement>(null)
  const scrim = useRef<HTMLDivElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLDivElement>(null)
  const closing = useRef(false)
  const changed = (p: Post) => { setPost(p); onPost?.(p) }
  // (the card under it gets the fresh numbers too)
  const reload = () => void req<{ post: Post }>("GET", `/posts/${postId}`).then((r) => { if (r) changed(r.post); else setFailed(true) })
  useEffect(reload, [postId])

  const slideAway = () => {
    if (closing.current) return
    closing.current = true
    const el = sheet.current
    if (!el) { onClose(); return }
    el.style.transition = "transform .2s ease-in"
    el.style.transform = "translateY(100%)"
    if (scrim.current) { scrim.current.style.transition = "opacity .2s"; scrim.current.style.opacity = "0" }
    setTimeout(onClose, 200)
  }
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") slideAway() }
    addEventListener("keydown", key)
    return () => removeEventListener("keydown", key)
  }, [])

  // drag: down closes it (or back to its size from the whole height), its top dragged up makes it the whole height;
  // in the list only while it's at its top (else the touch scrolls it)
  useEffect(() => {
    const el = sheet.current!
    let y0 = -1, x0 = 0, dy = 0, h0 = 0, dragging = false, fromHead = false, lastY = 0, lastT = 0, speed = 0
    const down = (e: TouchEvent) => {
      const target = e.target as HTMLElement
      fromHead = !!target.closest(".comment-head")
      const inList = !!target.closest(".comment-list")
      if (closing.current || (!fromHead && !(inList && (list.current?.scrollTop ?? 0) <= 0))) { y0 = -1; return }
      const t = e.touches[0]
      y0 = lastY = t.clientY; x0 = t.clientX; lastT = e.timeStamp; dy = 0; speed = 0; dragging = false; h0 = el.clientHeight
    }
    const move = (e: TouchEvent) => {
      if (y0 < 0) return
      const t = e.touches[0]
      dy = t.clientY - y0
      if (!dragging) {
        const sideways = Math.abs(t.clientX - x0) > Math.abs(dy)
        // sideways (the emoji row) or up in the list (it scrolls): not this sheet's drag
        if (sideways || (dy < 0 && !fromHead)) { if (Math.abs(dy) > 6 || Math.abs(t.clientX - x0) > 6) y0 = -1; return }
        if (Math.abs(dy) < 8) return
        dragging = true
        el.style.transition = "none"
      }
      e.preventDefault()             // the feed under it doesn't scroll along
      const dt = e.timeStamp - lastT
      if (dt > 0) speed = (t.clientY - lastY) / dt
      lastY = t.clientY; lastT = e.timeStamp
      if (dy >= 0) {
        el.style.transform = `translateY(${dy}px)`
        el.style.height = ""
        if (scrim.current) scrim.current.style.opacity = String(Math.max(0, 1 - dy / h0))
      } else {
        el.style.transform = ""
        el.style.height = `${Math.min(el.parentElement!.clientHeight, h0 - dy)}px`
      }
    }
    const up = () => {
      if (y0 < 0 || !dragging) { y0 = -1; return }
      y0 = -1
      const m = sheetMove(dy, h0, speed, el.classList.contains("full"))
      if (m === "close") { slideAway(); return }
      el.style.transition = ""
      el.style.transform = ""
      el.style.height = ""
      if (scrim.current) { scrim.current.style.transition = "opacity .2s"; scrim.current.style.opacity = "" }
      if (m === "expand") setFull(true)
      if (m === "collapse") setFull(false)
    }
    el.addEventListener("touchstart", down, { passive: true })
    el.addEventListener("touchmove", move, { passive: false })
    el.addEventListener("touchend", up)
    el.addEventListener("touchcancel", up)
    return () => {
      el.removeEventListener("touchstart", down); el.removeEventListener("touchmove", move)
      el.removeEventListener("touchend", up); el.removeEventListener("touchcancel", up)
    }
  }, [])

  const send = async () => {
    const text = comment.trim()
    if (!text) return
    const parent = replyTo
    const r = await req<{ post: Post }>("POST", `/posts/${postId}/comments`, parent ? { text, parent_id: parent.id } : { text })
    if (r) {
      changed(r.post); setComment(""); setReplyTo(null)
      // show the thread the reply landed in; a new comment of mine: at the end of the list
      if (parent) setExpanded((e) => new Set(e).add(parent.parent_id ?? parent.id))
      else requestAnimationFrame(() => { const l = list.current; if (l) l.scrollTop = l.scrollHeight })
    }
  }
  const focusField = () => input.current?.querySelector<HTMLElement>("input")?.focus()
  const reply = (c: CommentItem) => {
    setReplyTo(c)
    const u = c.user.username
    if (u !== me?.username && !comment.includes(`@${u}`)) setComment(`@${u} ${comment}`)
    focusField()
  }
  const row = (c: CommentItem) => <CommentRow key={c.id} c={c} selected={selected === c.id}
    onSelect={() => { if (c.can_delete || c.user.username !== me?.username) setSelected(c.id) }} onDeselect={() => setSelected(null)}
    onReport={c.user.username !== me?.username ? () => { setSelected(null); setReporting(c) } : undefined}
    onLikers={() => setLikers(`/comments/${c.id}/likes`)} onReply={() => reply(c)}
    onLike={async () => { const r = await req<{ post: Post }>(c.liked ? "DELETE" : "POST", `/comments/${c.id}/like`); if (r) changed(r.post) }}
    onDelete={async () => { setSelected(null); const r = await req<{ post: Post }>("DELETE", `/comments/${c.id}`); if (r) changed(r.post) }} />
  const all = post?.comment_list ?? []
  // its height in CSS (.comment-sheet): a drag sets the element's own height for a moment
  return <div class="comment-layer" style={{ "--comment-sheet-h": `${COMMENT_SHEET_FRACTION * 100}%` }}>
    <div ref={scrim} class="comment-scrim" onClick={slideAway} />
    <div ref={sheet} class={"comment-sheet" + (full ? " full" : "")} role="dialog" aria-label={s.comments}>
      <div class="comment-head">
        <div class="handle" />
        <div class="row" style={{ padding: "0 6px 6px" }}>
          <span style={{ width: 44, flex: "none" }} />
          <span class="t-title grow" style={{ fontSize: 17, textAlign: "center" }}>{s.comments}</span>
          <IconBtn icon="ui_share" alpha={.85} onClick={() => setSharing(true)} label="share" />
        </div>
      </div>
      <div ref={list} class="scroll comment-list">
        {!post ? ((failed || !online.value) && <OfflineState />)
          : all.length === 0 ? <EmptyHint title={s.noComments} sub={s.noCommentsSub} icon="ui_comment" />
          // threads: top-level comments, their replies (folded until opened) below them
          : threads(all).map(({ top, replies }) => {
            const opened = expanded.has(top.id)
            return <Fragment key={top.id}>
              {row(top)}
              {opened && replies.map(row)}
              {replies.length > 0 && <div class="t-small view-replies" style={{ fontSize: 12, padding: "2px 0 8px 58px", cursor: "pointer" }}
                onClick={(e) => { e.stopPropagation(); setExpanded((x) => { const n = new Set(x); if (opened) n.delete(top.id); else n.add(top.id); return n }) }}>
                {opened ? s.hideReplies : s.viewReplies(replies.length)}</div>}
            </Fragment>
          })}
      </div>
      {/* typing (the keyboard is up): the whole height, like Instagram */}
      <div class="comment-input col" ref={input} onFocusIn={(e) => { if ((e.target as HTMLElement).tagName === "INPUT") setFull(true) }}>
        <div style={{ padding: "0 12px" }}><MentionSuggestions text={comment} onPick={setComment} /></div>
        {replyTo && <div class="row" style={{ padding: "4px 4px 0 16px" }}>
          <span class="t-small grow" style={{ fontSize: 12, color: "var(--yellow)" }}>{s.replyTo(replyTo.user.display_name)}</span>
          <IconBtn icon="ui_close" alpha={.6} onClick={() => setReplyTo(null)} label="cancel reply" />
        </div>}
        {/* the owner turned comments off: nobody writes (the ones there stay readable) */}
        {post?.comments_off ? <div class="t-small comments-off" style={{ padding: "14px 16px calc(var(--safe-bottom) + 14px)", textAlign: "center" }}>{s.commentsAreOff}</div>
          : <div class="row" style={{ padding: "8px 12px calc(var(--safe-bottom) + 8px)", gap: 10 }}>
            {me && <span class="comment-me"><Avatar name={me.display_name} url={me.avatar} size={36} /></span>}
            <div class="grow"><PxTextField value={comment} onInput={setComment} user emoji placeholder={s.addComment} onDone={send} /></div>
            <IconBtn icon="ui_send" alpha={comment.trim() ? 1 : .3} onClick={send} label="send" />
          </div>}
      </div>
    </div>
    {likers && <LikersSheet path={likers} onClose={() => setLikers(null)} />}
    {/* blocking the writer afterwards: their comments disappear (reload) */}
    {reporting && <ContentReportSheet target={{ kind: "comment", id: reporting.id }} onClose={() => setReporting(null)} onBlocked={reload} />}
    {sharing && <SharePicker shares={[{ kind: "post", id: postId }]} onClose={() => setSharing(false)} />}
  </div>
}

/** One comment: avatar, "name · time" above the text, "reply" below it, the like heart with its count on the right.
 *  Replies are indented and get a smaller avatar. A long press: report (someone else's) / delete (mine, on my post). */
function CommentRow({ c, selected, onSelect, onDeselect, onLike, onLikers, onDelete, onReply, onReport }: {
  c: CommentItem; selected: boolean; onSelect: () => void; onDeselect: () => void
  onLike: () => void; onLikers: () => void; onDelete: () => void; onReply: () => void
  /** someone else's comment: "report" once it's long-pressed */
  onReport?: () => void
}) {
  const s = S.value
  const press = usePress(onDeselect, onSelect)
  const sec = secondsSince(c.at)
  const reply = c.parent_id != null
  const profile = (e: Event) => { e.stopPropagation(); nav.push({ r: "user", username: c.user.username }) }
  const stop = { onPointerDown: (e: Event) => e.stopPropagation(), onPointerUp: (e: Event) => e.stopPropagation() }
  return <div class="row list-item comment" {...press} style={{ padding: `8px 12px 8px ${reply ? 58 : 16}px`, gap: 10, alignItems: "flex-start", background: selected ? "var(--faint)" : undefined }}>
    <div style={{ cursor: "pointer" }} onClick={profile}>
      <Avatar name={c.user.display_name} url={c.user.avatar} size={reply ? 24 : 34} />
    </div>
    <div class="col grow" style={{ minWidth: 0, gap: 2 }}>
      <div class="row" style={{ gap: 6, flexWrap: "wrap" }}>
        <b class="t-small" style={{ fontSize: 13, fontWeight: 600, color: "var(--text)", cursor: "pointer" }} onClick={profile}>{c.user.display_name}</b>
        <span class="t-small" style={{ fontSize: 12 }}>{sec != null ? `· ${s.timeAgo(sec)}` : ""}</span>
      </div>
      <MentionText text={c.text} />
      <div class="row" style={{ gap: 14 }}>
        <span class="t-small" {...stop} style={{ fontSize: 12, fontWeight: 600, cursor: "pointer" }}
          onClick={(e) => { e.stopPropagation(); onReply() }}>{s.reply}</span>
        {/* report / delete only after a long press on the comment */}
        {selected && onReport && <button class="t-small" {...stop} onClick={(e) => { e.stopPropagation(); onReport() }}
          style={{ fontSize: 12, fontWeight: 600, color: "var(--orange)" }}>{s.reportAction}</button>}
      </div>
    </div>
    {c.can_delete && selected && <div {...stop}><IconBtn icon="ui_close" alpha={.8} onClick={onDelete} label="delete" /></div>}
    <div class="col" style={{ alignItems: "center", flex: "none" }} {...stop}>
      <LikeHeart liked={!!c.liked} size={16} onToggle={onLike} onShowLikers={onLikers} />
      {(c.likes ?? 0) > 0 && <span class="t-small" style={{ fontSize: 11, cursor: "pointer", marginTop: -6 }} onClick={onLikers}>{c.likes}</span>}
    </div>
  </div>
}
