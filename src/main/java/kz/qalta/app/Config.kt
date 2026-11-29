package kz.qalta.app

import android.content.Context
import java.util.UUID

object Config {
    // Эмулятор -> ноутбук: http://10.0.2.2:8000
    // Реальный телефон: http://IP-ноутбука:8000 (оба в одной Wi-Fi сети, сервер запущен с --host 0.0.0.0)
    const val DEFAULT_BASE_URL = "http://10.0.2.2:8000"

    /** Адрес сервера хранится на телефоне и меняется в приложении (поле «Сервер мекенжайы»). */
    fun baseUrl(ctx: Context): String =
        ctx.getSharedPreferences("qalta", Context.MODE_PRIVATE).getString("base_url", null) ?: DEFAULT_BASE_URL

    fun setBaseUrl(ctx: Context, url: String) {
        var u = url.trim().trimEnd('/')
        if (u.isNotEmpty() && !u.startsWith("http")) u = "http://$u"
        val e = ctx.getSharedPreferences("qalta", Context.MODE_PRIVATE).edit()
        if (u.isEmpty()) e.remove("base_url") else e.putString("base_url", u)
        e.apply()
    }

    // ПРОВЕРЬТЕ по логу на своём телефоне (см. KaspiNotificationListener). Это предположение.
    const val KASPI_PACKAGE = "kz.kaspi.mobile"

    /** Анонимный идентификатор устройства: создаётся один раз и хранится на телефоне. */
    fun deviceId(ctx: Context): String {
        val prefs = ctx.getSharedPreferences("qalta", Context.MODE_PRIVATE)
        return prefs.getString("device_id", null) ?: UUID.randomUUID().toString().also {
            prefs.edit().putString("device_id", it).apply()
        }
    }
}
