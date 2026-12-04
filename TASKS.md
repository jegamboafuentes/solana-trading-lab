# Implementation checklist

Phases 1 through 6 are in this tree. Live order submission stays off. The model stays off until an API key is set.

## Phase 1 — Foundation

- [x] Project scaffolding, environment template, Docker, README
- [x] SQLAlchemy models and Alembic migration for the full logical schema
- [x] Coinbase read-only adapter matched to the official SDK and REST docs
- [x] Mock venue for development and tests, clearly labeled
- [x] Portfolio discovery, explicit selection, scoped sync, quantity reconciliation
- [x] Paper book initialized at 0.777 SOL and marked with Decimal prices
- [x] Dashboard authentication
- [x] Overview, exchange-availability table, and settings
- [x] Pytest: auth, valuation, eligibility, portfolio isolation, transfer-key warning, migration, no order methods
- [ ] Click-through in a browser. The pages compile and return 200, and the same login, overview, scanner, and sync journey was run against the API. The in-editor browser was unavailable for clicks.

## Phase 2 — Market intelligence

- [x] Persist multi-timeframe candles with pagination past the 350-candle cap
- [x] Freshness checks and stale-data rejection
- [x] RSI(14), EMA 9/21/50/200, MACD, Bollinger Bands, ATR, relative volume, rate of change, support and resistance
- [x] Use only completed candles
- [x] Configurable opportunity score and buckets
- [x] Ranked scanner with liquidity, spread, and eligibility filters
- [x] Tests for indicator math and look-ahead exclusion

## Phase 3 — Trading engine

- [x] Strategy interface with independent enablement
- [x] Momentum, mean reversion, and breakout strategies
- [x] Risk engine for the stored profiles, fees, spread, slippage, minimums, cooldowns, duplicate client order ids, and drawdown
- [x] HOLD and NO_TRADE as normal outcomes
- [x] Paper execution with fees, spread, slippage, and partial fills
- [x] Tests for accounting, duplicate orders, and risk rejections

## Phase 4 — Backtesting and evaluation

- [x] Historical simulation with separate train, validation, and out-of-sample windows
- [x] Walk-forward run
- [x] Benchmarks: hold 0.777 SOL, hold USD, each strategy, combined rules, later AI
- [x] Report gaps instead of fabricating candles
- [x] Performance metrics: return, win rate, profit factor, drawdown, Sharpe, Sortino, holding period
- [x] Include fees, slippage, infrastructure, and AI cost in the profitability view

## Phase 5 — Autonomous live trading

- [x] Real order placement and preview through the official SDK
- [x] Persistent client order ids and reconciliation before any retry
- [x] Position management and exit checks
- [x] Non-overlapping five-minute scheduler
- [x] Circuit breakers for API failure, stale prices, and abnormal markets
- [x] Halt new entries when books do not reconcile
- [x] Emergency stop that the worker actually observes
- [x] Live mode stays off until an authenticated administrator confirms portfolio, capital, and risk
- [x] Refuse keys that include transfer permission
- [x] Tests that never send a real order

## Phase 6 — AI enhancement

- [x] Optional OpenAI client, disabled by default
- [x] Structured BUY / SELL / HOLD response validated by Pydantic
- [x] Risk engine can reject the model. The model cannot send orders
- [x] Dashboard explanations and an AI-versus-rules comparison
- [x] Record token cost against the paper book

## Phase 1 notes

- Drawdown percentages 10 / 15 / 25 and the 900-second cooldown are lab defaults. The brief left them unspecified.
- Order preview, placement, and cancel go through the official SDK and stay disabled unless `COINBASE_ORDER_SUBMISSION` is set. The lab process does not set it.
- Net return does not yet subtract infrastructure or AI cost. Both are stored at zero and shown separately.
