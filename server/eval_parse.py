"""Разбор трат: проверка точности на ваших примерах.

Как пользоваться:
  1) В examples.csv вставьте 20–30 РЕАЛЬНЫХ текстов уведомлений Kaspi
     (без имён, номеров карт и телефонов!) и правильные ответы.
  2) python eval_parse.py            # запасной разбор по словарю
     GEMINI_API_KEY=... python eval_parse.py   # с ИИ
Результат (проценты) идёт в раздел «Тестирование» документации и на слайд.
"""
import csv
import os
import sys

import main

path = sys.argv[1] if len(sys.argv) > 1 else "examples.csv"
total = amount_ok = cat_ok = ai_used = 0
errors = []
with open(path, encoding="utf-8") as f:
    for row in csv.DictReader(f):
        total += 1
        text = row["text"]
        amount = main.find_amount(text)
        info = main.fallback_parse(text)
        try:
            ai, _ = main.ai_parse(text)
            info, ai_used = {"merchant": ai["merchant"], "category": ai["category"]}, ai_used + 1
        except Exception:
            pass
        a_ok = amount is not None and abs(amount - float(row["expected_amount"])) < 0.01
        c_ok = info["category"] == row["expected_category"]
        amount_ok += a_ok
        cat_ok += c_ok
        if not (a_ok and c_ok):
            errors.append((text, amount, info["category"], row["expected_amount"], row["expected_category"]))

print(f"Примеров: {total}; ИИ использован: {ai_used}")
print(f"Сумма верно:     {amount_ok}/{total} = {100*amount_ok/total:.0f}%")
print(f"Категория верно: {cat_ok}/{total} = {100*cat_ok/total:.0f}%")
for e in errors:
    print("ОШИБКА:", e)
