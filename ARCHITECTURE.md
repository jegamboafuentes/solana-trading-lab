# Solana Trading Lab — Architecture

Phase 1 foundation. This document records the system design, the Coinbase behavior that was verified, and the decisions that later phases must keep.

The product is an experimental spot-trading lab for Solana-ecosystem assets listed on Coinbase Advanced Trade. Its job is to show whether a rules-based book beats simply holding the starting Solana. It is not an on-chain bot, a leverage system, or a promise of profit.

## Verified exchange surface

Checked against the Coinbase Developer Documentation and the Advanced Trade Python SDK (`coinbase-advanced-py` 1.8.4, `coinbase.rest.RESTClient`) on 29 November 2026.

| Need | Official surface | API key scope |
| --- | --- | --- |
| Host, spot and US derivatives | `https://api.coinbase.com/api/v3/brokerage` | — |
| Key permissions | `GET /key_permissions` | `view` |
| Portfolios | `GET /portfolios` | `view` |
| Portfolio balances | `GET /portfolios/{portfolio_uuid}` | `view` |
| Accounts | `GET /accounts?retail_portfolio_id=` | `view` |
| Products | `GET /products` | `view` |
| Product | `GET /products/{product_id}` | `view` |
| Candles | `GET /products/{product_id}/candles` | `view` |
| Order book | `GET /product_book` | `view` |
| Best bid/ask | `GET /best_bid_ask` | `view` |
| Fees | `GET /transaction_summary` | `view` |
| Orders (read) | `GET /orders/historical/batch` | `view` |
| Fills (read) | `GET /orders/historical/fills` | `view` |
| Place order | `POST /orders` | `trade` |
| Preview order | `POST /orders/preview` | `view` |
| Cancel | `POST /orders/batch_cancel` | `trade` |
| Move funds | `POST /portfolios/move_funds` | `transfer` |

SDK methods used for reads: `get_api_key_permissions`, `get_portfolios`, `get_portfolio_breakdown`, `get_accounts`, `get_products`, `get_product`, `get_candles`, `get_product_book`, `get_best_bid_ask`, `get_transaction_summary`, `list_orders`, `get_fills`.

The adapter wraps order preview, market placement, and cancel, and calls them only when `COINBASE_ORDER_SUBMISSION` is enabled. That flag stays off. The adapter does not wrap portfolio creation or `move_portfolio_funds`.

### Limits that shape the design

- Spot candles accept `ONE_MINUTE`, `FIVE_MINUTE`, `FIFTEEN_MINUTE`, `THIRTY_MINUTE`, `ONE_HOUR`, `TWO_HOUR`, `FOUR_HOUR`, `SIX_HOUR`, and `ONE_DAY`. There is no native weekly candle. A request returns at most 350 buckets. `start` and `end` are UNIX timestamps. The lab drops the bucket that is still open so later signals cannot see an unfinished candle.
- Product discovery is dynamic. `product_type=SPOT` is the only market this lab trades. `trading_disabled`, `is_disabled`, `cancel_only`, `view_only`, `auction_mode`, and a status other than `online` make a product ineligible. `limit_only` stays eligible because a later phase can still use limit orders.
- `GET /key_permissions` reports `can_view`, `can_trade`, `can_transfer`, and sometimes `portfolio_uuid`. A key scoped to one portfolio cannot be pointed at another. `can_transfer` means the key can move or withdraw funds. The lab records that as a risk event and will refuse live trading while it is present. Phase 1 still allows the read-only sync so the operator can see the problem.
- Portfolio breakdown `spot_positions` quantities are JSON numbers in the published schema. Account balances and candle prices are strings. Any JSON number is converted with `Decimal(str(value))` and the snapshot is flagged `float_fields_used`. Those values are display and reconciliation inputs. They are not order sizes. Phase 1 places no orders.
- Coinbase App rate limiting is documented at 10,000 requests per hour per API key, with HTTP 429 `rate_limit_exceeded`. The client surfaces 429 and does not retry in a loop. The five-minute cycle planned for Phase 5 fits inside that budget. Per-endpoint burst limits are not documented on the page that states the hourly cap, so the lab treats every 429 as a real throttle.
- Global Derivatives moved to the Deribit-powered gateway on 1 October 2026. This lab does not call that gateway. Futures, perpetuals, margin, and converts are out of scope.
- Official fee rates are account-specific. The lab reads `fee_tier.taker_fee_rate` and `fee_tier.maker_fee_rate`. It does not ship a hardcoded production fee schedule. Mock mode returns labeled illustration rates.

References:

- [Advanced Trade overview](https://docs.cdp.coinbase.com/coinbase-app/advanced-trade-apis/overview)
- [REST scopes](https://docs.cdp.coinbase.com/coinbase-app/advanced-trade-apis/rest-scopes)
- [Python SDK](https://docs.cdp.coinbase.com/coinbase-app/advanced-trade-apis/sdk)
- [Get Product Candles](https://docs.cdp.coinbase.com/api-reference/advanced-trade-api/rest-api/products/get-product-candles)
- [Get API Key Permissions](https://docs.cdp.coinbase.com/api-reference/advanced-trade-api/rest-api/data-api/get-api-key-permissions)
- [Rate limiting](https://docs.cdp.coinbase.com/coinbase-app/api-architecture/rate-limiting)
- [SDK reference](https://coinbase.github.io/coinbase-advanced-py/coinbase.rest.html)

## What this system is

Coinbase lists some Solana-ecosystem tokens as ordinary spot pairs such as `SOL-USD`. The lab trades that centralized venue. It does not submit Solana transactions and it does not route through Jupiter, Raydium, Orca, or any other DEX. A later exchange adapter can add a DEX. The strategy, risk, and portfolio layers talk to an exchange protocol, not to Coinbase types.

The candidate universe is SOL, BONK, WIF, JUP, JTO, PYTH, RAY, ORCA, KMNO, DRIFT, and POPCAT. A symbol stays in the universe only when the configured venue currently lists an eligible USD pair. USDC is the fallback quote when USD is absent. Missing listings are reported as `not_listed`. They are not backfilled from another data vendor.

The operator's stated book is 0.777 SOL, about $54.68. That figure is the experimental paper inventory. The mock SOL-USD price is the fixed decimal `70.37`, so the marked paper value is exactly `0.777 * 70.37 = 54.67749` USD. The first successful mark becomes the saved starting capital. Unrealized P&L is measured from that mark, which is the start of the experiment. It is not a Coinbase-reported tax cost basis.

## Operating modes

| Mode | Phase 1 behavior |
| --- | --- |
| Paper | Default. Real or mock market data. Simulated inventory. No orders are sent. |
| Live | The settings API rejects `trading_mode` and `live_trading_enabled`. A separate confirmation requires the portfolio, capital, and risk acknowledgements, trade permission, no transfer permission, and a reconciled book. This process still does not submit orders unless `COINBASE_ORDER_SUBMISSION` is set. |
| Backtest | Schema only. The engine is Phase 4. |

Paper inventory and the exchange snapshot are different books. Syncing Coinbase never overwrites paper quantities. The overview shows the paper book as the experiment and the exchange book as a read-only observation.

Mock mode is the default (`USE_MOCK_EXCHANGE=true`). With that flag on, stored Coinbase credentials are ignored. Mock products are labeled `is_mock`. The mock universe deliberately disables ORCA and omits DRIFT so eligibility handling is visible without a network call. Those fixtures are not claims about the live venue.

## Repository layout

```
.
├── ARCHITECTURE.md
├── TASKS.md
├── README.md
├── .env.example
├── docker-compose.yml
├── backend/
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── alembic/
│   ├── app/
│   │   ├── main.py                 # FastAPI app, lifespan, handlers
│   │   ├── config.py               # Environment settings
│   │   ├── database.py             # Engine and sessions
│   │   ├── domain/                 # Money, time, risk profiles, pure valuation
│   │   ├── models/                 # SQLAlchemy models
│   │   ├── exchange/               # Protocol, mock, Coinbase read adapter
│   │   ├── services/               # Seed, sync, mark, overview
│   │   ├── security/               # Session tokens and log redaction
│   │   ├── api/                    # Routes and dependencies
│   │   └── schemas/                # Pydantic request and response models
│   └── tests/
└── frontend/
    ├── Dockerfile
    └── src/app/                    # Next.js dashboard
```

Later phases add packages under `backend/app` rather than new services:

| Package | Phase | Responsibility |
| --- | --- | --- |
| `marketdata` | 2 | Candle storage, freshness, scanner metrics |
| `indicators` | 2 | RSI, EMA, MACD, Bollinger, ATR, ROC, support and resistance |
| `scoring` | 2 | Configurable 0–100 score and buckets |
| `strategies` | 3 | Momentum, mean reversion, breakout |
| `risk` | 3 | Profile checks, cooldowns, drawdown, kill switch enforcement |
| `execution` | 3 then 5 | Paper fills, then live orders with client order ids |
| `backtest` | 4 | Walk-forward simulation and benchmarks |
| `scheduler` | 5 | One non-overlapping cycle, default 300 seconds |
| `intelligence` | 6 | Optional OpenAI structured signal. The risk engine can reject it. It has no order path. |

## Request path

```
Browser (Bearer session)
    → FastAPI
        → service
            → exchange protocol
                → MockExchange
                → CoinbaseReadOnlyExchange
            → SQLAlchemy
    → SQLite
```

The dashboard password is compared with `hmac.compare_digest`. A successful login returns an HMAC-signed token. The token is not a Coinbase credential. Coinbase secrets stay in the backend process.

Protected routes require `Authorization: Bearer`. `/health` and `/ready` stay public so Docker can probe them. `/ready` runs `SELECT 1`.

## Data model

SQLAlchemy 2 models and an Alembic migration create the full logical schema now. Phase 1 writes only the tables it needs. The rest stay empty until their phase.

Written in Phase 1:

- `application_settings` — one row, mode, risk parameters, whitelist, emergency stop
- `strategy_configurations` — four strategies, AI off
- `paper_balances` — simulated inventory
- `assets`, `market_snapshots`, `ohlcv_candles`
- `portfolio_snapshots`, `portfolio_balances` — `source` is `paper` or `exchange`
- `risk_events`, `audit_logs`

Created and unused until later phases:

- `technical_indicators`, `trading_signals`, `orders`, `trades`, `positions`
- `ai_analyses`, `bot_execution_logs`, `backtest_results`

Quantities, prices, fees, and P&L are Python `Decimal` values. SQLite stores them as text because its numeric affinity would turn them into binary floats. The same type compiles to `Numeric(36, 18)` on PostgreSQL. Timestamps are UTC. Other column types stay portable (`DateTime(timezone=True)`, `JSON`, `String`, `Boolean`). A later move to PostgreSQL is a URL change plus a migration rehearsal, not a model rewrite.

Stop-loss and take-profit columns, when a position exists, are instruction prices. They are not guaranteed fill prices. The Phase 1 schema has no open positions.

## Risk defaults

The aggressive profile is the experimental starting point. Every number below is an unvalidated hypothesis and is editable.

| Parameter | Conservative | Balanced | Aggressive |
| --- | ---: | ---: | ---: |
| Max position allocation | 10% | 25% | 50% |
| Stop-loss distance | 3% | 5% | 8% |
| Take-profit distance | 5% | 10% | 15% |
| Max open positions | 1 | 2 | 3 |
| Max daily loss | 3% | 5% | 10% |
| Max drawdown | 10% | 15% | 25% |

The drawdown row is an application default. The original brief required a drawdown limit and did not assign the three numbers. Max capital allocation defaults to 100% of the experimental book and is separate from per-position allocation. Trade cooldown defaults to 900 seconds. The paper cycle reads these stored numbers. It does not keep a second copy.

A paper cycle prices a buy at the ask plus 5 basis points and a sell at the bid minus 5 basis points, then charges the taker fee from Get Transaction Summary. Five basis points of slippage is a lab assumption. HOLD and NO_TRADE are normal outcomes. A stop or target is an instruction: the fill still pays the spread and slippage, so it can be worse than the instruction. The same client order id cannot fill twice. A live order row is stored before the venue call. A retry reads that client order id and does not place a second order. The worker submits a live order only after confirmation and only when this process is allowed to submit. Until then it fills the paper book.

A backtest uses the same rules on stored hourly candles. The first 60 percent is train, the next 20 percent is validation, and the remainder is out of sample. Walk-forward tests roll forward by the validation length. A signal fills at the next bar's open only when that bar is exactly one hour later. A missing hour is reported and not synthesized. Historical bid and ask were not stored, so the spread filter is not applied to the replay.

Changing the named profile copies that profile onto the numeric columns. A numeric field sent in the same request wins, and the overview reports whether the numbers still match the named profile.

## Portfolio sync

1. Resolve the data source. Mock wins when `USE_MOCK_EXCHANGE=true` or credentials are absent.
2. Read key permissions.
3. If `can_view` is false, stop.
4. If `can_transfer` is true, write a risk event and continue the read so the operator can see balances. Live trading stays unavailable.
5. Resolve the only portfolio this process may read: `COINBASE_PORTFOLIO_UUID`, else the key's `portfolio_uuid`, else the portfolio the operator selected. An env lock and a key lock that disagree are a hard error. Account-wide keys do not auto-pick the first portfolio.
6. Load the breakdown and the accounts for that portfolio id only.
7. Reconcile quantities. A mismatch sets `reconciliation_ok` false and writes a risk event. The snapshot is still stored.
8. Refresh whitelist product metadata and market snapshots.
9. Append an `exchange` portfolio snapshot.
10. Revalue the paper book from those prices. Paper quantities stay as they were.

Order and fill reads also require the selected portfolio and pass `retail_portfolio_id`. They return the venue's current page and cursor. Phase 1 does not place or cancel anything.

## Valuation

Paper cash is USD quantity plus USDC quantity. USDC is marked at 1 USD until a `USDC-USD` price exists. That peg is an assumption and is flagged when used.

Non-cash value is quantity times the latest USD price. Invested capital is the non-cash market value. Unrealized P&L is `(price - average_entry) * quantity` after the first mark sets the entry. Realized P&L and fees live on settings and stay at zero until paper fills exist.

Overview net return is `(total - starting_capital) / starting_capital`. The backtest net column also subtracts stored infrastructure and AI cost. Both stay zero until a real amount is entered. The passive comparison is hold 0.777 SOL, hold USD, each rule, and the combined rules.

Max drawdown is the peak-to-trough drop of paper snapshot totals. Daily performance compares the latest paper total with the latest snapshot at least 24 hours older. With less history the field is null.

## Security decisions

- Secrets come from the environment or a CDP key file path. `.env.example` has placeholders. `.gitignore` blocks `.env`, key files, and database files.
- Logs pass through a redaction filter for private-key blocks and fields named like secrets.
- The frontend receives portfolio and market payloads. It never receives the API key or secret.
- Dashboard authentication is a single administrator password.
- The emergency-stop flag persists. The worker reads it and skips the cycle. A venue error, a stale price, a wide or missing spread, or a 24 hour move beyond 25 percent blocks new entries. The 25 percent figure is a lab default.
- Health responses include the mode and whether live trading is enabled. They do not include balances.

## Phase boundaries

Phase 1 delivers scaffolding, the schema, a read-only venue adapter, portfolio selection and sync, paper valuation, a dark dashboard, Docker, and tests. It does not scan for scored opportunities, compute indicators, run strategies, simulate fills, backtest, schedule cycles, or call an LLM.

Opportunity weights from the brief (momentum 25, volume 20, indicators 20, trend 15, liquidity 10, risk-adjusted 10) and the score buckets (Avoid, Monitor, Potential, Strong, Very strong) belong to Phase 2. They will be configuration, not constants buried in a formula.

The passive comparison the project exists to answer — traded book versus holding 0.777 SOL, holding USD, and each strategy — waits for Phase 4. Until then the dashboard shows the paper mark and states that no strategy has traded.

## Local and production shape

Docker Compose runs the API and the Next.js app. SQLite lives on a named volume. Restart policy is `unless-stopped`. The same compose file is the inexpensive single-VM deployment. PostgreSQL, a secrets manager, and a process supervisor can replace the defaults later without moving business rules into the venue adapter.

Development and automated tests use the mock venue. They do not send real orders. They do not need Coinbase credentials.
