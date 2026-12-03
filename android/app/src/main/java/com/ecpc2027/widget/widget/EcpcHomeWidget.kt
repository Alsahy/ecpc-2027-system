package com.ecpc2027.widget.widget

import android.content.Context
import android.graphics.Color
import androidx.compose.runtime.Composable
import androidx.compose.ui.unit.dp
import androidx.glance.GlanceId
import androidx.glance.GlanceModifier
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.provideContent
import androidx.glance.background
import androidx.glance.layout.Alignment
import androidx.glance.layout.Column
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.padding
import androidx.glance.text.Text
import androidx.glance.text.TextStyle
import androidx.glance.unit.ColorProvider

private data class WidgetTask(
    val name: String,
    val deadline: String,
    val overdue: Boolean
)

class EcpcHomeWidget : GlanceAppWidget() {
    override suspend fun provideGlance(context: Context, id: GlanceId) {
        val snapshot = try {
            WidgetCacheStore.read(context)
        } catch (_: Exception) {
            null
        }

        val user = snapshot?.optJSONObject("user")
        val summary = snapshot?.optJSONObject("summary")
        val tasksJson = snapshot?.optJSONArray("tasks")
        val tasks = buildList {
            if (tasksJson != null) {
                for (index in 0 until minOf(tasksJson.length(), 4)) {
                    val task = tasksJson.optJSONObject(index) ?: continue
                    add(
                        WidgetTask(
                            name = task.optString("name").ifBlank { "مهمة" },
                            deadline = task.optString("deadline"),
                            overdue = task.optBoolean("is_overdue")
                        )
                    )
                }
            }
        }

        val connected = snapshot?.optBoolean("ok") == true
        val errorMessage = snapshot?.optString("message").orEmpty()
        val name = user?.optString("name").orEmpty()
        val team = user?.optString("team_name").orEmpty()
        val open = summary?.optInt("open", 0) ?: 0
        val overdue = summary?.optInt("overdue", 0) ?: 0
        val dueToday = summary?.optInt("due_today", 0) ?: 0

        provideContent {
            WidgetContent(
                connected = connected,
                errorMessage = errorMessage,
                name = name,
                team = team,
                open = open,
                overdue = overdue,
                dueToday = dueToday,
                tasks = tasks
            )
        }
    }
}

@Composable
private fun WidgetContent(
    connected: Boolean,
    errorMessage: String,
    name: String,
    team: String,
    open: Int,
    overdue: Int,
    dueToday: Int,
    tasks: List<WidgetTask>
) {
    Column(
        modifier = GlanceModifier
            .fillMaxSize()
            .background(ColorProvider(Color.rgb(8, 15, 29)))
            .padding(14.dp),
        verticalAlignment = Alignment.Vertical.Top,
        horizontalAlignment = Alignment.Horizontal.Start
    ) {
        Text(
            text = "ECPC 2027",
            style = TextStyle(color = ColorProvider(Color.rgb(0, 220, 240)))
        )

        if (!connected) {
            Text(
                text = errorMessage.ifBlank {
                    "افتح تطبيق ECPC واضغط تحديث البيانات."
                },
                style = TextStyle(color = ColorProvider(Color.WHITE))
            )
        } else {
            Text(
                text = name.ifBlank { "متدرب ECPC" },
                style = TextStyle(color = ColorProvider(Color.WHITE))
            )
            if (team.isNotBlank()) {
                Text(
                    text = "الفريق: $team",
                    style = TextStyle(color = ColorProvider(Color.LTGRAY))
                )
            }
            Text(
                text = "مفتوحة: $open   |   متأخرة: $overdue   |   اليوم: $dueToday",
                style = TextStyle(color = ColorProvider(Color.WHITE))
            )
            if (tasks.isEmpty()) {
                Text(
                    text = "لا توجد مهام مفتوحة حاليًا.",
                    style = TextStyle(color = ColorProvider(Color.LTGRAY))
                )
            } else {
                tasks.forEach { task ->
                    Text(
                        text = (if (task.overdue) "• متأخرة: " else "• ") +
                            task.name +
                            if (task.deadline.isNotBlank()) " — " + task.deadline else "",
                        style = TextStyle(
                            color = ColorProvider(
                                if (task.overdue) Color.rgb(255, 130, 130) else Color.WHITE
                            )
                        )
                    )
                }
            }
        }
    }
}
