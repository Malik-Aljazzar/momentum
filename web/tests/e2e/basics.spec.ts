import { devices, expect, test } from "@playwright/test"
import { api, longPress, mailedCode, newUser, openApp, tab } from "./helpers"

test("sign up, confirm the e-mail address with the mailed code, choose a username, see the own profile", async ({ page, request }) => {
  await page.addInitScript(() => localStorage.setItem("language", "de"))
  await page.goto("/app/")
  await page.getByText("Neu hier? Konto erstellen").click()
  const name = `neu${Date.now().toString(36)}`
  await page.getByPlaceholder("E-Mail").fill(`${name}@example.com`)
  await page.getByPlaceholder("Passwort").fill("geheim1")
  await page.getByRole("button", { name: "Konto erstellen", exact: true }).click()
  // the code is on its way: required before anything else (server/mail.py)
  const confirm = page.locator(".confirm-email")
  await expect(confirm).toContainText(`${name}@example.com`)
  await expect(confirm.getByRole("button", { name: /Neuer Code in \d+ s/ })).toBeDisabled()
  await page.screenshot({ path: test.info().outputPath("confirm-email.png") })
  await page.getByPlaceholder("6-stelliger Code").fill("000000" === await mailedCode(request, `${name}@example.com`) ? "111111" : "000000")
  await page.getByRole("button", { name: "Bestätigen" }).click()
  await expect(page.getByText("Der Code stimmt nicht")).toBeVisible()
  await page.getByPlaceholder("6-stelliger Code").fill(await mailedCode(request, `${name}@example.com`))
  await page.getByRole("button", { name: "Bestätigen" }).click()
  await page.getByPlaceholder("@name").fill(name)
  await page.getByRole("button", { name: "Weiter" }).click()
  await expect(page.locator("nav.tabbar")).toBeVisible()
  await expect(page.getByText(name).first()).toBeVisible()
  // the own profile is the main page: the competition card with the way to the next vehicle
  await expect(page.locator(".competition-card")).toBeVisible()
  await expect(page.getByText("noch 1.000 Momentum · Motorroller")).toBeVisible()
  await expect(page.locator('nav.tabbar button[aria-label="home"]')).toHaveCount(0)        // no home tab any more
  await expect(page.locator("nav.tabbar button").last()).toHaveAttribute("aria-label", "profile")
})

test("tapping an accelerator raises the momentum", async ({ page, request }) => {
  const { token } = await newUser(request)
  await openApp(page, token)
  await tab(page, "rules").click()
  const card = page.locator('[data-rule="Aufgabe erledigt"] > div').first()
  await card.click()
  await expect.poll(async () => (await api(request, token, "GET", "/state")).state.momentum).toBe(100)
  await tab(page, "profile").click()
  await expect(page.locator(".today-stats")).toContainText("+100")
})

test("create a rule with the cloze editor", async ({ page, request }) => {
  const { token } = await newUser(request)
  await openApp(page, token)
  await tab(page, "rules").click()
  await page.getByText("Neuer Beschleuniger").click()
  await page.getByPlaceholder("Sport machen").fill("Lesen")
  await page.getByRole("button", { name: "Speichern" }).click()
  await expect(page.locator('[data-rule="Lesen"]')).toBeVisible()
  const st = (await api(request, token, "GET", "/state")).state
  expect(st.rules.some((r: any) => r.name === "Lesen" && r.kind === "acc")).toBeTruthy()
})

test("one selected rule: the arrows sort it, bulk makes it public", async ({ page, request }) => {
  const { token } = await newUser(request)
  await openApp(page, token)
  await tab(page, "rules").click()
  const names = async () => (await api(request, token, "GET", "/state")).state.rules.filter((r: any) => r.kind === "acc").map((r: any) => r.name)
  const before = await names()
  await longPress(page, page.locator(`[data-rule="${before[1]}"] > div`).first())
  await expect(page.getByText("1 ausgewählt")).toBeVisible()
  await page.locator(`[data-rule="${before[1]}"] button[aria-label="▲"]`).click()
  await expect.poll(names, { timeout: 5000 }).toEqual([before[1], before[0], ...before.slice(2)])
  await page.getByRole("button", { name: "Öffentlich (1)" }).click()
  await expect.poll(async () => (await api(request, token, "GET", "/state")).state.rules.find((r: any) => r.name === before[1]).public).toBe(true)
})

test("a rule that can't be tapped shows the blocked finger and counts nothing", async ({ page, request }) => {
  const { token } = await newUser(request)
  await api(request, token, "POST", "/rules", { kind: "acc", name: "Nur automatisch", icon: "star", mode: "constant", base: 50, tappable: false })
  await openApp(page, token)
  await tab(page, "rules").click()
  await page.locator('[data-rule="Nur automatisch"] > div > div').first().click()
  await expect(page.locator('[data-rule="Nur automatisch"] img[src*="ui_notap"]')).toBeVisible()
  await page.waitForTimeout(800)
  expect((await api(request, token, "GET", "/state")).state.momentum).toBe(0)
})

test("custom time: any number 0..365 in hours or days (auto-tap after 12 hours)", async ({ page, request }) => {
  const { token } = await newUser(request)
  await openApp(page, token)
  await tab(page, "rules").click()
  await page.getByText("Neuer Beschleuniger").click()
  await page.getByPlaceholder("Sport machen").fill("Wasser")
  await page.locator("select").filter({ has: page.locator('option[value="custom"]') }).first().selectOption("custom")
  const dialog = page.getByRole("dialog", { name: "Zeit wählen (0–365)" })
  await dialog.getByPlaceholder("0–365").fill("12")
  await dialog.getByRole("button", { name: "Std." }).click()
  await dialog.getByRole("button", { name: "Fertig" }).click()
  await expect(page.getByText("12 Stunden")).toBeVisible()
  await page.getByRole("button", { name: "Speichern" }).click()
  await expect.poll(async () => (await api(request, token, "GET", "/state")).state.rules.find((r: any) => r.name === "Wasser"))
    .toMatchObject({ idle_days: 12, idle_unit: "h" })
})

test("coming back from the Google sign-in logs in and clears the address", async ({ page, request }) => {
  const { token } = await newUser(request)
  await page.addInitScript(() => localStorage.setItem("language", "de"))
  await page.goto(`/app/#token=${token}`)
  await expect(page.locator("nav.tabbar")).toBeVisible()
  expect(new URL(page.url()).hash).toBe("")
  // not set up on this server: no Google button on the login screen
  const fresh = await page.context().browser()!.newPage()
  await fresh.addInitScript(() => localStorage.setItem("language", "de"))
  await fresh.goto(page.url())
  await expect(fresh.getByText("Neu hier? Konto erstellen")).toBeVisible()
  await expect(fresh.getByText("Mit Google fortfahren")).toHaveCount(0)
  await fresh.close()
})

/** A rule card's name (report #73): its height in px (one line = 20), how much wider the text is than its box, whether it
 *  slides (to its end and back) and how far the slide goes. */
const nameBox = (page: import("@playwright/test").Page, rule: string) => page.locator(`[data-rule="${rule}"] .rule-name`).evaluate((el) => {
  const text = el.querySelector<HTMLElement>(":scope > span")!
  const slide = /translateX\(-([\d.]+)px\)/.exec(el.querySelector("style")?.textContent ?? "")
  return { height: el.getBoundingClientRect().height, over: text.scrollWidth - el.clientWidth,
    sliding: getComputedStyle(text).animationName !== "none", slide: slide ? Number(slide[1]) : 0 }
})
/** One line; a name too wide for its box slides exactly as far as it's too wide (so all of it can be read). */
const oneLine = (name: { height: number; over: number; sliding: boolean; slide: number }, where: string) => {
  expect(name.height, where).toBeLessThanOrEqual(21)
  expect(name.sliding, where).toBe(name.over > 0)
  if (name.over > 0) expect(Math.abs(name.slide - name.over), where).toBeLessThanOrEqual(1)
}

for (const [lang, limitText, value] of [
  ["de", "Heute noch 12.800 von 12.800 Momentum möglich · vorläufig", "+2.500"],
  ["en", "12,800 of 12,800 momentum left today · provisional", "+2,500"],
] as const) {
  test(`a small phone (${lang}): the daily limit line in full, rule names on one line (long ones slide), numbers the ${lang} way`, async ({ browser, request }) => {
    const { token } = await newUser(request)
    await api(request, token, "POST", "/rules", { kind: "acc", name: "Snooze button", icon: "star", mode: "constant", base: 2500 })
    await api(request, token, "POST", "/rules", { kind: "acc", name: "Am Side-Project gearbeitet", icon: "star", mode: "constant", base: 250 })
    const long = "Abends noch eine Runde mit dem Hund raus"         // 40 characters, the most a name may have
    await api(request, token, "POST", "/rules", { kind: "acc", name: long, icon: "star", mode: "constant", base: 50 })
    for (const width of [360, 411]) {
      const ctx = await browser.newContext({ ...devices["iPhone 13"], viewport: { width, height: 780 },
        baseURL: test.info().project.use.baseURL, serviceWorkers: "block" })
      try {
        const page = await ctx.newPage()
        // the longest the line gets: five-digit numbers and "provisional"
        await page.route((url) => url.pathname === "/api/state", async (route) => {
          const res = await route.fetch()
          const body = await res.json()
          body.state.limit = { ...body.state.limit, cap: 12800, remaining: 12800, gained: 0, provisional: true }
          await route.fulfill({ response: res, json: body })
        })
        await openApp(page, token, lang)
        await tab(page, "rules").click()
        const line = page.locator(".limit-left")
        await expect(line).toHaveText(limitText)
        const banner = await line.evaluate((el) => {
          const card = el.closest(".banner-card")!
          const r = el.getBoundingClientRect(), c = card.getBoundingClientRect()
          return { cut: el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1, lines: Math.round(r.height / 18),
            inside: r.top >= c.top && r.bottom <= c.bottom && r.left >= c.left && r.right <= c.right }
        })
        expect(banner, `${width} px`).toMatchObject({ cut: false, inside: true })
        expect(banner.lines).toBeLessThanOrEqual(3)

        // names never wrap (report #73): one line, a long one slides to its end and back; the value stays whole
        const card = page.locator('[data-rule="Snooze button"]')
        await expect(card).toContainText(value)
        oneLine(await nameBox(page, "Snooze button"), `${width} px`)
        expect(await card.locator(".t-block").filter({ hasText: value }).evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
        oneLine(await nameBox(page, "Am Side-Project gearbeitet"), `${width} px`)
        // the longest name: too wide for one line - it slides, and really moves
        const longest = await nameBox(page, long)
        expect(longest.over).toBeGreaterThan(0)
        oneLine(longest, `${width} px`)
        await expect.poll(() => page.locator(`[data-rule="${long}"] .rule-name > span`).evaluate((el) => getComputedStyle(el).transform))
          .not.toBe("none")
        await page.screenshot({ path: test.info().outputPath(`rules-${width}-${lang}.png`) })
      } finally {
        await ctx.close()
      }
    }
  })
}
