// The app root (android/.../ui/App.kt): login / main screen, tabs, opened screens, overlays.
import { useEffect, useRef, useState } from "preact/hooks"
import { keepsTabs, layoutNow, nav, stack, swipeHolds, tab, tabsNow, type Route } from "./nav"
import { foreground, hyperLore, hyperspace, limitNews, milestone, nineLore, online, pending, refresh, screen, state, updateRequired, whatsNew } from "./store"
import { startE2E } from "./e2e"
import { installed, isIos, notifyPermission, postponeNotifyHint, requestNotifications } from "./push"
import { lang as currentLang, S } from "./strings"
import { Avatar, PixelIcon, PxButton, Sheet, ToastHost } from "./ui/components"
import { ConfirmEmailScreen, LoginScreen, OfflineScreen, UsernameScreen } from "./screens/Login"
import { RouteScreen } from "./screens/registry"
import { LeafScreen, TabGroupPage } from "./screens/TabGroup"
import { tabBadge, TabIcon } from "./screens/tabinfo"
import { isGroup, pageGroupId } from "./tablayout"
import { HyperLoreOverlay, HyperspaceOverlay, LimitChangeOverlay, MilestoneOverlay, UpdateScreen, WhatsNewOverlay } from "./screens/Overlays"
import { NineIcon, NineOverlay } from "./screens/Nine"
import { OverlayHost } from "./ui/overlay"
import { MediaHost } from "./screens/media"
import { CommentHost } from "./screens/Comments"
import { StoryHost } from "./screens/Stories"
import { OnTop } from "./ui/video"
import { CallHost } from "./screens/Call"
import { connectCalls, disconnectCalls, openCall } from "./calls"

export function App() {
  const sc = screen.value
  return <>
    {sc === "loading" && <div class="fill" />}
    {sc === "offline" && <OfflineScreen />}
    {sc === "login" && <LoginScreen />}
    {/* the e-mail address first (required: server/mail.py), then the username, then the app */}
    {sc === "main" && (state.value?.user.email_confirm?.required ? <ConfirmEmailScreen />
      : state.value?.user.needs_username ? <UsernameScreen /> : <MainScreen />)}
    <ToastHost bottom={sc === "main" ? "calc(var(--safe-bottom) + var(--tabbar) + 16px)" : "calc(var(--safe-bottom) + 32px)"} />
    {milestone.value && !hyperspace.value && <MilestoneOverlay onClose={() => { milestone.value = false }} />}
    {hyperspace.value && <HyperspaceOverlay onClose={() => { hyperspace.value = false; milestone.value = false }} />}
    {hyperLore.value && <HyperLoreOverlay bkey={hyperLore.value} onClose={() => { hyperLore.value = null }} />}
    {nineLore.value && <NineOverlay nkey={nineLore.value} onClose={() => { nineLore.value = null }} />}
    {sc === "main" && whatsNew.value && <WhatsNewOverlay releases={whatsNew.value} onClose={() => { whatsNew.value = null }} />}
    {/* both want the screen: what's new first, then the limit's change */}
    {sc === "main" && !whatsNew.value && limitNews.value && <LimitChangeOverlay news={limitNews.value} onClose={() => { limitNews.value = null }} />}
    {sc === "main" && <NotifyAsk />}
    {sc === "main" && <CommentHost />}
    <OverlayHost />
    <StoryHost />
    <MediaHost />
    {sc === "main" && <CallHost />}
    {updateRequired.value && <UpdateScreen />}
  </>
}

/** First start of the PWA: ask once for notifications (permission not decided yet). On iOS only the
 *  installed app can get them, and the browser's own question needs a tap - hence this sheet. */
function NotifyAsk() {
  const [open, setOpen] = useState(() => {
    try {
      return notifyPermission() === "default" && "serviceWorker" in navigator && (installed() || !isIos())
        && localStorage.getItem("notify_asked") == null
    } catch { return false }
  })
  if (!open || !state.value) return null
  const done = () => { try { localStorage.setItem("notify_asked", "1") } catch { /* private mode */ } setOpen(false) }
  const s = S.value
  return <Sheet onClose={done} label={s.notifyAskTitle}>
    <div class="row" style={{ gap: 12 }}><PixelIcon name="ui_bell" size={32} /><div class="t-title" style={{ fontSize: 20 }}>{s.notifyAskTitle}</div></div>
    <span class="t-small">{s.notifyAskSub}</span>
    <PxButton text={s.allowNotifications} onClick={async () => { done(); await requestNotifications(currentLang.value) }} />
    <PxButton text={s.notNow} kind="ghost" onClick={() => { done(); postponeNotifyHint() }} />
  </Sheet>
}

function MainScreen() {
  const st = state.value
  const pager = useRef<HTMLDivElement>(null)
  const current = tab.value
  const routes = stack.value
  const tabs = tabsNow()
  const layout = layoutNow()
  const groupOf = (page: string) => layout.find((i) => isGroup(i) && i.id === pageGroupId(page))
  // the start, the election ended, a tab hidden / an extension switched off: whoever was on it lands on the profile
  // (wherever it's placed)
  useEffect(() => { if (!tabs.includes(tab.value)) nav.showTab("profile") }, [tabs.join()])
  // opened from a notification (?open=chat:12, post:3, post:3:comments, challenge:5, notifications)
  useEffect(() => {
    const open = new URLSearchParams(location.search).get("open")
    if (!open) return
    history.replaceState(null, "", "/app/")
    const [kind, id, part] = open.split(":")
    const n = Number(id)
    if (kind === "chat" && n) { nav.showTab("chats"); nav.push({ r: "chat", id: n }) }
    else if (kind === "post" && n) nav.push({ r: "post", id: n, comments: part === "comments" })
    else if (kind === "challenge" && n) nav.push({ r: "challenge", id: n })
    else if (kind === "notifications") { nav.showTab("feed"); nav.push({ r: "notifications" }) }
    // the ringing notification: still ringing -> the call screen, over -> its chat
    else if (kind === "call" && n) void openCall(n).then((c) => {
      if (c && c.status === "ended") { nav.showTab("chats"); nav.push({ r: "chat", id: c.conversation_id }) }
    })
  }, [])
  // encrypted chats: my key on this device (made on the first device, else unlocked with the recovery key)
  const myId = st?.user.id
  useEffect(() => { if (myId != null && online.value) void startE2E(myId) }, [myId, online.value])
  // calls: the socket that brings the ringing (server/calls.py), open while logged in
  useEffect(() => {
    if (myId == null) return
    connectCalls()
    return () => disconnectCalls()
  }, [myId])
  // keep unread badges fresh while the app is open
  useEffect(() => {
    const h = setInterval(() => { if (foreground.value) void refresh() }, 20_000)
    return () => clearInterval(h)
  }, [])
  // the tabs sit side by side: swipe sideways or tap the bar
  // a tap on the bar scrolls there smoothly: the tabs passed on the way don't count
  const target = useRef<number | null>(null)
  const placed = useRef(false)
  // a hold on the swipe (swipeHolds) waits while the pager glides: WebKit glides only with a scrollable overflow and
  // stops a glide whose overflow changes
  const [gliding, setGliding] = useState(false)
  useEffect(() => {
    const el = pager.current
    if (!el) return
    const i = tabs.indexOf(current)
    if (i >= 0 && Math.round(el.scrollLeft / el.clientWidth) !== i) {
      target.current = i
      if (placed.current) {
        setGliding(true)
        el.style.overflowX = "auto"                  // = the next render's (a held page is left: free before gliding)
      }
      // the start (the profile is the main page): there at once; later taps glide there
      el.scrollTo({ left: i * el.clientWidth, behavior: placed.current ? "smooth" : "instant" })
    }
    placed.current = true
  }, [current, tabs.join()])
  const onScroll = () => {
    const el = pager.current
    if (!el) return
    if (target.current != null) {
      if (Math.abs(el.scrollLeft - target.current * el.clientWidth) < 2) {
        target.current = null
        setGliding(false)
      }
      return
    }
    // swiping: the highlight moves as soon as the next tab is more than half in view
    const i = Math.round(el.scrollLeft / el.clientWidth)
    if (tabs[i] && tabs[i] !== tab.value) tab.value = tabs[i]
  }
  if (!st) return null
  const top = routes[routes.length - 1]
  return <div class="fill">
    {/* an extension's page that edits something holds the swipe (swipeHolds, report #72): no sideways scrolling by
        hand then - taps on the bar still glide away (the glide frees the overflow first) */}
    <div ref={pager} class="fill main-pager" onScroll={onScroll} onTouchStart={() => { target.current = null; setGliding(false) }} style={{
      display: "flex", overflowX: swipeHolds.value.size && !gliding ? "hidden" : "auto", overflowY: "hidden",
      scrollSnapType: "x mandatory", scrollbarWidth: "none",
    }}>
      {tabs.map((t) => <section key={t} style={{ position: "relative", flex: "0 0 100%", height: "100%", scrollSnapAlign: "start", scrollSnapStop: "always" }}>
        {/* a tab covered by an opened screen (or not the current one) doesn't play videos */}
        <OnTop.Provider value={routes.length === 0 && current === t}>
          {(() => {
            const g = groupOf(t)
            return g && isGroup(g) ? <TabGroupPage group={g} st={st} active={current === t} />
              : <LeafScreen k={t} st={st} visible={routes.length === 0 && current === t} />
          })()}
        </OnTop.Provider>
      </section>)}
    </div>
    {(!online.value || pending.value > 0) && <div class="row" style={{
      position: "absolute", left: "50%", transform: "translateX(-50%)", bottom: "calc(var(--safe-bottom) + var(--tabbar) + 10px)", zIndex: 25,
      borderRadius: 999, background: "rgba(43,24,48,0.94)", padding: "7px 14px", gap: 8, whiteSpace: "nowrap",
    }}>
      <PixelIcon name="storm" size={16} />
      <span class="t-small" style={{ color: "var(--text)" }}>{pending.value > 0 ? S.value.offlinePending(pending.value) : S.value.offlineNow}</span>
    </div>}
    <nav class="tabbar"><div>
      {tabs.map((t) => {
        const sel = t === current && !routes.some((r) => !keepsTabs(r))
        const g = groupOf(t)
        // a group: its own icon, a dot when one of its tabs has something new
        const badge = g && isGroup(g) ? g.tabs.reduce((n, k) => n + tabBadge(k, st), 0) : tabBadge(t, st)
        return <button key={t} aria-label={t} onClick={() => nav.selectTab(t)}>
          {t === "profile"
            ? <div style={{ opacity: t === current ? 1 : .55 }}><Avatar name={st.user.display_name} url={st.user.avatar} size={24} /></div>
            : t === "election"
              // the election's tab: the Larper himself, animated, while the vote is on
              ? <NineIcon nkey="larper" size={28} style={{ margin: "-2px" }} />
              : <div style={{ position: "relative" }}>
              {g && isGroup(g) ? <PixelIcon name={g.icon} size={24} alpha={t === current ? 1 : .4} />
                : <TabIcon k={t} st={st} size={24} alpha={t === current ? 1 : .4} />}
              {badge > 0 && <i style={{ position: "absolute", top: -2, right: -4, width: 8, height: 8, background: "var(--orange)" }} />}
            </div>}
          <i class="dot" style={{ background: sel ? "var(--text)" : "transparent" }} />
        </button>
      })}
    </div></nav>
    {top && <RouteLayer key={routes.length + ":" + JSON.stringify(top)} route={top} />}
  </div>
}

/** An opened screen; swiping from the left edge goes back (iOS has no back button). */
function RouteLayer({ route }: { route: Route }) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    let x0 = -1, y0 = 0, dx = 0
    const down = (e: TouchEvent) => { const t = e.touches[0]; if (t.clientX < 24) { x0 = t.clientX; y0 = t.clientY; dx = 0 } }
    const move = (e: TouchEvent) => {
      if (x0 < 0) return
      const t = e.touches[0]
      dx = t.clientX - x0
      if (Math.abs(t.clientY - y0) > Math.abs(dx) && dx < 30) { x0 = -1; el.style.transform = ""; return }
      if (dx > 0) el.style.transform = `translateX(${dx}px)`
    }
    const up = () => {
      if (x0 < 0) return
      x0 = -1
      if (dx > el.clientWidth * .3) nav.pop()
      el.style.transform = ""               // still here: the screen asked first (unsaved work) or the swipe was short
    }
    el.addEventListener("touchstart", down, { passive: true })
    el.addEventListener("touchmove", move, { passive: true })
    el.addEventListener("touchend", up)
    return () => { el.removeEventListener("touchstart", down); el.removeEventListener("touchmove", move); el.removeEventListener("touchend", up) }
  }, [])
  return <div ref={ref} class={"route" + (keepsTabs(route) ? " keep-tabs" : "")}><RouteScreen route={route} /></div>
}
