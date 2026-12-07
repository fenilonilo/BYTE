package dev.bytehome.app

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.location.Geocoder
import android.location.Location
import android.location.LocationManager
import android.os.SystemClock
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.util.Locale

/**
 * Tells Byte where the phone is ("onde estou?", "tempo aqui"), only while the app is open:
 * on opening and when the owner talks or types to Byte. At most once every 2 minutes.
 */
object Where {
    private const val EVERY_MS = 120_000L
    private val PROVIDERS = listOf("fused", "network", "gps")
    @Volatile private var sentAt = 0L

    @SuppressLint("MissingPermission") // checked first: coarse is granted whenever fine is
    fun report(context: Context, scope: CoroutineScope) {
        if (context.checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) != PackageManager.PERMISSION_GRANTED) return
        val now = SystemClock.elapsedRealtime()
        if (sentAt != 0L && now - sentAt < EVERY_MS) return
        val manager = context.getSystemService(LocationManager::class.java)
        val enabled = manager.getProviders(true)
        val provider = PROVIDERS.firstOrNull { it in enabled } ?: return // location switched off
        sentAt = now
        manager.getCurrentLocation(provider, null, context.mainExecutor) { fresh ->
            val fix = fresh ?: manager.getLastKnownLocation(provider)
            if (fix == null) { sentAt = 0L; return@getCurrentLocation }
            scope.launch(Dispatchers.IO) {
                runCatching { context.api.reportLocation(body(context, fix)) }.onFailure { sentAt = 0L }
            }
        }
    }

    // the phone names the place itself, so the server calls no geocoding service
    private fun body(context: Context, fix: Location) = buildJsonObject {
        put("latitude", fix.latitude)
        put("longitude", fix.longitude)
        val address = runCatching {
            @Suppress("DEPRECATION") // the listener variant needs API 33; this runs on IO already
            Geocoder(context, Locale("pt", "BR")).getFromLocation(fix.latitude, fix.longitude, 1)?.firstOrNull()
        }.getOrNull() ?: return@buildJsonObject
        put("name", (address.locality ?: address.subAdminArea ?: "").take(80))
        put("region", (address.adminArea ?: "").take(80))
        put("country", (address.countryName ?: "").take(80))
        put("address", (address.getAddressLine(0) ?: "").take(200))
    }
}
