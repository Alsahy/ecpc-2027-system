package com.ecpc2027.widget

import androidx.activity.ComponentActivity
import android.os.Bundle
import android.view.Gravity
import android.view.ViewGroup
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import androidx.credentials.CredentialManager
import androidx.credentials.CustomCredential
import androidx.credentials.GetCredentialRequest
import androidx.lifecycle.lifecycleScope
import androidx.glance.appwidget.updateAll
import com.ecpc2027.widget.auth.DeviceTokenStore
import com.ecpc2027.widget.data.DeviceApi
import com.ecpc2027.widget.widget.EcpcHomeWidget
import com.ecpc2027.widget.widget.WidgetCacheStore
import com.ecpc2027.widget.widget.WidgetRefreshScheduler
import com.google.android.libraries.identity.googleid.GetGoogleIdOption
import com.google.android.libraries.identity.googleid.GoogleIdTokenCredential
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    private lateinit var status: TextView
    private lateinit var loginButton: Button
    private lateinit var logoutButton: Button
    private lateinit var refreshButton: Button

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        renderScreen()
        refreshSessionStatus()
    }

    private fun renderScreen() {
        status = TextView(this).apply {
            text = "جارٍ التحقق من حالة تسجيل الدخول..."
            textSize = 16f
            gravity = Gravity.CENTER
        }
        loginButton = Button(this).apply {
            text = "تسجيل الدخول باستخدام Google"
            setOnClickListener { signIn() }
        }
        refreshButton = Button(this).apply {
            text = "تحديث بيانات الـ Widget الآن"
            setOnClickListener {
                WidgetRefreshScheduler.refreshNow(this@MainActivity)
                status.text = "تم طلب تحديث البيانات."
            }
            visibility = android.view.View.GONE
        }
        logoutButton = Button(this).apply {
            text = "تسجيل الخروج من هذا الجهاز"
            setOnClickListener { signOut() }
            visibility = android.view.View.GONE
        }

        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(28, 28, 28, 28)
            addView(
                TextView(this@MainActivity).apply {
                    text = "ECPC 2027"
                    textSize = 26f
                    gravity = Gravity.CENTER
                },
                ViewGroup.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT
                )
            )
            addView(status)
            addView(loginButton)
            addView(refreshButton)
            addView(logoutButton)
        }
        setContentView(content)
    }

    private fun refreshSessionStatus() {
        lifecycleScope.launch {
            try {
                val token = DeviceTokenStore.read(this@MainActivity)
                val signedIn = !token.isNullOrBlank()
                status.text = if (signedIn) {
                    "تم ربط هذا الجهاز بحساب ECPC."
                } else {
                    "سجّل الدخول لإضافة Widget خاص بحسابك."
                }
                loginButton.visibility = if (signedIn) android.view.View.GONE else android.view.View.VISIBLE
                refreshButton.visibility = if (signedIn) android.view.View.VISIBLE else android.view.View.GONE
                logoutButton.visibility = if (signedIn) android.view.View.VISIBLE else android.view.View.GONE
                if (signedIn) WidgetRefreshScheduler.schedule(this@MainActivity)
            } catch (_: Exception) {
                DeviceTokenStore.clear(this@MainActivity)
                status.text = "تعذّر قراءة بيانات الدخول المحفوظة. سجّل الدخول مرة أخرى."
                loginButton.visibility = android.view.View.VISIBLE
                refreshButton.visibility = android.view.View.GONE
                logoutButton.visibility = android.view.View.GONE
            }
        }
    }

    private fun signIn() {
        if (BuildConfig.GOOGLE_WEB_CLIENT_ID.isBlank()) {
            status.text = "إعداد Google OAuth غير مكتمل. يلزم ضبط Web Client ID أولًا."
            return
        }

        loginButton.isEnabled = false
        status.text = "جارٍ فتح تسجيل الدخول..."
        lifecycleScope.launch {
            try {
                val googleOption = GetGoogleIdOption.Builder()
                    .setServerClientId(BuildConfig.GOOGLE_WEB_CLIENT_ID)
                    .setFilterByAuthorizedAccounts(false)
                    .setAutoSelectEnabled(false)
                    .build()
                val request = GetCredentialRequest.Builder()
                    .addCredentialOption(googleOption)
                    .build()
                val result = CredentialManager.create(this@MainActivity)
                    .getCredential(this@MainActivity, request)

                val credential = result.credential
                if (
                    credential !is CustomCredential ||
                    credential.type != GoogleIdTokenCredential.TYPE_GOOGLE_ID_TOKEN_CREDENTIAL
                ) {
                    error("لم يتم استلام Google ID Token صالح.")
                }

                val googleCredential = GoogleIdTokenCredential.createFrom(credential.data)
                val tokenResponse = DeviceApi.issueDeviceToken(googleCredential.idToken)
                DeviceTokenStore.save(this@MainActivity, tokenResponse.accessToken)
                WidgetRefreshScheduler.schedule(this@MainActivity)
                status.text = "أهلًا " + tokenResponse.name.ifBlank { "بك" } + "، تم ربط الجهاز بنجاح."
                refreshSessionStatus()
            } catch (error: Exception) {
                status.text = error.message ?: "فشل تسجيل الدخول. حاول مرة أخرى."
            } finally {
                loginButton.isEnabled = true
            }
        }
    }

    private fun signOut() {
        logoutButton.isEnabled = false
        status.text = "جارٍ إلغاء ربط الجهاز..."
        lifecycleScope.launch {
            try {
                val token = DeviceTokenStore.read(this@MainActivity)
                var revocationConfirmed = true

                if (!token.isNullOrBlank()) {
                    try {
                        DeviceApi.revokeDeviceToken(token)
                    } catch (_: Exception) {
                        revocationConfirmed = false
                    }
                }

                // Always remove local credentials, even if the server is unreachable.
                DeviceTokenStore.clear(this@MainActivity)
                WidgetRefreshScheduler.cancel(this@MainActivity)
                WidgetCacheStore.clear(this@MainActivity)
                EcpcHomeWidget().updateAll(this@MainActivity)

                loginButton.visibility = android.view.View.VISIBLE
                refreshButton.visibility = android.view.View.GONE
                logoutButton.visibility = android.view.View.GONE
                status.text = if (revocationConfirmed) {
                    "تم تسجيل الخروج وإلغاء ربط الجهاز."
                } else {
                    "تم تسجيل الخروج من الجهاز، لكن تعذّر تأكيد إلغاء التوكن على الخادم."
                }
            } catch (error: Exception) {
                status.text = error.message ?: "تعذّر حذف بيانات الربط من الجهاز."
            } finally {
                logoutButton.isEnabled = true
            }
        }
    }
}
