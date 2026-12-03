package com.ecpc2027.widget.widget

import android.appwidget.AppWidgetManager
import android.content.ComponentName
import android.content.Context
import android.graphics.Color
import android.widget.RemoteViews
import android.view.View
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import com.ecpc2027.widget.R

object EcpcWidgetUpdater {
    suspend fun updateAll(context: Context) {
        val manager = AppWidgetManager.getInstance(context)
        val component = ComponentName(context, EcpcWidgetReceiver::class.java)
        val ids = manager.getAppWidgetIds(component)
        update(context, ids)
    }

    suspend fun update(context: Context, ids: IntArray) {
        if (ids.isEmpty()) return

        val snapshot = try {
            WidgetCacheStore.read(context)
        } catch (_: Exception) {
            null
        }

        val views = buildRemoteViews(context, snapshot)
        withContext(Dispatchers.Main.immediate) {
            val manager = AppWidgetManager.getInstance(context)
            ids.forEach { manager.updateAppWidget(it, views) }
        }
    }

    private fun buildRemoteViews(context: Context, snapshot: JSONObject?): RemoteViews {
        val views = RemoteViews(context.packageName, com.ecpc2027.widget.R.layout.ecpc_widget_layout)
        val data = snapshot ?: JSONObject()
        val connected = data.optBoolean("ok")

        views.setTextViewText(R.id.widget_title, "ECPC 2027")

        if (!connected) {
            views.setViewVisibility(R.id.widget_message, View.VISIBLE)
            views.setTextViewText(
                R.id.widget_message,
                snapshot?.optString("message").orEmpty().ifBlank {
                    "افتح تطبيق ECPC واضغط تحديث البيانات."
                }
            )
            setVisible(views, false)
            return views
        }

        views.setViewVisibility(R.id.widget_message, View.GONE)
        setVisible(views, true)

        val user = data.optJSONObject("user")
        val summary = data.optJSONObject("summary")
        views.setTextViewText(
            R.id.widget_name,
            user?.optString("name").orEmpty().ifBlank { "متدرب ECPC" }
        )

        val team = user?.optString("team_name").orEmpty()
        views.setTextViewText(
            R.id.widget_team,
            if (team.isBlank()) "" else "الفريق: $team"
        )
        views.setViewVisibility(
            R.id.widget_team,
            if (team.isBlank()) View.GONE else View.VISIBLE
        )

        val open = summary?.optInt("open", 0) ?: 0
        val overdue = summary?.optInt("overdue", 0) ?: 0
        val dueToday = summary?.optInt("due_today", 0) ?: 0
        views.setTextViewText(
            R.id.widget_summary,
            "مفتوحة: $open   |   متأخرة: $overdue   |   اليوم: $dueToday"
        )

        val tasks = data.optJSONArray("tasks")
        val taskIds = intArrayOf(
            R.id.widget_task_1,
            R.id.widget_task_2,
            R.id.widget_task_3,
            R.id.widget_task_4
        )

        taskIds.forEachIndexed { index, viewId ->
            val task = tasks?.optJSONObject(index)
            if (task == null) {
                views.setViewVisibility(viewId, View.GONE)
            } else {
                val name = task.optString("name").ifBlank { "مهمة" }
                val deadline = task.optString("deadline")
                val isOverdue = task.optBoolean("is_overdue")
                val prefix = if (isOverdue) "• متأخرة: " else "• "
                val suffix = if (deadline.isBlank()) "" else " — $deadline"
                views.setTextViewText(viewId, prefix + name + suffix)
                views.setTextColor(
                    viewId,
                    if (isOverdue) Color.rgb(255, 130, 130) else Color.WHITE
                )
                views.setViewVisibility(viewId, View.VISIBLE)
            }
        }

        return views
    }

    private fun setVisible(views: RemoteViews, visible: Boolean) {
        val visibility = if (visible) View.VISIBLE else View.GONE
        intArrayOf(
            R.id.widget_name,
            R.id.widget_team,
            R.id.widget_summary,
            R.id.widget_task_1,
            R.id.widget_task_2,
            R.id.widget_task_3,
            R.id.widget_task_4
        ).forEach { views.setViewVisibility(it, visibility) }
    }
}
