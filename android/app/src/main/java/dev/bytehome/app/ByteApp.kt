package dev.bytehome.app

import android.app.Application
import android.content.Context

class ByteApp : Application() {
    lateinit var api: Api
        private set

    override fun onCreate() {
        super.onCreate()
        api = Api(Vault(this).apply { seed(BuildConfig.SERVER, BuildConfig.SEED_REFRESH) })
    }
}

val Context.api: Api get() = (applicationContext as ByteApp).api
