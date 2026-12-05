import { describe, expect, it } from "vitest"
import { chatHeadButtons } from "../../src/screens/Chat"

// A chat's top bar; the same cases as android/.../ui/ChatHeadTest.kt
describe("chat top bar", () => {
  it("a group shows only the calls: its name opens the overview, where mute lives", () => {
    expect(chatHeadButtons({ kind: "group", member: true })).toEqual(["video", "voice"])
  })
  it("a public group seen from outside: nothing", () => {
    expect(chatHeadButtons({ kind: "group", member: false })).toEqual([])
  })
  it("a direct chat keeps mute and its info", () => {
    expect(chatHeadButtons({ kind: "direct", member: true })).toEqual(["video", "voice", "mute", "info"])
  })
})
