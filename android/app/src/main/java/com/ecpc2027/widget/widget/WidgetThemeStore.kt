package com.ecpc2027.widget.widget

import android.content.Context

object WidgetThemeStore {
    private const val PREFS = "ecpc_widget_preferences"
    private const val KEY_THEME = "widget_theme"

    const val SYSTEM = "system"
    const val DARK = "dark"
    const val LIGHT = "light"

    fun get(context: Context): String =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString(KEY_THEME, SYSTEM) ?: SYSTEM

    fun set(context: Context, theme: String) {
        require(theme in setOf(SYSTEM, DARK, LIGHT))
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .edit().putString(KEY_THEME, theme).apply()
    }

    fun isDark(context: Context): Boolean {
        return when (get(context)) {
            DARK -> true
            LIGHT -> false
            else -> {
                val nightMode = context.resources.configuration.uiMode and
                    android.content.res.Configuration.UI_MODE_NIGHT_MASK
                nightMode == android.content.res.Configuration.UI_MODE_NIGHT_YES
            }
        }
    }
}