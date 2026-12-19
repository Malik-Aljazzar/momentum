// Extensions (server/extensions.py; = android .../ui/Extensions.kt): the settings page with the catalog (a grid of tiles),
// an extension's screen to download, switch on / off, set up (its settings screen) and remove it, and the tab an
// extension adds - its page in a sandboxed iframe, answered by the bridge (extensions.ts).
import { signal } from "@preact/signals"
import { useEffect, useRef, useState } from "preact/hooks"
import { answer, appDeps, forgetPage, pageOf, parseRequest, storePage, textOf, withOrigin } from "../extensions"
import type { CatalogExtension, InstalledExtension } from "../model"
import { holdSwipe, layoutNow, nav } from "../nav"
import { meta, online, refresh, req, state } from "../store"
import { extKey, locate } from "../tablayout"
import { lang, S } from "../strings"
import { EmptyHint, LoadMore, OfflineState, PixelIcon, PxButton, PxCard, Switch, TopBar } from "../ui/components"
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

/** The catalog, shared by the grid and an extension's screen (route "extension"): null = not loaded yet. */
const catalog = signal<CatalogExtension[] | null>(null)
const catalogMore = signal(false)
const catalogBusy = signal<string | null>(null)

async function loadCatalog(offset = 0) {
  const r = await req<{ extensions: CatalogExtension[] }>("GET", `/extensions?offset=${offset}&limit=50`)
  if (!r) return
  catalog.value = offset ? [...(catalog.value ?? []), ...r.extensions] : r.extensions
  catalogMore.value = r.extensions.length >= 50
}
const updateEntry = (e: CatalogExtension) => { catalog.value = catalog.value?.map((x) => (x.id === e.id ? e : x)) ?? null }
async function act(id: string, f: () => Promise<void>) {
  if (catalogBusy.value) return
  catalogBusy.value = id
  try { await f() } finally { catalogBusy.value = null }
}
const install = (e: CatalogExtension) => act(e.id, async () => {
  const r = await req<{ extension: CatalogExtension; page: string }>("POST", `/extensions/${e.id}/install`)
  if (!r) return
  await storePage(e.id, r.extension.version, r.page)          // downloaded: it opens offline too
  updateEntry(r.extension)
  await refresh()                                             // its tabs come with the state (to be placed)
})
const toggle = (e: CatalogExtension, on: boolean) => act(e.id, async () => {
  const r = await req<{ extension: CatalogExtension }>("PUT", `/extensions/${e.id}`, { enabled: on })
  if (r) { updateEntry(r.extension); await refresh() }
})
const remove = (e: CatalogExtension) => act(e.id, async () => {
  if (!(await req("DELETE", `/extensions/${e.id}`))) return
  await forgetPage(e.id)
  updateEntry({ ...e, installed: false, enabled: false })
  await refresh()
})

/** The catalog: a grid of tiles, two per row like apps on a phone, each on its own pixel scene (= ExtensionsCatalog in
 *  ui/Extensions.kt). A tap opens the extension's screen: what it does and may do, download / on-off / remove, its settings. */
function ExtensionsCatalog() {
  const s = S.value
  const list = catalog.value
  useEffect(() => { void loadCatalog() }, [])
  return <div class="fill scroll" style={{ padding: "4px 16px calc(var(--safe-bottom) + 32px)" }}>
    <div class="col" style={{ gap: 12 }}>
      <span class="t-small" style={{ marginBottom: 2 }}>{s.extensionsIntro}</span>
      {!list ? (!online.value && <OfflineState />) : list.length === 0 ? <EmptyHint title={s.extensionsNone} icon="sparkles" />
        : <div class="ext-grid">{list.map((e) => <ExtensionTile key={e.id} e={e} onOpen={() => nav.push({ r: "extension", id: e.id })} />)}</div>}
      {list && <LoadMore hasMore={catalogMore.value} load={() => loadCatalog(list.length)} />}
      <span class="t-small" style={{ textAlign: "center", padding: "6px 0" }}>{s.extensionsCommunity}</span>
    </div>
  </div>
}

/** "From Momentum · 2 tabs · 12 KB" */
function extensionLine(e: CatalogExtension) {
  const s = S.value
  return (e.official ? s.extensionOfficial : s.extensionBy(e.author)) + (e.tabs?.length ? " · " + s.extensionTabsCount(e.tabs.length) : "")
    + ` · ${sizeOf(e)}`
}
const sizeOf = (e: CatalogExtension) => `${Math.max(1, Math.round(e.size / 1024))} KB`

/** An extension's picture as a scene, scaled up without smoothing: the square tile (else the cover, its right part kept)
 *  or the wide cover; a dark veil keeps the text on it readable (= ExtensionCover in ui/Extensions.kt). */
function ExtensionCover({ e, tile = false }: { e: CatalogExtension; tile?: boolean }) {
  const src = tile ? e.tile ?? e.cover : e.cover
  return <>
    {src ? <img class="extension-cover" src={src} alt="" draggable={false} style={{
        position: "absolute", inset: 0, width: "100%", height: "100%", objectFit: "cover",
        objectPosition: tile && e.tile ? "center" : "right center", imageRendering: "pixelated",
      }} />
      : <div class="fill" style={{ background: "linear-gradient(135deg, #2e2b55, #1a1c2c)" }} />}
    <div class="fill" style={{
      background: tile
        ? "linear-gradient(to bottom, rgba(8,8,16,0.6), rgba(8,8,16,0) 48%), linear-gradient(to top, rgba(8,8,16,0.9), rgba(8,8,16,0.55) 28%, rgba(8,8,16,0) 50%)"
        : "linear-gradient(to top, rgba(8,8,16,0.92), rgba(8,8,16,0.5) 55%, rgba(8,8,16,0.08)), linear-gradient(to right, rgba(8,8,16,0.55), rgba(8,8,16,0) 65%)",
    }} />
  </>
}

/** One tile of the grid (like the pixel weather widgets of the first design): the name big at the top left, its icon
 *  and state under it, at the bottom three small columns - tabs, size, version. */
function ExtensionTile({ e, onOpen }: { e: CatalogExtension; onOpen: () => void }) {
  const s = S.value
  const l = lang.value
  const state = !e.installed ? s.extensionNew : e.enabled ? s.extensionOn : s.extensionOff
  const stateColor = !e.installed ? "var(--yellow)" : e.enabled ? "var(--lime)" : "var(--muted)"
  const cols: [string, string][] = [[s.extensionTabsShort, String(e.tabs?.length ?? 0)], [s.extensionSize, sizeOf(e)],
    [s.extensionVersion, e.version]]
  return <button class="ext-tile" data-ext={e.id} onClick={onOpen} aria-label={textOf(e.name, l)}>
    <ExtensionCover e={e} tile />
    <div class="col" style={{ position: "absolute", left: 14, right: 14, top: 12, gap: 6, alignItems: "flex-start" }}>
      <span class="t-title clamp-2" style={{ fontSize: 20, lineHeight: "22px", textAlign: "left" }}>{textOf(e.name, l)}</span>
      <span class="row ext-state" style={{ gap: 6 }}>
        <PixelIcon name={e.icon} size={16} />
        <span class="t-block" style={{ fontSize: 12, color: stateColor }}>{state}</span>
      </span>
    </div>
    <div class="row" style={{ position: "absolute", left: 14, right: 14, bottom: 12, justifyContent: "space-between", gap: 6 }}>
      {cols.map(([k, v]) => <span key={k} class="col" style={{ gap: 2, alignItems: "flex-start", minWidth: 0 }}>
        <span class="t-label" style={{ fontSize: 9, letterSpacing: ".5px" }}>{k}</span>
        <span class="t-block ellipsis" style={{ fontSize: 12, maxWidth: "100%" }}>{v}</span>
      </span>)}
    </div>
  </button>
}

/** An extension's screen (route "extension"): its cover, what it does and may do, its tabs, download / on-off / remove,
 *  and - downloaded, with a manifest "settings" - its settings screen: its page once more, told it's the tab "settings"
 *  (= ExtensionScreen in ui/Extensions.kt). */
export function ExtensionScreen({ id }: { id: string }) {
  const s = S.value
  const l = lang.value
  useEffect(() => { if (!catalog.value?.some((x) => x.id === id)) void loadCatalog() }, [id])
  const e = catalog.value?.find((x) => x.id === id)
  const busy = catalogBusy.value === id
  const installed = state.value?.extensions?.some((x) => x.id === id) ?? false
  return <div class="fill col">
    <TopBar title={e ? textOf(e.name, l) : s.extensionsTitle} />
    <div class="grow scroll" style={{ padding: "4px 16px calc(var(--safe-bottom) + 32px)" }}>
      {!e ? (!online.value && <OfflineState />) : <div class="col extension-details" data-ext={e.id} style={{ gap: 14 }}>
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
        {([["rules", s.extensionPermRules], ["momentum", s.extensionPermMomentum]] as const).filter(([p]) => e.permissions?.includes(p))
          .map(([p, text]) => <div key={p} class="row ext-permission" style={{ gap: 8 }}>
            <PixelIcon name="ui_lock" size={14} />
            <span class="t-small" style={{ color: "var(--yellow)" }}>{text}</span>
          </div>)}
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
          ? <PxButton text={busy ? "…" : s.extensionDownload} onClick={() => { if (!busy) void install(e) }} />
          : <>
            <div class="row" style={{ cursor: "pointer" }} onClick={() => { if (!busy) void toggle(e, !e.enabled) }}>
              <span class="t-body grow">{s.extensionActive}</span>
              <Switch on={e.enabled} onChange={(v) => { if (!busy) void toggle(e, v) }} label={s.extensionActive} />
            </div>
            {/* switched on, but a tab of it isn't placed yet: where to place it */}
            {e.enabled && (e.tabs ?? []).some((t) => !locate(layoutNow(), extKey(e.id, t.key))) && <div class="col tabs-waiting" style={{ gap: 10 }}>
              <span class="t-small">{s.extensionTabsWaiting}</span>
              <PxButton text={s.extensionArrangeTabs} kind="ghost" onClick={() => nav.push({ r: "settings", page: "tabs" })} />
            </div>}
            {e.settings && installed && <div class="col ext-settings" style={{ gap: 8 }}>
              <span class="t-label">{s.extensionSettings}</span>
              <div style={{ height: 340, borderRadius: 18, overflow: "hidden", background: "var(--bg)", border: "1px solid var(--line)" }}>
                <ExtensionFrame id={e.id} tabKey="settings" visible />
              </div>
            </div>}
            <ConfirmButton label={s.extensionRemove} confirm={s.extensionRemoveConfirm} onConfirm={() => void remove(e)} />
          </>}
      </div>}
    </div>
  </div>
}

/** An extension's tab "ext:<id>:<tabKey>": its page, told which tab it is (the bridge's context `tab`). */
export function ExtensionTab({ id, tabKey, visible }: { id: string; tabKey: string; visible: boolean }) {
  return <div class="fill col" data-ext-tab={`${id}:${tabKey}`} style={{ paddingTop: "var(--safe-top)", paddingBottom: "calc(var(--tabbar) + var(--safe-bottom))" }}>
    <ExtensionFrame id={id} tabKey={tabKey} visible={visible} />
  </div>
}

/** An extension's page in an iframe that may only run scripts (an opaque origin: no token, no app storage, no network
 *  by its CSP), told which of its tabs it is ("settings": its settings screen). [visible]: on screen now - the page hears
 *  "show" / "hide". */
function ExtensionFrame({ id, tabKey, visible }: { id: string; tabKey: string; visible: boolean }) {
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
  return <>
    {html ? <iframe ref={frame} class="extension-frame" data-ext-frame={`${id}:${tabKey}`} title={textOf(ext.name, lang.value)}
      sandbox="allow-scripts" srcDoc={html} style={{ flex: 1, width: "100%", height: "100%", border: 0, background: "var(--bg)", display: "block" }} />
      : failed && <EmptyHint title={textOf(ext.name, lang.value)} sub={s.extensionLoadFailed} icon={ext.icon} />}
    {picking && <IconPickSheet current={picking.current} onPick={finish} onClose={() => finish(null)} />}
  </>
}
