package com.momentum.admin

import android.content.Intent
import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch

/**
 * A newer admin app is on the server (/admin.apk): every admin call answers 426 (server/app.py
 * require_current_admin_app, the app sends X-Admin-Version) and the app shows nothing but [UpdateScreen].
 */
object UpdateGate {
    /** true from the first 426 on: the whole app is locked behind the update screen */
    var required by mutableStateOf(false)
        private set

    /** where the new APK is, on the app's server */
    var path: String = "/admin.apk"
        private set

    fun block(path: String?) {
        if (!path.isNullOrBlank()) this.path = path
        required = true
    }

    /** the server let a call through again (rolled back, or the check after installing) */
    fun clear() {
        required = false
    }
}

/** Full screen, nothing behind it reachable (taps and back are swallowed): download the new APK, or check again. */
@Composable
fun UpdateScreen(api: Api) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var checking by remember { mutableStateOf(false) }
    var info by remember { mutableStateOf<String?>(null) }
    BackHandler(enabled = true) {}
    Box(
        Modifier.fillMaxSize().background(Px.Bg)
            .clickable(interactionSource = remember { MutableInteractionSource() }, indication = null) {},
        contentAlignment = Alignment.Center,
    ) {
        Column(Modifier.fillMaxWidth().padding(28.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
            Text("UPDATE", style = T.block.copy(fontSize = 30.sp))
            Text(S.t("NÖTIG", "REQUIRED"), style = T.block.copy(fontSize = 30.sp, color = Px.Orange))
            Text(S.t("Auf dem Server liegt eine neue Admin-App. Diese Version ist gesperrt, bis du sie aktualisiert hast.",
                "There is a new admin app on the server. This version stays locked until you update it."), style = T.body)
            Text(S.t("Nach dem Download die APK öffnen und installieren - deine Anmeldung bleibt erhalten.",
                "After the download, open the APK and install it - you stay logged in."), style = T.small)
            Spacer(Modifier.height(6.dp))
            PixelButton(S.t("UPDATE LADEN", "DOWNLOAD UPDATE"), Modifier.fillMaxWidth(), color = Px.Yellow, filled = true) {
                ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(api.url(UpdateGate.path)))
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            }
            PixelButton(if (checking) "…" else S.t("ERNEUT PRÜFEN", "CHECK AGAIN"), Modifier.fillMaxWidth(), color = Px.Muted,
                enabled = !checking) {
                checking = true
                info = null
                scope.launch {
                    try {
                        api.me()                       // gets through: not outdated (any more)
                        UpdateGate.clear()
                    } catch (e: ApiException) {
                        // 426 keeps the gate; 401 means the gate is gone but the session isn't: back to the login
                        if (e.status == 401) UpdateGate.clear() else info = e.message
                    } finally {
                        checking = false
                    }
                }
            }
            info?.let { Text(it, style = T.small.copy(color = Px.Orange)) }
        }
    }
}
