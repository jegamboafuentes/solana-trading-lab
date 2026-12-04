"""Decimal helpers. Financial values stay out of binary floats."""

from decimal import Decimal, InvalidOperation
from typing import Any


def to_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        raise InvalidOperation("boolean is not a monetary amount")
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise InvalidOperation(f"cannot parse decimal from {type(value).__name__}") from exc


def money_str(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return format(value, "f")


def came_from_float(value: Any) -> bool:
    return isinstance(value, float)
