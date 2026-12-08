package dev.bytehome.app

import android.content.Intent
import android.hardware.biometrics.BiometricManager.Authenticators
import android.hardware.biometrics.BiometricPrompt
import android.media.AudioManager
import android.os.Bundle
import android.os.CancellationSignal
import android.os.SystemClock
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import dev.bytehome.app.ui.ByteTheme
import dev.bytehome.app.ui.LockScreen
import dev.bytehome.app.ui.MainScreen
import dev.bytehome.app.ui.SetupScreen

class MainActivity : ComponentActivity() {
    private val unlocked = mutableStateOf(false)
    private val link = mutableStateOf<String?>(null) // what a tapped notification opens, after unlock
    private var stoppedAt = 0L

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null) link.value = intent.getStringExtra(Push.LINK)
        volumeControlStream = AudioManager.STREAM_MUSIC // the volume keys reach Byte's voice
        // finances and the home stay out of screenshots and the recents preview
        if (!BuildConfig.DEBUG) window.setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE)
        enableEdgeToEdge()
        setContent {
            ByteTheme {
                val signedIn by api.signedIn.collectAsState()
                when {
                    !signedIn -> SetupScreen()
                    !unlocked.value -> LockScreen(onUnlock = ::unlock)
                    else -> MainScreen(link.value, onLink = { link.value = null })
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        intent.getStringExtra(Push.LINK)?.let { link.value = it }
    }

    override fun onStart() {
        super.onStart()
        if (stoppedAt != 0L && SystemClock.elapsedRealtime() - stoppedAt > RELOCK_MS) unlocked.value = false
        if (!unlocked.value && api.signedIn.value) unlock()
    }

    override fun onStop() {
        super.onStop()
        stoppedAt = SystemClock.elapsedRealtime()
    }

    private fun unlock() {
        val allowed = Authenticators.BIOMETRIC_STRONG or Authenticators.DEVICE_CREDENTIAL
        val manager = getSystemService(android.hardware.biometrics.BiometricManager::class.java)
        // a phone with no screen lock at all has nothing to ask for; that is the owner's call
        if (manager.canAuthenticate(allowed) == android.hardware.biometrics.BiometricManager.BIOMETRIC_ERROR_NONE_ENROLLED) {
            unlocked.value = true
            return
        }
        BiometricPrompt.Builder(this)
            .setTitle("Desbloquear o Byte")
            .setAllowedAuthenticators(allowed)
            .build()
            .authenticate(CancellationSignal(), mainExecutor, object : BiometricPrompt.AuthenticationCallback() {
                override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                    unlocked.value = true
                }
            })
    }

    private companion object {
        const val RELOCK_MS = 60_000L
    }
}
