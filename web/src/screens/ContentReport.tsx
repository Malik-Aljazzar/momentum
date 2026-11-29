// "Melden": report someone's post / comment / story / message / profile / group (android/.../ui/ContentReport.kt).
// Pick a reason (+ optional words), send it to the team; afterwards a thank-you and the offer to block the person.
// Errors show in the sheet (the toast sits under sheets).
import { useState } from "preact/hooks"
import { api, ApiError } from "../api"
import { contentReportBody, REPORT_REASONS, REPORT_TEXT_MAX, type ReportTarget } from "../contentreport"
import { mediaUrl } from "../e2e"
import type { MediaItem } from "../model"
import { onError, online, showToast } from "../store"
import { S } from "../strings"
import { PixelCheckbox, PixelIcon, PxButton, Sheet } from "../ui/components"

/** An encrypted photo's small version, opened here and uploaded for the report (best effort: null if it fails). */
async function openedPhoto(md: MediaItem): Promise<number | null> {
  try {
    const url = await mediaUrl(md, "thumb")
    if (!url) return null
    const blob = await (await fetch(url)).blob()
    const type = blob.type && blob.type.startsWith("image/") ? blob.type : md.mime?.startsWith("image/") ? md.mime : "image/jpeg"
    return (await api.upload<{ media: MediaItem }>("/media", blob, type)).media.id
  } catch {
    return null
  }
}

interface Sent { id: number; owner?: string | null; blocked?: boolean }

export function ContentReportSheet({ target, onClose, onBlocked }: { target: ReportTarget; onClose: () => void; onBlocked?: (name: string) => void }) {
  const s = S.value
  const [reason, setReason] = useState<string | null>(null)
  const [text, setText] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [sent, setSent] = useState<Sent | null>(null)
  const fail = (e: unknown) => {
    if (!(e instanceof ApiError)) throw e
    if (e.status === 401) onError(e)
    setError(e.status === 0 ? s.needsInternet : e.message)
  }
  const send = async () => {
    if (!reason || busy) return
    if (!online.value) { setError(s.needsInternet); return }
    setBusy(true); setError(null)
    try {
      const photo = target.photo ? await openedPhoto(target.photo) : null
      setSent(await api.call<Sent>("POST", "/content-reports", contentReportBody(target, reason, text, photo)))
    } catch (e) { fail(e) } finally { setBusy(false) }
  }
  const block = async (name: string) => {
    if (busy) return
    setBusy(true); setError(null)
    try {
      await api.raw("POST", `/users/${name}/block`)
      showToast(s.reportBlocked(name))
      onBlocked?.(name)
      onClose()
    } catch (e) { fail(e) } finally { setBusy(false) }
  }
  const owner = sent && !sent.blocked ? sent.owner ?? null : null
  return <Sheet onClose={onClose} label={s.reportTitleFor(target.kind)}>
    {!sent ? <>
      <div class="t-title" style={{ fontSize: 20 }}>{s.reportTitleFor(target.kind)}</div>
      <span class="t-small">{s.reportWhy}</span>
      <div class="col" role="radiogroup" style={{ gap: 6 }}>
        {REPORT_REASONS.map((r) => {
          const on = reason === r
          return <button key={r} role="radio" aria-checked={on} class="row report-reason" onClick={() => setReason(r)} style={{
            gap: 12, padding: 12, borderRadius: 12, textAlign: "left",
            background: on ? "rgba(255,205,117,0.14)" : "var(--faint)", border: `1px solid ${on ? "rgba(255,205,117,0.5)" : "var(--line)"}`,
          }}>
            <PixelCheckbox checked={on} />
            <span class="t-body">{s.reportReason(r)}</span>
          </button>
        })}
      </div>
      <textarea class="field user-text" rows={3} value={text} placeholder={s.reportDetails} aria-label={s.reportDetails}
        onInput={(e) => setText((e.target as HTMLTextAreaElement).value.slice(0, REPORT_TEXT_MAX))} />
      {target.e2e && <div class="row" style={{ gap: 8 }}>
        <PixelIcon name="ui_lock" size={14} alpha={.7} />
        <span class="t-small" style={{ color: "var(--yellow)" }}>{s.reportE2EHint}</span>
      </div>}
      {error && <span class="t-small" role="alert" style={{ color: "var(--orange)" }}>{error}</span>}
      <PxButton text={busy ? "…" : s.reportSendIt} style={{ width: "100%", opacity: reason && !busy ? 1 : .4 }} onClick={() => void send()} />
    </> : <>
      <div class="t-title" style={{ fontSize: 20, color: "var(--lime)" }}>✓ {s.reportDone}</div>
      <span class="t-small">{s.reportDoneHint}</span>
      {error && <span class="t-small" role="alert" style={{ color: "var(--orange)" }}>{error}</span>}
      {/* "done" first and big; blocking is offered below it, smaller (it was tapped by reflex when it came first) */}
      <PxButton text={s.done} style={{ width: "100%" }} onClick={onClose} />
      {owner && <PxButton text={s.reportBlockToo(owner)} kind="danger" class="small report-block" style={{ alignSelf: "center" }}
        onClick={() => void block(owner)} />}
    </>}
  </Sheet>
}

/** "Melden" as a menu line (long-press / dots menus). */
export function ReportMenuButton({ onClick }: { onClick: () => void }) {
  return <PxButton text={S.value.reportAction} kind="ghost" style={{ width: "100%" }} onClick={onClick} />
}
