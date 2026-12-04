"""Shared constants. Risk numbers are editable hypotheses, not measured edges."""

from decimal import Decimal

# Live Coinbase names. Jupiter trades as JUPITER. RAY, ORCA, DRIFT, POPCAT, KMNO, and JUP stay for the paper fixtures; Coinbase does not list those symbols.
DEFAULT_WHITELIST: tuple[str, ...] = (
    "SOL",
    "BONK",
    "WIF",
    "JUPITER",
    "JTO",
    "PYTH",
    "FARTCOIN",
    "RENDER",
    "PUMP",
    "PENGU",
    "TRUMP",
    "GRASS",
    "HONEY",
    "USELESS",
    "TROLL",
    "JUP",
    "RAY",
    "ORCA",
    "KMNO",
    "DRIFT",
    "POPCAT",
)

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
GEMINI_MODELS: tuple[tuple[str, str], ...] = (
    ("gemini-3.5-flash-lite", "3.5 Flash-Lite"),
    ("gemini-3.6-flash", "3.6 Flash"),
    ("gemini-3.8-flash", "3.8 Flash"),
    ("gemini-4-neon", "4 Neon"),
    ("gemini-4-carbon", "4 Carbon"),
)
GEMINI_MODEL_IDS = frozenset(model_id for model_id, _label in GEMINI_MODELS)

QUOTE_PREFERENCE: tuple[str, ...] = ("USD", "USDC")
TRADEABLE_QUOTES = frozenset(QUOTE_PREFERENCE)

# Official Advanced Trade candle granularities. UNKNOWN_GRANULARITY is rejected.
GRANULARITY_SECONDS: dict[str, int] = {
    "ONE_MINUTE": 60,
    "FIVE_MINUTE": 300,
    "FIFTEEN_MINUTE": 900,
    "THIRTY_MINUTE": 1800,
    "ONE_HOUR": 3600,
    "TWO_HOUR": 7200,
    "FOUR_HOUR": 14400,
    "SIX_HOUR": 21600,
    "ONE_DAY": 86400,
}

STRATEGY_SEEDS: tuple[tuple[str, str, bool], ...] = (
    ("momentum", "Momentum", True),
    ("mean_reversion", "Mean reversion", True),
    ("breakout", "Breakout", True),
    ("ai_assisted", "AI assisted", False),
)

# Drawdown limits are lab defaults. The brief required a limit and did not set these.
# Cooldown is also a lab default until Phase 3 enforces it.
RISK_PROFILES: dict[str, dict[str, Decimal | int]] = {
    "conservative": {
        "max_position_allocation_pct": Decimal("10"),
        "stop_loss_pct": Decimal("3"),
        "take_profit_pct": Decimal("5"),
        "max_open_positions": 1,
        "max_daily_loss_pct": Decimal("3"),
        "max_drawdown_pct": Decimal("10"),
    },
    "balanced": {
        "max_position_allocation_pct": Decimal("25"),
        "stop_loss_pct": Decimal("5"),
        "take_profit_pct": Decimal("10"),
        "max_open_positions": 2,
        "max_daily_loss_pct": Decimal("5"),
        "max_drawdown_pct": Decimal("15"),
    },
    "aggressive": {
        "max_position_allocation_pct": Decimal("50"),
        "stop_loss_pct": Decimal("8"),
        "take_profit_pct": Decimal("15"),
        "max_open_positions": 3,
        "max_daily_loss_pct": Decimal("10"),
        "max_drawdown_pct": Decimal("25"),
    },
}

DEFAULT_RISK_PROFILE = "aggressive"
DEFAULT_MAX_CAPITAL_ALLOCATION_PCT = Decimal("100")
DEFAULT_TRADE_COOLDOWN_SECONDS = 900
# Extra distance beyond the bid or ask. Five basis points is a lab assumption.
PAPER_SLIPPAGE_BPS = Decimal("5")
# The brief required separate windows and did not set the fractions.
BACKTEST_TRAIN_FRACTION = Decimal("0.60")
BACKTEST_VALIDATION_FRACTION = Decimal("0.20")
# Hourly bars, 24 * 365. Sharpe and Sortino use a zero risk-free rate.
BACKTEST_PERIODS_PER_YEAR = Decimal("8760")
DEFAULT_INTERVAL_SECONDS = 300
MOCK_SOL_USD = Decimal("70.37")
CANDLE_LIMIT_MAX = 350

# Scanner. Weights are the brief's hypothesis and must stay inputs to the formula.
SCAN_TIMEFRAMES: tuple[str, ...] = ("FIFTEEN_MINUTE", "ONE_HOUR", "FOUR_HOUR", "ONE_DAY")
SCORE_TIMEFRAME = "ONE_HOUR"
INDICATOR_HISTORY = 260
SNAPSHOT_MAX_AGE_SECONDS = 20 * 60
MAX_SPREAD_BPS = Decimal("50")
# A larger absolute 24h move blocks new entries for that asset. Exits still run.
# The brief required a circuit breaker and did not set this number.
ABNORMAL_MOVE_PCT = Decimal("25")
MIN_VOLUME_24H = Decimal("100000")
SCORE_WEIGHTS: dict[str, Decimal] = {
    "momentum": Decimal("25"),
    "volume": Decimal("20"),
    "indicators": Decimal("20"),
    "trend": Decimal("15"),
    "liquidity": Decimal("10"),
    "risk_adjusted": Decimal("10"),
}
# Inclusive lower bound, label. The last band is open-ended.
SCORE_BUCKETS: tuple[tuple[Decimal, str], ...] = (
    (Decimal("0"), "Avoid"),
    (Decimal("20"), "Monitor"),
    (Decimal("40"), "Potential"),
    (Decimal("60"), "Strong"),
    (Decimal("80"), "Very strong"),
)
