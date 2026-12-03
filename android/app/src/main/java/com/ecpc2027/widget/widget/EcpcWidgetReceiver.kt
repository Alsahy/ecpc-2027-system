package com.ecpc2027.widget.widget

import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.Context
import android.widget.RemoteViews
import com.ecpc2027.widget.R
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

class EcpcWidgetReceiver : AppWidgetProvider() {
    override fun onUpdate(
        context: Context,
        appWidgetManager: AppWidgetManager,
        appWidgetIds: IntArray
    ) {
        val loading = RemoteViews(
            context.packageName,
            com.ecpc2027.widget.R.layout.ecpc_widget_layout
        ).apply {
            setTextViewText(R.id.widget_title, "ECPC 2027")
            setTextViewText(R.id.widget_message, "جارٍ تحميل بياناتك...")
            setViewVisibility(R.id.widget_message, android.view.View.VISIBLE)
        }
        appWidgetIds.forEach { appWidgetManager.updateAppWidget(it, loading) }

        val pendingResult = goAsync()
        CoroutineScope(SupervisorJob() + Dispatchers.IO).launch {
            try {
                EcpcWidgetUpdater.update(context, appWidgetIds)
            } finally {
                pendingResult.finish()
            }
        }
    }
}
