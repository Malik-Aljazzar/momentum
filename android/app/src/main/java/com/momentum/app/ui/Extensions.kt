package com.momentum.app.ui

import android.annotation.SuppressLint
import android.webkit.JavascriptInterface
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.FilterQuality
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import coil3.compose.AsyncImage
import com.momentum.app.AppViewModel
import com.momentum.app.data.CatalogExtension
import com.momentum.app.data.CatalogResponse
import com.momentum.app.data.ExtensionBridge
import com.momentum.app.data.ExtensionPages
import com.momentum.app.data.ExtensionResponse
import com.momentum.app.data.InstallResponse
import com.momentum.app.data.InstalledExtension
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

// Extensions (server/extensions.py; = web/src/screens/Extensions.tsx): the settings page to download, switch on / off
// and remove them, and an extension's tabs - its page in a WebView per tab, answered by the bridge (data/Extensions.kt).
// Where the tabs go (the bar, a group, hidden) the player decides in settings -> tabs (ui/TabsEditor.kt).

/** Settings -> Extensions: the catalog - or, while extensions are off for players (meta `extensions`, since
 *  2026-11-29), only "coming soon" (the catalog and the extension tabs stay here for when they're back). */
@Composable
fun ExtensionsPage(vm: AppViewModel) {
    if (vm.meta?.extensions == true) ExtensionsCatalog(vm) else ExtensionsSoon()
}

/** = ExtensionsSoon in web/src/screens/Extensions.tsx */
@Composable
private fun ExtensionsSoon() {
    val S = LocalStrings.current
    Column(Modifier.fillMaxWidth().navigationBarsPadding().padding(start = 16.dp, end = 16.dp, top = 4.dp)) {
        PxCard {
            Row(verticalAlignment = Alignment.CenterVertically) {
                PixelIcon("sparkles", 40.dp)
                Spacer(Modifier.width(16.dp))
                Column(Modifier.weight(1f)) {
                    Text(S.extensionsSoonTitle, style = T.title.copy(fontSize = 20.sp, lineHeight = 24.sp, color = Px.Yellow))
                    Text(S.extensionsSoon, style = T.body)
                }
            }
        }
    }
}

/** The catalog: a card per extension like a rule card, its cover behind it (= ExtensionsCatalog in
 *  web/src/screens/Extensions.tsx). The card shows download / on-off at once; a tap on it opens its details. */
@Composable
private fun ExtensionsCatalog(vm: AppViewModel) {
    val S = LocalStrings.current
    val nav = LocalNav.current
    val scope = rememberCoroutineScope()
    val pages = ExtensionPages(LocalContext.current)
    // my tabs as shown: an extension whose tabs are placed nowhere says where they wait
    val st = vm.state
    val layout = st?.let { com.momentum.app.data.TabLayout.effectiveLayout(it.settings.tabs, com.momentum.app.data.TabLayout.availableTabs(it.extensions)) }
    var list by remember { mutableStateOf<List<CatalogExtension>?>(null) }
    var more by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf<String?>(null) }
    var details by remember { mutableStateOf<String?>(null) }
    val listState = rememberLazyListState()
    suspend fun load(offset: Int = 0) {
        val r = vm.req<CatalogResponse>("GET", "/extensions?offset=$offset&limit=50") ?: return
        list = if (offset > 0) list.orEmpty() + r.extensions else r.extensions
        more = r.extensions.size >= 50
    }
    LaunchedEffect(Unit) { load() }
    LoadMoreEffect(listState, list?.size ?: 0, more) { load(list?.size ?: 0) }
    fun update(e: CatalogExtension) { list = list?.map { if (it.id == e.id) e else it } }
    fun act(id: String, f: suspend () -> Unit) {
        if (busy != null) return
        busy = id
        scope.launch { try { f() } finally { busy = null } }
    }
    fun install(e: CatalogExtension) = act(e.id) {
        val r = vm.req<InstallResponse>("POST", "/extensions/${e.id}/install") ?: return@act
        pages.store(e.id, r.extension.version, r.page)          // downloaded: it opens offline too
        update(r.extension)
        vm.refresh()                                              // its tabs come with the state
    }
    fun toggle(e: CatalogExtension, on: Boolean) = act(e.id) {
        vm.req<ExtensionResponse>("PUT", "/extensions/${e.id}", buildJsonObject { put("enabled", on) })
            ?.let { update(it.extension); vm.refresh() }
    }
    fun remove(e: CatalogExtension) = act(e.id) {
        if (!vm.call("DELETE", "/extensions/${e.id}")) return@act
        pages.forget(e.id)
        update(e.copy(installed = false, enabled = false))
        vm.refresh()
    }
    LazyColumn(state = listState, contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 4.dp, bottom = 32.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.navigationBarsPadding()) {
        item { Text(S.extensionsIntro, style = T.small, modifier = Modifier.padding(bottom = 2.dp)) }
        val l = list
        if (l == null) { if (!vm.online) item { OfflineState() } }
        else if (l.isEmpty()) item { EmptyHint(S.extensionsNone, icon = "sparkles") }
        else items(l, key = { it.id }) { e ->
            ExtensionCard(e, vm.lang.code, busy == e.id, onOpen = { details = e.id }, onInstall = { install(e) }, onToggle = { toggle(e, it) })
        }
        item {
            Text(S.extensionsCommunity, style = T.small.copy(textAlign = TextAlign.Center),
                modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp))
        }
    }
    list?.find { it.id == details }?.let { e ->
        PxSheet(onDismiss = { details = null }) {
            val waiting = e.installed && e.enabled && layout != null && e.tabs.any {
                com.momentum.app.data.TabLayout.locate(layout, com.momentum.app.data.TabLayout.extKey(e.id, it.key)) == null
            }
            ExtensionDetails(e, vm.lang.code, busy == e.id, waiting, onInstall = { install(e) }, onToggle = { toggle(e, it) },
                onRemove = { remove(e) }, onArrange = { details = null; nav.push(Route.Settings("tabs")) })
        }
    }
}

/** "From Momentum · 2 tabs · 12 KB" */
@Composable
private fun extensionLine(e: CatalogExtension): String {
    val S = LocalStrings.current
    return (if (e.official) S.extensionOfficial else S.extensionBy(e.author)) +
        (if (e.tabs.isNotEmpty()) " · " + S.extensionTabsCount(e.tabs.size) else "") + " · ${maxOf(1, Math.round(e.size / 1024f))} KB"
}

/** An extension's cover as a scene: its picture scaled up without smoothing (cropped to fit, the right part kept) and a
 *  dark veil from below and the left so the text on it stays readable (= ExtensionCover in Extensions.tsx). */
@Composable
private fun ExtensionCover(e: CatalogExtension) {
    val url = LocalUrl.current(e.cover)
    Box(Modifier.fillMaxSize().background(Brush.linearGradient(listOf(Color(0xFF2E2B55), Color(0xFF1A1C2C))))) {
        if (url != null) AsyncImage(url, null, contentScale = ContentScale.Crop, alignment = Alignment.CenterEnd,
            filterQuality = FilterQuality.None, modifier = Modifier.fillMaxSize())
        Box(Modifier.fillMaxSize().background(Brush.verticalGradient(listOf(Color(0x14080810), Color(0x80080810), Color(0xEB080810)))))
        Box(Modifier.fillMaxSize().background(Brush.horizontalGradient(0f to Color(0x8C080810), .65f to Color.Transparent)))
    }
}

/** One extension in the catalog: like a rule card (icon, name, line) with its cover behind it; on the right its
 *  download button or its switch. A tap on the rest opens its details. */
@Composable
private fun ExtensionCard(e: CatalogExtension, lang: String, busy: Boolean, onOpen: () -> Unit, onInstall: () -> Unit,
                          onToggle: (Boolean) -> Unit) {
    val S = LocalStrings.current
    Box(
        Modifier.fillMaxWidth().height(128.dp).clip(RoundedCornerShape(22.dp)).clickable(onClick = onOpen)
            .semantics { contentDescription = "extension ${e.id}" },
    ) {
        ExtensionCover(e)
        if (e.installed) Text(
            if (e.enabled) S.extensionOn else S.extensionOff,
            style = T.label.copy(fontSize = 10.sp, color = if (e.enabled) Px.Lime else Px.Muted),
            modifier = Modifier.padding(start = 14.dp, top = 12.dp).clip(RoundedCornerShape(7.dp))
                .background(if (e.enabled) Px.Lime.copy(alpha = .18f) else Color(0x8C080810)).padding(horizontal = 7.dp, vertical = 3.dp),
        )
        Row(Modifier.align(Alignment.BottomStart).fillMaxWidth().padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(52.dp).clip(RoundedCornerShape(16.dp)).background(Color(0x8C080810)), contentAlignment = Alignment.Center) {
                PixelIcon(e.icon, 32.dp)
            }
            Spacer(Modifier.width(14.dp))
            Column(Modifier.weight(1f)) {
                SlidingText(e.name.of(lang), T.bodyStrong.copy(fontSize = 17.sp, lineHeight = 20.sp))
                Text(extensionLine(e), style = T.small.copy(fontSize = 12.sp, color = if (e.official) Px.Yellow else Px.Muted),
                    maxLines = 1, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
            }
            Spacer(Modifier.width(10.dp))
            if (!e.installed) Box(
                Modifier.clip(RoundedCornerShape(14.dp)).background(Color(0xFFB8863E)).padding(bottom = 3.dp)
                    .clip(RoundedCornerShape(14.dp)).background(Px.Yellow)
                    .clickable { if (!busy) onInstall() }.padding(horizontal = 13.dp, vertical = 9.dp)
                    .semantics { contentDescription = S.extensionDownload },
            ) { Text(if (busy) "…" else S.extensionGet.uppercase(), style = T.block.copy(fontSize = 12.sp, color = Color(0xFF1A1C2C))) }
            else androidx.compose.material3.Switch(e.enabled, { if (!busy) onToggle(it) },
                colors = androidx.compose.material3.SwitchDefaults.colors(
                    checkedThumbColor = Px.Lime, checkedTrackColor = Px.Lime.copy(alpha = .3f), checkedBorderColor = Color.Transparent,
                    uncheckedThumbColor = Px.Muted, uncheckedTrackColor = Color(0x8C080810), uncheckedBorderColor = Color.Transparent,
                ))
        }
    }
}

/** An extension's details (in a sheet): its cover, what it does and may do, its tabs, download / on-off / remove. */
@OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
@Composable
private fun ExtensionDetails(e: CatalogExtension, lang: String, busy: Boolean, waiting: Boolean, onInstall: () -> Unit,
                             onToggle: (Boolean) -> Unit, onRemove: () -> Unit, onArrange: () -> Unit) {
    val S = LocalStrings.current
    Box(Modifier.fillMaxWidth().height(150.dp).clip(RoundedCornerShape(22.dp))) {
        ExtensionCover(e)
        Row(Modifier.align(Alignment.BottomStart).fillMaxWidth().padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(52.dp).clip(RoundedCornerShape(16.dp)).background(Color(0x8C080810)), contentAlignment = Alignment.Center) {
                PixelIcon(e.icon, 32.dp)
            }
            Spacer(Modifier.width(14.dp))
            Column(Modifier.weight(1f)) {
                Text(e.name.of(lang), style = T.title.copy(fontSize = 22.sp, lineHeight = 26.sp))
                Text(extensionLine(e), style = T.small.copy(fontSize = 12.sp, color = if (e.official) Px.Yellow else Px.Muted))
            }
        }
    }
    Text(e.description.of(lang), style = T.body.copy(color = Px.Muted))
    if ("rules" in e.permissions) Row(verticalAlignment = Alignment.CenterVertically) {
        PixelIcon("ui_lock", 14.dp)
        Spacer(Modifier.width(8.dp))
        Text(S.extensionPermRules, style = T.small.copy(color = Px.Yellow))
    }
    if (e.tabs.isNotEmpty()) Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(S.extensionTabsTitle, style = T.label)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            e.tabs.forEach { t ->
                Row(Modifier.clip(RoundedCornerShape(12.dp)).background(Px.Faint).padding(horizontal = 10.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    PixelIcon(t.icon, 16.dp)
                    Spacer(Modifier.width(6.dp))
                    Text(t.name.of(lang), style = T.small.copy(color = Px.Text))
                }
            }
        }
    }
    if (!e.installed) PxButton(if (busy) "…" else S.extensionDownload, Modifier.fillMaxWidth()) { if (!busy) onInstall() }
    else {
        Toggle(S.extensionActive, e.enabled) { if (!busy) onToggle(it) }
        if (waiting) {
            Text(S.extensionTabsWaiting, style = T.small.copy(color = Px.Yellow))
            PxButton(S.extensionArrangeTabs, Modifier.fillMaxWidth(), style = BtnStyle.Ghost) { onArrange() }
        }
        ConfirmButton(S.extensionRemove, S.extensionRemoveConfirm) { onRemove() }
    }
}

/** What the page may ask the app for: its data on the server (the token stays here), a toast, who's playing and which
 *  of the extension's tabs it is ([tab]). */
private class AppDeps(private val vm: AppViewModel, private val tab: String?, private val ext: () -> InstalledExtension,
                      private val pick: suspend (String?) -> String?, private val hold: (Boolean) -> Unit) : ExtensionBridge.Deps {
    override suspend fun call(method: String, path: String, body: JsonElement?): JsonElement =
        vm.api.json.parseToJsonElement(vm.api.raw(method, path, body))

    override fun toast(text: String) = vm.showToast(text)

    override fun context(): JsonElement {
        val u = vm.state?.user
        return ExtensionBridge.context(vm.lang.code, u?.username.orEmpty(), u?.displayName.orEmpty(), ext(), tab)
    }

    override val permissions: List<String> get() = ext().permissions

    override fun rules() = vm.state?.rules.orEmpty().map {
        com.momentum.app.data.BridgeRule(it.id, it.name, it.icon, it.kind, it.value, it.tappable)
    }

    override suspend fun tap(rule: Int) = vm.extensionTap(rule)

    override suspend fun undo(event: Int) = vm.extensionUndo(event)

    override suspend fun pickIcon(current: String?) = pick(current)

    override fun lockSwipe(locked: Boolean) = hold(locked)
}

/** The page's way in: `window.MomentumAndroid.post(json)` (sdk.js); answers go back through `window.__momentumReceive`. */
private class JsBridge(private val web: WebView, private val scope: CoroutineScope, private val id: String,
                       private val deps: ExtensionBridge.Deps) {
    @JavascriptInterface
    fun post(text: String) {
        val r = ExtensionBridge.parse(text) ?: return
        scope.launch {                                   // the main thread: the answer goes back into the page there
            val answer = ExtensionBridge.answer(id, r, deps).toString()
            web.evaluateJavascript("window.__momentumReceive && window.__momentumReceive(${org.json.JSONObject.quote(answer)})", null)
            // the to-do list changed its tasks / days: its home screen widget fetches them again
            if (id == com.momentum.app.widget.TodoCache.EXT && r.method in setOf("data.put", "data.delete")) {
                com.momentum.app.widget.TodoWidget.changed(web.context)
            }
        }
    }
}

/**
 * One of an extension's tabs ([tab] = its manifest key): the extension's page in a WebView that may only run its
 * scripts - no navigation, no files, no window.open; its CSP allows no network. The page learns which tab it is from
 * the context. [visible]: on screen now - the page hears "show" / "hide".
 */
@SuppressLint("SetJavaScriptEnabled", "JavascriptInterface")
@Composable
fun ExtensionTab(vm: AppViewModel, id: String, tab: String?, visible: Boolean) {
    val S = LocalStrings.current
    val ext = vm.state?.extensions?.firstOrNull { it.id == id } ?: return
    val current by rememberUpdatedState(ext)
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var html by remember(id, ext.version) { mutableStateOf<String?>(null) }
    var failed by remember(id, ext.version) { mutableStateOf(false) }
    var web by remember { mutableStateOf<WebView?>(null) }
    // the page asked for an icon (bridge pickIcon): what's selected, and where the pick goes (null = closed without one)
    var picking by remember { mutableStateOf<Pair<String?, CompletableDeferred<String?>>?>(null) }
    val pick: suspend (String?) -> String? = { current ->
        val done = CompletableDeferred<String?>()
        picking?.second?.complete(null)                  // a second ask: the first one gets nothing
        picking = current to done
        done.await()
    }
    // the page edits something (bridge lockSwipe, report #72): no swiping to the next tab - only while it's on screen;
    // a new page holds nothing yet
    var holds by remember(id, ext.version) { mutableStateOf(false) }
    DisposableEffect(holds, visible, id, tab) {
        val who = "ext:$id:${tab.orEmpty()}"
        TabSwipe.hold(who, holds && visible)
        onDispose { TabSwipe.hold(who, false) }
    }
    LaunchedEffect(id, ext.version) {
        val page = ExtensionPages(context).pageOf(vm.api, ext)
        if (page != null) html = ExtensionBridge.withOrigin(page, vm.serverUrl) else failed = true
    }
    LaunchedEffect(visible, web) {
        web?.evaluateJavascript("window.__momentumReceive && window.__momentumReceive(" +
            org.json.JSONObject.quote(ExtensionBridge.event(if (visible) "show" else "hide")) + ")", null)
    }
    DisposableEffect(Unit) { onDispose { web = null; picking?.second?.complete(null) } }
    Box(Modifier.fillMaxSize().background(Px.Bg).statusBarsPadding().navigationBarsPadding().padding(bottom = TAB_BAR_HEIGHT)) {
        val page = html
        if (page != null) {
            androidx.compose.runtime.key(page) {
                AndroidView(
                    factory = { c ->
                        WebView(c).apply {
                            setBackgroundColor(android.graphics.Color.BLACK)
                            settings.javaScriptEnabled = true
                            settings.allowFileAccess = false
                            settings.allowContentAccess = false
                            settings.domStorageEnabled = false
                            settings.javaScriptCanOpenWindowsAutomatically = false
                            settings.setSupportMultipleWindows(false)
                            settings.setGeolocationEnabled(false)
                            // the page stays where it is: no links out, no other pages in this WebView
                            webViewClient = object : WebViewClient() {
                                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) = true
                            }
                            addJavascriptInterface(JsBridge(this, scope, id, AppDeps(vm, tab, { current }, pick) { holds = it }),
                                "MomentumAndroid")
                            loadDataWithBaseURL(null, page, "text/html", "utf-8", null)
                            web = this
                        }
                    },
                    onRelease = { it.removeJavascriptInterface("MomentumAndroid"); it.destroy() },
                    modifier = Modifier.fillMaxSize().semantics { contentDescription = "extension ${ext.id}:${tab.orEmpty()}" },
                )
            }
        } else if (failed) EmptyHint(ext.name.of(vm.lang.code), S.extensionLoadFailed, ext.icon)
    }
    picking?.let { (current, done) ->
        IconPickSheet(vm, current, onPick = { done.complete(it); picking = null }, onDismiss = { done.complete(null); picking = null })
    }
}

