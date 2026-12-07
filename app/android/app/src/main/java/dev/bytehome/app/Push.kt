package dev.bytehome.app

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import com.google.firebase.FirebaseApp
import com.google.firebase.messaging.FirebaseMessaging
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeoutOrNull

/**
 * Byte's notices through Firebase. Only `{id, link, priority}` crosses Google; the title and text
 * come from Byte over Tailscale. Without Tailscale the phone still says "Novo aviso".
 */
class ByteMessaging : FirebaseMessagingService() {
    override fun onNewToken(token: String) {
        if (api.signedIn.value) runBlocking { runCatching { api.registerPhone(token) } }
    }

    override fun onMessageReceived(message: RemoteMessage) {
        val id = message.data["id"] ?: return
        val notice = runBlocking {
            withTimeoutOrNull(FETCH_MS) { runCatching { api.notice(id) }.getOrNull() }
        }
        Push.show(
            this, id,
            notice?.title ?: "Byte",
            notice?.body ?: "Novo aviso. Toque para abrir.",
            message.data["link"].orEmpty(),
            message.data["priority"] == "urgent",
        )
    }

    private companion object {
        const val FETCH_MS = 8_000L // FCM gives a high-priority message about 10 s of work
    }
}

object Push {
    const val LINK = "dev.bytehome.app.LINK"
    private const val NOTICES = "avisos"
    private const val URGENT = "urgentes"

    /** Registers this phone with Byte; a build without google-services.json has no push. */
    fun register(context: Context, scope: CoroutineScope) {
        if (FirebaseApp.getApps(context).isEmpty()) return
        FirebaseMessaging.getInstance().token.addOnSuccessListener { token ->
            scope.launch { runCatching { context.api.registerPhone(token) } }
        }
    }

    fun show(context: Context, id: String, title: String, body: String, link: String, urgent: Boolean) {
        if (context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannels(
            listOf(
                NotificationChannel(NOTICES, "Avisos", NotificationManager.IMPORTANCE_HIGH),
                NotificationChannel(URGENT, "Alertas urgentes", NotificationManager.IMPORTANCE_HIGH),
            ),
        )
        // CLEAR_TOP + SINGLE_TOP: a running app gets the link in onNewIntent instead of losing it
        val open = Intent(context, MainActivity::class.java).putExtra(LINK, link).addFlags(
            Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP,
        )
        val tap = PendingIntent.getActivity(
            context, id.hashCode(), open, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val channel = if (urgent) URGENT else NOTICES
        // the lock screen shows only "Byte": titles can be about money or health
        val hidden = Notification.Builder(context, channel)
            .setSmallIcon(R.drawable.ic_launcher_monochrome)
            .setContentTitle("Byte")
            .setContentText("Novo aviso")
            .build()
        val notification = Notification.Builder(context, channel)
            .setSmallIcon(R.drawable.ic_launcher_monochrome)
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(Notification.BigTextStyle().bigText(body))
            .setCategory(if (urgent) Notification.CATEGORY_ALARM else Notification.CATEGORY_MESSAGE)
            .setVisibility(Notification.VISIBILITY_PRIVATE)
            .setPublicVersion(hidden)
            .setContentIntent(tap)
            .setAutoCancel(true)
            .build()
        manager.notify(id.hashCode(), notification)
    }
}
