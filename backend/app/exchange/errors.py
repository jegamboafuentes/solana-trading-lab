"""Errors raised by venue adapters. Messages stay free of response bodies."""


class ExchangeError(Exception):
    """The venue rejected a read or returned a shape we cannot trust."""


class ExchangeRateLimited(ExchangeError):
    """HTTP 429 from the venue."""


class ExchangeNotFound(ExchangeError):
    """The requested product or portfolio does not exist on this venue."""
