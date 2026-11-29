// Content reports ("Melden"): a post, a chat message, a profile; encrypted chats send what the phone opened.
import { devices, expect, test, type APIRequestContext, type Browser } from "@playwright/test"
import { api, longPress, newUser, openApp, tab } from "./helpers"

async function friends(request: APIRequestContext) {
  const ann = await newUser(request, "ann")
  const ben = await newUser(request, "ben")
  await api(request, ann.token, "POST", `/users/${ben.name}/follow`)
  await api(request, ben.token, "POST", `/users/${ann.name}/follow`)
  return { ann, ben }
}

/** What the admin app would list: the reports [name] filed (server/testserver.py). */
async function filed(request: APIRequestContext, name: string) {
  return (await (await request.get(`/api/test/content-reports?reporter=${name}`)).json()).reports
}

test("a post: pick a reason, send it, then block the author", async ({ page, request }) => {
  const { ann, ben } = await friends(request)
  await api(request, ann.token, "POST", "/posts", { text: "Kauf meine Kurse!!!" })
  await openApp(page, ben.token)
  await tab(page, "feed").click()
  const post = page.locator("article", { hasText: "Kauf meine Kurse" })
  await post.locator("button[aria-label=menu]").click()
  await page.locator(".sheet").getByRole("button", { name: "Melden" }).click()
  const sheet = page.getByRole("dialog", { name: "Beitrag melden" })
  await expect(sheet).toContainText("Warum meldest du das?")
  const send = sheet.getByRole("button", { name: "Senden" })
  await send.click()                                    // no reason yet: nothing happens
  expect(await filed(request, ben.name)).toEqual([])
  await sheet.getByRole("radio", { name: "Spam" }).click()
  await sheet.getByPlaceholder("Mehr dazu (optional)").fill("Werbung im Feed")
  await send.click()
  await expect(sheet).toContainText("Danke, wir schauen es uns an.")
  const [r] = await filed(request, ben.name)
  expect(r).toMatchObject({ kind: "post", reason: "spam", text: "Werbung im Feed", owner: ann.name, platform: "pwa" })
  expect(r.snapshot.text).toBe("Kauf meine Kurse!!!")
  // "done" comes first and big, blocking below it and smaller (it was tapped by reflex when it sat on top)
  const done = await sheet.getByRole("button", { name: "Fertig" }).boundingBox()
  const blockIt = sheet.getByRole("button", { name: `${ann.name} blockieren` })
  const b = await blockIt.boundingBox()
  expect(done!.y + done!.height).toBeLessThanOrEqual(b!.y)
  expect(b!.height).toBeLessThan(done!.height)
  expect(b!.width).toBeLessThan(done!.width)
  // blocking right from the sheet: the post leaves the feed
  await blockIt.click()
  await expect(post).toBeHidden()
  expect((await api(request, ben.token, "GET", "/blocks")).users.map((u: { username: string }) => u.username)).toEqual([ann.name])
})

test("a chat message from the long-press menu", async ({ page, request }) => {
  const { ann, ben } = await friends(request)
  const conv = (await api(request, ann.token, "POST", "/conversations/direct", { username: ben.name })).conversation
  await api(request, ann.token, "POST", `/conversations/${conv.id}/messages`, { text: "Du bist so schlecht" })
  await api(request, ben.token, "POST", `/conversations/${conv.id}/messages`, { text: "Lass das" })
  await openApp(page, ben.token)
  await tab(page, "chats").click()
  await page.getByText(ann.name).first().click()
  // my own message has no "report", hers does
  await longPress(page, page.locator(".bubble", { hasText: "Lass das" }))
  await expect(page.locator("[role=menu][aria-label=reactions]")).toBeVisible()
  await expect(page.locator("[role=menu][aria-label=reactions]").getByRole("menuitem", { name: "Melden" })).toHaveCount(0)
  await page.mouse.click(5, 300)
  await longPress(page, page.locator(".bubble", { hasText: "Du bist so schlecht" }))
  const bar = await page.locator("[role=menu][aria-label=reactions]").boundingBox()
  expect(bar!.x).toBeGreaterThanOrEqual(0)
  expect(bar!.x + bar!.width).toBeLessThanOrEqual(page.viewportSize()!.width)   // the flag isn't cut off
  await page.locator("[role=menu][aria-label=reactions]").getByRole("menuitem", { name: "Melden" }).click()
  const sheet = page.getByRole("dialog", { name: "Nachricht melden" })
  await expect(sheet).not.toContainText("verschlüsselt")      // a plain chat: the server has the message itself
  await sheet.getByRole("radio", { name: "Belästigung" }).click()
  await sheet.getByRole("button", { name: "Senden" }).click()
  await expect(sheet).toContainText("Danke")
  await sheet.getByRole("button", { name: "Fertig" }).click()
  await expect(sheet).toBeHidden()
  const reports = await filed(request, ben.name)
  expect(reports).toHaveLength(1)
  expect(reports[0]).toMatchObject({ kind: "message", reason: "harassment", owner: ann.name })
  expect(reports[0].snapshot).toMatchObject({ text: "Du bist so schlecht", e2e: false })
})

test("a profile from its menu", async ({ page, request }) => {
  const { ann, ben } = await friends(request)
  await api(request, ann.token, "PUT", "/settings", { bio: "Ich verkaufe Follower" })
  const conv = (await api(request, ann.token, "POST", "/conversations/direct", { username: ben.name })).conversation
  await api(request, ann.token, "POST", `/conversations/${conv.id}/messages`, { text: "Hi" })
  await openApp(page, ben.token)
  await tab(page, "chats").click()
  await page.getByText(ann.name).first().click()
  await page.locator(".msg-avatar").first().click()           // her picture next to her message: the profile
  await expect(page.getByText("Ich verkaufe Follower")).toBeVisible()
  await page.locator("button[aria-label=menu]").click()
  await page.locator(".sheet").getByRole("button", { name: "Melden" }).click()
  const sheet = page.getByRole("dialog", { name: "Profil melden" })
  await sheet.getByRole("radio", { name: "Sonstiges" }).click()
  await sheet.getByRole("button", { name: "Senden" }).click()
  await expect(sheet).toContainText("Danke")
  const [r] = await filed(request, ben.name)
  expect(r).toMatchObject({ kind: "user", reason: "other", owner: ann.name })
  expect(r.snapshot).toMatchObject({ username: ann.name, text: "Ich verkaufe Follower" })
})

async function phone(browser: Browser) {
  const ctx = await browser.newContext({ ...devices["iPhone 13"], baseURL: test.info().project.use.baseURL })
  return ctx.newPage()
}

test("an encrypted message: the phone sends what it opened, a photo as the opened picture", async ({ browser, request }) => {
  const { ann, ben } = await friends(request)
  const conv = (await api(request, ann.token, "POST", "/conversations/direct", { username: ben.name })).conversation
  await api(request, ann.token, "PUT", `/conversations/${conv.id}/e2e`, { on: true })      // the test server's chats start plain
  const a = await phone(browser), b = await phone(browser)
  await openApp(a, ann.token)
  await openApp(b, ben.token)
  for (const u of [ann, ben]) await expect.poll(async () => (await api(request, u.token, "GET", "/e2e/me")).public).toBeTruthy()
  await tab(a, "chats").click()
  await a.getByText(ben.name).first().click()
  await expect(a.locator(".e2e-note")).toBeVisible()
  await a.getByPlaceholder("Nachricht…").fill("Geheime Drohung")
  await a.locator("button[aria-label=send]").click()
  await expect(a.locator(".bubble").getByText("Geheime Drohung")).toBeVisible()
  const photo = Buffer.from((await a.evaluate(() => {
    const c = document.createElement("canvas")
    c.width = 800; c.height = 600
    const g = c.getContext("2d")!
    g.fillStyle = "#b13e53"; g.fillRect(0, 0, 800, 600)
    return c.toDataURL("image/png")
  })).split(",")[1], "base64")
  const chooser = a.waitForEvent("filechooser")
  await a.locator("button[aria-label=photo]").click()
  await (await chooser).setFiles({ name: "p.png", mimeType: "image/png", buffer: photo })
  await a.locator("button[aria-label='send photos']").click()

  await tab(b, "chats").click()
  await b.getByText(ann.name).first().click()
  const text = b.locator(".bubble", { hasText: "Geheime Drohung" })
  await expect(text).toBeVisible({ timeout: 15_000 })
  await longPress(b, text)
  await b.locator("[role=menu][aria-label=reactions]").getByRole("menuitem", { name: "Melden" }).click()
  let sheet = b.getByRole("dialog", { name: "Nachricht melden" })
  await expect(sheet).toContainText("verschlüsselt")          // the reporter is told it goes out readable
  await sheet.getByRole("radio", { name: "Hass oder Gewalt" }).click()
  await sheet.getByRole("button", { name: "Senden" }).click()
  await expect(sheet).toContainText("Danke")
  await sheet.getByRole("button", { name: "Fertig" }).click()

  const img = b.locator(".chat-photo img").first()
  await expect.poll(() => img.evaluate((i: HTMLImageElement) => i.src.startsWith("blob:") && i.complete ? i.naturalWidth : 0), { timeout: 20_000 }).toBeGreaterThan(0)
  await longPress(b, b.locator(".bubble", { has: b.locator(".chat-photo") }))
  await b.locator("[role=menu][aria-label=reactions]").getByRole("menuitem", { name: "Melden" }).click()
  sheet = b.getByRole("dialog", { name: "Nachricht melden" })
  await sheet.getByRole("radio", { name: "Nacktheit oder sexuelle Inhalte" }).click()
  await sheet.getByRole("button", { name: "Senden" }).click()
  await expect(sheet).toContainText("Danke")

  const [said, pic] = await filed(request, ben.name)
  expect(said).toMatchObject({ kind: "message", reason: "hate", owner: ann.name })
  expect(said.snapshot).toMatchObject({ text: "Geheime Drohung", e2e: true, from_reporter: true })
  expect(pic.snapshot).toMatchObject({ e2e: true, media_kind: "image" })
  expect(pic.snapshot.media).toHaveLength(1)                   // the opened picture's copy
  expect(pic.snapshot.media[0].key).toMatch(/^reports\/content\//)
})
