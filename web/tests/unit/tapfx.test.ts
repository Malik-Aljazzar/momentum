import { describe, expect, it } from "vitest"
import { easeOut, fullSegments, headSegment, limitFraction, limitKick, segmentFills } from "../../src/tapfx"
import type { AppState, DailyLimit, Rule } from "../../src/model"

const limit = (p: Partial<DailyLimit> = {}): DailyLimit => ({ cap: 1000, gained: 0, remaining: 1000, average: 0, bias: 100, players: 0, ...p })
const state = (p: Partial<DailyLimit> = {}, dailyLimit = true) =>
  ({ settings: { timezone: "Europe/Berlin", milestone_step: 1000, haptics: true, show_history: true, daily_limit: dailyLimit }, limit: limit(p) }) as AppState
const rule = (kind: string) => ({ id: 1, kind, name: "Sport", icon: "star", mode: "constant", base: 100, param: 0, min_value: 0, reset_days: 0, value: 100 }) as Rule

describe("tap effects (= TapFx.kt, the same cases as TapFxTest.kt)", () => {
  it("the bar's fraction: today's gain of the limit, 0..1; no limit counts as full", () => {
    expect(limitFraction(limit({ gained: 250 }))).toBe(.25)
    expect(limitFraction(limit({ gained: 1200 }))).toBe(1)
    expect(limitFraction(limit({ gained: -5 }))).toBe(0)
    expect(limitFraction(limit({ cap: 0 }))).toBe(1)
  })

  it("segments fill in quarters (pixel steps), never smoothly", () => {
    // +100 of 1000 on 16 segments = 1.6 segments: one full, the next half (1.6 -> 1.5)
    expect(segmentFills(.1, 16).slice(0, 3)).toEqual([1, .5, 0])
    expect(segmentFills(0, 4)).toEqual([0, 0, 0, 0])
    expect(segmentFills(1, 4)).toEqual([1, 1, 1, 1])
    expect(segmentFills(.3, 4)).toEqual([1, 0, 0, 0])         // 1.2 segments: not yet a quarter more
    expect(segmentFills(.32, 4)).toEqual([1, .25, 0, 0])      // 1.28 segments -> 1 + one quarter
    expect(segmentFills(.5 - 1e-12, 4)).toEqual([1, 1, 0, 0])  // float noise just under a boundary still reaches it
    expect(segmentFills(2, 4)).toEqual([1, 1, 1, 1])
    expect(segmentFills(.1, 20).filter((f) => f > 0)).toEqual([1, 1])
  })

  it("whole segments lit, and the one the fill's edge is in (it glints while filling)", () => {
    expect(fullSegments(.1, 16)).toBe(1)
    expect(fullSegments(.125, 16)).toBe(2)
    expect(fullSegments(1, 16)).toBe(16)
    expect(fullSegments(-1, 16)).toBe(0)
    expect(headSegment(segmentFills(.1, 16))).toBe(1)
    expect(headSegment(segmentFills(.125, 16))).toBe(1)
    expect(headSegment(segmentFills(0, 16))).toBe(-1)
  })

  it("the fill eases out: fast at first, ends exactly at the value", () => {
    expect(easeOut(0)).toBe(0)
    expect(easeOut(1)).toBe(1)
    expect(easeOut(.5)).toBeGreaterThan(.8)
  })

  it("which tap reaches the bar: accelerators in the competition; full = nothing (more) fits today", () => {
    const before = state({ gained: 900, remaining: 100 })
    expect(limitKick(rule("acc"), before, state({ gained: 950, remaining: 50 }))).toEqual({ full: false })
    expect(limitKick(rule("acc"), before, state({ gained: 1000, remaining: 0 }))).toEqual({ full: true })   // capped: filled up
    expect(limitKick(rule("acc"), state({ gained: 1000, remaining: 0 }), null)).toEqual({ full: true })     // refused: used up
    expect(limitKick(rule("acc"), state({ gained: 1000, remaining: 0 }), state({ gained: 1000, remaining: 0 }))).toEqual({ full: true }) // +0 (idle guard)
    expect(limitKick(rule("dec"), before, state({ gained: 860, remaining: 140 }))).toBeNull()             // not on the bar's side
    expect(limitKick(rule("acc"), state({}, false), state({}, false))).toBeNull()                           // no daily limit
  })
})
