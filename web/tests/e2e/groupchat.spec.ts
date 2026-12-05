// A group chat's top bar: only the calls up there; the group's name opens its overview, where it's muted.
import { expect, test } from "@playwright/test"
import { api, newUser, openApp, tab } from "./helpers"

test("group chat: no mute / group buttons in the top bar, the name opens the overview, mute lives there", async ({ page, request }) => {
  const ann = await newUser(request, "ann")
  const ben = await newUser(request, "ben")
  await api(request, ann.token, "POST", `/users/${ben.name}/follow`)
  await api(request, ben.token, "POST", `/users/${ann.name}/follow`)
  const name = `Frühaufsteher mit langem Namen ${Date.now() % 100000}`
  const conv = (await api(request, ann.token, "POST", "/conversations/group", { name, usernames: [ben.name] })).conversation
  await openApp(page, ann.token)
  await tab(page, "chats").click()
  await page.locator(".list-item", { hasText: name }).first().click()

  // the bar: back, video call, voice call - no bell, no group button
  const title = page.locator(".topbar .topbar-title")
  await expect(title).toHaveText(name)
  const bar = page.locator(".topbar", { has: page.locator(".topbar-title") })
  await expect(bar.getByRole("button", { name: "Videoanruf", exact: true })).toBeVisible()
  await expect(bar.getByRole("button", { name: "Sprachanruf", exact: true })).toBeVisible()
  await expect(bar.locator("button[aria-label=mute]")).toHaveCount(0)
  await expect(bar.locator("button[aria-label=group]")).toHaveCount(0)
  await expect(bar.locator(".icon-btn")).toHaveCount(3)
  // the whole title area is the button: the bar's full height, up to the call buttons; a long name ends in "…"
  const barBox = (await bar.boundingBox())!
  const titleBox = (await title.boundingBox())!
  const callBox = (await bar.getByRole("button", { name: "Videoanruf", exact: true }).boundingBox())!
  expect(titleBox.height).toBeCloseTo(barBox.height, 0)
  expect(titleBox.y).toBeCloseTo(barBox.y, 0)
  expect(titleBox.width).toBeGreaterThan(150)
  expect(titleBox.x + titleBox.width).toBeLessThanOrEqual(callBox.x + 1)
  expect(await title.evaluate((e) => e.scrollWidth > e.clientWidth)).toBe(true)
  await page.screenshot({ path: test.info().outputPath("group-chat-bar.png") })

  // a tap on the name: the overview, with the mute switch for members
  await title.click()
  const mute = page.getByRole("switch", { name: "Stummschalten" })
  await expect(mute).toBeVisible()
  await expect(mute).toHaveAttribute("aria-checked", "false")
  await page.screenshot({ path: test.info().outputPath("group-overview-mute.png") })
  await mute.click()
  await expect(mute).toHaveAttribute("aria-checked", "true")
  await expect.poll(async () => (await api(request, ann.token, "GET", `/conversations/${conv.id}`)).conversation.muted).toBe(true)
  await mute.click()
  await expect(mute).toHaveAttribute("aria-checked", "false")
  await expect.poll(async () => (await api(request, ann.token, "GET", `/conversations/${conv.id}`)).conversation.muted).toBe(false)
})

test("direct chat: the bar keeps its bell and the chat info, its name is no button", async ({ page, request }) => {
  const ann = await newUser(request, "ann")
  const ben = await newUser(request, "ben")
  await api(request, ann.token, "POST", `/users/${ben.name}/follow`)
  await api(request, ben.token, "POST", `/users/${ann.name}/follow`)
  const conv = (await api(request, ann.token, "POST", "/conversations/direct", { username: ben.name })).conversation
  await api(request, ann.token, "POST", `/conversations/${conv.id}/messages`, { text: "Hallo" })
  await openApp(page, ann.token)
  await tab(page, "chats").click()
  await page.locator(".list-item", { hasText: "Hallo" }).first().click()
  const bar = page.locator(".topbar", { has: page.locator("button[aria-label='chat info']") })
  await expect(bar.locator("button[aria-label=mute]")).toBeVisible()
  await expect(page.locator(".topbar .topbar-title")).toHaveCount(0)
})
