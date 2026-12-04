"""Optional model review.

The client returns text. This module stores a validated signal and its token
cost. It does not import or call order placement.
"""

import logging
from dataclasses import dataclass
from decimal import Decimal

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.domain.intelligence import parse_model_signal, token_cost
from app.domain.money import money_str
from app.domain.time import ensure_utc, utcnow
from app.models import AiAnalysis, ApplicationSetting, TradingSignal
from app.services.errors import AppError
from app.services.portfolio import require_settings

logger = logging.getLogger(__name__)

_SYSTEM = (
    "You review one completed spot candle for an experimental paper book. "
    "Reply with JSON only, using action BUY, SELL, or HOLD, confidence from 0 to 1, "
    "reasoning, risks as a list of short strings, and sentiment. "
    "You do not place orders and you do not choose size."
)


@dataclass(frozen=True)
class ModelReply:
    content: str
    prompt_tokens: int
    completion_tokens: int


class OpenAIModel:
    def __init__(self, api_key: str, model: str, input_usd_per_million: Decimal, output_usd_per_million: Decimal, timeout: float = 30) -> None:
        self._api_key = api_key
        self.model_name = model
        self.input_usd_per_million = input_usd_per_million
        self.output_usd_per_million = output_usd_per_million
        self._timeout = timeout

    def complete(self, prompt: str) -> ModelReply:
        try:
            response = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={
                    "model": self.model_name,
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": _SYSTEM},
                        {"role": "user", "content": prompt},
                    ],
                },
                timeout=self._timeout,
            )
            response.raise_for_status()
            body = response.json()
        except Exception as exc:
            logger.warning("model request failed: %s", exc.__class__.__name__)
            raise AppError("model_unavailable", "The model request failed. No order was sent.", 502) from exc
        usage = body.get("usage") or {}
        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AppError("model_unavailable", "The model request failed. No order was sent.", 502) from exc
        return ModelReply(
            content=str(content),
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
        )


class GeminiModel:
    def __init__(self, api_key: str, model: str, input_usd_per_million: Decimal, output_usd_per_million: Decimal, timeout: float = 20) -> None:
        self._api_key = api_key
        self.model_name = model
        self.input_usd_per_million = input_usd_per_million
        self.output_usd_per_million = output_usd_per_million
        self._timeout = timeout

    def complete(self, prompt: str) -> ModelReply:
        try:
            response = httpx.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{self.model_name}:generateContent",
                headers={"x-goog-api-key": self._api_key},
                json={
                    "systemInstruction": {"parts": [{"text": _SYSTEM}]},
                    "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                    "generationConfig": {
                        "temperature": 0,
                        "responseMimeType": "application/json",
                        "thinkingConfig": {"thinkingLevel": "MINIMAL"},
                    },
                },
                timeout=self._timeout,
            )
            response.raise_for_status()
            body = response.json()
            parts = body["candidates"][0]["content"]["parts"]
            texts = [part["text"] for part in parts if part.get("text") and not part.get("thought")]
            content = texts[-1]
        except Exception as exc:
            logger.warning("model request failed: %s", exc.__class__.__name__)
            raise AppError("model_unavailable", "The model request failed. No order was sent.", 502) from exc
        usage = body.get("usageMetadata") or {}
        completion = int(usage.get("candidatesTokenCount") or 0) + int(usage.get("thoughtsTokenCount") or 0)
        return ModelReply(content=_json_text(str(content)), prompt_tokens=int(usage.get("promptTokenCount") or 0), completion_tokens=completion)


class GrokModel(OpenAIModel):
    """xAI's chat endpoint uses the same request shape. It stays idle until GROK_API_KEY is set."""

    def complete(self, prompt: str) -> ModelReply:
        try:
            response = httpx.post(
                "https://api.x.ai/v1/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={
                    "model": self.model_name,
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": _SYSTEM},
                        {"role": "user", "content": prompt},
                    ],
                },
                timeout=self._timeout,
            )
            response.raise_for_status()
            body = response.json()
            content = body["choices"][0]["message"]["content"]
        except Exception as exc:
            logger.warning("model request failed: %s", exc.__class__.__name__)
            raise AppError("model_unavailable", "The model request failed. No order was sent.", 502) from exc
        usage = body.get("usage") or {}
        return ModelReply(
            content=_json_text(str(content)),
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
        )


def active_model_clients(settings: Settings | None = None, *, gemini_model: str | None = None) -> list[OpenAIModel | GeminiModel]:
    from app.domain.constants import DEFAULT_GEMINI_MODEL, GEMINI_MODEL_IDS

    settings = settings or get_settings()
    chosen = (gemini_model or settings.gemini_model or DEFAULT_GEMINI_MODEL).strip()
    if chosen not in GEMINI_MODEL_IDS:
        chosen = DEFAULT_GEMINI_MODEL
    clients: list[OpenAIModel | GeminiModel] = []
    if settings.gemini_api_key.strip():
        clients.append(
            GeminiModel(
                settings.gemini_api_key.strip(),
                chosen,
                settings.gemini_input_usd_per_million,
                settings.gemini_output_usd_per_million,
            )
        )
    if settings.grok_api_key.strip():
        clients.append(
            GrokModel(
                settings.grok_api_key.strip(),
                settings.grok_model.strip() or "grok-4.7",
                settings.grok_input_usd_per_million,
                settings.grok_output_usd_per_million,
            )
        )
    if clients:
        return clients
    if settings.openai_api_key.strip():
        return [
            OpenAIModel(
                settings.openai_api_key.strip(),
                settings.openai_model.strip() or "gpt-4o-mini",
                settings.openai_input_usd_per_million,
                settings.openai_output_usd_per_million,
            )
        ]
    return []


def build_model_client(settings: Settings) -> OpenAIModel | GeminiModel | None:
    clients = active_model_clients(settings)
    return clients[0] if clients else None


def model_client() -> OpenAIModel | GeminiModel | None:
    return build_model_client(get_settings())


def consider(
    db: Session,
    settings_row: ApplicationSetting,
    client: OpenAIModel | GeminiModel,
    *,
    symbol: str,
    product_id: str,
    context: dict,
    rules: list[dict],
) -> dict:
    prompt = _prompt(symbol, product_id, context, rules)
    reply = client.complete(prompt)
    app_settings = get_settings()
    model_name = getattr(client, "model_name", app_settings.openai_model)
    cost = token_cost(
        reply.prompt_tokens,
        reply.completion_tokens,
        getattr(client, "input_usd_per_million", app_settings.openai_input_usd_per_million),
        getattr(client, "output_usd_per_million", app_settings.openai_output_usd_per_million),
    )
    settings_row.ai_cost_usd += cost
    try:
        parsed = parse_model_signal(reply.content)
    except ValueError:
        analysis = _save(db, symbol, "NO_TRADE", None, "The model reply failed validation.", [], "invalid", model_name, "invalid_response")
        return {"action": "NO_TRADE", "reason": "The model reply failed validation.", "analysis_id": analysis.id, "cost": cost}
    analysis = _save(
        db,
        symbol,
        parsed.action,
        parsed.confidence,
        parsed.reasoning,
        parsed.risks,
        parsed.sentiment,
        model_name,
        None,
    )
    return {
        "action": parsed.action,
        "reason": parsed.reasoning,
        "analysis_id": analysis.id,
        "cost": cost,
    }


def mark_model_decision(db: Session, analysis_id: int, decision: str) -> None:
    row = db.get(AiAnalysis, analysis_id)
    if row is not None and row.risk_engine_decision is None:
        row.risk_engine_decision = decision[:32]


def intelligence_payload(db: Session) -> dict:
    row = require_settings(db)
    clients = active_model_clients(gemini_model=row.gemini_model)
    configured = bool(clients)
    analyses = db.scalars(select(AiAnalysis).order_by(AiAnalysis.created_at.desc(), AiAnalysis.id.desc()).limit(40)).all()
    signal_mode = "live" if row.trading_mode == "live" else "paper"
    signals = db.scalars(
        select(TradingSignal).where(TradingSignal.mode == signal_mode).order_by(TradingSignal.created_at.desc(), TradingSignal.id.desc()).limit(80)
    ).all()
    latest_ai: dict[str, AiAnalysis] = {}
    for item in analyses:
        latest_ai.setdefault(item.asset, item)
    latest_rules: dict[str, list[dict]] = {}
    for item in signals:
        if item.strategy_key == "ai_assisted":
            continue
        bucket = latest_rules.setdefault(item.product_id, [])
        if any(existing["strategy_key"] == item.strategy_key for existing in bucket):
            continue
        bucket.append(
            {
                "strategy_key": item.strategy_key,
                "signal": item.signal,
                "reason": item.reason,
                "created_at": ensure_utc(item.created_at).isoformat(),
            }
        )
    assets = sorted(set(latest_ai) | {product.split("-")[0] for product in latest_rules})
    rows = []
    for asset in assets:
        analysis = latest_ai.get(asset)
        product_id = f"{asset}-USD"
        rows.append(
            {
                "asset": asset,
                "rules": latest_rules.get(product_id, []),
                "model": None
                if analysis is None
                else {
                    "signal": analysis.signal,
                    "confidence": money_str(analysis.confidence),
                    "sentiment": analysis.sentiment,
                    "reasoning": analysis.reasoning,
                    "risks": list(analysis.risks or []),
                    "risk_engine_decision": analysis.risk_engine_decision,
                    "model": analysis.model,
                    "created_at": ensure_utc(analysis.created_at).isoformat(),
                },
            }
        )
    return {
        "enabled": row.ai_enabled,
        "configured": configured,
        "model": ", ".join(client.model_name for client in clients) if configured else None,
        "ai_cost": money_str(row.ai_cost_usd),
        "rows": rows,
        "note": "Gemini can recommend BUY, SELL, or HOLD. A live review is stored and is not sent to Coinbase. Grok joins as a second opinion.",
    }


def _save(db, asset, signal, confidence, reasoning, risks, sentiment, model, decision) -> AiAnalysis:
    row = AiAnalysis(
        asset=asset,
        signal=signal,
        confidence=confidence,
        sentiment=sentiment,
        reasoning=reasoning,
        risks=list(risks),
        suggested_entry=None,
        suggested_take_profit=None,
        suggested_stop_loss=None,
        risk_engine_decision=decision,
        model=model,
        created_at=utcnow(),
    )
    db.add(row)
    db.flush()
    return row


def _json_text(content: str) -> str:
    text = content.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        fence = text.rfind("```")
        if fence >= 0:
            text = text[:fence]
    return text.strip()


def _prompt(symbol: str, product_id: str, context: dict, rules: list[dict]) -> str:
    rule_text = ", ".join(f"{item.get('strategy_key')}:{item.get('signal')}" for item in rules) or "none"
    lines = [
        f"product {product_id}",
        f"asset {symbol}",
        f"rules {rule_text}",
    ]
    for key in ("close", "rsi_14", "ema_9", "ema_21", "roc", "spread_bps"):
        if context.get(key) is not None:
            lines.append(f"{key} {context[key]}")
    return "\n".join(lines)
