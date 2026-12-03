package com.ecpc2027.widget.widget

import android.content.Context
import android.graphics.Color
import androidx.compose.runtime.Composable
import androidx.compose.ui.unit.dp
import androidx.glance.GlanceId
import androidx.glance.Button
import androidx.glance.GlanceModifier
import androidx.glance.action.actionStartActivity
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.provideContent
import androidx.glance.appwidget.action.actionRunCallback
import androidx.glance.background
import androidx.glance.action.clickable
import androidx.glance.layout.Alignment
import androidx.glance.layout.Column
import androidx.glance.layout.Row
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.fillMaxWidth
import androidx.glance.layout.padding
import androidx.glance.text.Text
import androidx.glance.text.TextStyle
import androidx.glance.unit.ColorProvider
import com.ecpc2027.widget.MainActivity
import org.json.JSONObject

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
                            name = task.optString("name", "مهمة"),
                            deadline = task.optString("deadline", ""),
                            overdue = task.optBoolean("is_overdue")
                        )
                    )
                }
            }
        }
        val errorMessage = snapshot?.optString("message").orEmpty()

        provideContent {
            WidgetContent(
                name = user?.optString("name").orEmpty(),
                team = user?.optString("team_name").orEmpty(),
                open = summary?.optInt("open", 0) ?: 0,
                overdue = summary?.optInt("overdue", 0) ?: 0,
                dueToday = summary?.optInt("due_today", 0) ?: 0,
                tasks = tasks,
                errorMessage = errorMessage,
                isConnected = snapshot?.optBoolean("ok") == true
            )
        }
    }
}

@Composable
private fun WidgetContent(
    name: String,
    team: String,
    open: Int,
    overdue: Int,
    dueToday: Int,
    tasks: List<WidgetTask>,
    errorMessage: String,
    isConnected: Boolean
) {
    Column(
        modifier = GlanceModifier
            .fillMaxSize()
            .background(ColorProvider(Color.rgb(8, 15, 29)))
            .clickable(actionStartActivity<MainActivity>())
            .padding(16.dp),
        verticalAlignment = Alignment.Vertical.Top,
        horizontalAlignment = Alignment.Horizontal.Start
    ) {
        Text(
            text = "ECPC 2027",
            style = TextStyle(color = ColorProvider(Color.rgb(0, 220, 240)))
        )

        if (!isConnected) {
            Text(
                text = errorMessage.ifBlank { "افتح التطبيق لتسجيل الدخول وتحديث بياناتك." },
                style = TextStyle(color = ColorProvider(Color.WHITE))
            )
        } else {
            Text(
                text = if (name.isBlank()) "متدرب ECPC" else name,
                style = TextStyle(color = ColorProvider(Color.WHITE))
            )
            if (team.isNotBlank()) {
                Text(
                    text = team,
                    style = TextStyle(color = ColorProvider(Color.LTGRAY))
                )
            }
            Row(
                modifier = GlanceModifier.fillMaxWidth(),
                verticalAlignment = Alignment.Vertical.CenterVertically
            ) {
                Text("مفتوحة $open", style = TextStyle(color = ColorProvider(Color.WHITE)))
                Text("متأخرة $overdue", style = TextStyle(color = ColorProvider(Color.rgb(255, 100, 100))))
                Text("اليوم $dueToday", style = TextStyle(color = ColorProvider(Color.rgb(0, 220, 240))))
            }
            if (tasks.isEmpty()) {
                Text(
                    text = "لا توجد مهام مفتوحة حاليًا.",
                    style = TextStyle(color = ColorProvider(Color.LTGRAY))
                )
            } else {
                tasks.forEach { task ->
                    Text(
                        text = (if (task.overdue) "• متأخرة: " else "• ") + task.name +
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

        Button(
            text = "تحديث الآن",
            onClick = actionRunCallback<RefreshWidgetAction>()
        )
        Text(
            text = "اضغط لفتح التطبيق",
            style = TextStyle(color = ColorProvider(Color.rgb(130, 150, 170)))
        )
    }
}
