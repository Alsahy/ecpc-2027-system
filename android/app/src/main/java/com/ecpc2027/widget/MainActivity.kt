package com.ecpc2027.widget

import android.appwidget.AppWidgetManager
import android.content.Intent
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.credentials.CredentialManager
import androidx.credentials.CustomCredential
import androidx.credentials.GetCredentialRequest
import androidx.lifecycle.lifecycleScope
import com.ecpc2027.widget.auth.DeviceTokenStore
import com.ecpc2027.widget.data.DeviceApi
import com.ecpc2027.widget.widget.CoachWidgetUpdater
import com.ecpc2027.widget.widget.EcpcWidgetUpdater
import com.ecpc2027.widget.widget.WidgetCacheStore
import com.ecpc2027.widget.widget.CoachWidgetCacheStore
import com.ecpc2027.widget.widget.WidgetRefreshScheduler
import com.ecpc2027.widget.widget.WidgetThemeStore
import com.google.android.libraries.identity.googleid.GetGoogleIdOption
import com.google.android.libraries.identity.googleid.GoogleIdTokenCredential
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    private lateinit var status: TextView
    private lateinit var loginButton: Button
    private lateinit var doneButton: Button
    private lateinit var darkButton: Button
    private lateinit var lightButton: Button
    private lateinit var systemButton: Button
    private lateinit var logoutButton: Button
    private var widgetId: Int = AppWidgetManager.INVALID_APPWIDGET_ID

    private val isWidgetSetup: Boolean
        get() = widgetId != AppWidgetManager.INVALID_APPWIDGET_ID

    private val isCoachWidgetSetup: Boolean
        get() = isWidgetSetup &&
            AppWidgetManager.getInstance(this).getAppWidgetInfo(widgetId)
                ?.provider?.className == "$packageName.widget.CoachWidgetReceiver"

    private val expectedRole: String
        get() = if (isCoachWidgetSetup) "coach" else "trainee"

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        widgetId = intent.getIntExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, AppWidgetManager.INVALID_APPWIDGET_ID)
        if (isWidgetSetup) setResult(RESULT_CANCELED)
        renderScreen()
        refreshSessionStatus()
    }

    private fun renderScreen() {
        status = TextView(this).apply {
            text = "جارٍ التحقق من حالة الربط..."
            textSize = 14f
            gravity = Gravity.CENTER
            setTextColor(0xFF64748B.toInt())
        }
        loginButton = Button(this).apply {
            text = "ربط حساب Google"
            setOnClickListener { signIn() }
        }
        darkButton = Button(this).apply { text = "Dark"; setOnClickListener { chooseTheme(WidgetThemeStore.DARK) } }
        lightButton = Button(this).apply { text = "Light"; setOnClickListener { chooseTheme(WidgetThemeStore.LIGHT) } }
        systemButton = Button(this).apply { text = "System"; setOnClickListener { chooseTheme(WidgetThemeStore.SYSTEM) } }
        doneButton = Button(this).apply {
            text = if (isWidgetSetup) "إضافة الويدجيت" else "تم"
            setOnClickListener {
                lifecycleScope.launch {
                    WidgetRefreshScheduler.refreshNow(this@MainActivity)
                    completeWidgetConfiguration()
                }
            }
            visibility = if (isWidgetSetup) View.GONE else View.VISIBLE
        }
        logoutButton = Button(this).apply {
            text = "إلغاء ربط الحساب من هذا الجهاز"
            setOnClickListener { signOut() }
            visibility = View.GONE
        }
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(28, 28, 28, 28)
            addView(TextView(this@MainActivity).apply {
                text = when {
                    isCoachWidgetSetup -> "إعداد ECPC Coach Widget"
                    isWidgetSetup -> "إعداد ECPC Trainee Widget"
                    else -> "إعدادات ECPC Widget"
                }
                textSize = 22f
                gravity = Gravity.CENTER
                setTextColor(0xFF182230.toInt())
            }, matchWidth())
            addView(TextView(this@MainActivity).apply {
                text = "اختار المظهر"; textSize = 14f; gravity = Gravity.CENTER
                setPadding(0, 22, 0, 4); setTextColor(0xFF64748B.toInt())
            }, matchWidth())
            addView(systemButton, matchWidth())
            addView(darkButton, matchWidth())
            addView(lightButton, matchWidth())
            addView(status, matchWidth())
            addView(loginButton, matchWidth())
            addView(doneButton, matchWidth())
            addView(logoutButton, matchWidth())
        }
        setContentView(content)
        updateThemeButtons()
    }

    private fun matchWidth() = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)

    private fun chooseTheme(theme: String) {
        WidgetThemeStore.set(this, theme)
        updateThemeButtons()
        lifecycleScope.launch {
            EcpcWidgetUpdater.updateAll(this@MainActivity)
            CoachWidgetUpdater.updateAll(this@MainActivity)
        }
    }

    private fun updateThemeButtons() {
        val selected = WidgetThemeStore.get(this)
        systemButton.isEnabled = selected != WidgetThemeStore.SYSTEM
        darkButton.isEnabled = selected != WidgetThemeStore.DARK
        lightButton.isEnabled = selected != WidgetThemeStore.LIGHT
    }

    private fun refreshSessionStatus() {
        lifecycleScope.launch {
            val token = try { DeviceTokenStore.read(this@MainActivity) } catch (_: Exception) { null }
            val role = try { DeviceTokenStore.readRole(this@MainActivity) } catch (_: Exception) { "trainee" }
            val signedIn = !token.isNullOrBlank()
            val roleMatches = !isWidgetSetup || role == expectedRole
            status.text = when {
                !signedIn -> "اربط حساب Google لعرض بيانات الويدجيت."
                !roleMatches -> "الحساب الحالي من نوع مختلف. ألغِ الربط ثم استخدم حساب ${if (expectedRole == "coach") "Coach" else "Trainee"}."
                role == "coach" -> "حساب Coach مربوط. الويدجيت جاهزة لمتابعة الفرق المخصصة لك."
                else -> "الحساب مربوط. الويدجيت جاهزة لعرض مهامك."
            }
            loginButton.visibility = if (!signedIn) View.VISIBLE else View.GONE
            logoutButton.visibility = if (signedIn) View.VISIBLE else View.GONE
            if (signedIn && roleMatches) {
                WidgetRefreshScheduler.schedule(this@MainActivity)
                if (isWidgetSetup) doneButton.visibility = View.VISIBLE
            } else doneButton.visibility = View.GONE
        }
    }

    private fun signIn() {
        if (BuildConfig.GOOGLE_WEB_CLIENT_ID.isBlank()) {
            status.text = "إعداد Google OAuth غير مكتمل."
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
                val request = GetCredentialRequest.Builder().addCredentialOption(googleOption).build()
                val result = CredentialManager.create(this@MainActivity).getCredential(this@MainActivity, request)
                val credential = result.credential
                if (credential !is CustomCredential || credential.type != GoogleIdTokenCredential.TYPE_GOOGLE_ID_TOKEN_CREDENTIAL) {
                    error("لم يتم استلام Google ID Token صالح.")
                }
                val googleCredential = GoogleIdTokenCredential.createFrom(credential.data)
                val tokenResponse = DeviceApi.issueDeviceToken(googleCredential.idToken)
                if (isWidgetSetup && tokenResponse.role != expectedRole) error("نوع الحساب لا يطابق نوع الويدجيت المطلوب.")
                DeviceTokenStore.save(this@MainActivity, tokenResponse.accessToken, tokenResponse.role)
                if (tokenResponse.role == "coach") {
                    WidgetCacheStore.clear(this@MainActivity)
                    EcpcWidgetUpdater.updateAll(this@MainActivity)
                } else {
                    CoachWidgetCacheStore.clear(this@MainActivity)
                    CoachWidgetUpdater.updateAll(this@MainActivity)
                }
                WidgetRefreshScheduler.schedule(this@MainActivity)
                status.text = if (tokenResponse.role == "coach") "تم ربط حساب Coach بنجاح." else "تم ربط حساب المتدرب بنجاح."
                loginButton.visibility = View.GONE
                logoutButton.visibility = if (isWidgetSetup) View.GONE else View.VISIBLE
                if (isWidgetSetup) doneButton.visibility = View.VISIBLE
                if (tokenResponse.role == "coach") CoachWidgetUpdater.updateAll(this@MainActivity)
                else EcpcWidgetUpdater.updateAll(this@MainActivity)
            } catch (error: Exception) {
                status.text = error.message ?: "فشل تسجيل الدخول. حاول مرة أخرى."
            } finally { loginButton.isEnabled = true }
        }
    }

    private fun completeWidgetConfiguration() {
        if (isWidgetSetup) {
            setResult(RESULT_OK, Intent().putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, widgetId))
        }
        finish()
    }

    private fun signOut() {
        logoutButton.isEnabled = false
        status.text = "جارٍ إلغاء ربط الجهاز..."
        lifecycleScope.launch {
            try {
                val token = DeviceTokenStore.read(this@MainActivity)
                if (!token.isNullOrBlank()) try { DeviceApi.revokeDeviceToken(token) } catch (_: Exception) { }
                DeviceTokenStore.clear(this@MainActivity)
                WidgetRefreshScheduler.cancel(this@MainActivity)
                WidgetCacheStore.clear(this@MainActivity)
                CoachWidgetCacheStore.clear(this@MainActivity)
                EcpcWidgetUpdater.updateAll(this@MainActivity)
                CoachWidgetUpdater.updateAll(this@MainActivity)
                status.text = "تم إلغاء ربط الحساب من هذا الجهاز."
                loginButton.visibility = View.VISIBLE
                logoutButton.visibility = View.GONE
                doneButton.visibility = View.GONE
            } catch (error: Exception) {
                status.text = error.message ?: "تعذّر إلغاء الربط."
            } finally { logoutButton.isEnabled = true }
        }
    }
}
