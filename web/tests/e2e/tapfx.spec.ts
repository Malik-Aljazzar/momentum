import { expect, type Page, test } from "@playwright/test"
import { api, newUser, openApp, tab } from "./helpers"

// A tap on a rule (tapfx.ts, LimitBar in screens/Rules.tsx = ui/TapFx.kt): the daily-limit bar fills live in pixel steps
// and shakes a little; nothing (more) fits = orange and a harder shake; reduced motion = no shake, a quicker fill.

/** The lit part of the banner's limit bar in px (the sum of the segments' fills). */
const filled = (page: Page) => page.locator(".limit-bar").first().evaluate((bar) =>
  [...bar.querySelectorAll("b")].reduce((w, b) => w + b.getBoundingClientRect().width, 0))

/** How the bar's lit width went after a tap: the widths frame by frame from the tap's first change on, how long (ms) it
 *  took from that first change to the last one, and the bar's CSS animations seen meanwhile (its shake). */
interface Fill { widths: number[]; ms: number; end: number; shakes: string[] }

/** Taps [rule]'s card and records the bar's lit width every frame for [ms] (from just before the tap). */
async function tapAndWatch(page: Page, rule: string, ms = 2000): Promise<Fill> {
  const samples = page.evaluate((ms) => new Promise<{ frames: [number, number][]; shakes: string[] }>((resolve) => {
    const frames: [number, number][] = []
    const shakes = new Set<string>()
    const start = performance.now()
    const frame = (now: number) => {
      const bar = document.querySelector(".limit-bar")
      frames.push([now, bar ? [...bar.querySelectorAll("b")].reduce((w, b) => w + b.getBoundingClientRect().width, 0) : -1])
      if (bar?.classList.contains("limit-shake")) shakes.add(getComputedStyle(bar).animationName)
      if (now - start < ms) requestAnimationFrame(frame); else resolve({ frames, shakes: [...shakes] })
    }
    requestAnimationFrame(frame)
  }), ms)
  await page.locator(`[data-rule="${rule}"] > div > div`).first().click()
  const { frames, shakes } = await samples
  const all = frames.filter(([, w]) => w >= 0)
  const first = all.findIndex(([, w]) => Math.abs(w - all[0][1]) > .5)
  const end = all[all.length - 1][1]
  if (first < 0) return { widths: [end], ms: 0, end, shakes }
  const last = all.findIndex(([, w], i) => i >= first && all.slice(i).every(([, x]) => Math.abs(x - end) < .5))
  return { widths: all.slice(first).map(([, w]) => w), ms: all[last][0] - all[first][0], end, shakes }
}

const box = (page: Page) => page.locator(".limit-bar-box").first().evaluate((el) => {
  const r = el.getBoundingClientRect()
  return { width: Math.round(r.width), height: Math.round(r.height), top: Math.round(r.top) }
})

test("a tap fills the daily-limit bar live and shakes it a little; the bar keeps its place and size", async ({ page, request }) => {
  const { token } = await newUser(request)
  await openApp(page, token)
  await tab(page, "rules").click()
  await expect(page.locator(".limit-left")).toContainText("1.000 von 1.000")
  expect(await filled(page)).toBe(0)
  await expect(page.locator(".limit-shake")).toHaveCount(0)              // coming to the tab doesn't shake it
  const before = await box(page)

  // +100 of 1000 on 16 segments: 1.6 segments -> one and a half lit, reached in quarter steps over ~half a second
  const fill = await tapAndWatch(page, "Aufgabe erledigt")
  const seg = await page.locator(".limit-bar > i").first().evaluate((el) => el.getBoundingClientRect().width)
  expect(Math.abs(fill.end - 1.5 * seg)).toBeLessThan(1)
  const steps = [...new Set(fill.widths.map((w) => Math.round(w)))]
  expect(steps.length, `widths seen: ${steps.join(", ")}`).toBeGreaterThanOrEqual(3)       // it filled, it didn't jump
  expect(fill.ms).toBeGreaterThan(200)
  for (let i = 1; i < fill.widths.length; i++) expect(fill.widths[i]).toBeGreaterThanOrEqual(fill.widths[i - 1] - .5)
  // it shook (light: something still fits) and is still again (the class is gone), nothing around it moved
  expect(fill.shakes).toEqual(["limit-shake"])
  await expect(page.locator(".limit-shake")).toHaveCount(0)
  expect(await box(page)).toEqual(before)
  await expect(page.locator(".limit-left")).toContainText("900 von 1.000")
  await page.locator(".banner-card").first().screenshot({ path: test.info().outputPath("banner.png") })
  await expect.poll(async () => (await api(request, token, "GET", "/state")).state.limit.gained).toBe(100)
  expect(await page.locator(".limit-bar b").first().evaluate((el) => getComputedStyle(el).backgroundColor)).toBe("rgb(167, 240, 112)")

  // back on the tab later: the bar shows the value at once, no replayed shake
  await tab(page, "profile").click()
  await tab(page, "rules").click()
  await expect(page.locator(".limit-left")).toContainText("900 von 1.000")
  expect(Math.abs(await filled(page) - 1.5 * seg)).toBeLessThan(1)
  await expect(page.locator(".limit-shake")).toHaveCount(0)
})

test("nothing more fits: the bar turns orange and shakes harder, a refused tap shakes it again", async ({ page, request }) => {
  const { token } = await newUser(request)
  await api(request, token, "POST", "/rules", { kind: "acc", name: "Riesig", icon: "star", mode: "constant", base: 2000 })
  await openApp(page, token)
  await tab(page, "rules").click()
  await expect(page.locator('[data-rule="Riesig"]')).toBeVisible()
  // capped at the 1000 left: the bar fills to the end
  const fill = await tapAndWatch(page, "Riesig")
  const width = await page.locator(".limit-bar").first().evaluate((el) => el.getBoundingClientRect().width)
  expect(fill.end).toBeGreaterThan(width - 15 * 3 - 1)     // all 16 segments (15 gaps of 3 px)
  expect(fill.shakes).toEqual(["limit-shake-full"])
  await expect.poll(() => page.locator(".limit-bar b").first().evaluate((el) => getComputedStyle(el).backgroundColor)).toBe("rgb(239, 125, 87)")
  await expect.poll(async () => (await api(request, token, "GET", "/state")).state.limit.remaining).toBe(0)
  // 1,000 momentum is the first vehicle: its level-up screen comes first
  await page.getByRole("dialog", { name: "Level up!" }).getByRole("button", { name: "Weiter" }).click()

  // used up: the tap is refused - the full bar shakes again, nothing is counted
  const refused = await tapAndWatch(page, "Riesig", 1000)
  expect(refused.shakes).toEqual(["limit-shake-full"])
  expect(refused.ms).toBe(0)
  expect((await api(request, token, "GET", "/state")).state.momentum).toBe(1000)
})

test("reduced motion: no shake and no pop-in, the bar still fills (quicker)", async ({ page, request }) => {
  await page.emulateMedia({ reducedMotion: "reduce" })
  const { token } = await newUser(request)
  await openApp(page, token)
  await tab(page, "rules").click()
  await expect(page.locator(".limit-left")).toContainText("1.000 von 1.000")
  const fill = await tapAndWatch(page, "Aufgabe erledigt")
  const seg = await page.locator(".limit-bar > i").first().evaluate((el) => el.getBoundingClientRect().width)
  expect(Math.abs(fill.end - 1.5 * seg)).toBeLessThan(1)
  expect(fill.ms, `filled in ${fill.ms} ms`).toBeLessThan(300)            // 160 ms instead of 560 (a slow frame or two)
  expect(fill.shakes).toEqual(["none"])                                    // the class, but no animation
  await expect.poll(async () => (await api(request, token, "GET", "/state")).state.limit.gained).toBe(100)
  // the "+100" just rises (without reduced motion it also pops in: "rise, pop-in")
  await page.locator('[data-rule="Aufgabe erledigt"] > div > div').first().click()
  expect(await page.locator(".pop").first().evaluate((el) => getComputedStyle(el).animationName)).toBe("rise")
})
