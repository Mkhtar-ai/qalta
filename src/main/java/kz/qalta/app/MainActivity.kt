package kz.qalta.app

import android.Manifest
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch
import java.util.Locale

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { MaterialTheme { Surface { QaltaScreen() } } }
    }
}

private fun kzt(x: Double) = String.format(Locale.US, "%,.0f", x).replace(',', ' ') + " ₸"

@Composable
fun QaltaScreen() {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()

    var status by remember { mutableStateOf<Status?>(null) }
    var expenses by remember { mutableStateOf<List<Expense>>(emptyList()) }
    var limitText by remember { mutableStateOf("") }
    var expenseText by remember { mutableStateOf("") }
    var message by remember { mutableStateOf<String?>(null) }
    var explanation by remember { mutableStateOf<String?>(null) }
    var serverText by remember { mutableStateOf(Config.baseUrl(ctx)) }

    val notifPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { }

    fun refresh() {
        scope.launch {
            try {
                status = ApiClient.today(ctx)
                expenses = ApiClient.expenses(ctx)
            } catch (e: Exception) {
                message = "Сервермен байланыс жоқ. Сервер қосулы ма, мекенжайы дұрыс па?"
            }
        }
    }
    LaunchedEffect(Unit) { refresh() }

    val st = status
    LazyColumn(
        modifier = Modifier.fillMaxSize().padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        item { Text("Qalta", fontSize = 28.sp) }

        // --- Сервер мекенжайы (ноутбуктің IP-ы: http://192.168.1.5:8000)
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                OutlinedTextField(
                    value = serverText, onValueChange = { serverText = it },
                    label = { Text("Сервер мекенжайы") }, singleLine = true, modifier = Modifier.weight(1f)
                )
                Button(onClick = {
                    Config.setBaseUrl(ctx, serverText)
                    serverText = Config.baseUrl(ctx)
                    message = null
                    refresh()
                }) { Text("Сақтау") }
            }
        }

        // --- Қалдық
        item {
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (st == null || st.dailyLimit == null) {
                        Text("Күндік лимитті қойыңыз")
                    } else {
                        val color = if (st.exceeded) Color(0xFFC62828) else Color(0xFF2E7D32)
                        Text(
                            if (st.exceeded) "Лимит асты: ${kzt(st.overBy)}" else "Қалды: ${kzt(st.remaining ?: 0.0)}",
                            fontSize = 24.sp, color = color
                        )
                        Text("Жұмсалды ${kzt(st.spent)} / лимит ${kzt(st.dailyLimit)}")
                        LinearProgressIndicator(
                            progress = { (st.spent / st.dailyLimit).toFloat().coerceIn(0f, 1f) },
                            modifier = Modifier.fillMaxWidth()
                        )
                        st.categories.forEach { Text("${it.label}: ${kzt(it.total)}") }
                    }
                }
            }
        }

        // --- Лимит қою
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                OutlinedTextField(
                    value = limitText, onValueChange = { limitText = it.filter { c -> c.isDigit() } },
                    label = { Text("Күндік лимит, ₸") }, singleLine = true, modifier = Modifier.weight(1f)
                )
                Button(onClick = {
                    val v = limitText.toDoubleOrNull()
                    if (v != null && v > 0) scope.launch {
                        try { status = ApiClient.setLimit(ctx, v); expenses = ApiClient.expenses(ctx) }
                        catch (e: Exception) { message = "Лимит сақталмады: ${e.message}" }
                    }
                }) { Text("Сақтау") }
            }
        }

        // --- Қолмен шығын қосу
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                OutlinedTextField(
                    value = expenseText, onValueChange = { expenseText = it },
                    label = { Text("Мысалы: кофе 1500 ₸") }, singleLine = true, modifier = Modifier.weight(1f)
                )
                Button(onClick = {
                    val t = expenseText.trim()
                    if (t.isNotEmpty()) scope.launch {
                        try {
                            val r = ApiClient.addExpense(ctx, t)
                            message = if (r.saved) null else when (r.reason) {
                                "amount_not_found" -> "Соманы таппадым. Мысалы: кофе 1500 ₸"
                                "income_ignored" -> "Бұл шығын емес, өткізіп жібердім"
                                "duplicate" -> "Бұл шығын жаңа ғана қосылған"
                                else -> "Қосылмады"
                            }
                            expenseText = ""
                            refresh()
                        } catch (e: Exception) { message = "Қате: ${e.message}" }
                    }
                }) { Text("Қосу") }
            }
        }

        // --- ЖИ түсіндірмесі
        item {
            OutlinedButton(onClick = {
                scope.launch {
                    explanation = try { ApiClient.explain(ctx) } catch (e: Exception) { "Түсіндірме алынбады" }
                }
            }) { Text("ЖИ: бүгінгі шығынды түсіндір") }
            explanation?.let { Text(it, modifier = Modifier.padding(top = 8.dp)) }
        }

        message?.let { item { Text(it, color = Color(0xFFC62828)) } }

        // --- Рұқсаттар
        item {
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Автоматты есеп үшін 3 рұқсат керек", fontSize = 16.sp)
                    Button(onClick = {
                        if (Build.VERSION.SDK_INT >= 33) notifPermission.launch(Manifest.permission.POST_NOTIFICATIONS)
                    }) { Text("1. Ескертулерді көрсетуге рұқсат") }
                    Button(onClick = {
                        ctx.startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
                    }) { Text("2. Kaspi хабарламаларын оқуға рұқсат") }
                    Button(onClick = {
                        ctx.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
                    }) { Text("3. Kaspi ашылғанда ескерту (Qalta қосу)") }
                    Text("Қосымша тек төлем хабарламаларын және Kaspi ашылғанын біледі. Экран мазмұнын оқымайды.", fontSize = 12.sp)
                }
            }
        }

        item { Text("Бүгінгі шығындар", fontSize = 18.sp) }
        items(expenses) { e ->
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text("${e.merchant} · ${e.category}", modifier = Modifier.weight(1f))
                Text(kzt(e.amount))
            }
        }
    }
}
