package com.ecpc2027.widget.widget

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.view.View
import android.widget.RemoteViews
import com.ecpc2027.widget.R
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Locale
import java.util.TimeZone

object EcpcWidgetUpdater {
    suspend fun updateAll(context: Context) {
        val manager = AppWidgetManager.getInstance(context)
        val component = ComponentName(context, EcpcWidgetReceiver::class.java)
        update(context, manager.getAppWidgetIds(component))
    }

    suspend fun update(context: Context, ids: IntArray) {
        if (ids.isEmpty()) return
        val snapshot = try {
            WidgetCacheStore.read(context)
        } catch (_: Exception) {
            null
        }
        val views = buildRemoteViews(context, snapshot, ids.first())
        withContext(Dispatchers.Main.immediate) {
            val manager = AppWidgetManager.getInstance(context)
            ids.forEach { manager.updateAppWidget(it, views) }
        }
    }

    private fun buildRemoteViews(context: Context, snapshot: JSONObject?, widgetId: Int): RemoteViews {
        val views = RemoteViews(context.packageName, R.layout.ecpc_widget_layout)
        val data = snapshot ?: JSONObject()
        val connected = data.optBoolean("ok")
        val tasks = data.optJSONArray("tasks")
        val cardIds = intArrayOf(
            R.id.widget_task_card_1, R.id.widget_task_card_2,
            R.id.widget_task_card_3, R.id.widget_task_card_4
        )
        val titleIds = intArrayOf(
            R.id.widget_task_title_1, R.id.widget_task_title_2,
            R.id.widget_task_title_3, R.id.widget_task_title_4
        )
        val timeIds = intArrayOf(
            R.id.widget_task_time_1, R.id.widget_task_time_2,
            R.id.widget_task_time_3, R.id.widget_task_time_4
        )

        if (!connected) {
            views.setViewVisibility(R.id.widget_task_list, View.GONE)
            views.setViewVisibility(R.id.widget_empty, View.VISIBLE)
            views.setTextViewText(
                R.id.widget_empty,
                snapshot?.optString("message").orEmpty().ifBlank {
                    "افتح التطبيق لتحديث المهام"
                }
            )
            return views
        }

        val count = minOf(tasks?.length() ?: 0, cardIds.size)
        if (count == 0) {
            views.setViewVisibility(R.id.widget_task_list, View.GONE)
            views.setViewVisibility(R.id.widget_empty, View.VISIBLE)
            views.setTextViewText(R.id.widget_empty, "مفيش مهام حالياً")
            return views
        }

        views.setViewVisibility(R.id.widget_empty, View.GONE)
        views.setViewVisibility(R.id.widget_task_list, View.VISIBLE)

        for (index in cardIds.indices) {
            val task = tasks?.optJSONObject(index)
            if (index >= count || task == null) {
                views.setViewVisibility(cardIds[index], View.GONE)
                continue
            }

            val title = task.optString("name").ifBlank {
                task.optString("title").ifBlank { "مهمة" }
            }
            val deadline = task.optString("deadline")
            val isOverdue = task.optBoolean("is_overdue")
            views.setTextViewText(titleIds[index], title)
            views.setTextViewText(
                timeIds[index],
                when {
                    deadline.isBlank() -> "بدون موعد محدد"
                    isOverdue -> "متأخرة · ${formatDeadline(deadline)}"
                    else -> "الموعد · ${formatDeadline(deadline)}"
                }
            )
            val link = task.optString("url").ifBlank {
                task.optString("task_url").ifBlank { task.optString("link") }
            }
            if (link.startsWith("https://") || link.startsWith("http://")) {
                val intent = Intent(Intent.ACTION_VIEW, Uri.parse(link))
                val pendingIntent = PendingIntent.getActivity(
                    context,
                    widgetId * 10 + index,
                    intent,
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
                )
                views.setOnClickPendingIntent(cardIds[index], pendingIntent)
            } else {
                views.setOnClickPendingIntent(cardIds[index], null)
            }
            views.setViewVisibility(cardIds[index], View.VISIBLE)
        }
        return views
    }

    private fun formatDeadline(value: String): String {
        val datePart = value.substringBefore('T').substringBefore(' ')
        return try {
            val input = SimpleDateFormat("yyyy-MM-dd", Locale.US).apply {
                isLenient = false
                timeZone = TimeZone.getTimeZone("UTC")
            }
            val date = input.parse(datePart) ?: return value
            SimpleDateFormat("dd/MM/yyyy", Locale.US).format(date)
        } catch (_: Exception) {
            value.replace('T', ' ').take(16)
        }
    }
}