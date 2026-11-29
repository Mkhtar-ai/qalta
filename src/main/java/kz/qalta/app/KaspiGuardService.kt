package kz.qalta.app

import android.accessibilityservice.AccessibilityService
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.os.Build
import android.util.Log
import android.view.accessibility.AccessibilityEvent
import kotlin.concurrent.thread

/**
 * "Страж": замечает, что открылось приложение Kaspi, и показывает уведомление
 * с остатком лимита (текст приходит с сервера: GET /guard).
 *
 * Служба слушает ТОЛЬКО смену окон (typeWindowStateChanged) и НЕ читает содержимое
 * экранов (canRetrieveWindowContent=false). Напишите это в разделе «Риски и этика».
 * Включается пользователем вручную: Настройки -> Специальные возможности -> Qalta.
 * Для prototype-версии (без публикации в Google Play) этого достаточно.
 */
class KaspiGuardService : AccessibilityService() {

    private var wasInKaspi = false
    private var lastShownAt = 0L

    override fun onAccessibilityEvent(event: AccessibilityEvent) {
        if (event.eventType != AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) return
        val pkg = event.packageName?.toString() ?: return

        if (pkg == Config.KASPI_PACKAGE) {
            if (!wasInKaspi) onKaspiOpened()
            wasInKaspi = true
        } else if (pkg != "com.android.systemui" && !pkg.contains("inputmethod") && pkg != packageName) {
            wasInKaspi = false   // пользователь ушёл из Kaspi в другое приложение
        }
    }

    private fun onKaspiOpened() {
        val t = System.currentTimeMillis()
        if (t - lastShownAt < 20_000) return      // не чаще раза в 20 секунд
        lastShownAt = t
        thread {
            try {
                val g = ApiClient.guardBlocking(this)
                if (g.show) showNotification(g.title, g.body)
            } catch (e: Exception) {
                Log.e("QaltaGuard", "guard failed", e)
            }
        }
    }

    private fun showNotification(title: String, body: String) {
        val nm = getSystemService(NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= 26) {
            nm.createNotificationChannel(
                NotificationChannel("qalta_guard", "Qalta ескертулері", NotificationManager.IMPORTANCE_HIGH)
            )
        }
        val n = Notification.Builder(this, "qalta_guard")
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(Notification.BigTextStyle().bigText(body))
            .setAutoCancel(true)
            .build()
        nm.notify(1001, n)
    }

    override fun onInterrupt() {}
}
