package kz.qalta.app

import android.app.Notification
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import android.util.Log
import kotlin.concurrent.thread

/**
 * ШАГ 1 (сегодня): запустить с LOG_ALL = true, сделать покупку через Kaspi
 * и в Logcat (фильтр "QaltaNotif") найти строку с уведомлением Kaspi.
 *   -> запишите ТОЧНОЕ имя пакета в Config.KASPI_PACKAGE
 *   -> скопируйте 20–30 текстов в server/examples.csv (удалите имена и номера карт)
 *
 * ШАГ 2: поставить LOG_ALL = false: служба шлёт на сервер только уведомления Kaspi.
 */
class KaspiNotificationListener : NotificationListenerService() {

    companion object {
        private const val TAG = "QaltaNotif"
        private const val LOG_ALL = true
    }

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        val extras = sbn.notification.extras
        val title = extras.getCharSequence(Notification.EXTRA_TITLE)?.toString().orEmpty()
        val text = (extras.getCharSequence(Notification.EXTRA_BIG_TEXT)
            ?: extras.getCharSequence(Notification.EXTRA_TEXT))?.toString().orEmpty()

        if (LOG_ALL) Log.d(TAG, "pkg=${sbn.packageName} | title=$title | text=$text")
        if (sbn.packageName != Config.KASPI_PACKAGE) return
        if (text.isBlank()) return

        thread {
            try {
                val r = ApiClient.addExpenseBlocking(this, "$title $text".trim(), "kaspi_push")
                Log.d(TAG, "saved=${r.saved} reason=${r.reason}")
            } catch (e: Exception) {
                Log.e(TAG, "send failed", e)
            }
        }
    }
}
