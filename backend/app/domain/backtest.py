"""Replay stored candles. Missing bars are reported and never invented.

A signal uses only candles up to and including that bar. The fill, when the
next bar is exactly one interval later, is at that next bar's open. Historical
bid and ask were not stored, so the spread filter is not applied and the open
is adjusted by the paper slippage assumption.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal

from app.domain.constants import (
    BACKTEST_PERIODS_PER_YEAR,
    BACKTEST_TRAIN_FRACTION,
    BACKTEST_VALIDATION_FRACTION,
    GRANULARITY_SECONDS,
    PAPER_SLIPPAGE_BPS,
)
from app.domain.indicators import indicators_at
from app.domain.paper import fill_price, settle_fill
from app.domain.risk import OrderIntent, RiskLimits, review_order
from app.domain.strategies import BUY, SELL, decide
from app.domain.time import ensure_utc
from app.domain.valuation import max_drawdown_ratio, net_return_pct
from app.exchange.types import Candle

_HUNDRED = Decimal("100")
_ZERO = Decimal("0")
_ONE = Decimal("1")
ASSUMPTIONS = (
    "Train is the first 60 percent of stored bars, validation the next 20 percent, and the remainder is out of sample. Those fractions are lab defaults.",
    "A signal fills at the next bar's open only when that bar is exactly one interval later. Missing bars are counted and not synthesized.",
    "Historical bid and ask were not stored. The fill uses the next open plus 5 basis points of slippage, then the taker fee. The live spread filter is not applied.",
    "Sharpe and Sortino use a zero risk-free rate and annualize hourly returns with the square root of 8760.",
    "Hold USD converts the starting SOL once, at the first bar, with the same fee and slippage. Hold SOL never trades.",
    "Infrastructure and AI costs are the stored settings amounts. They are subtracted in net return and do not change the simulated fills. AI does not trade in this run.",
)


@dataclass(frozen=True)
class SampleWindow:
    name: str
    start_index: int
    end_index: int


@dataclass(frozen=True)
class Gap:
    product_id: str
    after: datetime
    before: datetime
    missing_bars: int


@dataclass
class Replay:
    starting: Decimal
    ending: Decimal
    fees: Decimal
    slippage: Decimal
    equity: list[Decimal]
    realized: list[Decimal]
    holding_hours: list[Decimal]
    trades: int
    skipped_gaps: int


@dataclass
class _Position:
    strategy_key: str
    quantity: Decimal
    entry: Decimal
    opened_at: datetime
    stop: Decimal
    target: Decimal


@dataclass
class _Pending:
    strategy_key: str
    side: str
    kind: str


@dataclass
class _Book:
    sol: Decimal
    usd: Decimal
    entry: Decimal | None
    positions: dict[str, _Position] = field(default_factory=dict)
    used_ids: set[str] = field(default_factory=set)
    fees: Decimal = _ZERO
    slippage: Decimal = _ZERO
    realized: list[Decimal] = field(default_factory=list)
    holding_hours: list[Decimal] = field(default_factory=list)
    trades: int = 0
    skipped_gaps: int = 0
    last_order_at: datetime | None = None
    peak: Decimal = _ZERO
    day_key: str | None = None
    day_start: Decimal = _ZERO


def find_gaps(product_id: str, candles: list[Candle], granularity: str) -> list[Gap]:
    step = timedelta(seconds=GRANULARITY_SECONDS[granularity])
    gaps: list[Gap] = []
    for previous, nxt in zip(candles, candles[1:]):
        elapsed = ensure_utc(nxt.start) - ensure_utc(previous.start)
        missing = int(elapsed / step) - 1
        if missing > 0:
            gaps.append(Gap(product_id, ensure_utc(previous.start), ensure_utc(nxt.start), missing))
    return gaps


def sample_windows(count: int) -> tuple[SampleWindow, ...]:
    """Split one stored series. The walk-forward tests roll forward by the validation length."""

    if count < 5:
        return ()
    train = max(1, int(BACKTEST_TRAIN_FRACTION * count))
    validation = max(1, int(BACKTEST_VALIDATION_FRACTION * count))
    if train + validation >= count:
        validation = max(1, count - train - 1)
    if train + validation >= count:
        return ()
    windows = [
        SampleWindow("train", 0, train),
        SampleWindow("validation", train, train + validation),
        SampleWindow("out_of_sample", train + validation, count),
    ]
    fold = 1
    cursor = 0
    while cursor + train + validation <= count and fold <= 12:
        test_start = cursor + train
        windows.append(SampleWindow(f"walk_forward_{fold}", test_start, test_start + validation))
        cursor += validation
        fold += 1
    return tuple(windows)


def signal_at(candles: list[Candle], index: int, strategy_key: str) -> str:
    prefix = candles[: index + 1]
    return decide(strategy_key, prefix, indicators_at(prefix, index)).action


def replay_book(
    candles: list[Candle],
    window: SampleWindow,
    strategy_keys: tuple[str, ...],
    *,
    limits: RiskLimits,
    fee_rate: Decimal,
    starting_sol: Decimal,
    granularity: str,
    hold: str | None = None,
) -> Replay:
    step = timedelta(seconds=GRANULARITY_SECONDS[granularity])
    if hold == "sol":
        return _hold_sol(candles, window, starting_sol)
    if hold == "usd":
        return _hold_usd(candles, window, starting_sol, fee_rate)
    book = _Book(sol=starting_sol, usd=_ZERO, entry=candles[window.start_index].close)
    equity: list[Decimal] = []
    pending: list[_Pending] = []
    for index in range(window.start_index, window.end_index):
        candle = candles[index]
        if pending:
            previous = candles[index - 1]
            if ensure_utc(candle.start) - ensure_utc(previous.start) != step:
                book.skipped_gaps += len(pending)
                pending = []
            else:
                _fill_pending(book, pending, candle, limits, fee_rate)
                pending = []
        _stop_or_target(book, candle, limits, fee_rate)
        marked = _mark(book, candle.close)
        book.peak = max(book.peak, marked)
        _roll_day(book, candle.start, marked)
        equity.append(marked)
        if index + 1 >= window.end_index:
            continue
        nxt = candles[index + 1]
        contiguous = ensure_utc(nxt.start) - ensure_utc(candle.start) == step
        for key in strategy_keys:
            action = signal_at(candles, index, key)
            if action not in {BUY, SELL}:
                continue
            if not contiguous:
                book.skipped_gaps += 1
                continue
            pending.append(_Pending(key, action, "exit" if action == SELL else "entry"))
    for position in book.positions.values():
        book.holding_hours.append(_hours(position.opened_at, candles[window.end_index - 1].start))
    starting = equity[0] if equity else _ZERO
    ending = equity[-1] if equity else _ZERO
    return Replay(starting, ending, book.fees, book.slippage, equity, book.realized, book.holding_hours, book.trades, book.skipped_gaps)


def performance(
    replay: Replay,
    *,
    infrastructure_cost: Decimal,
    ai_cost: Decimal,
) -> dict:
    returns = _returns(replay.equity)
    sharpe = _ratio(returns, downside=False)
    sortino = _ratio(returns, downside=True)
    wins = [item for item in replay.realized if item > 0]
    losses = [item for item in replay.realized if item < 0]
    win_rate = None if not replay.realized else Decimal(len(wins)) / Decimal(len(replay.realized)) * _HUNDRED
    profit_factor = None
    if losses:
        profit_factor = sum(wins, _ZERO) / abs(sum(losses, _ZERO))
    drawdown = max_drawdown_ratio(replay.equity)
    ending_net = replay.ending - infrastructure_cost - ai_cost
    holding = None
    if replay.holding_hours:
        holding = sum(replay.holding_hours, _ZERO) / Decimal(len(replay.holding_hours))
    return {
        "starting_capital": replay.starting,
        "ending_capital": replay.ending,
        "return_pct": net_return_pct(replay.ending, replay.starting),
        "net_ending": ending_net,
        "net_return_pct": net_return_pct(ending_net, replay.starting),
        "win_rate": win_rate,
        "profit_factor": profit_factor,
        "max_drawdown_pct": None if drawdown is None else drawdown * _HUNDRED,
        "sharpe": sharpe,
        "sortino": sortino,
        "avg_holding_hours": holding,
        "fees": replay.fees,
        "slippage_cost": replay.slippage,
        "infrastructure_cost": infrastructure_cost,
        "ai_cost": ai_cost,
        "trades": replay.trades,
        "skipped_gaps": replay.skipped_gaps,
    }


def _hold_sol(candles: list[Candle], window: SampleWindow, starting_sol: Decimal) -> Replay:
    equity = [starting_sol * candles[index].close for index in range(window.start_index, window.end_index)]
    return Replay(equity[0], equity[-1], _ZERO, _ZERO, equity, [], [], 0, 0)


def _hold_usd(candles: list[Candle], window: SampleWindow, starting_sol: Decimal, fee_rate: Decimal) -> Replay:
    first = candles[window.start_index]
    price = fill_price("SELL", bid=None, ask=None, mid=first.close, slippage_bps=PAPER_SLIPPAGE_BPS)
    assert price is not None
    fill = settle_fill("SELL", starting_sol, price, fee_rate, first.close)
    cash = fill.quote_delta
    slippage = (first.close - price) * starting_sol
    starting = starting_sol * first.close
    length = window.end_index - window.start_index
    equity = [starting, *([cash] * (length - 1))] if length > 1 else [cash]
    return Replay(starting, cash, fill.fee, slippage, equity, [fill.realized_pnl], [_ZERO], 1, 0)


def _fill_pending(book: _Book, pending: list[_Pending], candle: Candle, limits: RiskLimits, fee_rate: Decimal) -> None:
    ordered = sorted(pending, key=lambda item: 0 if item.side == SELL else 1)
    for item in ordered:
        _try_fill(book, item.strategy_key, item.side, item.kind, candle.open, candle.start, limits, fee_rate, None)


def _stop_or_target(book: _Book, candle: Candle, limits: RiskLimits, fee_rate: Decimal) -> None:
    for key, position in list(book.positions.items()):
        if candle.open <= position.stop:
            touch = candle.open
            kind = "stop"
        elif candle.low <= position.stop:
            touch = position.stop
            kind = "stop"
        elif candle.high >= position.target:
            touch = position.target
            kind = "take"
        else:
            continue
        _try_fill(book, key, SELL, kind, touch, candle.start, limits, fee_rate, position.quantity)


def _try_fill(
    book: _Book,
    strategy_key: str,
    side: str,
    kind: str,
    mid: Decimal,
    when: datetime,
    limits: RiskLimits,
    fee_rate: Decimal,
    requested: Decimal | None,
) -> None:
    price = fill_price(side, bid=None, ask=None, mid=mid, slippage_bps=PAPER_SLIPPAGE_BPS)
    if price is None:
        return
    equity = _mark(book, price)
    slot = _ZERO if price <= 0 else equity * limits.max_position_allocation_pct / _HUNDRED / price
    position = book.positions.get(strategy_key)
    if requested is None:
        if side == SELL and position is not None:
            requested = position.quantity
        elif side == SELL:
            requested = min(book.sol, slot)
        else:
            requested = slot
    client_id = f"{strategy_key}-{int(ensure_utc(when).timestamp())}-{side}-{kind}"
    intent = OrderIntent(
        side=side,
        requested_quantity=requested,
        price=price,
        fee_rate=fee_rate,
        is_exit=side == SELL,
        opens_new_position=side == BUY and position is None,
        duplicate=client_id in book.used_ids,
        spread_bps=_ZERO,
        base_available=book.sol,
        quote_available=book.usd,
        base_increment=Decimal("0.00000001"),
        base_min_size=Decimal("0.00000001"),
        quote_min_size=Decimal("0.01"),
        existing_position_notional=book.sol * price,
        invested_notional=book.sol * price,
        equity=equity,
        peak_equity=max(book.peak, equity),
        day_start_equity=book.day_start or equity,
        open_positions=len(book.positions),
        last_order_at=book.last_order_at,
        now=ensure_utc(when),
    )
    verdict = review_order(intent, limits)
    if not verdict.allowed:
        return
    fill = settle_fill(side, verdict.quantity, price, fee_rate, book.entry if side == SELL else None)
    if book.usd + fill.quote_delta < 0 or book.sol + fill.base_delta < 0:
        return
    book.used_ids.add(client_id)
    book.sol += fill.base_delta
    book.usd += fill.quote_delta
    book.fees += fill.fee
    book.slippage += abs(price - mid) * verdict.quantity
    book.last_order_at = ensure_utc(when)
    if side == BUY:
        _add_position(book, strategy_key, verdict.quantity, price, when, limits)
    else:
        book.trades += 1
        book.realized.append(fill.realized_pnl)
        _reduce_position(book, strategy_key, verdict.quantity, when)


def _add_position(book: _Book, key: str, quantity: Decimal, price: Decimal, when: datetime, limits: RiskLimits) -> None:
    current = book.positions.get(key)
    if current is None:
        book.positions[key] = _Position(
            key,
            quantity,
            price,
            ensure_utc(when),
            price * (_ONE - limits.stop_loss_pct / _HUNDRED),
            price * (_ONE + limits.take_profit_pct / _HUNDRED),
        )
    else:
        total = current.quantity + quantity
        current.entry = (current.quantity * current.entry + quantity * price) / total
        current.quantity = total
        current.stop = current.entry * (_ONE - limits.stop_loss_pct / _HUNDRED)
        current.target = current.entry * (_ONE + limits.take_profit_pct / _HUNDRED)
    if book.entry is None or book.sol == quantity:
        book.entry = price
    else:
        previous = book.sol - quantity
        if previous > 0 and book.entry is not None:
            book.entry = (previous * book.entry + quantity * price) / book.sol


def _reduce_position(book: _Book, key: str, quantity: Decimal, when: datetime) -> None:
    current = book.positions.get(key)
    if current is None:
        return
    current.quantity -= quantity
    if current.quantity <= 0:
        book.holding_hours.append(_hours(current.opened_at, when))
        book.positions.pop(key, None)
    if book.sol == 0:
        book.entry = None


def _mark(book: _Book, price: Decimal) -> Decimal:
    return book.usd + book.sol * price


def _roll_day(book: _Book, when: datetime, equity: Decimal) -> None:
    key = ensure_utc(when).date().isoformat()
    if key != book.day_key:
        book.day_key = key
        book.day_start = equity


def _hours(start: datetime, end: datetime) -> Decimal:
    return Decimal(str((ensure_utc(end) - ensure_utc(start)).total_seconds())) / Decimal("3600")


def _returns(equity: list[Decimal]) -> list[Decimal]:
    values: list[Decimal] = []
    for previous, current in zip(equity, equity[1:]):
        if previous > 0:
            values.append(current / previous - _ONE)
    return values


def _ratio(returns: list[Decimal], *, downside: bool) -> Decimal | None:
    if len(returns) < 2:
        return None
    mean = sum(returns, _ZERO) / Decimal(len(returns))
    if downside:
        squares = [item**2 for item in returns if item < 0]
        if not squares:
            return None
        deviation = (sum(squares, _ZERO) / Decimal(len(returns) - 1)).sqrt()
    else:
        variance = sum((item - mean) ** 2 for item in returns) / Decimal(len(returns) - 1)
        if variance == 0:
            return None
        deviation = variance.sqrt()
    if deviation == 0:
        return None
    return mean / deviation * BACKTEST_PERIODS_PER_YEAR.sqrt()
