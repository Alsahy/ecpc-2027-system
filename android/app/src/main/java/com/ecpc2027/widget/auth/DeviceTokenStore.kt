package com.ecpc2027.widget.auth

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.first
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

private val Context.deviceTokenStore by preferencesDataStore(name = "ecpc_device_credentials")

object DeviceTokenStore {
    private const val KEY_ALIAS = "ecpc_device_token_key"
    private val tokenKey = stringPreferencesKey("encrypted_device_token")
    private val roleKey = stringPreferencesKey("device_role")

    suspend fun save(context: Context, token: String, role: String = "trainee") {
        require(role == "trainee" || role == "coach")
        val encrypted = encrypt(token)
        context.deviceTokenStore.edit {
            it[tokenKey] = encrypted
            it[roleKey] = role
        }
    }

    suspend fun readRole(context: Context): String =
        context.deviceTokenStore.data.first()[roleKey] ?: "trainee"

    suspend fun read(context: Context): String? {
        val encrypted = context.deviceTokenStore.data.first()[tokenKey] ?: return null
        return decrypt(encrypted)
    }

    suspend fun clear(context: Context) {
        context.deviceTokenStore.edit {
            it.remove(tokenKey)
            it.remove(roleKey)
        }
    }

    private fun encrypt(value: String): String {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey())
        val encrypted = cipher.doFinal(value.toByteArray(Charsets.UTF_8))
        return Base64.encodeToString(cipher.iv + encrypted, Base64.NO_WRAP)
    }

    private fun decrypt(value: String): String {
        val combined = Base64.decode(value, Base64.NO_WRAP)
        require(combined.size > 12) { "Stored credential is invalid" }
        val iv = combined.copyOfRange(0, 12)
        val ciphertext = combined.copyOfRange(12, combined.size)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, getOrCreateKey(), GCMParameterSpec(128, iv))
        return cipher.doFinal(ciphertext).toString(Charsets.UTF_8)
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
