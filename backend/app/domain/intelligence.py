"""Validate a model reply. A reply is not an order."""

import json
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class ModelSignal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["BUY", "SELL", "HOLD"]
    confidence: Decimal = Field(ge=0, le=1)
    reasoning: str = Field(min_length=1, max_length=2000)
    risks: list[str] = Field(default_factory=list, max_length=8)
    sentiment: str = Field(min_length=1, max_length=64)


def agreed_action(actions: list[str]) -> str:
    """One side when every model names it. Disagreement holds."""
    usable = [item for item in actions if item in {"BUY", "SELL", "HOLD"}]
    if not usable or len(set(usable)) > 1:
        return "HOLD" if usable else "NO_TRADE"
    return usable[0]


def parse_model_signal(payload: str) -> ModelSignal:
    try:
        data = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise ValueError("model reply is not json") from exc
    try:
        return ModelSignal.model_validate(data)
    except ValidationError as exc:
        raise ValueError("model reply failed validation") from exc


def token_cost(
    prompt_tokens: int,
    completion_tokens: int,
    input_usd_per_million: Decimal,
    output_usd_per_million: Decimal,
) -> Decimal:
    million = Decimal("1000000")
    if prompt_tokens < 0 or completion_tokens < 0:
        raise ValueError("token counts cannot be negative")
    return (Decimal(prompt_tokens) / million) * input_usd_per_million + (
        Decimal(completion_tokens) / million
    ) * output_usd_per_million
