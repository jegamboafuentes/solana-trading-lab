"""The model is optional. These tests never call OpenAI and never place a venue order."""

from decimal import Decimal
from pathlib import Path

import pytest

from app.domain.intelligence import agreed_action, parse_model_signal, token_cost
from app.services.intelligence import GeminiModel, ModelReply


_VALID = (
    '{"action":"BUY","confidence":"0.70","reasoning":"Momentum is positive.",'
    '"risks":["Wide move"],"sentiment":"positive"}'
)


def test_invalid_reply_is_rejected():
    with pytest.raises(ValueError):
        parse_model_signal('{"action":"MAYBE","confidence":1,"reasoning":"x","sentiment":"n"}')
    with pytest.raises(ValueError):
        parse_model_signal('{"action":"BUY","confidence":2,"reasoning":"x","sentiment":"n","size":"1"}')


def test_token_cost_uses_the_configured_prices():
    cost = token_cost(100, 50, Decimal("0.15"), Decimal("0.60"))
    assert cost == Decimal("0.000045")


def test_disabled_model_is_not_called_and_places_nothing(client, auth, monkeypatch):
    class Boom:
        def complete(self, prompt):
            raise AssertionError(prompt)

    monkeypatch.setattr("app.services.cycle.model_client", lambda: Boom())
    response = client.post("/api/paper/cycle", headers=auth)
    assert response.status_code == 200, response.text
    assert all(row["strategy_key"] != "ai_assisted" for row in response.json()["signals"])
    view = client.get("/api/intelligence", headers=auth)
    assert view.status_code == 200
    body = view.json()
    assert body["configured"] is False
    assert body["enabled"] is False
    assert body["ai_cost"] == "0"
    blocked = client.post("/api/intelligence/run", headers=auth)
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "ai_disabled"


def test_risk_engine_rejects_a_model_buy_and_records_the_cost(client, auth, monkeypatch):
    class Fake:
        calls = 0

        def complete(self, prompt):
            Fake.calls += 1
            assert "product " in prompt
            return ModelReply(_VALID, 100, 50)

    monkeypatch.setattr("app.services.cycle.model_client", lambda: Fake())
    enabled = client.put("/api/settings", headers=auth, json={"strategies": {"ai_assisted": True}})
    assert enabled.status_code == 200, enabled.text
    from app.database import SessionLocal
    from app.models import ApplicationSetting

    with SessionLocal() as db:
        row = db.get(ApplicationSetting, 1)
        row.reconciliation_ok = False
        db.commit()
    response = client.post("/api/paper/cycle", headers=auth)
    assert response.status_code == 200, response.text
    ai = [row for row in response.json()["signals"] if row["strategy_key"] == "ai_assisted" and row["product_id"] == "SOL-USD"]
    assert ai
    assert ai[0]["signal"] == "BUY"
    assert ai[0]["accepted_by_risk"] is False
    assert ai[0]["reason"] == "books_unreconciled"
    assert not any(fill["strategy_key"] == "ai_assisted" for fill in response.json()["fills"])
    view = client.get("/api/intelligence", headers=auth).json()
    assert view["enabled"] is True
    sol = next(row for row in view["rows"] if row["asset"] == "SOL")
    assert sol["model"]["risk_engine_decision"] == "books_unreconciled"
    assert any(rule["strategy_key"] == "momentum" for rule in sol["rules"])
    assert Decimal(view["ai_cost"]) > 0
    assert Fake.calls > 0


def test_invalid_model_text_does_not_trade(client, auth, monkeypatch):
    class Fake:
        def complete(self, _prompt):
            return ModelReply("not-json", 10, 5)

    monkeypatch.setattr("app.services.cycle.model_client", lambda: Fake())
    client.put("/api/settings", headers=auth, json={"strategies": {"ai_assisted": True}})
    response = client.post("/api/paper/cycle", headers=auth)
    assert response.status_code == 200, response.text
    ai = [row for row in response.json()["signals"] if row["strategy_key"] == "ai_assisted"]
    assert ai
    assert all(row["signal"] == "NO_TRADE" for row in ai)
    assert not any(fill["strategy_key"] == "ai_assisted" for fill in response.json()["fills"])


def test_models_must_agree_before_a_side_is_tradable():
    assert agreed_action(["BUY", "BUY"]) == "BUY"
    assert agreed_action(["SELL"]) == "SELL"
    assert agreed_action(["BUY", "SELL"]) == "HOLD"
    assert agreed_action([]) == "NO_TRADE"


def test_gemini_reply_keeps_the_key_out_of_the_url(monkeypatch):
    captured = {}

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "candidates": [{"content": {"parts": [{"text": _VALID}]}}],
                "usageMetadata": {"promptTokenCount": 12, "candidatesTokenCount": 8, "thoughtsTokenCount": 2},
            }

    def fake_post(url, headers, json, timeout):
        captured["url"] = url
        captured["header"] = headers.get("x-goog-api-key")
        captured["thinking"] = json["generationConfig"]["thinkingConfig"]["thinkingLevel"]
        return Response()

    monkeypatch.setattr("app.services.intelligence.httpx.post", fake_post)
    reply = GeminiModel("test-key", "gemini-3.5-flash-lite", Decimal("0.30"), Decimal("2.50")).complete("product SOL-USD")
    assert "test-key" not in captured["url"]
    assert captured["header"] == "test-key"
    assert captured["thinking"] == "MINIMAL"
    assert reply.prompt_tokens == 12
    assert reply.completion_tokens == 10
    assert "BUY" in reply.content


def test_model_module_has_no_order_path():
    source = Path("app/services/intelligence.py").read_text()
    for banned in ("place_market_order", "submit_live_order", "preview_market_order", "cancel_orders"):
        assert banned not in source
