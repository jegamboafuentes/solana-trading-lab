"""Eligibility rules for spot products. Ranking arrives in Phase 2."""

from app.domain.constants import TRADEABLE_QUOTES
from app.exchange.types import Product


def ineligibility_reasons(product: Product) -> list[str]:
    reasons: list[str] = []
    if (product.product_type or "").upper() != "SPOT":
        reasons.append("not_spot")
    if (product.status or "").lower() != "online":
        reasons.append("status_not_online")
    if product.trading_disabled:
        reasons.append("trading_disabled")
    if product.is_disabled:
        reasons.append("disabled")
    if product.cancel_only:
        reasons.append("cancel_only")
    if product.view_only:
        reasons.append("view_only")
    if product.auction_mode:
        reasons.append("auction_mode")
    if product.quote_currency not in TRADEABLE_QUOTES:
        reasons.append("quote_not_supported")
    if not product.base_currency:
        reasons.append("missing_base_currency")
    return reasons


def is_eligible(product: Product) -> bool:
    return not ineligibility_reasons(product)
