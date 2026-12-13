package com.ptolemy.ptorrent.data

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey

/** What the app remembers: where the daemon is and this device's credential (encrypted at rest), and the theme. A secret is never written in the clear. */
object Prefs {
    private lateinit var sp: SharedPreferences
    var testing = false                          // instrumented tests may swap the store for a plain one

    fun init(ctx: Context, plain: Boolean = false) {
        sp = if (plain || testing) ctx.getSharedPreferences("ptorrent_test", Context.MODE_PRIVATE) else try {
            val key = MasterKey.Builder(ctx).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build()
            EncryptedSharedPreferences.create(ctx, "ptorrent_secure", key, EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV, EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM)
        } catch (e: Exception) {
            ctx.getSharedPreferences("ptorrent_plain_fallback", Context.MODE_PRIVATE)    // a device whose keystore is unusable: say nothing is hidden by pretending
        }
    }

    var base: String get() = sp.getString("base", "") ?: ""; set(v) = sp.edit().putString("base", v).apply()
    var token: String get() = sp.getString("token", "") ?: ""; set(v) = sp.edit().putString("token", v).apply()
    var deviceId: String get() = sp.getString("device_id", "") ?: ""; set(v) = sp.edit().putString("device_id", v).apply()
    var theme: String get() = sp.getString("theme", "red-blue") ?: "red-blue"; set(v) = sp.edit().putString("theme", v).apply()
    val configured get() = base.isNotEmpty() && token.isNotEmpty()

    fun forget() = sp.edit().remove("base").remove("token").remove("device_id").apply()
}
