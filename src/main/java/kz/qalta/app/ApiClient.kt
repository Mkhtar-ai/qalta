package kz.qalta.app

import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

data class CategorySum(val label: String, val total: Double)
data class Status(
    val dailyLimit: Double?, val spent: Double, val remaining: Double?,
    val exceeded: Boolean, val overBy: Double, val categories: List<CategorySum>
)
data class Expense(val amount: Double, val merchant: String, val category: String)
data class Guard(val show: Boolean, val title: String, val body: String)
data class AddResult(val saved: Boolean, val reason: String?)

/** Все обращения к серверу. Ключа ИИ в приложении нет: ИИ вызывает только сервер. */
object ApiClient {

    private fun call(ctx: Context, method: String, path: String, body: JSONObject? = null): String {
        val conn = URL(Config.baseUrl(ctx) + path).openConnection() as HttpURLConnection
        try {
            conn.requestMethod = method
            conn.setRequestProperty("X-Device-Id", Config.deviceId(ctx))
            conn.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            conn.connectTimeout = 8000
            conn.readTimeout = 20000
            if (body != null) {
                conn.doOutput = true
                conn.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val text = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
            if (code !in 200..299) throw RuntimeException("HTTP $code: $text")
            return text
        } finally {
            conn.disconnect()
        }
    }

    private fun parseStatus(o: JSONObject): Status {
        val arr = o.getJSONArray("by_category")
        val cats = (0 until arr.length()).map {
            val c = arr.getJSONObject(it)
            CategorySum(c.getString("label_kk"), c.getDouble("total"))
        }
        return Status(
            dailyLimit = if (o.isNull("daily_limit")) null else o.getDouble("daily_limit"),
            spent = o.getDouble("spent"),
            remaining = if (o.isNull("remaining")) null else o.getDouble("remaining"),
            exceeded = o.getBoolean("exceeded"),
            overBy = o.getDouble("over_by"),
            categories = cats
        )
    }

    // ---- блокирующая версия: для службы-стража (она уже работает в фоновом потоке)
    fun guardBlocking(ctx: Context): Guard {
        val o = JSONObject(call(ctx, "GET", "/guard"))
        return Guard(
            show = o.getBoolean("show"),
            title = o.optString("title"),
            body = o.optString("body")
        )
    }

    fun addExpenseBlocking(ctx: Context, text: String, source: String): AddResult {
        val o = JSONObject(call(ctx, "POST", "/expenses/parse",
            JSONObject().put("text", text).put("source", source)))
        return AddResult(o.getBoolean("saved"), o.optString("reason").ifEmpty { null })
    }

    // ---- suspend-версии: для экрана
    suspend fun today(ctx: Context): Status = withContext(Dispatchers.IO) {
        parseStatus(JSONObject(call(ctx, "GET", "/today")))
    }

    suspend fun setLimit(ctx: Context, limit: Double): Status = withContext(Dispatchers.IO) {
        parseStatus(JSONObject(call(ctx, "PUT", "/limit", JSONObject().put("daily_limit", limit))))
    }

    suspend fun addExpense(ctx: Context, text: String): AddResult = withContext(Dispatchers.IO) {
        val o = JSONObject(call(ctx, "POST", "/expenses/parse",
            JSONObject().put("text", text).put("source", "manual")))
        AddResult(o.getBoolean("saved"), o.optString("reason").ifEmpty { null })
    }

    suspend fun expenses(ctx: Context): List<Expense> = withContext(Dispatchers.IO) {
        val arr = org.json.JSONArray(call(ctx, "GET", "/expenses"))
        (0 until arr.length()).map {
            val e = arr.getJSONObject(it)
            Expense(e.getDouble("amount"), e.optString("merchant"), e.optString("category_label_kk"))
        }
    }

    suspend fun explain(ctx: Context): String = withContext(Dispatchers.IO) {
        JSONObject(call(ctx, "POST", "/today/explain")).getString("text")
    }
}
