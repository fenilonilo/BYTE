package dev.bytehome.app

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * What survives a restart: the server address and the device's refresh token, the latter
 * sealed with an AES-GCM key that never leaves the Android Keystore. The master token is
 * never stored; access tokens live only in memory.
 */
class Vault(context: Context) {
    private val prefs = context.getSharedPreferences("byte", Context.MODE_PRIVATE)

    var server: String?
        get() = prefs.getString("server", null)
        set(value) = prefs.edit().putString("server", value).apply()

    var refresh: String?
        get() = prefs.getString("refresh", null)?.let { runCatching { open(it) }.getOrNull() }
        set(value) = prefs.edit().putString("refresh", value?.let(::seal)).apply()

    /** First launch only: adopt the session provisioned into the build, then forget about it. */
    fun seed(server: String, refresh: String) {
        if (prefs.getBoolean("seeded", false) || server.isEmpty() || refresh.isEmpty()) return
        this.server = server
        this.refresh = refresh
        prefs.edit().putBoolean("seeded", true).apply()
    }

    val conversationId: String
        get() = prefs.getString("conversation", null)
            ?: ("app-" + UUID.randomUUID().toString().replace("-", "").take(20))
                .also { prefs.edit().putString("conversation", it).apply() }

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val spec = KeyGenParameterSpec.Builder(
            ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT,
        ).setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            .build()
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
            .apply { init(spec) }.generateKey()
    }

    private fun seal(plain: String): String {
        val cipher = Cipher.getInstance(TRANSFORM).apply { init(Cipher.ENCRYPT_MODE, key()) }
        val out = cipher.iv + cipher.doFinal(plain.toByteArray())
        return Base64.encodeToString(out, Base64.NO_WRAP)
    }

    private fun open(sealed: String): String {
        val raw = Base64.decode(sealed, Base64.NO_WRAP)
        val cipher = Cipher.getInstance(TRANSFORM)
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, raw, 0, 12))
        return String(cipher.doFinal(raw, 12, raw.size - 12))
    }

    private companion object {
        const val ALIAS = "byte.refresh"
        const val TRANSFORM = "AES/GCM/NoPadding"
    }
}
