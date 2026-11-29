"""Qalta: сервер (FastAPI).

Что делает:
  * хранит дневной лимит и траты пользователя (SQLite);
  * разбирает текст траты (из push-уведомления Kaspi или вручную):
      сумму находит ПРАВИЛО (код), магазин и категорию определяет ИИ;
      если ключа ИИ нет или он не ответил, работает запасной вариант по словарю;
  * ВСЕ суммы, остатки и превышения считает код, не ИИ;
  * ИИ только объясняет перерасход по уже посчитанным цифрам.

Запуск:  uvicorn main:app --reload --host 0.0.0.0 --port 8000
"""
import hashlib
import json
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

TZ = timezone(timedelta(hours=5))  # Қазақстан, UTC+5

CATEGORIES = {
    "food_cafe": "Тамақ және кафе",
    "groceries": "Азық-түлік",
    "transport": "Көлік",
    "entertainment": "Ойын-сауық",
    "shopping": "Киім және сатып алулар",
    "subscriptions": "Байланыс және жазылым",
    "health": "Денсаулық",
    "education": "Оқу",
    "other": "Басқа",
}

app = FastAPI(title="Qalta API", version="0.1")


# ----------------------------------------------------------------- база данных
def db_path() -> str:
    return os.getenv("QALTA_DB", "qalta.db")


@contextmanager
def db():
    con = sqlite3.connect(db_path())
    con.row_factory = sqlite3.Row
    try:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings(
                device_id TEXT PRIMARY KEY,
                daily_limit REAL
            );
            CREATE TABLE IF NOT EXISTS expenses(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id TEXT NOT NULL,
                amount REAL NOT NULL,
                merchant TEXT,
                category TEXT NOT NULL,
                raw_text TEXT,
                source TEXT,
                parsed_by TEXT,
                text_hash TEXT,
                created_at TEXT NOT NULL,
                day TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_exp_dev_day ON expenses(device_id, day);
            """
        )
        yield con
        con.commit()
    finally:
        con.close()


def now() -> datetime:
    return datetime.now(TZ)


def check_device(device_id: str) -> str:
    if not device_id or len(device_id) < 8 or len(device_id) > 64:
        raise HTTPException(401, "X-Device-Id керек (8–64 символ)")
    return device_id


# ------------------------------------------------------------ разбор текста траты
BALANCE_WORDS = ("баланс", "остаток", "доступно", "қалдық", "қолжетімді", "balance")
INCOME_WORDS = (
    "пополнение", "поступление", "зачисление", "получили перевод",
    "түсім", "толықтыру", "сізге аударды", "перевод от", "возврат",
)
AMOUNT_RE = re.compile(
    r"(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:[.,](\d{1,2}))?\s*(?:₸|тг\b|тенге|KZT|т\b)",
    re.IGNORECASE,
)


def find_amount(text: str):
    """Первая сумма в тенге, которая не похожа на баланс. None, если не нашли."""
    prev_end = 0
    for m in AMOUNT_RE.finditer(text):
        # смотрим только слова ПЕРЕД этой суммой в её же фразе (после точки, ; или переноса строки)
        segment = text[prev_end:m.start()]
        segment = re.split(r"[.;\n]", segment)[-1].lower()
        prev_end = m.end()
        if any(w in segment for w in BALANCE_WORDS):
            continue
        whole = re.sub(r"[ \u00a0\u202f]", "", m.group(1))
        value = float(whole + ("." + m.group(2) if m.group(2) else ""))
        if value > 0:
            return value
    return None


BARE_NUM_RE = re.compile(r"(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:[.,](\d{1,2}))?")


def find_bare_amount(text: str):
    """Для РУЧНОГО ввода («кофе 1500»): берём самое большое число в тексте."""
    best = None
    for m in BARE_NUM_RE.finditer(text):
        whole = re.sub(r"[ \u00a0\u202f]", "", m.group(1))
        value = float(whole + ("." + m.group(2) if m.group(2) else ""))
        if value > 0 and (best is None or value > best):
            best = value
    return best


def is_income(text: str) -> bool:
    t = text.lower()
    return any(w in t for w in INCOME_WORDS)


KEYWORDS = {
    "food_cafe": ["кофе", "coffee", "кафе", "cafe", "burger", "kfc", "mcdonald", "dodo", "пицц", "pizza",
                  "ресторан", "restaurant", "shaurma", "шаурма", "sushi", "суши", "wolt", "glovo", "starbucks"],
    "groceries": ["magnum", "small", "galmart", "market", "маркет", "супермаркет", "ярмарка", "азия"],
    "transport": ["yandex go", "yandex.go", "indriver", "такси", "taxi", "bus", "автобус", "onay", "азс", "gas"],
    "entertainment": ["cinema", "кино", "kino", "bowling", "боулинг", "playstation", "steam"],
    "shopping": ["wildberries", "ozon", "lamoda", "zara", "sulpak", "technodom", "kaspi магазин"],
    "subscriptions": ["netflix", "spotify", "youtube", "apple.com", "google", "beeline", "kcell", "activ", "tele2", "altel"],
    "health": ["аптека", "apteka", "pharm", "клиник", "clinic"],
    "education": ["курс", "course", "udemy", "coursera", "книг", "kitap"],
}


def fallback_parse(text: str) -> dict:
    t = text.lower()
    for cat, words in KEYWORDS.items():
        if any(w in t for w in words):
            return {"merchant": guess_merchant(text), "category": cat}
    return {"merchant": guess_merchant(text), "category": "other"}


def guess_merchant(text: str) -> str:
    cleaned = AMOUNT_RE.sub("", text)
    cleaned = re.sub(r"(?i)(покупка|оплата|төлем|purchase|payment|kaspi\s*gold|kaspi)[:\s-]*", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .,:;-")
    return cleaned[:60] or "Белгісіз"


# ------------------------------------------------------------------------- ИИ
def gemini_call(prompt: str, as_json: bool, timeout: float = 15.0):
    key = os.getenv("GEMINI_API_KEY", "")
    if not key:
        raise RuntimeError("GEMINI_API_KEY жоқ")
    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    gen = {"temperature": 0.2}
    if as_json:
        gen["responseMimeType"] = "application/json"
    r = httpx.post(
        url,
        headers={"x-goog-api-key": key},
        json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": gen},
        timeout=timeout,
    )
    r.raise_for_status()
    data = r.json()
    text = data["candidates"][0]["content"]["parts"][0]["text"]
    usage = data.get("usageMetadata", {})  # для раздела «Экономика»: сколько токенов ушло
    return (json.loads(text) if as_json else text.strip()), usage


PARSE_PROMPT = """Сен шығындарды талдайтын көмекшісің. Төменде банк хабарламасы немесе студенттің жазбасы.
Тек JSON қайтар: {{"is_expense": true/false, "merchant": "дүкен немесе қызмет атауы", "category": "<біреуі: {cats}>"}}
Ережелер: сомаға тиіспе, санатты тек тізімнен таңда, білмесең "other". Егер бұл шығын емес (кіріс, аударым қабылдау) болса, is_expense=false.
Мәтін: \"\"\"{text}\"\"\""""


def ai_parse(text: str):
    prompt = PARSE_PROMPT.format(cats=", ".join(CATEGORIES), text=text[:500])
    data, usage = gemini_call(prompt, as_json=True)
    cat = data.get("category", "other")
    if cat not in CATEGORIES:
        cat = "other"
    return {
        "is_expense": bool(data.get("is_expense", True)),
        "merchant": str(data.get("merchant", ""))[:60] or "Белгісіз",
        "category": cat,
    }, usage


EXPLAIN_PROMPT = """Сен студентке арналған қаржы көмекшісісің. Мейірімді, айыптамай, 2–3 қысқа сөйлеммен қазақ тілінде жауап бер.
Тек төмендегі дайын сандарды қолдан, жаңа сан ойлап таппа. Соңында бір нақты кеңес бер.
Күндік лимит: {limit} ₸. Бүгін жұмсалды: {spent} ₸. Лимиттен асты: {over} ₸.
Санаттар бойынша: {cats}."""


def explanation_fallback(st: dict) -> str:
    if st["daily_limit"] is None:
        return "Алдымен күндік лимитті қойыңыз."
    if st["exceeded"]:
        top = st["by_category"][0]["label_kk"] if st["by_category"] else "шығындар"
        return (f"Бүгін {st['spent']:.0f} ₸ жұмсалды, лимиттен {st['over_by']:.0f} ₸ асты. "
                f"Ең көп шығын: {top}. Ертең осы санатқа лимит қойып көріңіз.")
    return f"Бүгін {st['spent']:.0f} ₸ жұмсалды, {st['remaining']:.0f} ₸ қалды. Жақсы жүріп жатырсыз."


# ---------------------------------------------------------------- подсчёты (код)
def today_status(con, device_id: str, day: str | None = None) -> dict:
    day = day or now().strftime("%Y-%m-%d")
    row = con.execute("SELECT daily_limit FROM settings WHERE device_id=?", (device_id,)).fetchone()
    limit = row["daily_limit"] if row else None
    cats = con.execute(
        "SELECT category, ROUND(SUM(amount),2) AS total FROM expenses "
        "WHERE device_id=? AND day=? GROUP BY category ORDER BY total DESC",
        (device_id, day),
    ).fetchall()
    spent = round(sum(c["total"] for c in cats), 2)
    st = {
        "day": day,
        "daily_limit": limit,
        "spent": spent,
        "remaining": None if limit is None else round(limit - spent, 2),
        "exceeded": limit is not None and spent > limit,
        "over_by": 0 if limit is None else max(0, round(spent - limit, 2)),
        "by_category": [
            {"category": c["category"], "label_kk": CATEGORIES.get(c["category"], "Басқа"), "total": c["total"]}
            for c in cats
        ],
    }
    return st


# ------------------------------------------------------------------- схемы API
class LimitIn(BaseModel):
    daily_limit: float = Field(gt=0, le=10_000_000)


class ParseIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    source: str = Field(default="manual", pattern="^(kaspi_push|manual)$")


# ------------------------------------------------------------------- эндпоинты
@app.get("/health")
def health():
    return {"ok": True, "ai": bool(os.getenv("GEMINI_API_KEY"))}


@app.put("/limit")
def set_limit(body: LimitIn, x_device_id: str = Header(default="")):
    dev = check_device(x_device_id)
    with db() as con:
        con.execute(
            "INSERT INTO settings(device_id, daily_limit) VALUES(?,?) "
            "ON CONFLICT(device_id) DO UPDATE SET daily_limit=excluded.daily_limit",
            (dev, body.daily_limit),
        )
        return today_status(con, dev)


@app.post("/expenses/parse")
def parse_expense(body: ParseIn, x_device_id: str = Header(default="")):
    dev = check_device(x_device_id)
    text = body.text.strip()

    if is_income(text):
        return {"saved": False, "reason": "income_ignored"}

    amount = find_amount(text)
    if amount is None and body.source == "manual":
        amount = find_bare_amount(text)
    if amount is None:
        return {"saved": False, "reason": "amount_not_found"}

    text_hash = hashlib.sha256(text.encode()).hexdigest()
    ts = now()

    with db() as con:
        # push-хабарлама екі рет келуі мүмкін: 60 секунд ішінде бірдей мәтін = қайталама
        since = (ts - timedelta(seconds=60)).isoformat()
        dup = con.execute(
            "SELECT id FROM expenses WHERE device_id=? AND text_hash=? AND created_at>=?",
            (dev, text_hash, since),
        ).fetchone()
        if dup:
            return {"saved": False, "reason": "duplicate", "status": today_status(con, dev)}

        parsed_by, usage = "rules", {}
        info = fallback_parse(text)
        try:
            ai, usage = ai_parse(text)
            if not ai["is_expense"]:
                return {"saved": False, "reason": "income_ignored"}
            info = {"merchant": ai["merchant"], "category": ai["category"]}
            parsed_by = "ai"
        except Exception:
            pass  # ключ жоқ немесе ИИ жауап бермеді: сөздік арқылы

        cur = con.execute(
            "INSERT INTO expenses(device_id, amount, merchant, category, raw_text, source, parsed_by, text_hash, created_at, day) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (dev, amount, info["merchant"], info["category"], text, body.source, parsed_by,
             text_hash, ts.isoformat(), ts.strftime("%Y-%m-%d")),
        )
        return {
            "saved": True,
            "expense": {
                "id": cur.lastrowid,
                "amount": amount,
                "merchant": info["merchant"],
                "category": info["category"],
                "category_label_kk": CATEGORIES[info["category"]],
                "parsed_by": parsed_by,
                "tokens": usage,
            },
            "status": today_status(con, dev),
        }


@app.get("/today")
def get_today(x_device_id: str = Header(default="")):
    dev = check_device(x_device_id)
    with db() as con:
        return today_status(con, dev)


@app.get("/guard")
def guard(x_device_id: str = Header(default="")):
    """Kaspi ашылғанда қосымша осыны сұрайды. Жылдам болу үшін ИИ шақырылмайды."""
    dev = check_device(x_device_id)
    with db() as con:
        st = today_status(con, dev)
    if st["daily_limit"] is None:
        return {"show": False, "status": st}
    if st["exceeded"]:
        title, body = "Лимит асты", f"Бүгін {st['spent']:.0f} / {st['daily_limit']:.0f} ₸. Лимиттен {st['over_by']:.0f} ₸ артық."
    elif st["remaining"] <= 0.2 * st["daily_limit"]:
        title, body = "Лимит таусылуға жақын", f"Бүгін {st['remaining']:.0f} ₸ қалды (лимит {st['daily_limit']:.0f} ₸)."
    else:
        title, body = "Бүгінгі қалдық", f"{st['remaining']:.0f} ₸ қалды (лимит {st['daily_limit']:.0f} ₸)."
    return {"show": True, "title": title, "body": body, "status": st}


@app.post("/today/explain")
def explain(x_device_id: str = Header(default="")):
    dev = check_device(x_device_id)
    with db() as con:
        st = today_status(con, dev)
    if st["daily_limit"] is None:
        return {"text": explanation_fallback(st), "by": "rules"}
    cats = ", ".join(f"{c['label_kk']} {c['total']:.0f} ₸" for c in st["by_category"]) or "жоқ"
    prompt = EXPLAIN_PROMPT.format(limit=f"{st['daily_limit']:.0f}", spent=f"{st['spent']:.0f}",
                                   over=f"{st['over_by']:.0f}", cats=cats)
    try:
        text, usage = gemini_call(prompt, as_json=False)
        return {"text": text, "by": "ai", "tokens": usage}
    except Exception:
        return {"text": explanation_fallback(st), "by": "rules"}


@app.get("/expenses")
def list_expenses(x_device_id: str = Header(default=""), day: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
    dev = check_device(x_device_id)
    day = day or now().strftime("%Y-%m-%d")
    with db() as con:
        rows = con.execute(
            "SELECT id, amount, merchant, category, source, parsed_by, created_at FROM expenses "
            "WHERE device_id=? AND day=? ORDER BY id DESC", (dev, day)).fetchall()
    return [dict(r, category_label_kk=CATEGORIES.get(r["category"], "Басқа")) for r in rows]


@app.delete("/me")
def delete_my_data(x_device_id: str = Header(default="")):
    """Құпиялылық: пайдаланушы барлық деректерін өшіре алады."""
    dev = check_device(x_device_id)
    with db() as con:
        con.execute("DELETE FROM expenses WHERE device_id=?", (dev,))
        con.execute("DELETE FROM settings WHERE device_id=?", (dev,))
    return {"deleted": True}
