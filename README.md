# Solana Trading Lab

<p align="center">
  <img src="frontend/public/lab-mark.png" alt="Solana Trading Lab" width="240" />
</p>

Experimental spot-trading lab for Solana-ecosystem assets listed on Coinbase Advanced Trade. The paper book, the worker, and the optional model are in this tree. Live order submission stays off.

## Safety

- Default mode is paper trading. The settings screen cannot turn live trading on.
- `USE_MOCK_EXCHANGE=true` is the default. Stored Coinbase credentials are ignored while it is true.
- Order preview, placement, and cancel stay disabled unless `COINBASE_ORDER_SUBMISSION` is set. Leave it false.
- Create a CDP API key with view permission. Do not grant transfer permission.
- The optional model stays off until `OPENAI_API_KEY` is set and AI assisted is enabled. It cannot send an order.
- The lab reads only the portfolio you select, or `COINBASE_PORTFOLIO_UUID` when that lock is set.
- Dashboard login is an application password. The browser never receives the Coinbase key.

## Local development

Requires Python 3.12+ and Node.js 22+.

```bash
cp .env.example .env
# Put a real dashboard password and session secret in .env.
# Leave USE_MOCK_EXCHANGE=true.

cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
uvicorn app.main:app --reload --port 8000
```

In another shell:

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:3000 and sign in with `DASHBOARD_ADMIN_PASSWORD`. The API is http://localhost:8000 and its interactive schema is http://localhost:8000/docs.

The paper book starts at 0.777 SOL. The mock SOL-USD price is 70.37, so the exact mark is $54.67749 (about $54.68). Mock data labels itself. ORCA is listed and disabled, and DRIFT is omitted, so the availability table has something to reject. Those two fixtures are not claims about the live catalog.

Tests:

```bash
cd backend
pytest
```

## Connect a read-only Coinbase key

1. Create a CDP API key with view permission only.
2. Set `USE_MOCK_EXCHANGE=false`.
3. Set `COINBASE_API_KEY` and `COINBASE_API_SECRET`, or set `COINBASE_KEY_FILE` to the CDP JSON file.
4. Optionally set `COINBASE_PORTFOLIO_UUID` to lock the process to one portfolio.
5. Restart the API, sign in, choose the portfolio, and sync.

Sync reads balances, products, and prices. It does not send an order. If the key includes transfer permission, the sync is recorded as a risk event and live trading stays unavailable.

## Docker

```bash
cp .env.example .env
docker compose up --build
```

The API listens on port 8000 and the dashboard on port 3000. SQLite is stored in the `trading-data` volume. Both services restart unless stopped. The same file is the inexpensive single-VM deployment: copy the repo, set `.env`, and run Compose. Put a strong dashboard password in `.env` before exposing the host.

`NEXT_PUBLIC_API_URL` is baked into the frontend at build time. For a VM, set it to the browser-reachable API URL and rebuild the frontend.

## Google Cloud

The deploy unit is the Docker Compose file on one small VM. Two replicas would fight over the SQLite file. Cloud Run is a poor fit for the always-on worker.

Before a VM is reachable from the internet:

- Use a long `DASHBOARD_ADMIN_PASSWORD` and `DASHBOARD_SESSION_SECRET`. The local placeholders are not for a public host.
- Copy the Coinbase key file to the VM, mode `600`, and point `COINBASE_KEY_FILE` at it. Do not put the secret in the image or in git.
- Leave `COINBASE_ORDER_SUBMISSION` unset or false. Keep the key view-only.
- Set `SCHEDULER_ENABLED=true` only if the VM should run the paper worker.
- Set `CORS_ORIGINS` to the dashboard origin and rebuild the frontend with `NEXT_PUBLIC_API_URL` set to the public API origin.
- Put HTTPS in front of the two ports. The browser calls the API directly.

Leave `OPENAI_API_KEY` empty to keep the model off. Add it only when you want that review, and set the token prices to the prices on the OpenAI account.

## Layout

`ARCHITECTURE.md` records the venue limits, module boundaries, and the decisions later phases have to keep. `TASKS.md` is the phase checklist. Business rules live under `backend/app`. Coinbase-specific code stays in `backend/app/exchange`.

## What is not in this version

A backtest replays stored candles and does not send an order or change the paper book. The worker runs one paper cycle at a time. The emergency stop skips that cycle. Live submission stays off unless an administrator confirms the portfolio, capital, and risk limits and the process is explicitly allowed to submit orders. A paper cycle can fill the lab book from completed candles. The model can recommend BUY, SELL, or HOLD, and the risk engine can reject it. Overview net return is the paper mark against starting capital. The backtest net column also subtracts stored infrastructure and AI cost.
