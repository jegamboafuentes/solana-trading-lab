"""Exact decimal storage.

SQLite NUMERIC affinity stores values as binary floats. Money uses TEXT there
and Numeric(36, 18) on PostgreSQL, and both directions stay Decimal.
"""

from decimal import Decimal

from sqlalchemy import Numeric, String, TypeDecorator


class Money(TypeDecorator):
    impl = String(48)
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(Numeric(36, 18))
        return dialect.type_descriptor(String(48))

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if not isinstance(value, Decimal):
            value = Decimal(str(value))
        if dialect.name == "postgresql":
            return value
        return format(value, "f")

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return Decimal(str(value))
