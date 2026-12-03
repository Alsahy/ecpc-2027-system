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

object CoachWidgetUpdater {
    private const val DASHBOARD_URL = "https://ecpc-2027-system.vercel.app/coach-x7k9m2.html"
    suspend fun updateAll(context: Context) {
        val manager = AppWidgetManager.getInstance(context)
        update(context, manager.getAppWidgetIds(ComponentName(context, CoachWidgetReceiver::class.java)))
    }
    suspend fun update(context: Context, ids: IntArray) {
        if (ids.isEmpty()) return
        val snapshot = try { CoachWidgetCacheStore.read(context) } catch (_: Exception) { null }
        val manager = AppWidgetManager.getInstance(context)
        ids.forEach { id ->
            val expanded = manager.getAppWidgetOptions(id)
                .getInt(AppWidgetManager.OPTION_APPWIDGET_MIN_HEIGHT) >= 190
            manager.updateAppWidget(id, buildRemoteViews(context, snapshot, id, expanded))
        }
    }
    private fun buildRemoteViews(context: Context, snapshot: org.json.JSONObject?, widgetId: Int, expanded: Boolean): RemoteViews {
        val views = RemoteViews(context.packageName, R.layout.ecpc_coach_widget_layout)
        val connected = snapshot?.optBoolean("ok") == true
        val summary = snapshot?.optJSONObject("summary")
        val attention = snapshot?.optJSONArray("attention")
        val dashboard = PendingIntent.getActivity(
            context, widgetId + 19000, Intent(Intent.ACTION_VIEW, Uri.parse(DASHBOARD_URL)),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        views.setOnClickPendingIntent(R.id.coach_widget_heading, dashboard)
        views.setOnClickPendingIntent(R.id.coach_widget_attention, dashboard)
        applyTheme(context, views)
        if (!connected) {
            views.setTextViewText(R.id.coach_widget_status, snapshot?.optString("message").orEmpty().ifBlank { "اربط حساب Coach لعرض متابعة الفريق" })
            views.setViewVisibility(R.id.coach_widget_metrics, View.GONE)
            views.setViewVisibility(R.id.coach_widget_attention, View.GONE)
            return views
        }
        views.setTextViewText(R.id.coach_widget_status, "متابعة الالتزام · ${snapshot?.optString("generated_on").orEmpty()}")
        views.setViewVisibility(R.id.coach_widget_metrics, View.VISIBLE)
        views.setTextViewText(R.id.coach_widget_total, summary?.optInt("total_trainees", 0).toString())
        views.setTextViewText(R.id.coach_widget_solved, summary?.optInt("solved_today", 0).toString())
        views.setTextViewText(R.id.coach_widget_attention_count, summary?.optInt("needs_attention", 0).toString())
        views.setTextViewText(R.id.coach_widget_overdue, "متأخرة: ${summary?.optInt("overdue_tasks", 0) ?: 0}")
        views.setTextViewText(R.id.coach_widget_team_tasks, "مهام الفريق المفتوحة: ${summary?.optInt("pending_team_tasks", 0) ?: 0}")
        if (!expanded) {
            views.setViewVisibility(R.id.coach_widget_attention, View.GONE)
        } else {
            views.setViewVisibility(R.id.coach_widget_attention, View.VISIBLE)
            bindAlert(views, R.id.coach_widget_alert_1, attention?.optJSONObject(0))
            bindAlert(views, R.id.coach_widget_alert_2, attention?.optJSONObject(1))
        }
        return views
    }
    private fun bindAlert(views: RemoteViews, viewId: Int, alert: org.json.JSONObject?) {
        if (alert == null) { views.setViewVisibility(viewId, View.GONE); return }
        val name = alert.optString("name").ifBlank { "متدرب" }
        val reason = when (alert.optString("type")) {
            "multiple_overdue" -> "مهام متأخرة: ${alert.optInt("count", 0)}"
            "due_today_not_solved" -> "مستحق اليوم دون حل مسجل"
            else -> alert.optString("reason")
        }
        views.setTextViewText(viewId, "$name · $reason")
        views.setViewVisibility(viewId, View.VISIBLE)
    }
    private fun applyTheme(context: Context, views: RemoteViews) {
        val dark = WidgetThemeStore.isDark(context)
        val background = if (dark) 0xFF101827.toInt() else 0xFFF3F5F8.toInt()
        val primary = if (dark) 0xFFF3F4F6.toInt() else 0xFF182230.toInt()
        val secondary = if (dark) 0xFFD6A83B.toInt() else 0xFF946A12.toInt()
        val muted = if (dark) 0xFFAAB5C5.toInt() else 0xFF64748B.toInt()
        views.setInt(R.id.coach_widget_root, "setBackgroundColor", background)
        views.setTextColor(R.id.coach_widget_heading, primary)
        views.setTextColor(R.id.coach_widget_status, muted)
        views.setTextColor(R.id.coach_widget_total, primary)
        views.setTextColor(R.id.coach_widget_solved, primary)
        views.setTextColor(R.id.coach_widget_attention_count, secondary)
        views.setTextColor(R.id.coach_widget_overdue, secondary)
        views.setTextColor(R.id.coach_widget_team_tasks, muted)
        views.setTextColor(R.id.coach_widget_alert_1, primary)
        views.setTextColor(R.id.coach_widget_alert_2, primary)
    }
}
