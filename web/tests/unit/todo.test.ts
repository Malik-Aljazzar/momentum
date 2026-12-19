import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import vector from "./todo-vector.json"

// The to-do extension's rules: the page's own logic block (server/shipped_extensions/todo/index.html, <script
// id="todo-logic">) against the vector the Android widget is checked with too (TodoLogicTest).
const page = readFileSync(join(__dirname, "../../../server/shipped_extensions/todo/index.html"), "utf-8")
const code = /<script id="todo-logic">([\s\S]*?)<\/script>/.exec(page)![1]
// eslint-disable-next-line @typescript-eslint/no-implied-eval
const L = new Function(`${code}; return TodoLogic`)() as {
  isOpen: (t: unknown, days: unknown, today: string) => boolean
  clicks: (t: unknown, days: unknown, today: string) => number
  nextDue: (t: unknown, days: unknown, today: string) => string | null
  doneToday: (days: unknown, today: string) => { id: string }[]
  gainOf: (t: unknown, rules: unknown) => number
}

describe("to-do logic (the vector)", () => {
  vector.cases.forEach((c) => {
    it(`on ${c.today}: open, taps so far, next, done today`, () => {
      expect(c.tasks.filter((t) => L.isOpen(t, c.days, c.today)).map((t) => t.id)).toEqual(c.open)
      for (const [id, n] of Object.entries(c.clicks)) expect(L.clicks(c.tasks.find((t) => t.id === id), c.days, c.today), id).toBe(n)
      for (const [id, next] of Object.entries(c.next)) expect(L.nextDue(c.tasks.find((t) => t.id === id), c.days, c.today), id).toBe(next)
      expect(L.doneToday(c.days, c.today).map((d) => d.id)).toEqual(c.doneToday)
    })
  })
  it("what a task's taps bring (gone rules count nothing)", () => {
    for (const g of vector.gain) expect(L.gainOf({ taps: g.taps, momentum: (g as { momentum?: number }).momentum }, vector.rules)).toBe(g.gain)
  })
})

describe("the page", () => {
  it("shows its cover offline (embedded) and keeps to the bridge", () => {
    expect(page).toMatch(/\/\* cover:start \*\/url\("data:image\/png;base64,[A-Za-z0-9+/]{100,}={0,2}"\)\/\* cover:end \*\//)
    expect(page).not.toMatch(/fetch\(|XMLHttpRequest|localStorage/)
  })
})
