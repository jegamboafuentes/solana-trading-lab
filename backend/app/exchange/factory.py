"""Choose the mock venue or the Coinbase client.

Order submission stays off unless COINBASE_ORDER_SUBMISSION is set. The
running lab does not set it.
"""

from app.config import Settings
from app.exchange.base import Exchange
from app.exchange.errors import ExchangeError
from app.exchange.mock import MockExchange


def build_exchange(settings: Settings) -> Exchange:
    if settings.uses_mock_exchange:
        return MockExchange()
    try:
        from coinbase.rest import RESTClient
    except ImportError as exc:
        raise ExchangeError("coinbase-advanced-py is not installed") from exc

    kwargs: dict = {"timeout": settings.coinbase_timeout_seconds}
    if settings.coinbase_key_file.strip():
        # Pass None so an empty COINBASE_API_KEY in the environment does not
        # make the SDK reject the key file.
        client = RESTClient(
            api_key=None,
            api_secret=None,
            key_file=settings.coinbase_key_file.strip(),
            **kwargs,
        )
    else:
        client = RESTClient(
            api_key=settings.coinbase_api_key.strip(),
            api_secret=settings.normalized_api_secret,
            **kwargs,
        )
    from app.exchange.coinbase import CoinbaseReadOnlyExchange

    return CoinbaseReadOnlyExchange(client, orders_enabled=settings.coinbase_order_submission)
