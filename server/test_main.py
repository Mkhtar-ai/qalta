import os
import tempfile
import pytest
from fastapi.testclient import TestClient

os.environ.pop("GEMINI_API_KEY", None)   # тесты работают без ИИ (запасной разбор)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("QALTA_DB", str(tmp_path / "t.db"))
    import main
    return TestClient(main.app)


H = {"X-Device-Id": "test-device-001"}


def test_requires_device_id(client):
    assert client.get("/today").status_code == 401


def test_limit_and_remaining(client):
    client.put("/limit", json={"daily_limit": 2500}, headers=H)
    r = client.post("/expenses/parse", json={"text": "Покупка 1 500 ₸ Coffee Boom", "source": "kaspi_push"}, headers=H)
    d = r.json()
    assert d["saved"] and d["expense"]["amount"] == 1500
    assert d["expense"]["category"] == "food_cafe"
    assert d["status"]["remaining"] == 1000 and not d["status"]["exceeded"]


def test_exceeded_and_guard(client):
    client.put("/limit", json={"daily_limit": 2500}, headers=H)
    client.post("/expenses/parse", json={"text": "Покупка 1 500 ₸ Coffee Boom"}, headers=H)
    d = client.post("/expenses/parse", json={"text": "Оплата 2 200 ₸ Magnum"}, headers=H).json()
    assert d["status"]["spent"] == 3700
    assert d["status"]["exceeded"] and d["status"]["over_by"] == 1200
    g = client.get("/guard", headers=H).json()
    assert g["show"] and g["title"] == "Лимит асты"


def test_duplicate_notification_counted_once(client):
    client.put("/limit", json={"daily_limit": 5000}, headers=H)
    t = {"text": "Покупка 1 000 ₸ Magnum"}
    assert client.post("/expenses/parse", json=t, headers=H).json()["saved"]
    d = client.post("/expenses/parse", json=t, headers=H).json()
    assert d["reason"] == "duplicate" and d["status"]["spent"] == 1000


def test_balance_is_not_amount(client):
    client.put("/limit", json={"daily_limit": 5000}, headers=H)
    d = client.post("/expenses/parse", json={"text": "Баланс: 25 000 ₸. Покупка 1 500 ₸ KFC"}, headers=H).json()
    assert d["expense"]["amount"] == 1500


def test_income_ignored(client):
    d = client.post("/expenses/parse", json={"text": "Пополнение 50 000 ₸"}, headers=H).json()
    assert d["saved"] is False and d["reason"] == "income_ignored"


def test_no_amount(client):
    d = client.post("/expenses/parse", json={"text": "Сәлем!"}, headers=H).json()
    assert d["saved"] is False and d["reason"] == "amount_not_found"


def test_decimals_and_nbsp(client):
    client.put("/limit", json={"daily_limit": 9000}, headers=H)
    d = client.post("/expenses/parse", json={"text": "Покупка: 12\u00a0345,50 ₸ Technodom"}, headers=H).json()
    assert d["expense"]["amount"] == 12345.5


def test_explain_fallback_without_ai(client):
    client.put("/limit", json={"daily_limit": 1000}, headers=H)
    client.post("/expenses/parse", json={"text": "Покупка 2 000 ₸ Pizza"}, headers=H)
    r = client.post("/today/explain", headers=H).json()
    assert r["by"] == "rules" and "1000" in r["text"]


def test_delete_my_data(client):
    client.put("/limit", json={"daily_limit": 1000}, headers=H)
    client.post("/expenses/parse", json={"text": "Покупка 500 ₸ Cafe"}, headers=H)
    assert client.delete("/me", headers=H).json()["deleted"]
    assert client.get("/today", headers=H).json()["daily_limit"] is None


def test_balance_first_then_purchase(client):
    client.put("/limit", json={"daily_limit": 5000}, headers=H)
    d = client.post("/expenses/parse", json={"text": "Баланс 25 000 ₸. Покупка 990 ₸ Netflix"}, headers=H).json()
    assert d["expense"]["amount"] == 990 and d["expense"]["category"] == "subscriptions"


def test_manual_entry_without_currency_sign(client):
    client.put("/limit", json={"daily_limit": 5000}, headers=H)
    d = client.post("/expenses/parse", json={"text": "кофе 1500", "source": "manual"}, headers=H).json()
    assert d["saved"] and d["expense"]["amount"] == 1500 and d["expense"]["category"] == "food_cafe"


def test_push_without_currency_sign_is_not_saved(client):
    d = client.post("/expenses/parse", json={"text": "Код 1234", "source": "kaspi_push"}, headers=H).json()
    assert d["saved"] is False
