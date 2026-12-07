import { describe, expect, it } from "vitest"
import { applied, catalyst, fieldText, fmt, fmtShort, fmtVal, nextValue, parseNum, setNumberLang, signed } from "../../src/format"
import { DE, EN, setLang } from "../../src/strings"
import { applyLocal, applyTap, dropUndone, limitCounted, moveRule, revertLocal, vehicleFor } from "../../src/logic"
import type { AppState, Rule } from "../../src/model"

const LADDER = [0, 1000, 2000, 4000, 8000, 16000, 32000, 64000, 128000, 256000, 512000, 1_000_000, 2_000_000]

function rule(p: Partial<Rule>): Rule {
  return { id: 1, kind: "acc", name: "Sport", icon: "star", mode: "constant", base: 100, param: 0, min_value: 0, reset_days: 0, value: 100, origin: "own", ...p }
}

function state(p: Partial<AppState> = {}): AppState {
  return {
    unread: { messages: 0, notifications: 0 },
    user: { username: "ann", display_name: "ann" },
    momentum: 900, ranked_momentum: 900, free_score: 900,
    vehicle: { index: 0, reached_at: 0, next_at: 1000, milestones: LADDER, hyperspace_at: 4_000_000 },
    settings: { timezone: "Europe/Berlin", milestone_step: 1000, haptics: true, show_history: true, daily_limit: true },
    decay: { base: 50, threshold: 200, catalyst_mode: "none", catalyst_a: 0, catalyst_b: 1, streak: 0, today_gain: 0, tonight: 50 },
    rules: [rule({}), rule({ id: 2, kind: "dec", name: "Doom", value: 40, base: 40 })],
    events: [],
    limit: { cap: 1000, gained: 0, remaining: 1000, average: 0, bias: 100, players: 0 },
    ...p,
  }
}

let n = 0
const tempId = () => -(++n)

describe("format (same as Format.kt)", () => {
  it("rounds like the server: accelerators up, decelerators down", () => {
    expect(applied("acc", 10.2)).toBe(11)
    expect(applied("dec", 10.8)).toBe(10)
    expect(applied("acc", 10.0000001)).toBe(10)        // float noise isn't a fraction
  })
  it("formats momentum with German grouping and short big numbers", () => {
    expect(fmt(1234567, "de")).toBe("1.234.567")
    expect(fmt(128200.4, "de")).toBe("128.200")
    expect(fmt(-1500, "de")).toBe("-1.500")
    expect(fmt(999, "de")).toBe("999")
    expect(fmtShort(950, "de")).toBe("950")
    expect(fmtShort(9999, "de")).toBe("9.999")
    expect(fmtShort(12_345, "de")).toBe("12,3K")
    expect(fmtShort(4_000_000, "de")).toBe("4M")
    expect(fmtShort(1_250_000_000, "de")).toBe("1,3B")
    expect(fieldText(0.9, "de")).toBe("0,9")
    expect(fieldText(12, "de")).toBe("12")
  })
  it("formats the English way in English: 128,200 · 12.3K · 0.9", () => {
    expect(fmt(128200, "en")).toBe("128,200")
    expect(fmt(1234567, "en")).toBe("1,234,567")
    expect(fmt(-1500, "en")).toBe("-1,500")
    expect(fmtShort(9999, "en")).toBe("9,999")
    expect(fmtShort(12_345, "en")).toBe("12.3K")
    expect(fmtShort(-12_345, "en")).toBe("-12.3K")
    expect(fmtShort(4_000_000, "en")).toBe("4M")
    expect(fieldText(0.9, "en")).toBe("0.9")
    expect(parseNum(fieldText(0.9, "en"))).toBe(.9)
    expect(parseNum(fieldText(0.9, "de"))).toBe(.9)
  })
  it("follows the app language by default", () => {
    try {
      setLang("en")
      expect(fmt(12800)).toBe("12,800")
      expect(fmtVal(2500)).toBe("2,500")
      expect(signed(-1500)).toBe("−1,500")
      expect(fmtShort(12_345)).toBe("12.3K")
      expect(EN.limitLeft(fmt(800), fmt(12800))).toBe("800 of 12,800 momentum left today")
      setLang("de")
      expect(fmt(12800)).toBe("12.800")
      expect(fmtShort(12_345)).toBe("12,3K")
      expect(DE.limitLeft(fmt(1700), fmt(12800))).toBe("Heute noch 1.700 von 12.800 Momentum möglich")
      // a text with a number in it uses its own language, whatever the app shows
      setNumberLang("en")
      expect(DE.modeHint(rule({ mode: "linear", param: 1500 }))).toBe("linear · −1.500 pro Klick")
      expect(EN.modeHint(rule({ mode: "linear", param: 1500 }))).toBe("linear · −1,500 per tap")
    } finally {
      setLang("de")
    }
  })
  it("rule and decay formulas match server/momentum.py", () => {
    expect(nextValue("linear", 100, 30, 20)).toBe(70)
    expect(nextValue("linear", 30, 30, 20)).toBe(20)
    expect(nextValue("exponential", 100, .5, 10)).toBe(50)
    expect(catalyst("linear", 10, 0, 3)).toBe(30)
    expect(catalyst("exponential", 10, 2, 3)).toBe(40)
    expect(catalyst("none", 10, 2, 3)).toBe(0)
  })
})

describe("milestone ladder", () => {
  it("finds the vehicle on the doubling ladder sent by the server", () => {
    const v = vehicleFor(5000, state().vehicle)
    expect(v.index).toBe(3)
    expect(v.reached_at).toBe(4000)
    expect(v.next_at).toBe(8000)
    expect(vehicleFor(3_000_000, state().vehicle).next_at).toBeNull()
  })
})

describe("taps (applied locally like the server)", () => {
  it("adds momentum, logs the event, counts the limit and passes a milestone", () => {
    const t = applyTap(state(), rule({}), "2026-10-18T10:00:00Z", tempId, (i) => ["fahrrad", "motorroller"][i])!
    expect(t.state.momentum).toBe(1000)
    expect(t.milestone).toBe(true)
    expect(t.state.vehicle.index).toBe(1)
    expect(t.state.events[0]).toMatchObject({ kind: "milestone", label: "motorroller" })
    expect(t.state.events[1]).toMatchObject({ kind: "acc", delta: 100, undoable: true })
    expect(t.state.limit.gained).toBe(100)
    expect(t.state.decay.today_gain).toBe(100)
  })
  it("a vehicle reached before is no milestone again (back above the line the decay pulled me under, report #74)", () => {
    const below = state({ vehicle: { ...state().vehicle, best: 1 } })
    const t = applyTap(below, rule({}), "x", tempId, (i) => ["fahrrad", "motorroller"][i])!
    expect(t.state.vehicle.index).toBe(1)
    expect(t.milestone).toBe(false)
    expect(t.state.events.map((e) => e.kind)).toEqual(["acc"])
    // a new best: celebrated, and it is the best now; undone, the best goes back
    const first = applyTap(state(), rule({}), "x", tempId, (i) => ["fahrrad", "motorroller"][i])!
    expect(first.state.vehicle.best).toBe(1)
    const back = revertLocal(first.state, first.state.events.find((e) => e.kind === "acc")!, ["fahrrad", "motorroller"])
    expect(back.vehicle.best).toBe(0)
  })
  it("caps at the daily limit and refuses when it's used up", () => {
    const st = state({ limit: { ...state().limit, gained: 950, remaining: 50 } })
    const t = applyTap(st, rule({}), "x", tempId, () => "")!
    expect(t.capped).toBe(true)
    expect(t.state.momentum).toBe(950)
    expect(applyTap(state({ limit: { ...state().limit, gained: 1000, remaining: 0 } }), rule({}), "x", tempId, () => "")).toBeNull()
  })
  it("a used-up limit still takes a +0 tap that keeps the automatic decelerator away", () => {
    const full = state({ limit: { ...state().limit, gained: 1000, remaining: 0 } })
    const guard = rule({ idle_days: 2, idle_rule_id: 2 })
    const t = applyTap(full, guard, "x", tempId, () => "")!
    expect(t.capped).toBe(true)
    expect(t.amount).toBe(0)
    expect(t.state.momentum).toBe(900)
    expect(t.state.events[0]).toMatchObject({ kind: "acc", delta: 0 })
    expect(applyTap(full, { ...guard, idle_paused: true }, "x", tempId, () => "")).toBeNull()      // paused: nothing to keep away
  })
  it("decelerators always work and never go below zero", () => {
    const t = applyTap(state({ momentum: 10, limit: { ...state().limit, remaining: 0 } }), rule({ id: 2, kind: "dec", value: 40 }), "x", tempId, () => "")!
    expect(t.state.momentum).toBe(0)
  })
  it("without the daily limit the free score moves and nothing is capped", () => {
    const st = state({ settings: { ...state().settings, daily_limit: false }, limit: { ...state().limit, remaining: 0 } })
    const t = applyTap(st, rule({}), "x", tempId, () => "")!
    expect(t.state.momentum).toBe(1000)
    expect(t.state.ranked_momentum).toBe(900)
  })
  it("a linear rule gets weaker with every tap", () => {
    const t = applyTap(state(), rule({ mode: "linear", param: 30, min_value: 20 }), "x", tempId, () => "")!
    expect(t.state.rules[0].value).toBe(70)
  })
  it("undo takes the tap back", () => {
    const t = applyTap(state(), rule({}), "x", tempId, () => "")!
    const back = revertLocal(t.state, t.state.events.find((e) => e.kind === "acc")!, ["fahrrad", "motorroller"])
    expect(back.momentum).toBe(900)
    expect(back.events).toHaveLength(0)            // the milestone is gone too
    expect(back.limit.gained).toBe(0)
  })
  it("undo from the history's older pages: the tap goes, and the milestones it took back (= ui/Me.kt)", () => {
    const ev = (id: number, kind: string, label = "Sport") => ({ id, kind, label, icon: "", delta: kind === "acc" ? 100 : 0, at: "" })
    const older = [ev(9, "acc"), ev(8, "milestone", "motorroller"), ev(7, "acc"), ev(6, "milestone", "fahrrad"), ev(5, "acc")]
    const keys = ["fahrrad", "motorroller", "kleinwagen"]
    // back on the first vehicle: the scooter's milestone went with the tap
    expect(dropUndone(older, older[0], keys, 0).map((e) => e.id)).toEqual([7, 6, 5])
    // still on the scooter: only the tap goes
    expect(dropUndone(older, older[2], keys, 1).map((e) => e.id)).toEqual([9, 8, 6, 5])
    // a tap that isn't in these pages: nothing changes
    expect(dropUndone(older, ev(20, "acc"), keys, 1)).toHaveLength(5)
  })
  it("a rule that can't be tapped changes nothing", () => {
    expect(applyTap(state(), rule({ tappable: false }), "x", tempId, () => "")).toBeNull()
  })
  it("the limit counts net momentum, never below zero", () => {
    expect(limitCounted(state().limit, -50)).toMatchObject({ gained: 0, remaining: 1000 })
  })
})

describe("offline changes", () => {
  it("keeps my tab layout offline (settings -> tabs)", () => {
    const tabs = [{ tab: "profile" }, { tab: "rules" }]
    expect(applyLocal(state(), "PUT", "/settings", { tabs }, tempId).settings.tabs).toEqual(tabs)
    expect(applyLocal(state(), "PUT", "/settings", { tabs: null }, tempId).settings.tabs).toBeNull()
    expect(applyLocal(state(), "PUT", "/settings", { haptics: false }, tempId).settings.tabs).toBeUndefined()
  })
  it("creates, edits and deletes rules locally", () => {
    let st = applyLocal(state(), "POST", "/rules", { kind: "acc", name: "Lesen", base: 33.2, client_id: "c1" }, tempId)
    const created = st.rules.at(-1)!
    expect(created).toMatchObject({ name: "Lesen", value: 34, client_id: "c1" })
    expect(created.id).toBeLessThan(0)
    st = applyLocal(st, "PUT", `/rules/${created.id}`, { name: "Lesen!", base: 50 }, tempId)
    expect(st.rules.at(-1)).toMatchObject({ name: "Lesen!", value: 50 })
    st = applyLocal(st, "DELETE", `/rules/${created.id}`, undefined, tempId)
    expect(st.rules.some((r) => r.name === "Lesen!")).toBe(false)
  })
  it("decay settings update tonight's loss", () => {
    const st = applyLocal(state(), "PUT", "/decay", { base: 80, catalyst_mode: "linear", catalyst_a: 10 }, tempId)
    expect(st.decay.tonight).toBe(90)             // base + catalyst for a missed day (today 0 < threshold)
  })
})

describe("sorting with the arrows", () => {
  it("moves one step within its kind only", () => {
    const rules = [rule({ id: 1 }), rule({ id: 2, kind: "dec" }), rule({ id: 3 }), rule({ id: 4 })]
    expect(moveRule(rules, 3, -1)!.map((r) => r.id)).toEqual([3, 1, 4, 2])
    expect(moveRule(rules, 1, -1)).toBeNull()
    expect(moveRule(rules, 4, 1)).toBeNull()
  })
})
