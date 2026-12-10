package com.momentum.app.ui

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.momentum.app.data.E2EStore
import com.momentum.app.data.LocalStore
import com.momentum.app.data.Prefs
import com.momentum.app.data.Push
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * The website APK's farewell (buildType "farewell", 2026-12-10): Android comes only from Google Play now. Older website
 * APKs get 426 and their update screen downloads this build from /app.apk; it shows nothing but this screen - the way
 * to Play and the recovery key (the Play app is another package: none of this app's data comes along, its encrypted
 * chats stay locked until the key is typed in).
 */
object Farewell {
    const val PLAY_PACKAGE = "com.scriptum_zeta.momentum"

    /** No more background checks, notifications, pushes or calls from this app (the Play app takes them over). */
    fun quiet(ctx: Context) {
        runCatching { androidx.work.WorkManager.getInstance(ctx).cancelAllWork() }
        runCatching { androidx.core.app.NotificationManagerCompat.from(ctx).cancelAll() }
        Push.unregister(ctx)
    }

    fun openPlay(ctx: Context) {
        val market = Intent(Intent.ACTION_VIEW, Uri.parse("market://details?id=$PLAY_PACKAGE"))
        val web = Intent(Intent.ACTION_VIEW, Uri.parse("https://play.google.com/store/apps/details?id=$PLAY_PACKAGE"))
        runCatching { ctx.startActivity(market) }.onFailure { runCatching { ctx.startActivity(web) } }
    }

    /** The logged-in account's recovery key: its id from the offline copy of the state (data/Offline.kt). */
    fun recoveryCode(ctx: Context): String? {
        val uid = runCatching {
            LocalStore(ctx, Json).read("state")?.let { Json.parseToJsonElement(it).jsonObject["user"]?.jsonObject?.get("id")?.jsonPrimitive?.intOrNull }
        }.getOrNull()
        return E2EStore.storedRecoveryCode(ctx, uid)
    }
}

@Composable
fun FarewellScreen() {
    val ctx = LocalContext.current
    val S = remember { stringsFor(if (Prefs(ctx).language == "de") Lang.DE else Lang.EN) }
    val code = remember { Farewell.recoveryCode(ctx) }
    CompositionLocalProvider(LocalStrings provides S) {
        Column(
            Modifier.fillMaxSize().background(Px.Bg).verticalScroll(rememberScrollState()).navigationBarsPadding(),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            // the scooter rides off
            Box(Modifier.fillMaxWidth().height(240.dp).clipToBounds()) {
                BannerBackground("dusk", Modifier.matchParentSize(), groundDp = 60f, speed = vehicleSpeed("motorroller"))
                VehicleSprite("motorroller", 3f, Modifier.align(Alignment.BottomCenter).padding(bottom = 50.dp), night = true)
            }
            Column(Modifier.padding(horizontal = 28.dp, vertical = 24.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                Label(S.farewellTag, color = Px.Yellow)
                Spacer(Modifier.height(10.dp))
                Text(S.farewellTitle, style = T.title, textAlign = TextAlign.Center)
                Spacer(Modifier.height(14.dp))
                Text(S.farewellText, style = T.body, textAlign = TextAlign.Center)
                Spacer(Modifier.height(24.dp))
                PxButton(S.farewellButton, Modifier.width(280.dp)) { Farewell.openPlay(ctx) }
                if (code != null) {
                    Spacer(Modifier.height(36.dp))
                    Label(S.recoveryTitle, color = Px.Yellow)
                    Spacer(Modifier.height(10.dp))
                    Text(S.farewellKeyText, style = T.body, textAlign = TextAlign.Center)
                    Spacer(Modifier.height(14.dp))
                    RecoveryCode(code)
                    Spacer(Modifier.height(10.dp))
                    PxButton(S.recoveryCopy, Modifier.fillMaxWidth(), style = BtnStyle.Ghost) {
                        val cm = ctx.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                        cm.setPrimaryClip(ClipData.newPlainText(S.recoveryTitle, code))
                        Toast.makeText(ctx, S.copied, Toast.LENGTH_SHORT).show()
                    }
                }
                Spacer(Modifier.height(28.dp))
                Text(S.farewellAfter, style = T.small, textAlign = TextAlign.Center)
            }
        }
    }
}
