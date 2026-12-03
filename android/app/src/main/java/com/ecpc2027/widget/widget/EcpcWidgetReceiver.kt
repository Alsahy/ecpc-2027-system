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
        val loading = RemoteViews(context.packageName, R.layout.ecpc_widget_layout).apply {
            setViewVisibility(R.id.widget_task_list, android.view.View.GONE)
            setViewVisibility(R.id.widget_empty, android.view.View.VISIBLE)
            setTextViewText(R.id.widget_empty, "جارٍ تحميل المهام...")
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