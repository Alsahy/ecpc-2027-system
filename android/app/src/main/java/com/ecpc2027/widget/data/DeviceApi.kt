package com.ecpc2027.widget.data

import com.ecpc2027.widget.BuildConfig
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL

data class DeviceTokenResponse(
    val accessToken: String,
    val expiresIn: Long,
    val name: String,
    val handle: String,
    val role: String
)

object DeviceApi {
    suspend fun issueDeviceToken(googleIdToken: String): DeviceTokenResponse =
        withContext(Dispatchers.IO) {
            val body = JSONObject().put("credential", googleIdToken).toString()
            val json = request("/api/auth/device", "POST", body = body)
            DeviceTokenResponse(
                accessToken = json.getString("access_token"),
                expiresIn = json.optLong("expires_in"),
                name = json.optJSONObject("user")?.optString("name").orEmpty(),
                handle = json.optJSONObject("user")?.optString("handle").orEmpty(),
                role = json.optJSONObject("user")?.optString("role").orEmpty().ifBlank { "trainee" }
            )
        }

    suspend fun fetchWidgetData(deviceToken: String): JSONObject =
        withContext(Dispatchers.IO) {
            request("/api/data/widget_device", "GET", bearerToken = deviceToken)
        }

    suspend fun fetchCoachWidgetData(deviceToken: String): JSONObject =
        withContext(Dispatchers.IO) {
            request("/api/data/coach_widget", "GET", bearerToken = deviceToken)
        }

    suspend fun revokeDeviceToken(deviceToken: String) {
        withContext(Dispatchers.IO) {
            request("/api/auth/device_revoke", "POST", bearerToken = deviceToken)
        }
    }

    private fun request(
        path: String,
        method: String,
        body: String? = null,
        bearerToken: String? = null
    ): JSONObject {
        val connection = (URL(BuildConfig.API_BASE_URL + path).openConnection()
            as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 15_000
            readTimeout = 20_000
            setRequestProperty("Accept", "application/json")
            setRequestProperty("Cache-Control", "no-store")
            if (body != null) {
                doOutput = true
                setRequestProperty("Content-Type", "application/json; charset=utf-8")
            }
            if (bearerToken != null) setRequestProperty("Authorization", "Bearer $bearerToken")
        }

        try {
            if (body != null) {
                connection.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
            }
            val status = connection.responseCode
            val stream = if (status in 200..299) connection.inputStream else connection.errorStream
            val responseText = stream?.use { input ->
                BufferedReader(InputStreamReader(input, Charsets.UTF_8)).use { it.readText() }
            }.orEmpty()
            val json = if (responseText.isBlank()) JSONObject() else JSONObject(responseText)

            if (status !in 200..299 || json.optBoolean("ok") == false) {
                throw DeviceApiException(
                    status,
                    json.optString("error").ifBlank { "ECPC service returned HTTP $status" }
                )
            }
            return json
        } finally {
            connection.disconnect()
        }
    }
}

class DeviceApiException(val statusCode: Int, message: String) : Exception(message)
