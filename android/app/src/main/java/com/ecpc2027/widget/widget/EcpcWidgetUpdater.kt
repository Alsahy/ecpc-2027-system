package com.ecpc2027.widget.widget

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.view.View
import android.widget.RemoteViews
import com.ecpc2027.widget.MainActivity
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
        withContext(Dispatchers.Main.immediate) {
            val manager = AppWidgetManager.getInstance(context)
            ids.forEach { id ->
                manager.updateAppWidget(id, buildRemoteViews(context, snapshot, id))
            }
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

        applyTheme(context, views, cardIds, titleIds, timeIds)

        val settingsIntent = Intent(context, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        val settingsPending = PendingIntent.getActivity(
            context, widgetId + 9000, settingsIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        views.setOnClickPendingIntent(R.id.widget_heading, settingsPending)

        if (!connected) {
            views.setViewVisibility(R.id.widget_task_list, View.GONE)
            views.setViewVisibility(R.id.widget_empty, View.VISIBLE)
            views.setTextViewText(
                R.id.widget_empty,
                snapshot?.optString("message").orEmpty().ifBlank {
                    "أضف الويدجيت وسجّل الدخول لعرض مهامك"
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

            // The API exposes task links as an array named "urls" (from Notion URL rollups).
            val urls = task.optJSONArray("urls")
            val link = sequenceOf(
                urls?.optString(0).orEmpty(),
                task.optString("url"),
                task.optString("task_url"),
                task.optString("link")
            ).firstOrNull { it.startsWith("https://") || it.startsWith("http://") }

            if (link != null) {
                val openIntent = Intent(Intent.ACTION_VIEW, Uri.parse(link))
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                val pending = PendingIntent.getActivity(
                    context,
                    widgetId * 100 + index,
                    openIntent,
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
                )
                views.setOnClickPendingIntent(cardIds[index], pending)
            } else {
                views.setOnClickPendingIntent(cardIds[index], null)
            }
            views.setViewVisibility(cardIds[index], View.VISIBLE)
        }
        return views
    }

    private fun applyTheme(
        context: Context,
        views: RemoteViews,
        cards: IntArray,
        titles: IntArray,
        times: IntArray
    ) {
        val dark = WidgetThemeStore.isDark(context)
        val background = if (dark) 0xFF101827.toInt() else 0xFFF3F5F8.toInt()
        val card = if (dark) 0xFF192538.toInt() else 0xFFFFFFFF.toInt()
        val border = if (dark) 0xFF26364C.toInt() else 0xFFE0E5EC.toInt()
        val primary = if (dark) 0xFFF3F4F6.toInt() else 0xFF182230.toInt()
        val secondary = if (dark) 0xFFD6A83B.toInt() else 0xFF946A12.toInt()
        val muted = if (dark) 0xFFAAB5C5.toInt() else 0xFF64748B.toInt()

        views.setInt(R.id.widget_root, "setBackgroundColor", background)
        views.setTextColor(R.id.widget_heading, primary)
        views.setTextColor(R.id.widget_empty, muted)
        cards.forEach { views.setInt(it, "setBackgroundResource", if (dark) R.drawable.ecpc_widget_task_card else R.drawable.ecpc_widget_task_card_light) }
        titles.forEach { views.setTextColor(it, primary) }
        times.forEach { views.setTextColor(it, secondary) }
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