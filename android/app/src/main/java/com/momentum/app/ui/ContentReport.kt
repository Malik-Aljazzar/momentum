package com.momentum.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.momentum.app.AppViewModel
import com.momentum.app.data.ApiException
import com.momentum.app.data.ChatMessage
import com.momentum.app.data.E2EStore
import com.momentum.app.data.MediaItem
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** Why something is reported (server/contentreports.py REASONS), in the sheet's order. */
val REPORT_REASONS = listOf("spam", "harassment", "sexual", "hate", "other")
const val REPORT_TEXT_MAX = 1000

/**
 * What is reported: [kind] post | comment | story | message | user | group with its [id] (a profile: its
 * [username]). An encrypted chat's message ([e2e]) brings what this phone opened: its [plainText] and, for a photo,
 * the [photo] (its small version is decrypted and uploaded with the report - the server can't read the chat).
 */
data class ReportTarget(
    val kind: String, val id: Int? = null, val username: String? = null,
    val e2e: Boolean = false, val plainText: String? = null, val photo: MediaItem? = null,
) {
    companion object {
        /** A chat message as this phone shows it (encrypted ones are already opened, unless sealed). */
        fun message(m: ChatMessage): ReportTarget {
            val e2e = m.e2e != null
            return ReportTarget("message", m.id, e2e = e2e, plainText = if (e2e && !m.sealed) m.text else null,
                photo = m.media?.takeIf { e2e && !m.sealed && it.encrypted && it.kind == "image" && it.key != null })
        }
    }
}

/** POST /api/content-reports */
fun contentReportBody(target: ReportTarget, reason: String, text: String, openedPhotoId: Int? = null): JsonObject = buildJsonObject {
    put("kind", target.kind)
    if (target.id != null) put("id", target.id)
    if (target.username != null) put("username", target.username)
    put("reason", reason)
    put("text", text.trim().take(REPORT_TEXT_MAX))
    put("platform", "android")
    if (target.e2e) {
        target.plainText?.let { put("plain_text", it) }
        if (openedPhotoId != null) put("media_ids", JsonArray(listOf(JsonPrimitive(openedPhotoId))))
    }
}

@Serializable
private data class ContentReportSent(val id: Int = 0, val owner: String? = null, val blocked: Boolean = false)

/** The image type of decrypted bytes (the apps send JPEG / WebP / PNG small copies). */
internal fun imageType(bytes: ByteArray): String = when {
    bytes.size > 12 && String(bytes, 0, 4, Charsets.ISO_8859_1) == "RIFF" && String(bytes, 8, 4, Charsets.ISO_8859_1) == "WEBP" -> "image/webp"
    bytes.size > 4 && bytes[0] == 0x89.toByte() && bytes[1] == 'P'.code.toByte() -> "image/png"
    else -> "image/jpeg"
}

/**
 * "Melden": pick a reason (+ optional words) and send it to the team; afterwards a thank-you and the offer to block
 * the person. Errors show in the sheet (a toast would sit under it).
 */
@Composable
fun ContentReportSheet(vm: AppViewModel, target: ReportTarget, onBlocked: (String) -> Unit = {}, onDismiss: () -> Unit) {
    val S = LocalStrings.current
    val scope = rememberCoroutineScope()
    val ctx = androidx.compose.ui.platform.LocalContext.current
    var reason by remember { mutableStateOf<String?>(null) }
    var text by remember { mutableStateOf("") }
    var sending by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var sent by remember { mutableStateOf<ContentReportSent?>(null) }
    var blocked by remember { mutableStateOf(false) }

    suspend fun send(why: String) {
        if (!vm.online) { error = S.needsInternet; return }
        sending = true
        error = null
        try {
            // an encrypted photo: its small version, opened here, goes along (best effort - the report goes anyway)
            val photoId = target.photo?.let { md ->
                runCatching {
                    val file = E2EStore.mediaFile(ctx, vm.api, md, thumb = true) ?: return@runCatching null
                    val bytes = withContext(Dispatchers.IO) { java.io.File(android.net.Uri.parse(file).path!!).readBytes() }
                    vm.api.json.decodeFromString<com.momentum.app.data.MediaResponse>(vm.api.upload("/media", bytes, imageType(bytes))).media.id
                }.getOrNull()
            }
            val raw = vm.api.raw("POST", "/content-reports", contentReportBody(target, why, text, photoId))
            sent = vm.api.json.decodeFromString<ContentReportSent>(raw)
        } catch (e: ApiException) {
            if (e.status == 401) vm.onError(e)
            error = if (e.status == 0) S.needsInternet else e.message
        } finally {
            sending = false
        }
    }

    PxSheet(onDismiss) {
        val done = sent
        if (done == null) {
            Text(S.reportTitleFor(target.kind), style = T.title.copy(fontSize = 20.sp))
            Text(S.reportWhy, style = T.small)
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                REPORT_REASONS.forEach { r ->
                    val on = reason == r
                    Row(
                        Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp))
                            .background(if (on) Px.Yellow.copy(alpha = .14f) else Px.Faint)
                            .border(1.dp, if (on) Px.Yellow.copy(alpha = .5f) else Px.Line, RoundedCornerShape(12.dp))
                            .clickable { reason = r }.padding(horizontal = 12.dp, vertical = 12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        PixelCheckbox(on)
                        Spacer(Modifier.width(12.dp))
                        Text(S.reportReason(r), style = T.body)
                    }
                }
            }
            PxTextField(text, { text = it.take(REPORT_TEXT_MAX) }, Modifier.fillMaxWidth(), placeholder = S.reportDetails, userContent = true)
            if (target.e2e) Row(verticalAlignment = Alignment.CenterVertically) {
                PixelIcon("ui_lock", 14.dp, alpha = .7f)
                Spacer(Modifier.width(8.dp))
                Text(S.reportE2EHint, style = T.small.copy(color = Px.Yellow))
            }
            error?.let { Text(it, style = T.small.copy(color = Px.Orange)) }
            val ready = reason != null && !sending
            PxButton(if (sending) "…" else S.reportSendIt, Modifier.fillMaxWidth().alpha(if (ready) 1f else .4f)) {
                val why = reason
                if (why != null && !sending) scope.launch { send(why) }
            }
        } else {
            Text("✓ " + S.reportDone, style = T.title.copy(fontSize = 20.sp, color = Px.Lime))
            Text(S.reportDoneHint, style = T.small)
            error?.let { Text(it, style = T.small.copy(color = Px.Orange)) }
            // "done" first and big; blocking is offered below it, smaller (it was tapped by reflex when it came first)
            PxButton(S.done, Modifier.fillMaxWidth()) { onDismiss() }
            val owner = done.owner
            if (owner != null && !done.blocked && !blocked) {
                PxButton(S.reportBlockToo(owner), Modifier.align(Alignment.CenterHorizontally), style = BtnStyle.Danger, small = true) {
                    if (!sending) scope.launch {
                        sending = true
                        try {
                            vm.api.raw("POST", "/users/$owner/block")
                            blocked = true
                            vm.showToast(S.reportBlocked(owner))
                            onBlocked(owner)
                            onDismiss()
                        } catch (e: ApiException) {
                            if (e.status == 401) vm.onError(e)
                            error = if (e.status == 0) S.needsInternet else e.message
                        } finally {
                            sending = false
                        }
                    }
                }
            }
        }
    }
}

/** A menu entry "Melden" in the long-press / dots menus (a plain pixel-font line). */
@Composable
fun ReportMenuText(modifier: Modifier = Modifier, color: Color = Px.Orange) {
    Text(LocalStrings.current.reportAction, style = T.body.copy(color = color), modifier = modifier)
}
