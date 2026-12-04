"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { percent, usd } from "@/lib/format";

type Metrics = {
  return_pct: string | null;
  net_return_pct: string | null;
  max_drawdown_pct: string | null;
  sharpe: string | null;
  sortino: string | null;
  win_rate: string | null;
  profit_factor: string | null;
  avg_holding_hours: string | null;
  fees: string | null;
  slippage_cost: string | null;
  infrastructure_cost: string | null;
  ai_cost: string | null;
  trades: number;
  ending_capital: string | null;
};

type Window = { name: string; start: string; end: string; metrics: Metrics };
type Book = { strategy_key: string; windows: Window[] };
type Payload = {
  timeframe: string | null;
  fee_rate: string | null;
  slippage_bps: string | null;
  assumptions: string[];
  gaps: { product_id: string; missing_bars: number }[];
  books: Book[];
};

const LABELS: Record<string, string> = {
  hold_sol: "Hold 0.777 SOL",
  hold_usd: "Hold USD",
  momentum: "Momentum",
  mean_reversion: "Mean reversion",
  breakout: "Breakout",
  combined: "Combined rules",
};

export default function BacktestPage() {
  const [payload, setPayload] = useState<Payload | null>(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);

  useEffect(() => {
    api<Payload>("/api/backtest")
      .then(setPayload)
      .catch((err: Error) => setError(err.message));
  }, []);

  async function run() {
    setPending(true);
    setError("");
    try {
      setPayload(await api<Payload>("/api/backtest", { method: "POST" }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Backtest failed");
    } finally {
      setPending(false);
    }
  }

  if (error && !payload) return <p className="text-sm text-rose-300">{error}</p>;
  if (!payload) return <p className="text-sm text-zinc-500">Loading backtest…</p>;
  const gaps = payload.gaps.reduce((total, gap) => total + gap.missing_bars, 0);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="text-2xl font-semibold">Backtest</h1>
        <Button className="ml-auto" size="sm" onClick={run} disabled={pending}>
          {pending ? "Replaying…" : "Run backtest"}
        </Button>
      </div>
      <p className="max-w-3xl text-sm text-zinc-400">
        Replays stored {payload.timeframe || "ONE_HOUR"} candles. It does not send an order and does not change the paper book.
        {payload.fee_rate ? ` Taker fee ${payload.fee_rate}.` : ""} Slippage {payload.slippage_bps || "5"} bps.
      </p>
      {error ? <p className="text-sm text-rose-300">{error}</p> : null}
      <p className="text-sm text-zinc-300">{gaps === 0 ? "No missing bars in the stored series." : `${gaps} missing bars were reported and not filled in.`}</p>
      {payload.books.length === 0 ? (
        <p className="text-sm text-zinc-500">No study yet. Score markets once so SOL candles exist, then run the backtest.</p>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-white/10">
          <table className="w-full min-w-[980px] text-left text-sm">
            <thead className="bg-black/40 text-xs uppercase tracking-wide text-zinc-500">
              <tr>
                <th className="px-3 py-2">Book</th>
                <th className="px-3 py-2">Window</th>
                <th className="px-3 py-2">Return</th>
                <th className="px-3 py-2">Net</th>
                <th className="px-3 py-2">Drawdown</th>
                <th className="px-3 py-2">Sharpe</th>
                <th className="px-3 py-2">Sortino</th>
                <th className="px-3 py-2">Win rate</th>
                <th className="px-3 py-2">Trades</th>
              </tr>
            </thead>
            <tbody>
              {payload.books.flatMap((book) =>
                book.windows
                  .filter((window) => window.name === "out_of_sample" || window.name.startsWith("walk_forward"))
                  .map((window) => (
                    <tr key={`${book.strategy_key}-${window.name}`} className="border-t border-white/5">
                      <td className="px-3 py-2">{LABELS[book.strategy_key] || book.strategy_key}</td>
                      <td className="px-3 py-2">{window.name.replaceAll("_", " ")}</td>
                      <td className="px-3 py-2 font-mono">{percent(window.metrics.return_pct)}</td>
                      <td className="px-3 py-2 font-mono">{percent(window.metrics.net_return_pct)}</td>
                      <td className="px-3 py-2 font-mono">{percent(window.metrics.max_drawdown_pct)}</td>
                      <td className="px-3 py-2 font-mono">{window.metrics.sharpe ? Number(window.metrics.sharpe).toFixed(2) : "—"}</td>
                      <td className="px-3 py-2 font-mono">{window.metrics.sortino ? Number(window.metrics.sortino).toFixed(2) : "—"}</td>
                      <td className="px-3 py-2 font-mono">{percent(window.metrics.win_rate)}</td>
                      <td className="px-3 py-2 font-mono">{window.metrics.trades}</td>
                    </tr>
                  )),
              )}
            </tbody>
          </table>
        </div>
      )}
      <section className="max-w-3xl space-y-2">
        <h2 className="text-lg font-semibold">How the numbers are made</h2>
        {payload.assumptions.map((line) => (
          <p key={line} className="text-sm text-zinc-400">
            {line}
          </p>
        ))}
        {payload.books[0] ? (
          <p className="text-sm text-zinc-500">
            Stored infrastructure {usd(payload.books[0].windows[0]?.metrics.infrastructure_cost)} and AI{" "}
            {usd(payload.books[0].windows[0]?.metrics.ai_cost)} are subtracted only in the net column.
          </p>
        ) : null}
      </section>
    </div>
  );
}
