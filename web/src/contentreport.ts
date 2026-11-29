// Content reports (server/contentreports.py): what the app sends - android/.../ui/ContentReport.kt
// (REPORT_REASONS, ReportTarget, contentReportBody).
import type { ChatMessage, MediaItem } from "./model"

/** Why something is reported, in the sheet's order. */
export const REPORT_REASONS = ["spam", "harassment", "sexual", "hate", "other"] as const
export const REPORT_TEXT_MAX = 1000

export type ReportKind = "post" | "comment" | "story" | "message" | "user" | "group"

/** What is reported: its kind and id (a profile: its username). An encrypted chat's message brings what this
 *  device opened: its text and, for a photo, the photo (its small version is opened and uploaded with the report). */
export interface ReportTarget {
  kind: ReportKind; id?: number; username?: string
  e2e?: boolean; plainText?: string | null; photo?: MediaItem | null
}

/** A chat message as shown here (encrypted ones are already opened, unless sealed). */
export function messageTarget(m: ChatMessage): ReportTarget {
  const e2e = !!m.e2e
  const opened = e2e && !m.sealed
  const md = m.media
  return {
    kind: "message", id: m.id, e2e, plainText: opened ? m.text ?? "" : null,
    photo: opened && md && md.encrypted && md.kind === "image" && md.key ? md : null,
  }
}

/** POST /api/content-reports */
export function contentReportBody(target: ReportTarget, reason: string, text: string, openedPhotoId?: number | null): Record<string, unknown> {
  const body: Record<string, unknown> = { kind: target.kind, reason, text: text.trim().slice(0, REPORT_TEXT_MAX), platform: "pwa" }
  if (target.id != null) body.id = target.id
  if (target.username != null) body.username = target.username
  if (target.e2e) {
    if (target.plainText != null) body.plain_text = target.plainText
    if (openedPhotoId != null) body.media_ids = [openedPhotoId]
  }
  return body
}
