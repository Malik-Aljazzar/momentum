package com.momentum.app

import android.Manifest
import android.content.Intent
import android.graphics.Color
import android.os.Build
import androidx.activity.result.contract.ActivityResultContracts
import com.momentum.app.data.Notifier
import com.momentum.app.data.PlayUpdate
import android.os.Bundle
import androidx.activity.SystemBarStyle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import com.momentum.app.ui.MomentumApp
import com.momentum.app.ui.MomentumTheme

class MainActivity : ComponentActivity() {
    private val vm: AppViewModel by viewModels()
    // Play's update screens (data/PlayUpdate.kt)
    private val updateLauncher = registerForActivityResult(ActivityResultContracts.StartIntentSenderForResult()) {
        PlayUpdate.onResult(it.resultCode)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // dark UI everywhere -> light status/navigation bar icons
        enableEdgeToEdge(SystemBarStyle.dark(Color.TRANSPARENT), SystemBarStyle.dark(Color.TRANSPARENT))
        // the website APK's farewell build: only the way to Google Play, the app itself never starts
        if (BuildConfig.FAREWELL) {
            com.momentum.app.ui.Farewell.quiet(this)
            setContent { MomentumTheme { com.momentum.app.ui.FarewellScreen() } }
            return
        }
        handleOpen(intent)
        setContent {
            MomentumTheme { MomentumApp(vm) }
        }
        // Android 13+: notifications need the user's OK (asked once)
        if (Build.VERSION.SDK_INT >= 33 && !Notifier.allowed(this)) {
            registerForActivityResult(ActivityResultContracts.RequestPermission()) {}
                .launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }

    override fun dispatchKeyEvent(event: android.view.KeyEvent): Boolean {
        val handled = super.dispatchKeyEvent(event)
        if (event.action == android.view.KeyEvent.ACTION_DOWN) {
            when (event.keyCode) {
                android.view.KeyEvent.KEYCODE_VOLUME_UP -> com.momentum.app.ui.Videos.soundOn = true
                android.view.KeyEvent.KEYCODE_VOLUME_DOWN -> {
                    val audio = getSystemService(android.media.AudioManager::class.java)
                    if (audio.getStreamVolume(android.media.AudioManager.STREAM_MUSIC) == 0) com.momentum.app.ui.Videos.soundOn = false
                }
            }
        }
        return handled
    }

    override fun onResume() {
        super.onResume()
        if (!BuildConfig.FAREWELL) vm.onForegroundChanged(true)
        if (BuildConfig.PLAY) PlayUpdate.check(this, updateLauncher)      // a newer version on Play?
    }

    override fun onDestroy() {
        PlayUpdate.detach(updateLauncher)
        super.onDestroy()
    }

    override fun onPause() {
        super.onPause()
        if (!BuildConfig.FAREWELL) vm.onForegroundChanged(false)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (!BuildConfig.FAREWELL) handleOpen(intent)
    }

    /** Tapped a notification: open that chat or the activity list; a call: its screen (answer: at once); the history
     *  widget: the own history. */
    private fun handleOpen(intent: Intent?) {
        intent ?: return
        val chat = intent.getIntExtra(Notifier.EXTRA_CHAT, 0)
        val call = intent.getIntExtra(Notifier.EXTRA_CALL, 0)
        if (call != 0) intent.removeExtra(Notifier.EXTRA_CALL)       // not again when the activity is made anew
        when {
            call > 0 -> vm.openCall(call, intent.getBooleanExtra(Notifier.EXTRA_ANSWER, false))
            call < 0 -> com.momentum.app.data.Calls.minimize(false)       // the ongoing call's notification
            chat > 0 -> vm.openRequest = chat
            intent.getBooleanExtra(Notifier.EXTRA_ACTIVITY, false) -> vm.openRequest = -1
            intent.action == com.momentum.app.widget.HistoryWidget.ACTION_OPEN_HISTORY -> vm.openRequest = -2
            intent.action == com.momentum.app.widget.TodoWidget.ACTION_OPEN_TODO -> vm.openRequest = -3
        }
    }
}
