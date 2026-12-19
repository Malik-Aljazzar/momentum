// Extensions (server/extensions.py; = android .../ui/Extensions.kt): the settings page to download, switch on / off and
// remove them, and the tab an extension adds - its page in a sandboxed iframe, answered by the bridge (extensions.ts).
import { useEffect, useRef, useState } from "preact/hooks"
import { answer, appDeps, forgetPage, pageOf, parseRequest, storePage, textOf, withOrigin } from "../extensions"
import type { CatalogExtension, InstalledExtension } from "../model"
import { holdSwipe, layoutNow, nav } from "../nav"
import { meta, online, refresh, req, state } from "../store"
import { extKey, locate } from "../tablayout"
import { lang, S } from "../strings"
import { EmptyHint, LoadMore, OfflineState, PixelIcon, PxButton, PxCard, Sheet, SlidingText, Switch } from "../ui/components"
import { IconPickSheet } from "./Editors"
import { ConfirmButton } from "./Settings"

/** Settings -> Extensions: the catalog - or, while extensions are off for players (meta `extensions`, since 2026-11-29),
 *  only "coming soon" (the catalog and the extension tabs stay here for when they're back). */
export function ExtensionsPage() {
  return meta.value?.extensions ? <ExtensionsCatalog /> : <ExtensionsSoon />
}

/** = ExtensionsSoon in android .../ui/Extensions.kt */
function ExtensionsSoon() {
  const s = S.value
  return <div class="fill scroll" style={{ padding: "4px 16px calc(var(--safe-bottom) + 32px)" }}>
    <PxCard class="extensions-soon"><div class="row" style={{ gap: 16 }}>
      <PixelIcon name="sparkles" size={40} />
      <div class="col grow">
        <span class="t-title" style={{ fontSize: 20, lineHeight: "24px", color: "var(--yellow)" }}>{s.extensionsSoonTitle}</span>
        <span class="t-body">{s.extensionsSoon}</span>
      </div>
    </div></PxCard>
  </div>
}

/** The catalog: a card per extension like a rule card, its cover behind it (= ExtensionsCatalog in ui/Extensions.kt).
 *  The card shows download / on-off at once; a tap on it opens its details (what it does, may do, its tabs, remove). */
function ExtensionsCatalog() {
  const s = S.value
  const [list, setList] = useState<CatalogExtension[] | null>(null)
  const [more, setMore] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [details, setDetails] = useState<string | null>(null)
  const load = async (offset = 0) => {
    const r = await req<{ extensions: CatalogExtension[] }>("GET", `/extensions?offset=${offset}&limit=50`)
    if (!r) return
    setList((old) => (offset ? [...(old ?? []), ...r.extensions] : r.extensions))
    setMore(r.extensions.length >= 50)
  }
  useEffect(() => { void load() }, [])
  const update = (e: CatalogExtension) => setList((l) => l?.map((x) => (x.id === e.id ? e : x)) ?? null)
  const act = async (id: string, f: () => Promise<void>) => {
    if (busy) return
    setBusy(id)
    try { await f() } finally { setBusy(null) }
  }
  const install = (e: CatalogExtension) => act(e.id, async () => {
    const r = await req<{ extension: CatalogExtension; page: string }>("POST", `/extensions/${e.id}/install`)
    if (!r) return
    await storePage(e.id, r.extension.version, r.page)          // downloaded: it opens offline too
    update(r.extension)
    await refresh()                                             // its tabs come with the state (to be placed)
  })
  const toggle = (e: CatalogExtension, on: boolean) => act(e.id, async () => {
    const r = await req<{ extension: CatalogExtension }>("PUT", `/extensions/${e.id}`, { enabled: on })
    if (r) { update(r.extension); await refresh() }
  })
  const remove = (e: CatalogExtension) => act(e.id, async () => {
    if (!(await req("DELETE", `/extensions/${e.id}`))) return
    await forgetPage(e.id)
    update({ ...e, installed: false, enabled: false })
    await refresh()
  })
  const shown = list?.find((e) => e.id === details)
  return <div class="fill scroll" style={{ padding: "4px 16px calc(var(--safe-bottom) + 32px)" }}>
    <div class="col" style={{ gap: 12 }}>
      <span class="t-small" style={{ marginBottom: 2 }}>{s.extensionsIntro}</span>
      {!list ? (!online.value && <OfflineState />) : list.length === 0 ? <EmptyHint title={s.extensionsNone} icon="sparkles" />
        : list.map((e) => <ExtensionCard key={e.id} e={e} busy={busy === e.id} onOpen={() => setDetails(e.id)}
          onInstall={() => void install(e)} onToggle={(on) => void toggle(e, on)} />)}
      {list && <LoadMore hasMore={more} load={() => load(list.length)} />}
      <span class="t-small" style={{ textAlign: "center", padding: "6px 0" }}>{s.extensionsCommunity}</span>
    </div>
    {shown && <Sheet label="extension" onClose={() => setDetails(null)}>
      <ExtensionDetails e={shown} busy={busy === shown.id} onInstall={() => void install(shown)}
        onToggle={(on) => void toggle(shown, on)} onRemove={() => void remove(shown)} />
    </Sheet>}
  </div>
}

/** "From Momentum · 2 tabs · 12 KB" */
function extensionLine(e: CatalogExtension) {
  const s = S.value
  return (e.official ? s.extensionOfficial : s.extensionBy(e.author)) + (e.tabs?.length ? " · " + s.extensionTabsCount(e.tabs.length) : "")
    + ` · ${Math.max(1, Math.round(e.size / 1024))} KB`
}

/** An extension's cover as a scene: its picture scaled up without smoothing (cropped to fit, the right part kept) and
 *  a dark veil from below and the left so the text on it stays readable (= ExtensionCover in ui/Extensions.kt). */
function ExtensionCover({ e }: { e: CatalogExtension }) {
  return <>
    {e.cover ? <img class="extension-cover" src={e.cover} alt="" draggable={false} style={{
        position: "absolute", inset: 0, width: "100%", height: "100%", objectFit: "cover", objectPosition: "right center", imageRendering: "pixelated",
      }} />
      : <div class="fill" style={{ background: "linear-gradient(135deg, #2e2b55, #1a1c2c)" }} />}
    <div class="fill" style={{
      background: "linear-gradient(to top, rgba(8,8,16,0.92), rgba(8,8,16,0.5) 55%, rgba(8,8,16,0.08)), linear-gradient(to right, rgba(8,8,16,0.55), rgba(8,8,16,0) 65%)",
    }} />
  </>
}

/** One extension in the catalog: like a rule card (icon, name, line) with its cover behind it; on the right its
 *  download button or its switch. A tap on the rest opens its details. */
function ExtensionCard({ e, busy, onOpen, onInstall, onToggle }: {
  e: CatalogExtension; busy: boolean; onOpen: () => void; onInstall: () => void; onToggle: (on: boolean) => void
}) {
  const s = S.value
  const l = lang.value
  return <div class="extension-card" data-ext={e.id} onClick={onOpen} style={{
    position: "relative", borderRadius: 22, overflow: "hidden", height: 128, cursor: "pointer", background: "#1a1c2c", flex: "none",
  }}>
    <ExtensionCover e={e} />
    <div class="row" style={{ position: "absolute", left: 0, right: 0, bottom: 0, padding: "14px 14px 14px 14px", gap: 14 }}>
      <div class="center" style={{ width: 52, height: 52, borderRadius: 16, background: "rgba(8,8,16,0.55)", flex: "none" }}>
        <PixelIcon name={e.icon} size={32} />
      </div>
      <div class="col grow" style={{ minWidth: 0 }}>
        <SlidingText text={textOf(e.name, l)} class="t-strong" style={{ fontSize: 17, lineHeight: "20px" }} />
        <span class="t-small ellipsis" style={{ fontSize: 12, color: e.official ? "var(--yellow)" : undefined }}>{extensionLine(e)}</span>
      </div>
      {!e.installed
        ? <button class="ext-get" aria-label={s.extensionDownload} onClick={(ev) => { ev.stopPropagation(); if (!busy) onInstall() }} style={{
          flex: "none", borderRadius: 14, padding: "9px 13px", background: "var(--yellow)", color: "#1a1c2c", boxShadow: "0 3px 0 #b8863e",
          font: "700 12px Silkscreen", letterSpacing: ".04em", textTransform: "uppercase",
        }}>{busy ? "…" : s.extensionGet}</button>
        : <Switch on={e.enabled} onChange={(v) => { if (!busy) onToggle(v) }} label={s.extensionActive} />}
    </div>
    {e.installed && <span class="t-label ext-state" style={{
      position: "absolute", top: 12, left: 14, padding: "3px 7px", borderRadius: 7, fontSize: 10,
      background: e.enabled ? "rgba(167,240,112,0.18)" : "rgba(8,8,16,0.55)", color: e.enabled ? "var(--lime)" : "var(--muted)",
    }}>{e.enabled ? s.extensionOn : s.extensionOff}</span>}
  </div>
}

/** An extension's details (a sheet): its cover, what it does and may do, its tabs, download / on-off / remove. */
function ExtensionDetails({ e, busy, onInstall, onToggle, onRemove }: {
  e: CatalogExtension; busy: boolean; onInstall: () => void; onToggle: (on: boolean) => void; onRemove: () => void
}) {
  const s = S.value
  const l = lang.value
  return <div class="col extension-details" data-ext={e.id} style={{ gap: 14 }}>
    <div style={{ position: "relative", height: 150, borderRadius: 22, overflow: "hidden", background: "#1a1c2c", flex: "none" }}>
      <ExtensionCover e={e} />
      <div class="row" style={{ position: "absolute", left: 0, right: 0, bottom: 0, padding: 16, gap: 14 }}>
        <div class="center" style={{ width: 52, height: 52, borderRadius: 16, background: "rgba(8,8,16,0.55)", flex: "none" }}>
          <PixelIcon name={e.icon} size={32} />
        </div>
        <div class="col grow" style={{ minWidth: 0 }}>
          <span class="t-title" style={{ fontSize: 22, lineHeight: "26px" }}>{textOf(e.name, l)}</span>
          <span class="t-small" style={{ fontSize: 12, color: e.official ? "var(--yellow)" : undefined }}>{extensionLine(e)}</span>
        </div>
      </div>
    </div>
    <span class="t-body" style={{ color: "var(--muted)" }}>{textOf(e.description, l)}</span>
    {e.permissions?.includes("rules") && <div class="row ext-permission" style={{ gap: 8 }}>
      <PixelIcon name="ui_lock" size={14} />
      <span class="t-small" style={{ color: "var(--yellow)" }}>{s.extensionPermRules}</span>
    </div>}
    {(e.tabs?.length ?? 0) > 0 && <div class="col" style={{ gap: 8 }}>
      <span class="t-label">{s.extensionTabsTitle}</span>
      <div class="row" style={{ gap: 8, flexWrap: "wrap" }}>
        {e.tabs!.map((t) => <span key={t.key} class="row" style={{ gap: 6, padding: "6px 10px", borderRadius: 12, background: "var(--faint)" }}>
          <PixelIcon name={t.icon} size={16} />
          <span class="t-small" style={{ color: "var(--text)" }}>{textOf(t.name, l)}</span>
        </span>)}
      </div>
    </div>}
    {!e.installed
      ? <PxButton text={busy ? "…" : s.extensionDownload} onClick={() => { if (!busy) onInstall() }} />
      : <>
        <div class="row" style={{ cursor: "pointer" }} onClick={() => { if (!busy) onToggle(!e.enabled) }}>
          <span class="t-body grow">{s.extensionActive}</span>
          <Switch on={e.enabled} onChange={(v) => { if (!busy) onToggle(v) }} label={s.extensionActive} />
        </div>
        {/* switched on, but a tab of it isn't placed yet: where to place it */}
        {e.enabled && (e.tabs ?? []).some((t) => !locate(layoutNow(), extKey(e.id, t.key))) && <div class="col tabs-waiting" style={{ gap: 10 }}>
          <span class="t-small">{s.extensionTabsWaiting}</span>
          <PxButton text={s.extensionArrangeTabs} kind="ghost" onClick={() => nav.push({ r: "settings", page: "tabs" })} />
        </div>}
        <ConfirmButton label={s.extensionRemove} confirm={s.extensionRemoveConfirm} onConfirm={onRemove} />
      </>}
  </div>
}

/** The tab an extension adds: its page in an iframe that may only run scripts (an opaque origin: no token, no app
 *  storage, no network by its CSP). [visible]: on screen now - the page hears "show" / "hide". */
/** An extension's tab "ext:<id>:<tabKey>": its page, told which tab it is (the bridge's context `tab`). */
export function ExtensionTab({ id, tabKey, visible }: { id: string; tabKey: string; visible: boolean }) {
  const s = S.value
  const ext = state.value?.extensions?.find((e) => e.id === id)
  const [html, setHtml] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)
  const frame = useRef<HTMLIFrameElement>(null)
  const current = useRef<InstalledExtension | undefined>(ext)
  current.current = ext
  // the page asked for an icon (bridge pickIcon): the sheet is open until a pick or closing it (= null)
  const [picking, setPicking] = useState<{ current: string | null } | null>(null)
  const pending = useRef<((icon: string | null) => void) | null>(null)
  const finish = (icon: string | null) => {
    pending.current?.(icon)
    pending.current = null
    setPicking(null)
  }
  const pickIcon = (cur: string | null) => new Promise<string | null>((done) => {
    pending.current?.(null)                       // a second ask: the first one picked nothing
    pending.current = done
    setPicking({ current: cur })
  })
  useEffect(() => () => pending.current?.(null), [])
  // the page edits something (bridge lockSwipe, report #72): no swiping to the next tab - only while it's on screen
  const [holds, setHolds] = useState(false)
  useEffect(() => {
    const who = `ext:${id}:${tabKey}`
    holdSwipe(who, holds && visible)
    return () => holdSwipe(who, false)
  }, [holds, visible, id, tabKey])
  useEffect(() => {
    if (!ext) return
    let alive = true
    setFailed(false)
    setHolds(false)                              // a new page holds nothing yet
    void pageOf(ext).then((page) => {
      if (!alive) return
      if (page) setHtml(withOrigin(page, location.origin)); else setFailed(true)
    })
    return () => { alive = false }
  }, [id, ext?.version])
  // the bridge: only messages from this frame, answered to it alone
  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      const win = frame.current?.contentWindow
      const ex = current.current
      if (!win || e.source !== win || !ex) return
      const r = parseRequest(e.data)
      if (!r) return
      void answer(ex.id, r, appDeps(ex, tabKey, pickIcon, setHolds)).then((a) => frame.current?.contentWindow?.postMessage(JSON.stringify(a), "*"))
    }
    addEventListener("message", onMessage)
    return () => removeEventListener("message", onMessage)
  }, [])
  useEffect(() => {
    frame.current?.contentWindow?.postMessage(JSON.stringify({ momentum: 1, event: visible ? "show" : "hide" }), "*")
  }, [visible])
  if (!ext) return null
  return <div class="fill col" data-ext-tab={`${id}:${tabKey}`} style={{ paddingTop: "var(--safe-top)", paddingBottom: "calc(var(--tabbar) + var(--safe-bottom))" }}>
    {html ? <iframe ref={frame} class="extension-frame" title={textOf(ext.name, lang.value)} sandbox="allow-scripts" srcDoc={html}
      style={{ flex: 1, width: "100%", border: 0, background: "var(--bg)", display: "block" }} />
      : failed && <EmptyHint title={textOf(ext.name, lang.value)} sub={s.extensionLoadFailed} icon={ext.icon} />}
    {picking && <IconPickSheet current={picking.current} onPick={finish} onClose={() => finish(null)} />}
  </div>
}
