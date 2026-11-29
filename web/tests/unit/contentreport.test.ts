import { describe, expect, it } from "vitest"
import { contentReportBody, messageTarget, REPORT_REASONS, REPORT_TEXT_MAX } from "../../src/contentreport"
import type { ChatMessage, MediaItem } from "../../src/model"
import { DE, EN } from "../../src/strings"

// the same cases as android/.../ui/ContentReportTest.kt
const env = { eph: "e", spk: "s", pv: "p", ct: "c" } as unknown as ChatMessage["e2e"]
const photo = (encrypted: boolean): MediaItem => ({ id: 1, kind: "image", url: "/media/a", thumb: "/media/a_t", encrypted, key: encrypted ? "k" : undefined })

describe("content reports", () => {
  it("offer the reasons in the sheet's order, worded in both languages", () => {
    expect([...REPORT_REASONS]).toEqual(["spam", "harassment", "sexual", "hate", "other"])
    expect(DE.reportReason("sexual")).toBe("Nacktheit oder sexuelle Inhalte")
    expect(EN.reportReason("harassment")).toBe("Harassment")
    expect(EN.reportTitleFor("message")).toBe("Report message")
  })
  it("send a post with its id, a profile with its name", () => {
    const post = contentReportBody({ kind: "post", id: 7 }, "spam", "  Werbung  ")
    expect(post).toEqual({ kind: "post", id: 7, reason: "spam", text: "Werbung", platform: "pwa" })
    const user = contentReportBody({ kind: "user", username: "ann" }, "hate", "x".repeat(2000))
    expect(user.id).toBeUndefined()
    expect(user.username).toBe("ann")
    expect((user.text as string).length).toBe(REPORT_TEXT_MAX)
  })
  it("an encrypted message brings what this device opened", () => {
    const m: ChatMessage = { id: 5, text: "Geheim", at: "", e2e: env, media: photo(true) }
    const t = messageTarget(m)
    expect(t.e2e).toBe(true)
    expect(t.plainText).toBe("Geheim")
    expect(t.photo?.id).toBe(1)
    const body = contentReportBody(t, "sexual", "", 42)
    expect(body.plain_text).toBe("Geheim")
    expect(body.media_ids).toEqual([42])
    // sealed here: nothing opened to send
    const sealed = messageTarget({ ...m, sealed: true })
    expect(sealed.plainText).toBeNull()
    expect(sealed.photo).toBeNull()
    // a plain chat: the server has the message itself
    const plain = messageTarget({ id: 6, text: "Hallo", at: "", media: photo(false) })
    expect(plain.e2e).toBe(false)
    const plainBody = contentReportBody(plain, "spam", "", 42)
    expect("plain_text" in plainBody).toBe(false)
    expect("media_ids" in plainBody).toBe(false)
  })
})
