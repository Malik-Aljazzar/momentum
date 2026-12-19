// Extensions (server/extensions.py): downloaded and switched on in the settings, their tabs placed by hand (settings ->
// tabs), their page in a sandboxed iframe that talks through the bridge (server/shipped_extensions/sdk.js) - the
// to-do list: one-off and recurring tasks that tap the player's rules (permission "rules"), a done tab that takes them
// back, a task's own momentum (permission "momentum": "via To-do" in the history). The catalog: a grid of tiles (2 per
// row, like apps), a tap opens the extension's screen - download, on / off, its settings screen (the page as tab
// "settings"), remove.
// Off for players from 2026-11-29 to 2026-12-19: the settings said "coming soon" (still the case with the switch off);
// the test server's default is off, these specs switch it on (/api/test/extensions) for as long as they run.
import { type APIRequestContext, expect, type Page, test } from "@playwright/test"
import { api, newUser, openApp, tab } from "./helpers"

const frameOf = (page: Page, key: string) => page.frameLocator(`[data-ext-tab='todo:${key}'] iframe.extension-frame`)
const extensions = async (request: APIRequestContext, on: boolean) =>
  expect((await request.post("/api/test/extensions", { data: { on } })).ok()).toBeTruthy()

test("switched off: settings -> extensions says coming soon, no extension tabs anywhere (also ones placed before)", async ({ page, request }) => {
  const ann = await newUser(request, "ann")
  // from before the switch: the to-do list downloaded, a tab of it in the bar
  await extensions(request, true)
  try {
    await api(request, ann.token, "POST", "/extensions/todo/install")
    await api(request, ann.token, "PUT", "/settings", { tabs: [{ tab: "rules" }, { tab: "ext:todo:list" }, { tab: "chats" }, { tab: "profile" }] })
  } finally {
    await extensions(request, false)
  }
  await openApp(page, ann.token)
  await expect(page.locator("nav.tabbar button:not([aria-label=election])")).toHaveCount(3)
  await expect(tab(page, "ext:todo:list")).toHaveCount(0)
  await tab(page, "profile").click()
  await page.locator("button[aria-label=settings]").click()
  await expect(page.locator("[data-page=extensions]")).toContainText("Kommt bald")
  await page.locator("[data-page=tabs]").click()
  await expect(page.locator(".tabs-editor")).toBeVisible()
  await expect(page.locator(".tabs-editor [data-tab^='ext:']")).toHaveCount(0)
  await page.locator(".topbar button[aria-label=back]").click()
  await page.locator("[data-page=extensions]").click()
  const soon = page.locator(".extensions-soon")
  await expect(soon).toContainText("Kommt bald")
  await expect(soon).toContainText("Extensions kommen bald.")
  await expect(page.locator(".ext-tile")).toHaveCount(0)
  await page.screenshot({ path: test.info().outputPath("extensions-soon.png") })
})

test.describe("switched on (the system, for when it's back)", () => {
  test.beforeEach(({ request }) => extensions(request, true))
  test.afterEach(({ request }) => extensions(request, false))

test("the catalog's tiles and the to-do list: one-off and recurring tasks with icons bring their momentum and tap their rules once done, the done tab takes them back", async ({ page, request }) => {
  test.setTimeout(150_000)                         // a long walk: ~20 s alone, much more while the whole suite runs
  const errors: string[] = []
  // the test's own start script (openApp: localStorage) runs in the sandboxed frame too and is refused there -
  // not the app's error, rather the sandbox at work
  page.on("pageerror", (e) => { if (!String(e.stack).includes("web-inspector://")) errors.push(String(e)) })
  const ann = await newUser(request, "ann")
  await api(request, ann.token, "PUT", "/settings", { daily_limit: false })        // every tap counts
  const acc = (await api(request, ann.token, "GET", "/state")).state.rules.find((r: any) => r.kind === "acc")
  await openApp(page, ann.token)
  await tab(page, "profile").click()
  await page.locator("button[aria-label=settings]").click()
  await page.locator("[data-page=extensions]").click()

  // the grid: square tiles, two per row like apps, each on its own pixel scene (its tile, really drawn)
  const card = page.locator(".ext-tile[data-ext=todo]")
  await expect(card).toContainText("To-do")
  await expect(card.locator(".ext-state")).toHaveText("Neu")
  await expect(card).toContainText("1.1.0")
  await expect(page.locator(".ext-tile[data-ext=journal], .ext-tile[data-ext=daylist]")).toHaveCount(0)          // retired
  const cover = card.locator("img.extension-cover")
  await expect.poll(() => cover.evaluate((i: HTMLImageElement) => i.naturalWidth)).toBe(64)
  const box = (await card.boundingBox())!
  expect(Math.round(box.height)).toBe(Math.round(box.width))                          // square
  expect(box.width).toBeLessThan((await page.locator(".ext-grid").boundingBox())!.width / 2)       // two in a row
  const img = (await cover.boundingBox())!
  expect(Math.round(img.width)).toBe(Math.round(box.width))                           // fills the tile
  await page.screenshot({ path: test.info().outputPath("catalog.png") })
  // its screen: what it does and may do, its tabs; downloaded there - its tabs wait to be placed: straight to settings -> tabs
  await card.click()
  const details = page.locator(".extension-details[data-ext=todo]")
  await expect(page.locator(".topbar", { hasText: "To-do" }).locator("button[aria-label=back]")).toBeVisible()
  await expect(details.locator(".ext-permission")).toHaveCount(2)
  await expect(details.locator(".ext-permission").first()).toContainText("Darf deine antippbaren Regeln sehen und für dich antippen")
  await expect(details.locator(".ext-permission").last()).toContainText("Darf dir Momentum geben")
  await expect(details).toContainText("Erledigt")
  await expect(details.locator(".ext-settings")).toHaveCount(0)                       // not downloaded: no settings yet
  await details.getByRole("button", { name: "Herunterladen" }).click()
  await expect(details.getByRole("switch")).toHaveAttribute("aria-checked", "true")
  await expect(details.locator(".tabs-waiting")).toContainText("Einstellungen → Tabs")
  // its settings screen: its page once more, told it's the tab "settings" - new tasks bring 30 by themselves
  const settings = page.frameLocator("[data-ext-frame='todo:settings']")
  await expect(settings.locator("#defMomentum")).toBeVisible()
  await settings.locator("#defMomentum").fill("30")
  await settings.locator("#saveSettings").click()
  await expect(page.locator(".toast")).toContainText("Gespeichert")
  expect((await api(request, ann.token, "GET", "/extensions/todo/data/settings/main")).doc.value).toEqual({ momentum: 30, upcoming: true })
  await page.screenshot({ path: test.info().outputPath("catalog-details.png"), fullPage: true })
  await details.getByRole("button", { name: "Tabs anordnen" }).click()
  await page.locator(".tabs-hidden [data-tab='ext:todo:list'] button").click()        // no groups: into the bar
  await page.getByRole("button", { name: "Speichern" }).click()
  await expect(page.locator(".toast")).toContainText("Gespeichert")
  // the done tab instead of the feed (the bar is full now)
  await api(request, ann.token, "PUT", "/settings", { tabs: [{ tab: "rules" }, { tab: "chats" }, { tab: "ext:todo:list" }, { tab: "ext:todo:done" }, { tab: "profile" }] })
  await page.reload()
  // the placed tab's page was already loading: WebKit reports a request cut off by the reload as "access control checks"
  errors.splice(0, errors.length, ...errors.filter((e) => !e.includes("due to access control checks")))

  // the list: sandboxed, a banner with the cover, empty - "New" at the top adds a task
  await tab(page, "ext:todo:list").click()
  const frame = page.locator("[data-ext-tab='todo:list'] iframe.extension-frame")
  await expect(frame).toHaveAttribute("sandbox", "allow-scripts")
  await expect.poll(async () => Math.round((await frame.boundingBox())!.x)).toBe(0)        // the pager has glided there
  const list = frameOf(page, "list")
  await expect(list.locator("#title")).toHaveText("Heute")
  await expect(list.locator("#noTasks")).toContainText("Noch keine Aufgaben")
  expect(Math.round((await list.locator("#banner").boundingBox())!.height)).toBe(184)
  await list.locator("#new").click()
  await list.locator("#name").fill("Beten")
  // its icon: the app's picker over the page, the same icons and emojis as a rule's (bridge pickIcon)
  await list.locator("#icon").click()
  const icons = page.locator(".sheet[aria-label=icons]")
  await expect(icons).toContainText("Icon wählen")
  await icons.locator("[data-icon=star]").click()
  await expect(icons).toHaveCount(0)
  await expect(list.locator("#icon img")).toHaveAttribute("src", "sprites/icons/star.png")
  await expect.poll(() => list.locator("#icon img").evaluate((i: HTMLImageElement) => i.naturalWidth)).toBeGreaterThan(0)
  await expect(list.locator("#name")).toHaveValue("Beten")                              // typed text stays
  // recurring (every day), three taps until it's done, then the rule twice
  await list.locator("[data-kind=repeat]").click()
  await expect(list.locator("[data-type=days]")).toHaveClass(/on/)
  await list.locator("#times .plus").click()
  await list.locator("#times .plus").click()
  await expect(list.locator("#times")).toContainText("3×")
  await list.locator("#addRule").click()
  await list.locator(`.pick[data-rule='${acc.id}']`).click()
  await list.locator(`.link[data-rule='${acc.id}'] .plus`).click()                      // two taps of it
  await expect(list.locator(`.link[data-rule='${acc.id}']`)).toContainText("×2")
  // its own momentum: the settings' 30 to start with, 50 typed
  await expect(list.locator("#momentum")).toHaveValue("30")
  await list.locator("#momentum").fill("50")
  await expect(list.locator("#brings")).toContainText("Bringt +")
  await page.screenshot({ path: test.info().outputPath("todo-task.png") })
  await list.locator("#saveTask").click()
  // a weekday task that isn't due today: coming up, not open
  const wd = ((new Date().getDay() + 6) % 7) + 1                                          // Monday 1 .. Sunday 7
  const other = (wd % 7) + 1
  await list.locator("#new").click()
  await list.locator("#name").fill("Wäsche")
  // an emoji as its icon; closing the picker without a pick keeps it
  await list.locator("#icon").click()
  await icons.locator("button[aria-label=emoji]").click()
  await page.locator("[data-testid=emoji-grid] .emoji-cell").first().click()
  await expect(icons).toHaveCount(0)
  const emoji = (await list.locator("#icon .emo").textContent())!
  expect(emoji.length).toBeGreaterThan(0)
  await list.locator("#icon").click()
  await page.locator(".sheet-scrim").last().click({ position: { x: 30, y: 30 } })       // above the sheet
  await expect(icons).toHaveCount(0)
  await expect(list.locator("#icon .emo")).toHaveText(emoji)
  await list.locator("[data-kind=repeat]").click()
  await list.locator("[data-type=weekdays]").click()
  await list.locator(`[data-wd='${wd}']`).click()                                         // today off
  await list.locator(`[data-wd='${other}']`).click()                                      // tomorrow on
  await list.locator("#saveTask").click()
  // a one-off (the default): today
  await list.locator("#new").click()
  await expect(list.locator("[data-kind=once]")).toHaveClass(/on/)
  await list.locator("#name").fill("Einkaufen")
  await list.locator("#momentum").fill("0")                                               // brings nothing
  await list.locator("#saveTask").click()
  await expect(list.locator("#open .task")).toHaveCount(2)
  await expect(list.locator("#later .card")).toHaveCount(1)
  const later = list.locator("#later .card", { hasText: "Wäsche" })
  await expect(later.locator(".when")).toHaveText("Morgen")
  await expect(later.locator(".tile .emo")).toHaveText(emoji)

  // three taps until it counts; then the rule is tapped twice for me
  const row = list.locator("#open .task", { hasText: "Beten" })
  await expect(row.locator(".pips i")).toHaveCount(3)                                    // a little bar fills up
  await expect(row.locator(".tile img").first()).toHaveAttribute("src", "sprites/icons/star.png")
  const size = (await row.boundingBox())!
  expect(size.height).toBeGreaterThan(70)                                                 // a real card, not a squeezed line
  await expect(row.locator(".pips i.on")).toHaveCount(0)
  await row.locator(".tap").click()
  await expect(row.locator(".pips i.on")).toHaveCount(1)
  await row.locator(".tap").click()
  await expect(row.locator(".pips i.on")).toHaveCount(2)
  // one tap too many? one back, and again
  await row.locator(".back1").click()
  await expect(row.locator(".pips i.on")).toHaveCount(1)
  await row.locator(".tap").click()
  await expect(row.locator(".pips i.on")).toHaveCount(2)
  await page.screenshot({ path: test.info().outputPath("todo-list.png") })
  const before = (await api(request, ann.token, "GET", "/state")).state.momentum
  await row.locator(".tap").click()
  await expect(page.locator(".toast")).toContainText("Erledigt: Beten")
  await expect(list.locator("#doneList .done-row", { hasText: "Beten" })).toBeVisible()
  const events = (await api(request, ann.token, "GET", "/events?limit=10")).events
  expect(events.filter((e: any) => e.label === acc.name)).toHaveLength(2)
  // its own momentum: an accelerator's tap without a rule, named after the task, from To-do
  const own = events.filter((e: any) => e.label === "Beten")
  expect(own.map((e: any) => [e.delta, e.icon, e.via])).toEqual([[50, "star", { de: "To-do", en: "To-do" }]])
  expect((await api(request, ann.token, "GET", "/state")).state.momentum).toBeGreaterThan(before)
  await list.locator("#open .task", { hasText: "Einkaufen" }).locator(".tap").click()
  await expect(page.locator(".toast")).toContainText("Erledigt: Einkaufen")
  await expect(list.locator("#allDone")).toBeVisible()
  await expect(list.locator("#sub")).toContainText("2 von 2 erledigt")
  await expect(list.locator("#meter i.on")).toHaveCount(2)
  await page.screenshot({ path: test.info().outputPath("todo-done.png") })

  // the done tab: both - Beten undone, its taps are taken back and it's in the list again (one tap short)
  await tab(page, "ext:todo:done").click()
  const done = frameOf(page, "done")
  await expect(done.locator("#title")).toHaveText("Erledigt")
  await expect(done.locator(".done-row")).toHaveCount(2)
  await expect(done.locator(".done-row", { hasText: "Beten" }).locator(".tile img").first()).toHaveAttribute("src", "sprites/icons/star.png")
  await done.locator(".done-row", { hasText: "Beten" }).locator(".tap").click()
  await expect(page.locator(".toast")).toContainText("Zurück in der Liste: Beten")
  await expect(done.locator(".done-row")).toHaveCount(1)
  expect((await api(request, ann.token, "GET", "/events?limit=10")).events.filter((e: any) => e.label === acc.name || e.label === "Beten")).toHaveLength(0)
  expect((await api(request, ann.token, "GET", "/state")).state.momentum).toBe(before)
  await tab(page, "ext:todo:list").click()
  await expect(list.locator("#open .task", { hasText: "Beten" }).locator(".pips i.on")).toHaveCount(2)
  const tasks = (await api(request, ann.token, "GET", "/extensions/todo/data/tasks")).docs
  expect(tasks).toHaveLength(3)
  expect(tasks.find((d: any) => d.value.name === "Beten").value.icon).toBe("star")
  expect(tasks.find((d: any) => d.value.name === "Beten").value.repeat).toEqual({ type: "days", every: 1 })
  expect(tasks.find((d: any) => d.value.name === "Beten").value.momentum).toBe(50)
  expect(tasks.find((d: any) => d.value.name === "Einkaufen").value.momentum).toBeUndefined()
  expect(tasks.find((d: any) => d.value.name === "Wäsche").value.icon).toBe(emoji)
  expect(tasks.find((d: any) => d.value.name === "Einkaufen").value.icon).toBeUndefined()
  expect(tasks.find((d: any) => d.value.name === "Einkaufen").value.done).toMatch(/^\d{4}-\d\d-\d\d$/)

  // the page itself reaches nothing: no token, no app storage, no network
  const peek = await page.frame({ url: /about:srcdoc/ })?.evaluate(async () => {
    let storage = "none"
    try { storage = String(localStorage.getItem("token")) } catch { storage = "blocked" }
    let net = "blocked"
    try { await fetch("/api/state"); net = "open" } catch { net = "blocked" }
    return { storage, net, origin: location.origin }
  })
  expect(peek).toEqual({ storage: "blocked", net: "blocked", origin: "null" })

  // the profile's history: Beten done again, its momentum "via To-do"
  await row.locator(".tap").click()
  await expect(page.locator(".toast")).toContainText("Erledigt: Beten")
  await tab(page, "profile").click()
  await page.locator("button[aria-label=history]").click()
  const entry = page.locator(".my-history .history-entry", { hasText: "Beten" })
  await expect(entry).toContainText("durch To-do")
  await expect(entry).toContainText("+50")

  // removed (on its screen): its tabs and its data go
  await page.locator("button[aria-label=settings]").click()
  await page.locator("[data-page=extensions]").click()
  await expect(card.locator(".ext-state")).toHaveText("An")
  await card.click()
  await details.getByRole("button", { name: "Entfernen" }).click()
  await details.getByRole("button", { name: /Sicher/ }).click()
  await expect(details.getByRole("button", { name: "Herunterladen" })).toBeVisible()
  await expect(details.locator(".ext-settings")).toHaveCount(0)
  expect((await api(request, ann.token, "GET", "/state")).state.extensions).toEqual([])
  await page.locator(".topbar", { hasText: "To-do" }).locator("button[aria-label=back]").click()
  await expect(card.locator(".ext-state")).toHaveText("Neu")
  await page.locator(".topbar", { hasText: "Extensions" }).locator("button[aria-label=back]").click()
  await page.locator("button[aria-label=back]").first().click()
  await expect(tab(page, "ext:todo:list")).toHaveCount(0)
  expect((await api(request, ann.token, "GET", "/state")).state.settings.tabs.some((t: any) => String(t.tab).startsWith("ext:"))).toBe(false)
  expect(errors).toEqual([])
})

test("creating or editing a to-do task holds the tab swipe (bridge lockSwipe, report #72) - only while it's on screen", async ({ page, request }) => {
  const ann = await newUser(request, "ann")
  await api(request, ann.token, "POST", "/extensions/todo/install")
  await api(request, ann.token, "PUT", "/settings", { tabs: [{ tab: "rules" }, { tab: "ext:todo:list" }, { tab: "chats" }, { tab: "profile" }] })
  await openApp(page, ann.token)
  const pager = page.locator(".main-pager")
  // swiping by hand = the pager scrolls sideways by itself (overflow auto); held = it doesn't (hidden)
  const swipes = () => pager.evaluate((el) => getComputedStyle(el).overflowX)
  await tab(page, "ext:todo:list").click()
  const list = frameOf(page, "list")
  await expect(list.locator("#title")).toHaveText("Heute")
  expect(await swipes()).toBe("auto")
  // a new task: held while it's being written
  await list.locator("#new").click()
  await expect(list.locator("#name")).toBeVisible()
  await expect.poll(swipes).toBe("hidden")
  // the bar still switches - and on another tab the pager swipes again; back, the open editor holds it again
  await tab(page, "chats").click()
  await expect.poll(async () => Math.round((await page.locator("[data-ext-tab='todo:list']").boundingBox())?.x ?? 0)).toBeLessThan(0)
  await expect.poll(swipes).toBe("auto")
  await tab(page, "ext:todo:list").click()
  await expect.poll(async () => Math.round((await page.locator("[data-ext-tab='todo:list']").boundingBox())!.x)).toBe(0)
  await expect(list.locator("#name")).toBeVisible()
  await expect.poll(swipes).toBe("hidden")
  await list.locator("#name").fill("Beten")
  await list.locator("#saveTask").click()                        // saved: back in the list, free again
  await expect(list.locator("#open .task")).toHaveCount(1)
  await expect.poll(swipes).toBe("auto")
  // editing it holds too; back without saving frees it
  await list.locator("#open .task .edit").click()
  await expect(list.locator("#name")).toHaveValue("Beten")
  await expect.poll(swipes).toBe("hidden")
  await list.locator("#back").click()
  await expect(list.locator("#open .task")).toHaveCount(1)
  await expect.poll(swipes).toBe("auto")
})
})
