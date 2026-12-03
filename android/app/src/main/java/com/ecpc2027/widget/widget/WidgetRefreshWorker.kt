package com.ecpc2027.widget.widget

import android.content.Context
import androidx.glance.appwidget.updateAll
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import com.ecpc2027.widget.auth.DeviceTokenStore
import com.ecpc2027.widget.data.DeviceApi
import com.ecpc2027.widget.data.DeviceApiException

class WidgetRefreshWorker(
    appContext: Context,
    params: WorkerParameters
) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        val token = try {
            DeviceTokenStore.read(applicationContext)
        } catch (_: Exception) {
            null
        }

        if (token.isNullOrBlank()) {
            WidgetCacheStore.saveError(
                applicationContext,
                "افتح التطبيق وسجّل الدخول لعرض بياناتك."
            )
            EcpcHomeWidget().updateAll(applicationContext)
            return Result.success()
        }

        return try {
            val response = DeviceApi.fetchWidgetData(token)
            WidgetCacheStore.save(applicationContext, response.toString())
            EcpcHomeWidget().updateAll(applicationContext)
            Result.success()
        } catch (error: DeviceApiException) {
            if (error.statusCode == 401 || error.statusCode == 403) {
                WidgetCacheStore.saveError(
                    applicationContext,
                    "انتهت صلاحية الربط. افتح التطبيق وسجّل الدخول مجددًا."
                )
                EcpcHomeWidget().updateAll(applicationContext)
                Result.success()
            } else {
                Result.retry()
            }
        } catch (_: Exception) {
            Result.retry()
        }
    }
}
