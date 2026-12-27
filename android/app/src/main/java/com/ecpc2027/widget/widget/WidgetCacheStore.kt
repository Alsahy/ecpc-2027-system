package com.ecpc2027.widget.widget

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.first
import org.json.JSONObject
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

private val Context.widgetCacheStore by preferencesDataStore(name = "ecpc_widget_cache")

object WidgetCacheStore {
    private const val KEY_ALIAS = "ecpc_widget_cache_key"
    private val cacheKey = stringPreferencesKey("encrypted_widget_snapshot")

    suspend fun save(context: Context, snapshot: String) {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey())
        val encrypted = cipher.doFinal(snapshot.toByteArray(Charsets.UTF_8))
        val value = Base64.encodeToString(cipher.iv + encrypted, Base64.NO_WRAP)
        context.widgetCacheStore.edit { it[cacheKey] = value }
    }

    suspend fun saveError(context: Context, message: String) {
        save(context, JSONObject().put("ok", false).put("message", message).toString())
    }

    suspend fun read(context: Context): JSONObject? {
        val value = context.widgetCacheStore.data.first()[cacheKey] ?: return null
        val combined = Base64.decode(value, Base64.NO_WRAP)
        require(combined.size > 12) { "Widget cache is invalid" }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(
            Cipher.DECRYPT_MODE,
            getOrCreateKey(),
            GCMParameterSpec(128, combined.copyOfRange(0, 12))
        )
        val plaintext = cipher.doFinal(combined.copyOfRange(12, combined.size))
        return JSONObject(plaintext.toString(Charsets.UTF_8))
    }

    suspend fun clear(context: Context) {
        context.widgetCacheStore.edit { it.remove(cacheKey) }
    }

    private fun getOrCreateKey(): SecretKey {
        val keyStore = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val existing = keyStore.getKey(KEY_ALIAS, null) as? SecretKey
        if (existing != null) return existing

        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(
            KeyGenParameterSpec.Builder(
                KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setRandomizedEncryptionRequired(true)
                .build()
        )
        return generator.generateKey()
    }
}
