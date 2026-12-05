// The feed like Instagram: a tap on a post opens nothing, a double tap likes it, the sound has its own button, and the
// comment icon opens the comments as a sheet from the bottom (my own picture in its input row).
import { expect, test, type APIRequestContext } from "@playwright/test"
import { api, newUser, openApp, tab } from "./helpers"

const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64")

async function friends(request: APIRequestContext) {
  const ann = await newUser(request, "ann")
  const ben = await newUser(request, "ben")
  await api(request, ann.token, "POST", `/users/${ben.name}/follow`)
  await api(request, ben.token, "POST", `/users/${ann.name}/follow`)
  return { ann, ben }
}

async function photoPost(request: APIRequestContext, token: string, text: string) {
  const r = await request.post("/api/media", { headers: { Authorization: `Bearer ${token}`, "Content-Type": "image/png" }, data: PNG })
  expect(r.ok(), await r.text()).toBeTruthy()
  return (await api(request, token, "POST", "/posts", { text, media_ids: [(await r.json()).media.id] })).post
}

test("a tap on a post opens nothing, a double tap likes it, the comment icon opens the sheet", async ({ page, request }) => {
  const { ann, ben } = await friends(request)
  // my own picture (shown in the sheet's input row, like Instagram)
  const pic = await request.post("/api/settings/avatar", { headers: { Authorization: `Bearer ${ann.token}`, "Content-Type": "image/png" }, data: PNG })
  expect(pic.ok(), await pic.text()).toBeTruthy()
  const post = await photoPost(request, ben.token, "Gipfel")
  await api(request, ben.token, "POST", `/posts/${post.id}/comments`, { text: "erster!" })
  await openApp(page, ann.token)
  await tab(page, "feed").click()
  const card = page.locator("article", { hasText: "Gipfel" })
  const media = card.locator(".dbltap")
  await expect(media.locator("img[src*='/media/']").last()).toBeVisible()

  // one tap: nothing opens (no big view, no screen, no sheet), nothing liked
  await media.click()
  await page.waitForTimeout(600)
  await expect(page.getByRole("dialog")).toHaveCount(0)
  await expect(page.locator(".route")).toHaveCount(0)
  expect((await api(request, ben.token, "GET", `/posts/${post.id}`)).post.likes).toBe(0)

  // a double tap: liked, the big heart pops up
  await media.dblclick()
  await expect(card.locator(".big-heart")).toBeVisible()
  await expect.poll(async () => (await api(request, ben.token, "GET", `/posts/${post.id}`)).post.likes).toBe(1)
  await expect(page.getByRole("dialog")).toHaveCount(0)

  // the comment icon: the sheet from the bottom, about three quarters of the screen, over the dimmed feed
  await card.locator("button[aria-label=comments]").click()
  const sheet = page.getByRole("dialog", { name: "Kommentare" })
  await expect(sheet).toBeVisible()
  await expect(page.locator(".comment-scrim")).toBeVisible()
  await page.waitForTimeout(400)                                // slid in
  const vp = page.viewportSize()!
  const box = (await sheet.boundingBox())!
  expect(box.height / vp.height).toBeGreaterThan(.66)
  expect(box.height / vp.height).toBeLessThan(.78)
  expect(Math.abs(box.y + box.height - vp.height)).toBeLessThan(2)       // down to the bottom
  expect(box.width).toBeGreaterThan(vp.width - 2)
  // the title in the middle, the comment with its name, "reply" and the heart
  const title = (await sheet.getByText("Kommentare", { exact: true }).boundingBox())!
  expect(Math.abs(title.x + title.width / 2 - vp.width / 2)).toBeLessThan(6)
  const row = sheet.locator(".comment").filter({ hasText: "erster!" })
  await expect(row.locator("b")).toHaveText(ben.name)
  await expect(row.getByText("Antworten", { exact: true })).toBeVisible()
  await expect(row.locator("button[aria-label=like]")).toBeVisible()
  // the input row at the bottom: my picture on the left, the field, send
  const field = sheet.getByPlaceholder("Kommentar hinzufügen…")
  const me = sheet.locator(".comment-me img")
  await expect(me).toHaveAttribute("src", /\/avatars\//)
  await expect.poll(() => me.evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth > 0)).toBe(true)
  const meBox = (await me.boundingBox())!, fieldBox = (await field.boundingBox())!
  expect(meBox.width).toBeGreaterThan(30)
  expect(meBox.x + meBox.width).toBeLessThanOrEqual(fieldBox.x)
  expect(Math.abs((meBox.y + meBox.height / 2) - (fieldBox.y + fieldBox.height / 2))).toBeLessThan(8)
  expect(vp.height - (fieldBox.y + fieldBox.height)).toBeLessThan(60)
  await page.screenshot({ path: test.info().outputPath("sheet.png") })

  // a tap on the dimmed feed closes it; the post stayed where it was
  await page.locator(".comment-scrim").click({ position: { x: vp.width / 2, y: 30 } })
  await expect(sheet).toHaveCount(0)
  await expect(card).toBeInViewport()
  // "view all comments" opens it again; typing makes it the whole height (the keyboard's room), like Instagram
  await card.getByText("1 Kommentar ansehen").click()
  await expect(sheet).toBeVisible()
  await field.fill("stark!")
  await expect.poll(async () => (await sheet.boundingBox())!.height / vp.height).toBeGreaterThan(.95)
  await sheet.locator("button[aria-label=send]").click()
  await expect(sheet.locator(".comment").filter({ hasText: "stark!" })).toBeVisible()
  await expect(field).toHaveValue("")
  expect((await api(request, ben.token, "GET", `/posts/${post.id}`)).post.comment_list.map((c: any) => c.text)).toEqual(["erster!", "stark!"])
  await page.screenshot({ path: test.info().outputPath("sheet-full.png") })
  // Escape (the hardware back's job on a phone) closes it; the card counts the new comment
  await page.keyboard.press("Escape")
  await expect(sheet).toHaveCount(0)
  await expect(card.getByText("Alle 2 Kommentare ansehen")).toBeVisible()
})

test("the sheet: reply, report and delete keep working; a profile from it closes it", async ({ page, request }) => {
  const { ann, ben } = await friends(request)
  const post = await photoPost(request, ann.token, "Strand")
  await api(request, ben.token, "POST", `/posts/${post.id}/comments`, { text: "wer kommt mit?" })
  await openApp(page, ann.token)
  await tab(page, "feed").click()
  await page.locator("article", { hasText: "Strand" }).locator("button[aria-label=comments]").click()
  const sheet = page.getByRole("dialog", { name: "Kommentare" })
  // reply: lands in the thread
  await sheet.locator(".comment").filter({ hasText: "wer kommt mit?" }).getByText("Antworten", { exact: true }).click()
  await expect(sheet.getByText(`Antwort an ${ben.name}`)).toBeVisible()
  await sheet.getByPlaceholder("Kommentar hinzufügen…").pressSequentially("ich!")
  await sheet.locator("button[aria-label=send]").click()
  await expect(sheet.getByText("— Antworten ausblenden")).toBeVisible()
  const list = (await api(request, ann.token, "GET", `/posts/${post.id}`)).post.comment_list
  expect(list[1]).toMatchObject({ parent_id: list[0].id })
  // a long press on someone else's comment: report; on my post: delete it too
  const theirs = sheet.locator(".comment").filter({ hasText: "wer kommt mit?" })
  await theirs.dispatchEvent("pointerdown", { clientX: 100, clientY: 100 })
  await page.waitForTimeout(650)
  await theirs.dispatchEvent("pointerup")
  await expect(theirs.getByRole("button", { name: "Melden" })).toBeVisible()
  await theirs.getByRole("button", { name: "Melden" }).click()
  await expect(page.locator(".sheet")).toBeVisible()            // the report sheet, above the comment sheet
  await page.locator(".sheet-scrim").click({ position: { x: 20, y: 20 } })
  await theirs.dispatchEvent("pointerdown", { clientX: 100, clientY: 100 })
  await page.waitForTimeout(650)
  await theirs.dispatchEvent("pointerup")
  await theirs.locator("button[aria-label=delete]").click()
  await expect(sheet.getByText("wer kommt mit?")).toHaveCount(0)
  expect((await api(request, ann.token, "GET", `/posts/${post.id}`)).post.comment_list).toHaveLength(0)
  await expect(sheet.getByText("Noch keine Kommentare")).toBeVisible()
  // a name in the sheet opens the profile and the sheet is gone
  await api(request, ben.token, "POST", `/posts/${post.id}/comments`, { text: "nochmal" })
  await page.keyboard.press("Escape")
  await page.locator("article", { hasText: "Strand" }).locator("button[aria-label=comments]").click()
  await sheet.locator(".comment b").filter({ hasText: ben.name }).click()
  await expect(sheet).toHaveCount(0)
  await expect(page.locator(".route")).toContainText(ben.name)
})

test("an activity about a comment opens the post with its comment sheet", async ({ page, request }) => {
  const { ann, ben } = await friends(request)
  const post = await photoPost(request, ann.token, "Abendrot")
  await api(request, ben.token, "POST", `/posts/${post.id}/comments`, { text: "wow" })
  await openApp(page, ann.token)
  await tab(page, "feed").click()
  await page.locator("button[aria-label=activity]").click()
  await page.locator(".list-item").filter({ hasText: "wow" }).click()
  await expect(page.locator(".route .topbar")).toContainText("Beitrag")
  const sheet = page.getByRole("dialog", { name: "Kommentare" })
  await expect(sheet.locator(".comment").filter({ hasText: "wow" })).toBeVisible()
  await page.keyboard.press("Escape")
  await expect(sheet).toHaveCount(0)
  await expect(page.locator(".route article")).toContainText("Abendrot")      // the post itself, the same card as in the feed
})
